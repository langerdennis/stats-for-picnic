from __future__ import annotations

import json
import logging
import re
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

logger = logging.getLogger("stats_for_picnic.deals.kaufda")

# Public Bonial/kaufDA content API endpoint used by kaufDA web frontend for brochures near coordinates
BONIAL_BROCHURES_URL = "https://www.kaufda.de/webapp/api/slots/brochureSearch"
KAUFDA_OFFERS_URL = "https://www.kaufda.de/webapp/api/slots/offerSearch"
KAUFDA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "de-DE,de;q=0.9",
}


def _parse_iso_date(raw: Any) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    try:
        if "T" in text:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _extract_kaufda_offers(
    payload: dict[str, Any], allowed_chains: set[str]
) -> dict[str, list[FetchedOffer]]:
    """Extract offers grouped by canonical chain from kaufDA/Bonial JSON responses."""
    offers_by_chain: dict[str, list[FetchedOffer]] = {}

    raw_items: list[dict[str, Any]] = []
    if isinstance(payload.get("offers"), list):
        raw_items = payload["offers"]
    elif isinstance(payload.get("_embedded"), dict):
        embedded = payload["_embedded"]
        if isinstance(embedded.get("offers"), list):
            raw_items = embedded["offers"]
        elif isinstance(embedded.get("contents"), list):
            for c in embedded["contents"]:
                if isinstance(c, dict) and isinstance(c.get("content"), dict):
                    raw_items.append(c["content"])
                elif isinstance(c, dict):
                    raw_items.append(c)

    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        publisher = item.get("publisher") or item.get("retailer") or {}
        pub_name = (
            publisher.get("name")
            if isinstance(publisher, dict)
            else str(item.get("publisherName") or item.get("retailerName") or "")
        )
        chain, _label, _shop_min = normalize_chain(pub_name, pub_name)
        if allowed_chains and chain not in allowed_chains:
            continue

        title = str(
            item.get("title")
            or item.get("name")
            or ((item.get("products") or [{}])[0].get("name") if item.get("products") else "")
            or ""
        ).strip()
        if not title:
            continue

        price_cents = (
            parse_euro_to_cents(item.get("price"))
            or parse_euro_to_cents(item.get("dealPrice"))
            or parse_euro_to_cents((item.get("deals") or [{}])[0].get("min") if item.get("deals") else None)
        )
        if not price_cents:
            continue

        reg_cents = (
            parse_euro_to_cents(item.get("regularPrice"))
            or parse_euro_to_cents(item.get("oldPrice"))
            or parse_euro_to_cents(item.get("referencePrice"))
        )
        brand = None
        if isinstance(item.get("brand"), dict):
            brand = item["brand"].get("name")
        elif isinstance(item.get("brand"), str):
            brand = item.get("brand")

        desc_parts = [
            str(item.get("description") or "").strip(),
            str(item.get("priceByBaseUnit") or item.get("unitPrice") or "").strip(),
        ]
        conds = item.get("priceConditions") or []
        if isinstance(conds, list):
            desc_parts.extend(str(c) for c in conds if c)
        description = " · ".join(p for p in desc_parts if p) or None

        image_url = None
        images = item.get("images") or item.get("imageUrl")
        if isinstance(images, str):
            image_url = images
        elif isinstance(images, list) and images:
            first = images[0]
            image_url = first.get("url") if isinstance(first, dict) else str(first)

        offer = normalize_offer_pricing(
            FetchedOffer(
                external_id=f"kaufda:{item.get('id') or item.get('offerId') or f'{chain}_{idx}'}",
                chain=chain,
                title=title[:250],
                brand=str(brand)[:120] if brand else None,
                description=description,
                category=str(item.get("categoryName") or item.get("category") or "")[:120] or None,
                price_cents=price_cents,
                regular_price_cents=reg_cents if reg_cents and reg_cents > price_cents else None,
                unit_price_text=str(item.get("priceByBaseUnit") or item.get("unitPrice") or "")[:120]
                or None,
                valid_from=_parse_iso_date(item.get("validFrom")),
                valid_until=_parse_iso_date(item.get("validUntil")),
                image_url=image_url[:500] if image_url else None,
                page_number=int(item["pageNumber"]) if str(item.get("pageNumber", "")).isdigit() else None,
            )
        )
        offers_by_chain.setdefault(chain, []).append(offer)

    return offers_by_chain


def _extract_kaufda_brochures(
    payload: dict[str, Any],
    allowed_chains: set[str],
    offers_by_chain: dict[str, list[FetchedOffer]],
) -> list[FetchedBrochure]:
    raw_items: list[dict[str, Any]] = []
    if isinstance(payload.get("brochures"), list):
        raw_items = payload["brochures"]
    elif isinstance(payload.get("_embedded"), dict):
        embedded = payload["_embedded"]
        if isinstance(embedded.get("brochures"), list):
            raw_items = embedded["brochures"]
        elif isinstance(embedded.get("contents"), list):
            for c in embedded["contents"]:
                if isinstance(c, dict) and isinstance(c.get("content"), dict):
                    raw_items.append(c["content"])
                elif isinstance(c, dict):
                    raw_items.append(c)

    brochures: list[FetchedBrochure] = []
    seen_chains: set[str] = set()
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        publisher = item.get("publisher") or item.get("retailer") or {}
        pub_name = (
            publisher.get("name")
            if isinstance(publisher, dict)
            else str(item.get("publisherName") or item.get("title") or "")
        )
        chain, chain_label, _ = normalize_chain(pub_name, pub_name)
        if allowed_chains and chain not in allowed_chains:
            continue
        if chain in seen_chains:
            continue
        seen_chains.add(chain)

        ext_id = str(item.get("id") or item.get("contentId") or f"{chain}_{idx}")
        title = str(item.get("title") or f"{chain_label} Wochenprospekt").strip()[:250]
        viewer_url = item.get("viewerUrl") or item.get("url")
        if not viewer_url and item.get("id"):
            viewer_url = f"https://www.kaufda.de/webapp/viewer/{item['id']}"

        cover = item.get("coverUrl") or item.get("previewImage")
        if isinstance(cover, dict):
            cover = cover.get("url")

        chain_offers = offers_by_chain.get(chain, [])
        brochures.append(
            FetchedBrochure(
                external_id=f"kaufda:{ext_id}",
                chain=chain,
                chain_label=chain_label,
                title=title,
                source_provider="kaufda",
                valid_from=_parse_iso_date(item.get("validFrom")),
                valid_until=_parse_iso_date(item.get("validUntil")),
                viewer_url=str(viewer_url)[:500] if viewer_url else None,
                cover_image_url=str(cover)[:500] if cover else None,
                offers=chain_offers,
            )
        )

    # Also synthesize brochure containers for chains that returned offers without brochure metadata
    for chain, offers in offers_by_chain.items():
        if chain in seen_chains or not offers:
            continue
        _, chain_label, _ = normalize_chain(chain, chain)
        brochures.append(
            FetchedBrochure(
                external_id=f"kaufda:offers:{chain}",
                chain=chain,
                chain_label=chain_label,
                title=f"{chain_label} Aktuelle Angebote (kaufDA)",
                source_provider="kaufda",
                valid_from=offers[0].valid_from,
                valid_until=offers[0].valid_until,
                viewer_url=f"https://www.kaufda.de/Geschaefte/{chain_label.replace(' ', '-')}",
                offers=offers,
            )
        )

    return brochures


def parse_next_data_from_html(html: str) -> dict[str, Any] | None:
    """Extract __NEXT_DATA__ JSON blob if an HTML page embeds Next.js props."""
    m = re.search(
        r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        html,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


class KaufdaProvider(BrochureProvider):
    """Fetches local German supermarket brochures & offers via kaufDA public web endpoints."""

    name = "kaufda"

    async def fetch(
        self,
        *,
        postal_code: str,
        lat: float,
        lon: float,
        chains: list[str],
        client: httpx.AsyncClient | None = None,
    ) -> ProviderFetchResult:
        # Round coordinates to ~1.1 km precision for privacy
        r_lat = round(lat, 2)
        r_lon = round(lon, 2)
        allowed = set(chains)

        close_client = client is None
        http = client or httpx.AsyncClient(
            timeout=12.0,
            headers=KAUFDA_HEADERS,
            follow_redirects=True,
        )
        try:
            brochure_payload: dict[str, Any] = {}
            offer_payload: dict[str, Any] = {}
            blocked = False

            params = {
                "lat": f"{r_lat:.2f}",
                "lng": f"{r_lon:.2f}",
                "zip": postal_code,
                "size": "80",
            }

            try:
                b_resp = await http.get(BONIAL_BROCHURES_URL, params=params)
                if b_resp.status_code in (401, 403, 429):
                    blocked = True
                elif b_resp.status_code == 200 and "json" in b_resp.headers.get("content-type", ""):
                    brochure_payload = b_resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                logger.info("kaufDA brochure endpoint unavailable: %s", exc)

            if not blocked:
                try:
                    o_resp = await http.get(KAUFDA_OFFERS_URL, params=params)
                    if o_resp.status_code in (401, 403, 429):
                        blocked = True
                    elif o_resp.status_code == 200 and "json" in o_resp.headers.get("content-type", ""):
                        offer_payload = o_resp.json()
                except (httpx.HTTPError, ValueError) as exc:
                    logger.info("kaufDA offer endpoint unavailable: %s", exc)

            if blocked:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="blocked",
                    message="kaufDA blockiert automatisierte Abrufe (HTTP 403/429). Bitte später erneut versuchen oder Angebote manuell importieren.",
                )

            offers_by_chain = _extract_kaufda_offers(offer_payload, allowed)
            brochures = _extract_kaufda_brochures(brochure_payload, allowed, offers_by_chain)

            total_offers = sum(len(b.offers) for b in brochures)
            if not brochures:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="empty",
                    message=f"kaufDA lieferte keine strukturierten Prospekte für PLZ {postal_code}.",
                )

            return ProviderFetchResult(
                provider_name=self.name,
                status="ok" if total_offers > 0 else "partial",
                message=f"{len(brochures)} Prospekte und {total_offers} Angebote über kaufDA geladen.",
                brochures=brochures,
            )
        except Exception as exc:
            logger.warning("KaufdaProvider failed unexpectedly: %s", exc)
            return ProviderFetchResult(
                provider_name=self.name,
                status="error",
                message=f"kaufDA-Abruf fehlgeschlagen: {exc}",
            )
        finally:
            if close_client:
                await http.aclose()
