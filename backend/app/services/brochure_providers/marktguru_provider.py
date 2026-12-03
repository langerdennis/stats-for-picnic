from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import httpx

from app.services.brochure_providers.base import (
    BrochureProvider,
    FetchedBrochure,
    FetchedOffer,
    ProviderFetchResult,
    normalize_offer_pricing,
    parse_euro_to_cents,
)
from app.services.geo_service import normalize_chain

logger = logging.getLogger("stats_for_picnic.deals.marktguru")

MARKTGURU_OFFERS_URL = "https://api.marktguru.de/api/v1/offers/search"
MARKTGURU_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "de-DE,de;q=0.9",
    "x-clientkey": "WU/RH+PMGDi+gkVv/2/4134567890",
}

# Broad core German grocery search terms to gather representative weekly supermarket deals
# without spamming external servers (max 4 small queries per daily sync).
_CORE_SEARCH_TERMS = ("milch", "gemüse", "fleisch", "kaffee")


def _parse_mg_date(raw: Any) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        if "T" in raw:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def parse_marktguru_results(
    results: list[dict[str, Any]],
    allowed_chains: set[str],
) -> list[FetchedBrochure]:
    """Convert raw Marktguru search results into FetchedBrochure objects grouped by chain."""
    offers_by_chain: dict[str, list[FetchedOffer]] = {}
    chain_labels: dict[str, str] = {}
    seen_offer_ids: set[str] = set()

    for idx, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        adv = item.get("advertisers") or []
        adv_name = ""
        if isinstance(adv, list) and adv and isinstance(adv[0], dict):
            adv_name = str(adv[0].get("name") or "")
        elif isinstance(item.get("advertiser"), dict):
            adv_name = str(item["advertiser"].get("name") or "")
        if not adv_name:
            continue

        chain, chain_label, _ = normalize_chain(adv_name, adv_name)
        if allowed_chains and chain not in allowed_chains:
            continue
        chain_labels[chain] = chain_label

        prod = item.get("product") or {}
        brand_obj = item.get("brand") or {}
        prod_name = str(prod.get("name") or item.get("title") or "").strip()
        brand_name = str(brand_obj.get("name") or "").strip() if isinstance(brand_obj, dict) else ""
        if not prod_name and not brand_name:
            continue
        full_title = (
            f"{brand_name} {prod_name}".strip()
            if brand_name and brand_name.lower() not in prod_name.lower()
            else (prod_name or brand_name)
        )

        price_cents = parse_euro_to_cents(item.get("price"))
        if not price_cents:
            continue
        old_price = parse_euro_to_cents(item.get("oldPrice") or item.get("referencePrice"))

        ext_id = f"mg:{item.get('id') or f'{chain}_{idx}'}"
        if ext_id in seen_offer_ids:
            continue
        seen_offer_ids.add(ext_id)

        unit_obj = item.get("unit") or {}
        unit_name = str(unit_obj.get("shortName") or unit_obj.get("name") or "").strip()
        quantity = item.get("quantity")
        qty_str = f"{quantity} {unit_name}".strip() if quantity and unit_name else ""
        desc_raw = str(item.get("description") or "").strip()
        description = " · ".join(p for p in (qty_str, desc_raw) if p) or None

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
                external_id=ext_id,
                chain=chain,
                title=full_title[:250],
                brand=brand_name[:120] if brand_name else None,
                description=description,
                category=str((item.get("categories") or [{}])[0].get("name") or "")[:120]
                if item.get("categories")
                else None,
                price_cents=price_cents,
                regular_price_cents=old_price if old_price and old_price > price_cents else None,
                unit_price_text=str(item.get("referencePriceText") or "")[:120] or None,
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
        label = chain_labels.get(chain, chain.title())
        brochures.append(
            FetchedBrochure(
                external_id=f"marktguru:{chain}",
                chain=chain,
                chain_label=label,
                title=f"{label} Wochenangebote (Marktguru)",
                source_provider="marktguru",
                valid_from=offers[0].valid_from,
                valid_until=offers[0].valid_until,
                viewer_url=f"https://www.marktguru.de/b/{chain.replace('_', '-')}",
                offers=offers,
            )
        )
    return brochures


class MarktguruProvider(BrochureProvider):
    """Fetches regional German supermarket offers by postal code via Marktguru."""

    name = "marktguru"

    async def fetch(
        self,
        *,
        postal_code: str,
        lat: float,
        lon: float,
        chains: list[str],
        client: httpx.AsyncClient | None = None,
    ) -> ProviderFetchResult:
        allowed = set(chains)
        close_client = client is None
        http = client or httpx.AsyncClient(timeout=10.0, headers=MARKTGURU_HEADERS)
        try:
            all_results: list[dict[str, Any]] = []
            blocked = False
            for term in _CORE_SEARCH_TERMS:
                try:
                    resp = await http.get(
                        MARKTGURU_OFFERS_URL,
                        params={
                            "as": "web",
                            "limit": "40",
                            "offset": "0",
                            "q": term,
                            "zipCode": postal_code,
                        },
                    )
                    if resp.status_code in (401, 403, 429):
                        blocked = True
                        break
                    if resp.status_code == 200:
                        data = resp.json()
                        items = data.get("results") or []
                        if isinstance(items, list):
                            all_results.extend(items)
                except (httpx.HTTPError, ValueError) as exc:
                    logger.info("Marktguru query '%s' failed: %s", term, exc)

            if blocked and not all_results:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="blocked",
                    message="Marktguru erfordert aktuell einen gültigen Client-Key oder blockiert den Abruf (HTTP 401/403).",
                )

            brochures = parse_marktguru_results(all_results, allowed)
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
