from __future__ import annotations

import json
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Brochure, BrochureOffer, LocalSupermarket, OfferMatch, Product
from app.schemas import (
    BrochureOfferOut,
    BrochureOut,
    DealsConfigOut,
    DealsOverviewResponse,
    MatchedOfferOut,
    PicnicBaselineOut,
    ProviderDiagnosticOut,
    RankedSupermarketOut,
)
from app.services.settings_store import (
    KEY_DEALS_PROVIDER_STATUS_JSON,
    get_effective_deals_config,
    get_setting,
    is_demo_mode,
)

_HEALTHY_BUCKETS = {"produce", "protein", "whole_food"}
_PICNIC_ORDER_MINUTES = 5.0


def _format_eur(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    euros = abs(cents) / 100.0
    return f"{sign}{euros:.2f} €".replace(".", ",")


def _compute_travel_metrics(
    distance_km_one_way: float,
    drive_minutes_one_way: float,
    *,
    transport_mode: str,
    fuel_consumption: float,
    fuel_price_eur: float,
    wear_eur_per_km: float,
) -> tuple[float, float, int]:
    """Return (round_trip_km, round_trip_travel_minutes, fuel_cost_cents)."""
    round_trip_km = round(max(0.0, distance_km_one_way) * 2.0, 2)

    if transport_mode in ("car", "ev"):
        travel_min = round(max(1.0, drive_minutes_one_way) * 2.0, 1)
        energy_cost_per_km = (fuel_consumption / 100.0) * fuel_price_eur
        total_cost_eur = round_trip_km * (energy_cost_per_km + wear_eur_per_km)
        fuel_cost_cents = int(round(max(0.0, total_cost_eur) * 100.0))
        return round_trip_km, travel_min, fuel_cost_cents

    if transport_mode == "bike":
        # Average urban bike speed ~16 km/h + 2 min lock/unlock overhead
        travel_min = round((round_trip_km / 16.0) * 60.0 + 2.0, 1)
        return round_trip_km, travel_min, 0

    # Walk (~5 km/h)
    travel_min = round((round_trip_km / 5.0) * 60.0, 1)
    return round_trip_km, travel_min, 0


def _load_provider_diagnostics(db: Session) -> list[ProviderDiagnosticOut]:
    raw = get_setting(db, KEY_DEALS_PROVIDER_STATUS_JSON, "")
    if not raw:
        return []
    try:
        items = json.loads(raw)
        if not isinstance(items, list):
            return []
        return [ProviderDiagnosticOut.model_validate(item) for item in items]
    except (ValueError, TypeError):
        return []


def compute_deals_overview(db: Session) -> DealsOverviewResponse:
    """Compute weighted supermarket recommendations vs. Picnic baseline from cached SQLite data."""
    demo = is_demo_mode(db)
    raw_cfg = get_effective_deals_config(db)
    config = DealsConfigOut(**raw_cfg)  # type: ignore[arg-type]

    all_stores = list(
        db.scalars(select(LocalSupermarket).order_by(LocalSupermarket.distance_km.asc()))
    )
    stores = [
        s
        for s in all_stores
        if s.distance_source == "manual" or s.distance_km <= config.radius_km + 0.05
    ]
    in_radius_chains = {s.chain for s in stores}
    all_brochures = list(db.scalars(select(Brochure).order_by(Brochure.chain_label.asc())))
    brochures = [
        b
        for b in all_brochures
        if b.source_provider == "import" or not all_stores or b.chain in in_radius_chains
    ]
    visible_brochure_ids = {b.id for b in brochures}
    offers = [o for o in db.scalars(select(BrochureOffer)) if o.brochure_id in visible_brochure_ids]
    matches = list(db.scalars(select(OfferMatch).where(OfferMatch.dismissed.is_(False))))
    products_map: dict[str, Product] = {p.picnic_id: p for p in db.scalars(select(Product))}
    providers = _load_provider_diagnostics(db)

    picnic_time_cost_cents = int(
        round((_PICNIC_ORDER_MINUTES / 60.0) * config.hourly_time_value_eur * 100.0)
    )
    picnic_baseline = PicnicBaselineOut(
        distance_km=0.0,
        fuel_cost_cents=0,
        total_duration_minutes=_PICNIC_ORDER_MINUTES,
        time_cost_cents=picnic_time_cost_cents,
        net_benefit_cents=0,
        summary=(
            f"Picnic-Lieferung: 0 km Fahrt, 0,00 € Sprit, ca. {int(_PICNIC_ORDER_MINUTES)} Min. Bestellung "
            f"(Referenz-Baseline 0,00 €)."
        ),
    )

    if not config.configured and not stores:
        return DealsOverviewResponse(
            demo_mode=demo,
            config=config,
            recommended_choice="unconfigured",
            recommendation_headline="Standort eingeben, um Supermarkt-Angebote zu vergleichen",
            recommendation_detail=(
                "Gib deine Postleitzahl (und optional Straße) ein, um Prospekte in deiner Umgebung "
                "automatisch gegen dein Picnic-Kaufverhalten abzugleichen."
            ),
            picnic_baseline=picnic_baseline,
            providers=providers,
        )

    brochures_by_id = {b.id: b for b in brochures}
    brochures_by_chain: dict[str, list[Brochure]] = defaultdict(list)
    for b in brochures:
        brochures_by_chain[b.chain].append(b)
    # Prefer localized kaufDA brochures first for direct branch viewer links
    for b_list in brochures_by_chain.values():
        b_list.sort(key=lambda b: (0 if b.source_provider == "kaufda" else 1, -b.offer_count))

    offers_by_id = {o.id: o for o in offers}
    offers_by_chain: dict[str, list[BrochureOffer]] = defaultdict(list)
    for o in offers:
        offers_by_chain[o.chain].append(o)

    # Build MatchedOfferOut grouped by chain and brochure
    matches_by_chain: dict[str, list[MatchedOfferOut]] = defaultdict(list)
    matched_count_by_brochure: dict[int, int] = defaultdict(int)
    all_matched_out: list[MatchedOfferOut] = []

    for m in matches:
        offer = offers_by_id.get(m.offer_id)
        product = products_map.get(m.picnic_id)
        if offer is None or product is None:
            continue
        if offer.requires_app and not config.include_app_prices:
            continue
        brochure = brochures_by_id.get(offer.brochure_id)
        chain_label = brochure.chain_label if brochure else offer.chain.title()

        # Respect live toggle for cart boost cleanly without re-running matcher
        eff_weight = m.habit_weight
        if not config.use_cart_boost and m.in_live_cart:
            eff_weight = max(0.20, round(m.habit_weight - 0.30, 3))
        weighted_savings = int(round(m.estimated_savings_cents * eff_weight))

        out = MatchedOfferOut(
            match_id=m.id,
            offer_id=offer.id,
            chain=offer.chain,
            chain_label=chain_label,
            offer_title=offer.title,
            brand=offer.brand,
            description=offer.description,
            category=offer.category,
            price_cents=offer.price_cents,
            regular_price_cents=offer.regular_price_cents,
            unit_price_text=offer.unit_price_text,
            requires_app=offer.requires_app,
            app_condition=offer.app_condition,
            valid_from=offer.valid_from,
            valid_until=offer.valid_until,
            image_url=offer.image_url,
            brochure_url=brochure.viewer_url if brochure else None,
            page_number=offer.page_number,
            picnic_id=product.picnic_id,
            picnic_name=product.name,
            picnic_bucket=product.bucket,
            picnic_unit_quantity=product.unit_quantity,
            picnic_purchase_count=product.purchase_count,
            picnic_ref_price_cents=m.picnic_ref_price_cents,
            estimated_savings_cents=m.estimated_savings_cents,
            weighted_savings_cents=weighted_savings,
            savings_pct=m.savings_pct,
            habit_weight=eff_weight,
            in_live_cart=m.in_live_cart,
            match_type=m.match_type,
            match_source=m.match_source,
            confidence=m.confidence,
            reason=m.reason,
        )
        matches_by_chain[offer.chain].append(out)
        matched_count_by_brochure[offer.brochure_id] += 1
        all_matched_out.append(out)

    # Rank each supermarket
    ranked_stores: list[RankedSupermarketOut] = []
    for store in stores:
        chain_brochures = brochures_by_chain.get(store.chain, [])
        chain_offers = offers_by_chain.get(store.chain, [])
        raw_chain_matches = matches_by_chain.get(store.chain, [])

        # Deduplicate per picnic_id: keep single best deal per Picnic product at this supermarket
        best_per_product: dict[str, MatchedOfferOut] = {}
        for mo in raw_chain_matches:
            existing = best_per_product.get(mo.picnic_id)
            if existing is None or (mo.weighted_savings_cents, mo.estimated_savings_cents, mo.confidence) > (
                existing.weighted_savings_cents,
                existing.estimated_savings_cents,
                existing.confidence,
            ):
                best_per_product[mo.picnic_id] = mo

        dedup_matches = sorted(
            best_per_product.values(),
            key=lambda x: (x.weighted_savings_cents, x.in_live_cart, x.savings_pct),
            reverse=True,
        )

        # Only count positive-savings offers into gross savings (still display all matched staples)
        positive_matches = [m for m in dedup_matches if m.estimated_savings_cents > 0]
        gross_savings_cents = sum(m.weighted_savings_cents for m in positive_matches)
        max_gross_savings_cents = sum(m.estimated_savings_cents for m in positive_matches)
        matched_count = len(dedup_matches)
        cart_match_count = sum(1 for m in dedup_matches if m.in_live_cart)
        healthy_match_count = sum(1 for m in dedup_matches if m.picnic_bucket in _HEALTHY_BUCKETS)

        round_trip_km, travel_min_rt, fuel_cost_cents = _compute_travel_metrics(
            store.distance_km,
            store.drive_minutes,
            transport_mode=config.transport_mode,
            fuel_consumption=config.fuel_consumption,
            fuel_price_eur=config.fuel_price_eur,
            wear_eur_per_km=config.wear_eur_per_km,
        )

        base_shop_min = store.estimated_shop_minutes or config.default_shop_minutes
        in_store_minutes = round(
            base_shop_min + max(1, matched_count) * config.minutes_per_item, 1
        )
        total_duration_minutes = round(travel_min_rt + in_store_minutes, 1)

        # Extra time compared to Picnic's 5-minute app order
        extra_time_minutes = max(0.0, total_duration_minutes - _PICNIC_ORDER_MINUTES)
        time_cost_cents = int(
            round((extra_time_minutes / 60.0) * config.hourly_time_value_eur * 100.0)
        )

        net_benefit_cents = gross_savings_cents - fuel_cost_cents - time_cost_cents

        # Transparent 0-100 score anchored around 50 (break-even vs Picnic)
        # +10 € net -> ~90; 0 € net -> ~50; -10 € net -> ~10; small bonus for matched staples & healthy share
        if matched_count == 0:
            rec_score = max(0, min(25, int(round(20 - store.distance_km * 1.5))))
        else:
            net_component = 50.0 + (net_benefit_cents / 100.0) * 4.2
            coverage_bonus = min(10.0, matched_count * 1.2 + cart_match_count * 1.5)
            rec_score = int(round(max(0.0, min(100.0, net_component + coverage_bonus))))

        if matched_count == 0:
            if chain_offers:
                verdict = f"{len(chain_offers)} Prospekt-Angebote verfügbar (kein Picnic-Treffer)"
            else:
                verdict = "Keine passenden Prospekt-Angebote gefunden"
        elif net_benefit_cents >= 300:
            verdict = f"Lohnt sich deutlich (+{_format_eur(net_benefit_cents)} netto)"
        elif net_benefit_cents > 0:
            verdict = f"Leichter Netto-Vorteil (+{_format_eur(net_benefit_cents)})"
        elif max_gross_savings_cents - fuel_cost_cents - time_cost_cents > 0:
            verdict = "Lohnt sich nur, wenn du alle passenden Angebote mitnimmst"
        else:
            verdict = f"Picnic ist insgesamt günstiger ({_format_eur(net_benefit_cents)} netto)"

        brochure_url = next((b.viewer_url for b in chain_brochures if b.viewer_url), None)

        ranked_stores.append(
            RankedSupermarketOut(
                supermarket_id=store.id,
                chain=store.chain,
                chain_label=store.chain_label,
                name=store.name,
                address=store.address,
                distance_km=round(store.distance_km, 2),
                round_trip_km=round_trip_km,
                drive_minutes_one_way=round(store.drive_minutes, 1),
                drive_minutes_round_trip=travel_min_rt,
                distance_source=store.distance_source,
                estimated_shop_minutes=base_shop_min,
                in_store_minutes=in_store_minutes,
                total_duration_minutes=total_duration_minutes,
                enabled=store.enabled,
                brochure_count=len(chain_brochures),
                total_offer_count=len(chain_offers),
                matched_product_count=matched_count,
                cart_match_count=cart_match_count,
                healthy_match_count=healthy_match_count,
                gross_savings_cents=gross_savings_cents,
                max_gross_savings_cents=max_gross_savings_cents,
                fuel_cost_cents=fuel_cost_cents,
                time_cost_cents=time_cost_cents,
                net_benefit_cents=net_benefit_cents,
                recommendation_score=rec_score,
                verdict=verdict,
                brochure_url=brochure_url,
                top_matches=dedup_matches[:12],
            )
        )

    # Sort enabled stores first by net benefit & score, stores with offers ahead of empty ones
    ranked_stores.sort(
        key=lambda s: (
            s.enabled,
            s.matched_product_count > 0,
            s.total_offer_count > 0,
            s.net_benefit_cents,
            s.recommendation_score,
            -s.distance_km,
        ),
        reverse=True,
    )

    enabled_with_matches = [
        s for s in ranked_stores if s.enabled and s.matched_product_count > 0
    ]
    best_store = enabled_with_matches[0] if enabled_with_matches else None

    if best_store is not None and best_store.net_benefit_cents > 0:
        recommended_choice = "supermarket"
        headline = (
            f"Empfehlung: {best_store.name} ({best_store.distance_km:.1f} km) · "
            f"+{_format_eur(best_store.net_benefit_cents)} netto"
        )
        detail = (
            f"{best_store.matched_product_count} passende Angebote aus deinem Kaufverhalten "
            f"(erwartete Ersparnis {_format_eur(best_store.gross_savings_cents)}, "
            f"max. {_format_eur(best_store.max_gross_savings_cents)}) abzüglich "
            f"{_format_eur(best_store.fuel_cost_cents)} Fahrtkosten und "
            f"{int(round(best_store.total_duration_minutes))} Min. Gesamtdauer "
            f"({_format_eur(best_store.time_cost_cents)} Zeitwert)."
        )
    elif best_store is not None:
        recommended_choice = "picnic"
        headline = "Empfehlung diese Woche: Bei Picnic bleiben"
        detail = (
            f"Bester lokaler Markt wäre {best_store.name} ({best_store.distance_km:.1f} km) mit "
            f"{best_store.matched_product_count} Treffern ({_format_eur(best_store.gross_savings_cents)} "
            f"Brutto-Ersparnis), aber nach {_format_eur(best_store.fuel_cost_cents)} Fahrtkosten und "
            f"{int(round(best_store.total_duration_minutes))} Min. Einkaufsdauer bleiben "
            f"{_format_eur(best_store.net_benefit_cents)} netto."
        )
    elif offers:
        recommended_choice = "picnic"
        headline = f"{len(offers)} lokale Angebote geladen – noch keine Picnic-Treffer"
        detail = (
            f"Aus {len(brochures)} Prospekten in deiner Umgebung wurden {len(offers)} aktuelle Angebote "
            f"geladen. Durchsuche sie direkt unter „Alle Angebote“ oder synchronisiere deine "
            f"Picnic-Bestellungen für den automatischen Preisvergleich."
        )
    else:
        recommended_choice = "picnic"
        headline = "Aktuell bei Picnic bleiben – keine passenden Prospekt-Treffer"
        detail = (
            "Für deine gespeicherten Märkte liegen derzeit noch keine passenden Angebote vor. "
            "Starte einen Prospekt-Abruf oder importiere Angebote manuell."
        )

    brochures_out = [
        BrochureOut(
            id=b.id,
            chain=b.chain,
            chain_label=b.chain_label,
            title=b.title,
            valid_from=b.valid_from,
            valid_until=b.valid_until,
            source_provider=b.source_provider,
            viewer_url=b.viewer_url,
            cover_image_url=b.cover_image_url,
            offer_count=b.offer_count,
            matched_offer_count=matched_count_by_brochure.get(b.id, 0),
            fetched_at=b.fetched_at,
        )
        for b in brochures
    ]

    # Top deals across all enabled supermarkets
    enabled_chains = {s.chain for s in stores if s.enabled}
    top_deals = sorted(
        [m for m in all_matched_out if (not enabled_chains or m.chain in enabled_chains) and m.estimated_savings_cents > 0],
        key=lambda x: (x.weighted_savings_cents, x.in_live_cart, x.savings_pct),
        reverse=True,
    )[:20]

    return DealsOverviewResponse(
        demo_mode=demo,
        config=config,
        recommended_choice=recommended_choice,
        recommended_supermarket=best_store,
        recommendation_headline=headline,
        recommendation_detail=detail,
        picnic_baseline=picnic_baseline,
        supermarkets=ranked_stores,
        brochures=brochures_out,
        top_deals=top_deals,
        providers=providers,
        total_brochures=len(brochures_out),
        total_offers=len(offers),
        total_matches=len(all_matched_out),
    )


def _normalize_search_text(text: str) -> str:
    lowered = text.lower()
    return (
        lowered.replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def list_brochure_offers(
    db: Session,
    *,
    chain: str | None = None,
    q: str = "",
    only_matched: bool = False,
    only_healthy: bool = False,
    hide_app_only: bool = False,
    limit: int = 120,
) -> list[BrochureOfferOut]:
    """Return searchable & filterable brochure offers enriched with their best Picnic match."""
    brochures_map = {b.id: b for b in db.scalars(select(Brochure))}
    products_map = {p.picnic_id: p for p in db.scalars(select(Product))}

    best_match_by_offer: dict[int, OfferMatch] = {}
    for m in db.scalars(select(OfferMatch).where(OfferMatch.dismissed.is_(False))):
        cur = best_match_by_offer.get(m.offer_id)
        if cur is None or m.confidence > cur.confidence:
            best_match_by_offer[m.offer_id] = m

    stmt = select(BrochureOffer).order_by(BrochureOffer.chain.asc(), BrochureOffer.price_cents.asc())
    if chain and chain != "all":
        if chain == "aldi":
            stmt = stmt.where(BrochureOffer.chain.in_({"aldi", "aldi_sued", "aldi_nord"}))
        else:
            stmt = stmt.where(BrochureOffer.chain == chain)

    raw_offers = list(db.scalars(stmt))
    query_tokens = [tok for tok in q.strip().lower().split() if tok]
    query_tokens_norm = [_normalize_search_text(tok) for tok in query_tokens]
    results: list[BrochureOfferOut] = []

    for o in raw_offers:
        if hide_app_only and o.requires_app:
            continue
        match = best_match_by_offer.get(o.id)
        product = products_map.get(match.picnic_id) if match else None
        if only_matched and match is None:
            continue
        if only_healthy and (product is None or product.bucket not in _HEALTHY_BUCKETS):
            continue

        brochure = brochures_map.get(o.brochure_id)
        chain_label = brochure.chain_label if brochure else o.chain.title()

        if query_tokens:
            haystack_raw = " ".join(
                t
                for t in (
                    o.title,
                    o.brand or "",
                    o.description or "",
                    o.category or "",
                    chain_label,
                    o.chain,
                    product.name if product else "",
                )
            ).lower()
            haystack_norm = _normalize_search_text(haystack_raw)
            if not all(
                (tok in haystack_raw or norm_tok in haystack_norm)
                for tok, norm_tok in zip(query_tokens, query_tokens_norm, strict=True)
            ):
                continue

        results.append(
            BrochureOfferOut(
                id=o.id,
                brochure_id=o.brochure_id,
                chain=o.chain,
                chain_label=chain_label,
                title=o.title,
                brand=o.brand,
                description=o.description,
                category=o.category,
                price_cents=o.price_cents,
                regular_price_cents=o.regular_price_cents,
                unit_price_text=o.unit_price_text,
                requires_app=o.requires_app,
                app_condition=o.app_condition,
                valid_from=o.valid_from,
                valid_until=o.valid_until,
                image_url=o.image_url,
                brochure_url=brochure.viewer_url if brochure else None,
                page_number=o.page_number,
                matched_picnic_id=product.picnic_id if product else None,
                matched_picnic_name=product.name if product else None,
                matched_picnic_bucket=product.bucket if product else None,
                estimated_savings_cents=match.estimated_savings_cents if match else None,
                savings_pct=match.savings_pct if match else None,
                in_live_cart=match.in_live_cart if match else False,
            )
        )

    # Sort matched offers with highest savings first, then by regular discount %, then lowest price
    results.sort(
        key=lambda x: (
            x.matched_picnic_id is not None,
            x.in_live_cart,
            x.estimated_savings_cents or 0,
            (x.regular_price_cents - x.price_cents)
            if x.regular_price_cents and x.regular_price_cents > x.price_cents
            else 0,
            -x.price_cents,
        ),
        reverse=True,
    )
    return results[: max(1, min(300, limit))]
