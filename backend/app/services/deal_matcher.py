from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import median

import httpx
from sqlalchemy import delete, desc, select
from sqlalchemy.orm import Session

from app.models import (
    BrochureOffer,
    CartSnapshot,
    Delivery,
    DeliveryItem,
    OfferMatch,
    Product,
    utcnow,
)
from app.services.brochure_providers.base import extract_pack_weight_g
from app.services.llm_enrichment import LLMEnrichmentError, match_offers_with_llm
from app.services.settings_store import get_effective_llm_config

logger = logging.getLogger("stats_for_picnic.deals.matcher")

_STOPWORDS: set[str] = {
    "bio",
    "frisch",
    "frische",
    "frischer",
    "frisches",
    "regional",
    "regionale",
    "natur",
    "original",
    "klassik",
    "classic",
    "gut",
    "günstig",
    "guenstig",
    "ja",
    "rewe",
    "edeka",
    "lidl",
    "aldi",
    "kaufland",
    "penny",
    "netto",
    "picnic",
    "beste",
    "wahl",
    "feine",
    "zart",
    "zarte",
    "mild",
    "milde",
    "extra",
    "vergine",
    "fairtrade",
    "msc",
    "fit",
    "light",
    "groesse",
    "größe",
    "stueck",
    "stück",
    "pack",
    "packung",
    "becher",
    "glas",
    "dose",
    "beutel",
    "flasche",
    "geschnitten",
    "gewaschen",
    "ungezuckert",
    "aromatisch",
    "essreif",
    "mix",
    "ampel",
    "medium",
    "im",
    "in",
    "der",
    "die",
    "das",
    "mit",
    "und",
    "aus",
    "von",
    "für",
    "fuer",
    "ohne",
    "all",
    "one",
}

# Compound-word mismatch guards: if product has key but NOT value, reject offer that contains value
_MISMATCH_GUARDS: dict[str, tuple[str, ...]] = {
    "tomaten": ("ketchup", "mark", "suppe", "soße", "sauce", "saft", "pesto"),
    "apfel": ("saft", "mus", "essig", "schorle", "kuchen", "strudel"),
    "äpfel": ("saft", "mus", "essig", "schorle", "kuchen", "strudel"),
    "milch": ("schoko", "kokos", "mandel", "hafer", "soja", "eis", "reis", "schnitte"),
    "käse": ("kuchen", "soße", "sauce", "spätzle", "chips"),
    "brot": ("aufstrich", "chips", "würfel"),
    "kartoffel": ("chips", "püree", "salat", "puffer"),
    "hähnchen": ("nuggets", "würstchen", "aufschnitt", "salat"),
    "hafer": ("drink", "milch", "keks", "kekse", "riegel"),
    "wasser": ("melone", "eis"),
    "bananen": ("chips", "nektar", "saft", "milch"),
}

_UNIT_TOKEN_RE = re.compile(r"^\d+(?:[.,]\d+)?(?:g|kg|ml|l|st|stk)?$")


@dataclass
class PurchaseProfileItem:
    picnic_id: str
    name: str
    unit_quantity: str | None
    parsed_weight_g: float | None
    picnic_category: str | None
    bucket: str
    is_food: bool
    ignored: bool
    purchase_count: int
    recent_90d_units: int
    avg_qty_per_order: float
    picnic_ref_price_cents: int
    picnic_unit: str | None  # "kg" | "l" | "pcs"
    picnic_unit_price_cents: int | None
    in_live_cart: bool
    habit_weight: float
    tokens: set[str]
    is_bio: bool


def _normalize_text(text: str) -> str:
    lowered = text.lower()
    lowered = lowered.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", " ", lowered).strip()


def _tokenize(text: str) -> set[str]:
    raw_lower = text.lower()
    # Keep raw umlaut words AND transliterated stems for solid German matching
    raw_words = re.findall(r"[a-zäöüß]{2,}", raw_lower)
    tokens: set[str] = set()
    for word in raw_words:
        if _UNIT_TOKEN_RE.match(word):
            continue
        if word in _STOPWORDS:
            continue
        norm = _normalize_text(word)
        if not norm or norm in _STOPWORDS or len(norm) < 3:
            continue
        tokens.add(norm)
        # Lightweight German plural/inflection trimming
        for suffix in ("en", "er", "es", "e", "n", "s"):
            if len(norm) >= 6 and norm.endswith(suffix):
                tokens.add(norm[: -len(suffix)])
                break
    return tokens


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _infer_picnic_unit(product: Product) -> tuple[str | None, float | None]:
    weight_or_pcs, unit = extract_pack_weight_g(product.unit_quantity, product.name)
    if unit in ("kg", "l") and weight_or_pcs and weight_or_pcs > 0:
        return unit, weight_or_pcs
    if unit == "pcs" and weight_or_pcs and weight_or_pcs > 0:
        return "pcs", weight_or_pcs
    if product.parsed_weight_g and product.parsed_weight_g > 0:
        if product.bucket == "beverage":
            return "l", product.parsed_weight_g
        return "kg", product.parsed_weight_g
    return None, None


def build_purchase_profile(
    db: Session,
    *,
    include_ignored: bool = False,
    use_cart_boost: bool = True,
    now: datetime | None = None,
) -> dict[str, PurchaseProfileItem]:
    """Build a weighted household purchase profile from Picnic deliveries, products, and live cart."""
    ref_now = _as_utc(now) or datetime.now(UTC)

    products = list(db.scalars(select(Product)))
    deliveries = {d.delivery_id: d for d in db.scalars(select(Delivery))}
    delivery_items = list(db.scalars(select(DeliveryItem)))

    # Live cart items
    cart_picnic_ids: set[str] = set()
    latest_cart = db.scalar(select(CartSnapshot).order_by(desc(CartSnapshot.id)).limit(1))
    if latest_cart and latest_cart.items_json:
        try:
            for item in json.loads(latest_cart.items_json):
                if isinstance(item, dict) and item.get("picnic_id"):
                    cart_picnic_ids.add(str(item["picnic_id"]))
        except (ValueError, TypeError):
            pass

    unit_prices_by_pid: dict[str, list[int]] = defaultdict(list)
    qtys_by_pid: dict[str, list[int]] = defaultdict(list)
    recent_90d_units: dict[str, int] = defaultdict(int)
    hits_by_pid: dict[str, int] = defaultdict(int)

    for di in delivery_items:
        qty = max(1, di.quantity or 1)
        unit_price = int(round((di.price_cents or 0) / qty)) if di.price_cents else 0
        if unit_price > 0:
            unit_prices_by_pid[di.picnic_id].append(unit_price)
        qtys_by_pid[di.picnic_id].append(qty)
        hits_by_pid[di.picnic_id] += 1
        d = deliveries.get(di.delivery_id)
        dt = _as_utc(d.delivery_time) if d else None
        if dt is not None and (ref_now - dt).days <= 90:
            recent_90d_units[di.picnic_id] += qty

    profile: dict[str, PurchaseProfileItem] = {}
    for p in products:
        if p.ignored and not include_ignored:
            continue
        prices = unit_prices_by_pid.get(p.picnic_id, [])
        ref_price = int(round(median(prices))) if prices else 0
        # Skip products with no price history and zero purchases unless in live cart
        in_cart = p.picnic_id in cart_picnic_ids
        total_hits = max(p.purchase_count or 0, hits_by_pid.get(p.picnic_id, 0))
        if total_hits <= 0 and not in_cart:
            continue

        avg_qty = (
            sum(qtys_by_pid[p.picnic_id]) / len(qtys_by_pid[p.picnic_id])
            if qtys_by_pid.get(p.picnic_id)
            else 1.0
        )
        p_unit, p_qty_val = _infer_picnic_unit(p)
        p_unit_price: int | None = None
        if ref_price > 0 and p_unit in ("kg", "l") and p_qty_val and p_qty_val > 0:
            p_unit_price = int(round(ref_price * (1000.0 / p_qty_val)))
        elif ref_price > 0 and p_unit == "pcs" and p_qty_val and p_qty_val > 0:
            p_unit_price = int(round(ref_price / p_qty_val))

        # Habit weight in [0.20, 1.0]: frequency + recency decay + optional live-cart boost
        freq_score = min(1.0, math.log1p(total_hits) / math.log1p(8))
        last_dt = _as_utc(p.last_purchased_at)
        if last_dt is not None:
            age_days = max(0, (ref_now - last_dt).days)
            recency_factor = math.exp(-age_days / 75.0)
        else:
            recency_factor = 0.6
        weight = 0.20 + 0.55 * freq_score * (0.45 + 0.55 * recency_factor)
        if in_cart and use_cart_boost:
            weight = min(1.0, weight + 0.35)
        weight = round(max(0.20, min(1.0, weight)), 3)

        tokens = _tokenize(p.name)
        if not tokens:
            continue

        profile[p.picnic_id] = PurchaseProfileItem(
            picnic_id=p.picnic_id,
            name=p.name,
            unit_quantity=p.unit_quantity,
            parsed_weight_g=p.parsed_weight_g,
            picnic_category=p.picnic_category,
            bucket=p.bucket,
            is_food=p.is_food,
            ignored=p.ignored,
            purchase_count=total_hits,
            recent_90d_units=recent_90d_units.get(p.picnic_id, 0),
            avg_qty_per_order=round(avg_qty, 2),
            picnic_ref_price_cents=ref_price,
            picnic_unit=p_unit,
            picnic_unit_price_cents=p_unit_price,
            in_live_cart=in_cart,
            habit_weight=weight,
            tokens=tokens,
            is_bio="bio" in p.name.lower(),
        )

    return profile


def _violates_mismatch_guard(product_name: str, offer_text: str) -> bool:
    p_low = product_name.lower()
    o_low = offer_text.lower()
    for base_word, forbidden_terms in _MISMATCH_GUARDS.items():
        if base_word in p_low:
            for term in forbidden_terms:
                if term in o_low and term not in p_low:
                    return True
    return False


def compute_savings_for_match(
    offer: BrochureOffer,
    item: PurchaseProfileItem,
) -> tuple[int, int, float]:
    """Return (picnic_ref_price_cents, estimated_savings_cents, savings_pct) fairly normalized."""
    # Cap typical weekly multiplier so bulk purchases stay realistic
    typical_mult = max(1.0, min(2.0, round(item.avg_qty_per_order)))

    # Best case: comparable normalized unit price (€/kg, €/l, or €/pc)
    if (
        item.picnic_unit_price_cents
        and offer.normalized_price_cents_per_unit
        and item.picnic_unit == offer.normalized_unit
        and item.picnic_ref_price_cents > 0
    ):
        picnic_u = item.picnic_unit_price_cents
        offer_u = offer.normalized_price_cents_per_unit
        # Guard against wildly implausible parsing outliers (e.g. > 5x difference)
        if 0.15 <= (offer_u / picnic_u) <= 5.0:
            unit_savings_ratio = max(0.0, (picnic_u - offer_u) / picnic_u)
            comparable_picnic_cents = int(round(item.picnic_ref_price_cents * typical_mult))
            savings_cents = int(round(comparable_picnic_cents * unit_savings_ratio))
            return comparable_picnic_cents, max(0, savings_cents), round(unit_savings_ratio * 100.0, 1)

    # Second best: direct pack comparison when Picnic ref price is known and sizes are roughly similar
    if item.picnic_ref_price_cents > 0 and offer.price_cents > 0:
        size_ok = True
        if item.parsed_weight_g and offer.pack_weight_g:
            ratio = offer.pack_weight_g / item.parsed_weight_g
            size_ok = 0.55 <= ratio <= 1.85
        if size_ok and offer.price_cents < item.picnic_ref_price_cents:
            comparable_picnic_cents = int(round(item.picnic_ref_price_cents * typical_mult))
            savings_cents = int(round((item.picnic_ref_price_cents - offer.price_cents) * typical_mult))
            pct = (
                (item.picnic_ref_price_cents - offer.price_cents) / item.picnic_ref_price_cents * 100.0
            )
            return comparable_picnic_cents, max(0, savings_cents), round(pct, 1)

    # Fallback: regular brochure price vs offer price
    if offer.regular_price_cents and offer.regular_price_cents > offer.price_cents:
        savings = offer.regular_price_cents - offer.price_cents
        pct = (savings / offer.regular_price_cents) * 100.0
        return offer.regular_price_cents, savings, round(pct, 1)

    return item.picnic_ref_price_cents, 0, 0.0


def match_offer_deterministic(
    offer: BrochureOffer,
    profile: dict[str, PurchaseProfileItem],
) -> tuple[PurchaseProfileItem, str, float, str] | None:
    """Rule + token-overlap matcher between a single brochure offer and the user's Picnic catalog."""
    offer_text = f"{offer.brand or ''} {offer.title} {offer.description or ''}".strip()
    offer_tokens = _tokenize(f"{offer.brand or ''} {offer.title}")
    if not offer_tokens:
        return None

    offer_norm_full = _normalize_text(offer.title)
    offer_is_bio = "bio" in offer.title.lower()

    best: tuple[float, PurchaseProfileItem, str, str] | None = None

    for item in profile.values():
        if _violates_mismatch_guard(item.name, offer_text):
            continue

        prod_norm_full = _normalize_text(item.name)
        overlap = offer_tokens & item.tokens
        # Also allow substring stem hits for German compound nouns (e.g. "haehnchenbrust" in "haehnchenbrustfilet")
        compound_hits = 0
        for ot in offer_tokens:
            if ot in overlap or len(ot) < 5:
                continue
            for pt in item.tokens:
                if len(pt) >= 5 and (ot in pt or pt in ot):
                    compound_hits += 1
                    break

        effective_hits = len(overlap) + 0.85 * compound_hits
        if effective_hits <= 0:
            continue

        denom = min(len(item.tokens), len(offer_tokens))
        recall_prod = effective_hits / max(1, len(item.tokens))
        precision_offer = effective_hits / max(1, len(offer_tokens))
        containment = effective_hits / max(1, denom)

        score = 0.50 * containment + 0.30 * recall_prod + 0.20 * precision_offer

        # Exact/near-exact full-name boost
        if prod_norm_full in offer_norm_full or offer_norm_full in prod_norm_full:
            score = max(score, 0.94)

        # Soft bio alignment bonus
        if item.is_bio and offer_is_bio:
            score = min(0.99, score + 0.05)

        # Require meaningful specificity so generic single short words don't cause noise
        if len(overlap) == 1 and compound_hits == 0:
            single_tok = next(iter(overlap))
            if len(single_tok) < 5 or recall_prod < 0.45:
                continue

        if score < 0.56:
            continue

        match_type = "exact" if score >= 0.84 else "similar"
        reason = (
            "Direkter Produkttreffer"
            if match_type == "exact"
            else "Ähnliches Produkt aus deinem Kaufverlauf"
        )
        if best is None or score > best[0]:
            best = (score, item, match_type, reason)

    if best is None:
        return None
    score, item, match_type, reason = best
    return item, match_type, round(min(0.99, score), 3), reason


async def match_all_brochure_offers(
    db: Session,
    *,
    use_llm: bool = True,
    use_cart_boost: bool = True,
    client: httpx.AsyncClient | None = None,
) -> int:
    """Match all current brochure offers against the user's purchase profile (2-stage hybrid)."""
    profile = build_purchase_profile(db, include_ignored=False, use_cart_boost=use_cart_boost)
    if not profile:
        return 0

    offers = list(db.scalars(select(BrochureOffer)))
    if not offers:
        return 0

    # Remember user-dismissed (offer_id, picnic_id) pairs so re-matching respects dismissals
    dismissed_pairs: set[tuple[int, str]] = {
        (m.offer_id, m.picnic_id)
        for m in db.scalars(select(OfferMatch).where(OfferMatch.dismissed.is_(True)))
    }

    # Clear non-dismissed matches and recompute cleanly
    db.execute(delete(OfferMatch).where(OfferMatch.dismissed.is_(False)))
    db.flush()

    matched_offer_ids: set[int] = set()
    created_count = 0

    # Stage 1: Fast deterministic matcher
    unmatched_offers: list[BrochureOffer] = []
    for offer in offers:
        res = match_offer_deterministic(offer, profile)
        if res is None:
            unmatched_offers.append(offer)
            continue
        item, match_type, confidence, reason = res
        if (offer.id, item.picnic_id) in dismissed_pairs:
            continue
        ref_cents, savings_cents, savings_pct = compute_savings_for_match(offer, item)
        db.add(
            OfferMatch(
                offer_id=offer.id,
                picnic_id=item.picnic_id,
                match_type=match_type,
                match_source="rule",
                confidence=confidence,
                picnic_ref_price_cents=ref_cents,
                picnic_unit_price_cents=item.picnic_unit_price_cents,
                estimated_savings_cents=savings_cents,
                savings_pct=savings_pct,
                habit_weight=item.habit_weight,
                in_live_cart=item.in_live_cart,
                reason=reason,
                dismissed=False,
                matched_at=utcnow(),
            )
        )
        matched_offer_ids.add(offer.id)
        created_count += 1

    # Stage 2: Optional DeepSeek Flash semantic matcher for remaining unmatched offers
    if use_llm and unmatched_offers:
        base_url, api_key, model, use_responses = get_effective_llm_config(db)
        if api_key:
            top_catalog = sorted(
                profile.values(),
                key=lambda x: (x.in_live_cart, x.habit_weight, x.purchase_count),
                reverse=True,
            )[:65]
            catalog_payload = [
                {
                    "picnic_id": it.picnic_id,
                    "name": it.name,
                    "unit_quantity": it.unit_quantity,
                    "category": it.picnic_category,
                }
                for it in top_catalog
            ]
            # Process up to 60 unmatched offers in batches of 30
            offer_map = {o.id: o for o in unmatched_offers[:60]}
            batch_list = list(offer_map.values())
            for i in range(0, len(batch_list), 30):
                chunk = batch_list[i : i + 30]
                offers_payload = [
                    {
                        "offer_id": o.id,
                        "title": o.title,
                        "brand": o.brand,
                        "description": o.description,
                        "category": o.category,
                    }
                    for o in chunk
                ]
                try:
                    llm_matches = await match_offers_with_llm(
                        offers_payload,
                        catalog_payload,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        use_responses_api=use_responses,
                        client=client,
                    )
                except LLMEnrichmentError as exc:
                    logger.warning("LLM offer matching skipped/failed: %s", exc)
                    break

                for lm in llm_matches:
                    if (
                        not lm.picnic_id
                        or lm.match_type == "none"
                        or lm.confidence < 0.65
                        or lm.offer_id not in offer_map
                        or lm.picnic_id not in profile
                    ):
                        continue
                    if (lm.offer_id, lm.picnic_id) in dismissed_pairs:
                        continue
                    offer = offer_map[lm.offer_id]
                    item = profile[lm.picnic_id]
                    ref_cents, savings_cents, savings_pct = compute_savings_for_match(offer, item)
                    db.add(
                        OfferMatch(
                            offer_id=offer.id,
                            picnic_id=item.picnic_id,
                            match_type=lm.match_type,
                            match_source="llm",
                            confidence=round(lm.confidence, 3),
                            picnic_ref_price_cents=ref_cents,
                            picnic_unit_price_cents=item.picnic_unit_price_cents,
                            estimated_savings_cents=savings_cents,
                            savings_pct=savings_pct,
                            habit_weight=item.habit_weight,
                            in_live_cart=item.in_live_cart,
                            reason=(lm.reason or "KI-Abgleich mit deinem Kaufverhalten")[:250],
                            dismissed=False,
                            matched_at=utcnow(),
                        )
                    )
                    created_count += 1

    db.commit()
    return created_count
