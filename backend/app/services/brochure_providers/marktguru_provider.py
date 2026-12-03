from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.services.brochure_providers.base import (
    BrochureProvider,
    FetchedBrochure,
    FetchedOffer,
    ProviderFetchResult,
    normalize_offer_pricing,
    parse_euro_to_cents,
)
from app.services.geo_service import (
    MAJOR_GROCERY_CHAINS,
    PRIORITY_GROCERY_ORDER,
    chain_in_allowed,
    get_chain_label,
    normalize_chain,
    resolve_chain_alias,
)

logger = logging.getLogger("stats_for_picnic.deals.marktguru")

MARKTGURU_HOME_URL = "https://www.marktguru.de/"
MARKTGURU_OFFERS_URL = "https://api.marktguru.de/api/v1/offers/search"

# Public Marktguru web app keys (automatically refreshed from marktguru.de HTML on 401)
_DEFAULT_API_KEY = "8Kk+pmbf7TgJ9nVj2cXeA7P5zBGv8iuutVVMRfOfvNE="
_DEFAULT_CLIENT_KEY = "WU/RH+PMGDi+gkZer3WbMelt6zcYHSTytNB7VpTia90="
_cached_keys: tuple[str, str] | None = None

_BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "de-DE,de;q=0.9",
}

_BERLIN_TZ = ZoneInfo("Europe/Berlin")

_API_KEY_RE = re.compile(r'"apiKey"\s*:\s*"([^"]+)"')
_CLIENT_KEY_RE = re.compile(r'"clientKey"\s*:\s*"([^"]+)"')

_CHAIN_SEARCH_QUERIES: dict[str, str] = {
    "aldi_sued": "aldi süd",
    "aldi_nord": "aldi nord",
    "aldi": "aldi",
    "lidl": "lidl",
    "rewe": "rewe",
    "edeka": "edeka",
    "kaufland": "kaufland",
    "penny": "penny",
    "netto": "netto marken-discount",
    "norma": "norma",
    "globus": "globus",
    "hit": "hit",
    "tegut": "tegut",
    "famila": "famila",
    "combi": "combi",
    "alnatura": "alnatura",
    "denns": "denns",
    "dm": "dm",
    "rossmann": "rossmann",
    "mueller": "müller",
}

_DEFAULT_CHAINS: tuple[str, ...] = (
    "rewe",
    "lidl",
    "aldi_sued",
    "aldi_nord",
    "edeka",
    "kaufland",
    "penny",
    "netto",
)

_CHAIN_APP_LABELS: dict[str, str] = {
    "lidl": "Lidl Plus App",
    "kaufland": "Kaufland Card",
    "rewe": "REWE Bonus App",
    "edeka": "EDEKA App",
    "penny": "PENNY App",
    "netto": "Netto App",
}

_MAX_SEARCH_CHAINS = 20


def _get_marktguru_headers() -> dict[str, str]:
    api_key, client_key = _cached_keys or (_DEFAULT_API_KEY, _DEFAULT_CLIENT_KEY)
    return {
        **_BASE_HEADERS,
        "x-apikey": api_key,
        "x-clientkey": client_key,
    }


async def _refresh_marktguru_keys(http: httpx.AsyncClient) -> tuple[str, str] | None:
    """Extract current public web apiKey & clientKey from marktguru.de homepage HTML."""
    global _cached_keys
    try:
        resp = await http.get(
            MARKTGURU_HOME_URL,
            headers={
                "User-Agent": _BASE_HEADERS["User-Agent"],
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "de-DE,de;q=0.9",
            },
            timeout=10.0,
        )
        if resp.status_code != 200:
            return None
        api_m = _API_KEY_RE.search(resp.text)
        client_m = _CLIENT_KEY_RE.search(resp.text)
        if api_m and client_m:
            _cached_keys = (api_m.group(1), client_m.group(1))
            logger.info("Refreshed Marktguru public web keys from homepage.")
            return _cached_keys
    except httpx.HTTPError as exc:
        logger.info("Failed to refresh Marktguru public keys: %s", exc)
    return None


def _parse_mg_date(raw: Any) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if "T" in text:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                return dt.astimezone(_BERLIN_TZ).date()
            return dt.date()
        return date.fromisoformat(text[:10])
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _format_mg_unit_price(reference_price: Any, unit_short: str) -> str | None:
    """Format Marktguru referencePrice (EUR per unit) into German unit price text."""
    if not isinstance(reference_price, (int, float)) or isinstance(reference_price, bool):
        return None
    val = float(reference_price)
    if val <= 0 or val > 500 or not unit_short:
        return None
    u_low = unit_short.strip().lower()
    if u_low in ("kg", "l", "stk", "stück", "st", "st."):
        label = "Stk" if u_low.startswith("st") else u_low
        return f"1 {label} = {val:.2f} €".replace(".", ",")
    return None


def _extract_mg_pack_weight(volume: Any, quantity: Any, unit_short: str) -> tuple[float | None, str]:
    """Return (pack_weight_g_or_ml, human_qty_text) from Marktguru volume/quantity/unit fields."""
    u_low = unit_short.strip().lower()
    vol = float(volume) if isinstance(volume, (int, float)) and not isinstance(volume, bool) and volume > 0 else None
    qty = float(quantity) if isinstance(quantity, (int, float)) and not isinstance(quantity, bool) and quantity > 0 else None

    if u_low in ("kg", "l"):
        # In Marktguru, volume is in kg/l (e.g. 0.4 kg), while quantity is pack count (e.g. 1.0 or 6.0)
        if vol is not None:
            total_base = vol * (qty if qty and qty > 1.0 and vol < 5.0 else 1.0)
            grams_or_ml = round(total_base * 1000.0, 1)
            if grams_or_ml < 1000:
                small_u = "g" if u_low == "kg" else "ml"
                return grams_or_ml, f"{int(round(grams_or_ml))} {small_u}"
            formatted = f"{total_base:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            return grams_or_ml, f"{formatted} {u_low}"
        if qty is not None:
            grams_or_ml = round(qty * 1000.0, 1)
            formatted = f"{qty:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            return grams_or_ml, f"{formatted} {u_low}"
    elif u_low in ("g", "ml"):
        val = vol or qty
        if val is not None:
            return round(val, 1), f"{int(round(val))} {u_low}"
    elif qty is not None and unit_short:
        val_str = f"{qty:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        return None, f"{val_str} {unit_short}"
    return None, ""


def parse_marktguru_results(
    results: list[dict[str, Any]],
    allowed_chains: set[str],
    *,
    lat: float | None = None,
) -> list[FetchedBrochure]:
    """Convert raw Marktguru search results into FetchedBrochure objects grouped by chain."""
    offers_by_chain: dict[str, list[FetchedOffer]] = {}
    chain_labels: dict[str, str] = {}
    chain_unique_names: dict[str, str] = {}
    seen_offer_ids: set[str] = set()

    for idx, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        adv = item.get("advertisers") or []
        adv_name = ""
        adv_unique_name = ""
        if isinstance(adv, list) and adv and isinstance(adv[0], dict):
            adv_name = str(adv[0].get("name") or "")
            adv_unique_name = str(adv[0].get("uniqueName") or "")
        elif isinstance(item.get("advertiser"), dict):
            adv_name = str(item["advertiser"].get("name") or "")
            adv_unique_name = str(item["advertiser"].get("uniqueName") or "")
        if not adv_name:
            continue

        raw_chain, raw_label, _ = normalize_chain(adv_name, adv_name)
        chain, chain_label = resolve_chain_alias(
            raw_chain, raw_label, allowed_chains=allowed_chains, lat=lat
        )
        if not chain_in_allowed(chain, allowed_chains):
            continue
        if not allowed_chains and chain not in MAJOR_GROCERY_CHAINS and chain not in ("dm", "rossmann", "mueller"):
            continue

        chain_labels[chain] = chain_label
        if adv_unique_name and chain not in chain_unique_names:
            chain_unique_names[chain] = adv_unique_name

        prod = item.get("product") or {}
        brand_obj = item.get("brand") or {}
        prod_name = str(prod.get("name") or item.get("title") or "").strip()
        brand_name = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else ""
        if not prod_name and not brand_name:
            continue

        # Avoid prepending store's own chain name (e.g. brand="ALDI Süd" on ALDI SÜD offers)
        brand_is_store = brand_name.lower() in (adv_name.lower(), chain_label.lower())
        if brand_name and not brand_is_store and brand_name.lower() not in prod_name.lower():
            full_title = f"{brand_name} {prod_name}".strip()
        else:
            full_title = prod_name or brand_name

        price_cents = parse_euro_to_cents(item.get("price"))
        if not price_cents:
            continue
        # Only oldPrice is the strikethrough/regular price; referencePrice is the base unit price!
        old_price = parse_euro_to_cents(item.get("oldPrice"))

        ext_id = f"mg:{item.get('id') or f'{chain}_{idx}'}"
        if ext_id in seen_offer_ids:
            continue
        seen_offer_ids.add(ext_id)

        unit_obj = item.get("unit") or {}
        unit_short = str(unit_obj.get("shortName") or unit_obj.get("name") or "").strip()
        pack_weight_g, qty_str = _extract_mg_pack_weight(
            item.get("volume"), item.get("quantity"), unit_short
        )
        desc_raw = str(item.get("description") or "").strip()
        desc_parts = [p for p in (qty_str, desc_raw) if p and p.lower() not in desc_raw.lower()] if desc_raw else ([qty_str] if qty_str else [])
        if desc_raw:
            desc_parts.append(desc_raw)
        description = " · ".join(desc_parts) or None

        unit_price_text = (
            str(item.get("referencePriceText") or "").strip()
            or _format_mg_unit_price(item.get("referencePrice"), unit_short)
            or None
        )

        # Marktguru spells the loyalty flag 'requiresLoyalityMembership'
        requires_loyalty = bool(
            item.get("requiresLoyalityMembership") or item.get("requiresLoyaltyMembership")
        )
        app_condition = _CHAIN_APP_LABELS.get(chain, "Händler-App") if requires_loyalty else None

        validity = (item.get("validityDates") or [{}])[0] if item.get("validityDates") else {}
        valid_from = _parse_mg_date(validity.get("from") if isinstance(validity, dict) else None)
        valid_until = _parse_mg_date(validity.get("to") if isinstance(validity, dict) else None)

        image_id = item.get("id")
        image_url = (
            f"https://mg2de.b-cdn.net/api/v1/offers/{image_id}/images/default/0/medium.webp"
            if image_id
            else None
        )

        offer = normalize_offer_pricing(
            FetchedOffer(
                external_id=ext_id[:128],
                chain=chain,
                title=full_title[:250],
                brand=brand_name[:120] if brand_name else None,
                description=description,
                category=str((item.get("categories") or [{}])[0].get("name") or "")[:120]
                if item.get("categories")
                else None,
                price_cents=price_cents,
                regular_price_cents=old_price if old_price and old_price > price_cents else None,
                unit_price_text=unit_price_text[:120] if unit_price_text else None,
                pack_weight_g=pack_weight_g,
                requires_app=requires_loyalty,
                app_condition=app_condition,
                valid_from=valid_from,
                valid_until=valid_until,
                image_url=image_url,
            )
        )
        offers_by_chain.setdefault(chain, []).append(offer)

    brochures: list[FetchedBrochure] = []
    for chain, offers in offers_by_chain.items():
        if not offers:
            continue
        label = chain_labels.get(chain) or get_chain_label(chain)
        unique_name = chain_unique_names.get(chain) or chain.replace("_", "-")
        brochures.append(
            FetchedBrochure(
                external_id=f"marktguru:{chain}",
                chain=chain,
                chain_label=label,
                title=f"{label} Wochenangebote (Marktguru)",
                source_provider="marktguru",
                valid_from=offers[0].valid_from,
                valid_until=offers[0].valid_until,
                viewer_url=f"https://www.marktguru.de/rp/{unique_name}-prospekte",
                offers=offers,
            )
        )
    return brochures


def _select_chain_queries(chains: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    chain_set = set(chains)

    def _add(chain_key: str) -> None:
        if chain_key in seen or len(ordered) >= _MAX_SEARCH_CHAINS:
            return
        q = _CHAIN_SEARCH_QUERIES.get(chain_key)
        if q:
            seen.add(chain_key)
            ordered.append(q)

    for c in PRIORITY_GROCERY_ORDER:
        if c in chain_set:
            _add(c)
    for c in chains:
        _add(c)
    if not ordered:
        for c in _DEFAULT_CHAINS:
            _add(c)
    return ordered


class MarktguruProvider(BrochureProvider):
    """Fetches regional German supermarket offers by postal code via Marktguru public API v1."""

    name = "marktguru"

    async def fetch(
        self,
        *,
        postal_code: str,
        lat: float,
        lon: float,
        chains: list[str],
        store_locations: dict[str, tuple[str | None, float, float]] | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> ProviderFetchResult:
        allowed = set(chains)
        queries = _select_chain_queries(chains)

        close_client = client is None
        http = client or httpx.AsyncClient(timeout=12.0, follow_redirects=True)
        try:
            headers = _get_marktguru_headers()
            key_refresh_lock = asyncio.Lock()
            keys_refreshed = False
            sem = asyncio.Semaphore(5)

            async def _fetch_term(term: str, zip_code: str) -> tuple[bool, list[dict[str, Any]]]:
                nonlocal headers, keys_refreshed
                async with sem:
                    params = {
                        "as": "web",
                        "limit": "100",
                        "offset": "0",
                        "q": term,
                        "zipCode": zip_code,
                    }
                    try:
                        resp = await http.get(MARKTGURU_OFFERS_URL, params=params, headers=headers)
                        if resp.status_code == 401:
                            async with key_refresh_lock:
                                if not keys_refreshed:
                                    keys_refreshed = True
                                    new_keys = await _refresh_marktguru_keys(http)
                                    if new_keys is not None:
                                        headers = _get_marktguru_headers()
                            resp = await http.get(MARKTGURU_OFFERS_URL, params=params, headers=headers)

                        if resp.status_code in (401, 403, 429):
                            return True, []
                        if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                            data = resp.json()
                            items = data.get("results") or []
                            if isinstance(items, list):
                                return False, items
                    except (httpx.HTTPError, ValueError) as exc:
                        logger.info("Marktguru query '%s' (PLZ %s) failed: %s", term, zip_code, exc)
                    return False, []

            query_results = await asyncio.gather(*(_fetch_term(q, postal_code) for q in queries))
            all_results: list[dict[str, Any]] = []
            blocked = False
            for q_blocked, items in query_results:
                if q_blocked:
                    blocked = True
                all_results.extend(items)

            if blocked and not all_results:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="blocked",
                    message="Marktguru erfordert aktuell einen gültigen Client-Key oder blockiert den Abruf (HTTP 401/403).",
                )

            brochures = parse_marktguru_results(all_results, allowed, lat=lat)

            # Retry zero-offer discovered chains with that store's own postal code (e.g. Combi in adjacent PLZ)
            if store_locations and not blocked:
                found_chains = {b.chain for b in brochures if b.offers}
                retry_pairs: list[tuple[str, str]] = []
                for chain in chains:
                    if chain in found_chains:
                        continue
                    q = _CHAIN_SEARCH_QUERIES.get(chain)
                    s_loc = store_locations.get(chain)
                    if not q or not s_loc:
                        continue
                    s_zip = (s_loc[0] or "").strip()
                    if s_zip and s_zip != postal_code:
                        retry_pairs.append((q, s_zip))

                if retry_pairs:
                    retry_results = await asyncio.gather(
                        *(_fetch_term(q, s_zip) for q, s_zip in retry_pairs[:6])
                    )
                    added = False
                    for _b, items in retry_results:
                        if items:
                            all_results.extend(items)
                            added = True
                    if added:
                        brochures = parse_marktguru_results(all_results, allowed, lat=lat)

            total_offers = sum(len(b.offers) for b in brochures)
            if not brochures:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="empty",
                    message=f"Marktguru lieferte keine Angebote für PLZ {postal_code}.",
                )

            return ProviderFetchResult(
                provider_name=self.name,
                status="ok",
                message=f"{len(brochures)} Prospekte und {total_offers} Angebote über Marktguru geladen.",
                brochures=brochures,
            )
        except Exception as exc:
            logger.warning("MarktguruProvider failed: %s", exc)
            return ProviderFetchResult(
                provider_name=self.name,
                status="error",
                message=f"Marktguru-Abruf fehlgeschlagen: {exc}",
            )
        finally:
            if close_client:
                await http.aclose()
