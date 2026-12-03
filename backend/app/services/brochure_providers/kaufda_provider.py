from __future__ import annotations

import asyncio
import logging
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
    haversine_km,
    normalize_chain,
    resolve_chain_alias,
)

logger = logging.getLogger("stats_for_picnic.deals.kaufda")

# Verified public kaufDA JSON API endpoints used by the kaufDA web application
KAUFDA_SHELF_URL = "https://www.kaufda.de/api/shelf"
KAUFDA_SEARCH_URL = "https://www.kaufda.de/api/search"
KAUFDA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "de-DE,de;q=0.9",
}

_BERLIN_TZ = ZoneInfo("Europe/Berlin")

# Chain key -> kaufDA /api/search query string
_CHAIN_SEARCH_QUERIES: dict[str, str] = {
    "edeka": "EDEKA",
    "rewe": "REWE",
    "lidl": "Lidl",
    "kaufland": "Kaufland",
    "penny": "PENNY",
    "netto": "Netto Marken-Discount",
    "aldi_nord": "ALDI Nord",
    "aldi_sued": "ALDI Süd",
    "aldi": "ALDI",
    "norma": "NORMA",
    "globus": "Globus",
    "hit": "HIT",
    "tegut": "tegut",
    "famila": "famila",
    "combi": "Combi",
    "alnatura": "Alnatura",
    "denns": "Denns BioMarkt",
    "dm": "dm",
    "rossmann": "ROSSMANN",
    "mueller": "Müller",
}

_DEFAULT_SEARCH_CHAINS: tuple[str, ...] = (
    "rewe",
    "lidl",
    "edeka",
    "kaufland",
    "penny",
    "netto",
    "aldi_nord",
    "combi",
    "denns",
)

_MAX_SEARCH_CHAINS = 20
_MAX_BROCHURE_STORE_DIST_KM = 25.0


def _parse_iso_date(raw: Any) -> date | None:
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


def _extract_brochure_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract raw brochure content dicts from /api/shelf or /api/search payloads."""
    raw_items: list[dict[str, Any]] = []

    # 1) /api/shelf -> contents[]
    if isinstance(payload.get("contents"), list):
        for entry in payload["contents"]:
            if not isinstance(entry, dict):
                continue
            ctype = str(entry.get("contentType") or "")
            if ctype and ctype not in ("brochure", "brochurePremium", "brochure_premium"):
                continue
            content = entry.get("content")
            raw_items.append(content if isinstance(content, dict) else entry)

    # 2) /api/search -> searchResults.contents.brochures[]
    search_results = payload.get("searchResults")
    if isinstance(search_results, dict):
        sr_contents = search_results.get("contents")
        if isinstance(sr_contents, dict) and isinstance(sr_contents.get("brochures"), list):
            for entry in sr_contents["brochures"]:
                if not isinstance(entry, dict):
                    continue
                content = entry.get("content")
                raw_items.append(content if isinstance(content, dict) else entry)

    # 3) Legacy / flat mock fallback -> brochures[]
    if isinstance(payload.get("brochures"), list):
        for entry in payload["brochures"]:
            if isinstance(entry, dict):
                raw_items.append(entry)

    return raw_items


def _extract_offer_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract raw offer dicts from /api/search payloads (plus legacy flat shapes)."""
    search_results = payload.get("searchResults")
    if isinstance(search_results, dict):
        sr_contents = search_results.get("contents")
        if isinstance(sr_contents, dict) and isinstance(sr_contents.get("offers"), list):
            return [x for x in sr_contents["offers"] if isinstance(x, dict)]
    if isinstance(payload.get("offers"), list):
        return [x for x in payload["offers"] if isinstance(x, dict)]
    return []


def _build_localized_viewer_url(
    content_id: str,
    *,
    raw_url: Any = None,
    target_lat: float | None = None,
    target_lon: float | None = None,
    target_zip: str | None = None,
) -> str | None:
    base = str(raw_url).strip() if raw_url else ""
    if not base and content_id:
        base = f"https://www.kaufda.de/webapp/viewer/{content_id}"
    if not base:
        return None
    if "kaufda.de/webapp/viewer/" in base and target_lat is not None and target_lon is not None:
        sep = "&" if "?" in base else "?"
        qp = f"lat={target_lat:.4f}&lng={target_lon:.4f}"
        if target_zip:
            qp += f"&zip={target_zip}"
        base = f"{base}{sep}{qp}"
    return base[:500]


def _parse_brochure_metadata(
    raw_items: list[dict[str, Any]],
    *,
    allowed_chains: set[str],
    lat: float | None = None,
    lon: float | None = None,
    postal_code: str = "",
    store_locations: dict[str, tuple[str | None, float, float]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (meta_by_content_id, primary_brochure_by_chain) preferring nearest local branches."""
    meta_by_id: dict[str, dict[str, Any]] = {}
    by_chain: dict[str, dict[str, Any]] = {}
    best_rank_by_chain: dict[str, tuple[int, float, int]] = {}

    for idx, item in enumerate(raw_items):
        publisher = item.get("publisher") or item.get("retailer") or {}
        pub_name = (
            str(publisher.get("name") or "")
            if isinstance(publisher, dict)
            else str(item.get("publisherName") or item.get("title") or "")
        ).strip()
        if not pub_name:
            continue

        raw_chain, raw_label, _ = normalize_chain(pub_name, pub_name)
        chain, chain_label = resolve_chain_alias(
            raw_chain, raw_label, allowed_chains=allowed_chains, lat=lat
        )
        if not chain_in_allowed(chain, allowed_chains):
            continue
        if not allowed_chains and chain not in MAJOR_GROCERY_CHAINS and chain not in ("dm", "rossmann", "mueller"):
            continue

        content_id = str(item.get("contentId") or item.get("id") or f"{chain}_{idx}").strip()
        raw_title = str(item.get("title") or f"{chain_label} Wochenprospekt").strip()
        valid_from = _parse_iso_date(item.get("validFrom"))
        valid_until = _parse_iso_date(item.get("validUntil"))

        # Determine reference coordinate: prefer discovered local store for this chain, else user coords
        store_loc = (store_locations or {}).get(chain)
        ref_zip = (store_loc[0] if store_loc and store_loc[0] else None) or postal_code or None
        ref_lat = store_loc[1] if store_loc else lat
        ref_lon = store_loc[2] if store_loc else lon

        closest_store = item.get("closestStore") if isinstance(item.get("closestStore"), dict) else None
        cs_lat = closest_store.get("latitude") if closest_store else None
        cs_lon = closest_store.get("longitude") if closest_store else None
        cs_city = str(closest_store.get("city") or "").strip() if closest_store else ""
        cs_zip = str(closest_store.get("zip") or "").strip() if closest_store else ""

        branch_dist_km: float | None = None
        if cs_lat is not None and cs_lon is not None and ref_lat is not None and ref_lon is not None:
            branch_dist_km = haversine_km(ref_lat, ref_lon, float(cs_lat), float(cs_lon))

        # Ignore brochures explicitly tied to a distant branch (> 25 km from local store/user)
        if branch_dist_km is not None and branch_dist_km > _MAX_BROCHURE_STORE_DIST_KM:
            continue

        # Target coords for viewer URL: exact nearby closestStore when close, else local store / rounded user coords
        viewer_lat = float(cs_lat) if (cs_lat is not None and branch_dist_km is not None) else ref_lat
        viewer_lon = float(cs_lon) if (cs_lon is not None and branch_dist_km is not None) else ref_lon
        viewer_zip = cs_zip or ref_zip

        raw_viewer = item.get("viewerUrl") or item.get("url")
        cid_for_url = "" if content_id.startswith(f"{chain}_") else content_id
        viewer_url = _build_localized_viewer_url(
            cid_for_url,
            raw_url=raw_viewer,
            target_lat=viewer_lat,
            target_lon=viewer_lon,
            target_zip=viewer_zip,
        )

        # Annotate generic regional titles (e.g. "Dein Markt", "Aktuelle Angebote") with local branch city
        title = raw_title
        if cs_city and cs_city.lower() not in raw_title.lower() and len(raw_title) < 60:
            title = f"{raw_title} · {cs_city}"
        title = title[:250]

        cover = None
        header = item.get("header")
        if isinstance(header, dict) and isinstance(header.get("image"), dict):
            cover = header["image"].get("url")
        if not cover and isinstance(item.get("brochureImage"), dict):
            cover = item["brochureImage"].get("url")
        if not cover:
            raw_cover = item.get("coverUrl") or item.get("previewImage")
            cover = raw_cover.get("url") if isinstance(raw_cover, dict) else raw_cover

        meta = {
            "content_id": content_id,
            "chain": chain,
            "chain_label": chain_label,
            "title": title,
            "valid_from": valid_from,
            "valid_until": valid_until,
            "viewer_url": viewer_url,
            "cover_image_url": str(cover)[:500] if cover else None,
            "branch_dist_km": branch_dist_km,
        }
        if content_id not in meta_by_id or (
            meta_by_id[content_id].get("branch_dist_km") is None and branch_dist_km is not None
        ):
            meta_by_id[content_id] = meta
        if item.get("id") is not None:
            legacy_key = str(item["id"])
            if legacy_key not in meta_by_id or (
                meta_by_id[legacy_key].get("branch_dist_km") is None and branch_dist_km is not None
            ):
                meta_by_id[legacy_key] = meta

        # Rank primary brochure per chain:
        # 1) Has a verified local closestStore (0 = yes, 1 = no)
        # 2) Closest branch distance in km
        # 3) Original order (keeps weekly main brochure ahead of secondary promo leaflets at same store)
        rank = (0 if branch_dist_km is not None else 1, round(branch_dist_km or 999.0, 2), idx)
        if chain not in best_rank_by_chain or rank < best_rank_by_chain[chain]:
            best_rank_by_chain[chain] = rank
            by_chain[chain] = meta

    return meta_by_id, by_chain


def _extract_category_name(item: dict[str, Any]) -> str | None:
    cat_paths = item.get("categoryPaths")
    if isinstance(cat_paths, list) and cat_paths:
        first_path = cat_paths[0]
        if isinstance(first_path, list) and first_path:
            # Prefer leaf category name, fallback to parent
            for node in reversed(first_path):
                if isinstance(node, dict) and node.get("name"):
                    return str(node["name"]).strip()[:120]
    raw = item.get("categoryName") or item.get("category")
    return str(raw).strip()[:120] if raw else None


def _extract_offer_image(item: dict[str, Any]) -> str | None:
    offer_images = item.get("offerImages")
    if isinstance(offer_images, dict):
        url_map = offer_images.get("url")
        if isinstance(url_map, dict):
            for key in ("normal", "large", "thumbnail"):
                val = url_map.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()[:500]
        elif isinstance(url_map, str) and url_map.strip():
            return url_map.strip()[:500]

    images = item.get("images") or item.get("imageUrl")
    if isinstance(images, str) and images.strip():
        return images.strip()[:500]
    if isinstance(images, list) and images:
        first = images[0]
        val = first.get("url") if isinstance(first, dict) else str(first)
        if val:
            return str(val).strip()[:500]
    return None


def parse_kaufda_offers(
    raw_offers: list[dict[str, Any]],
    *,
    allowed_chains: set[str],
    brochure_meta_by_id: dict[str, dict[str, Any]],
    lat: float | None = None,
) -> dict[str, list[FetchedOffer]]:
    """Parse kaufDA /api/search offers grouped by canonical chain."""
    offers_by_chain: dict[str, list[FetchedOffer]] = {}
    seen_ids: set[str] = set()

    for idx, item in enumerate(raw_offers):
        publisher = item.get("publisher") or item.get("retailer") or {}
        pub_name = (
            str(publisher.get("name") or "")
            if isinstance(publisher, dict)
            else ""
        ).strip() or str(item.get("publisherName") or item.get("retailerName") or "").strip()
        if not pub_name:
            continue

        raw_chain, raw_label, _ = normalize_chain(pub_name, pub_name)
        chain, chain_label = resolve_chain_alias(
            raw_chain, raw_label, allowed_chains=allowed_chains, lat=lat
        )
        if not chain_in_allowed(chain, allowed_chains):
            continue
        if not allowed_chains and chain not in MAJOR_GROCERY_CHAINS and chain not in ("dm", "rossmann", "mueller"):
            continue

        raw_title = str(item.get("title") or item.get("name") or "").strip()
        if not raw_title:
            continue

        brand: str | None = None
        if isinstance(item.get("brand"), dict):
            brand = str(item["brand"].get("name") or "").strip() or None
        elif isinstance(item.get("brand"), str):
            brand = item["brand"].strip() or None

        # Prepend product brand if it adds real context (not already in title and not the store chain itself)
        title = raw_title
        if (
            brand
            and brand.lower() not in raw_title.lower()
            and brand.lower() not in (pub_name.lower(), chain_label.lower())
        ):
            title = f"{brand} {raw_title}".strip()

        prices = item.get("prices") if isinstance(item.get("prices"), dict) else {}
        price_cents = (
            parse_euro_to_cents(prices.get("mainPrice"))
            or parse_euro_to_cents(prices.get("mainPriceFormatted"))
            or parse_euro_to_cents(item.get("price"))
            or parse_euro_to_cents(item.get("dealPrice"))
        )
        if not price_cents:
            continue

        reg_cents = (
            parse_euro_to_cents(prices.get("secondaryPrice"))
            or parse_euro_to_cents(prices.get("secondaryPriceFormatted"))
            or parse_euro_to_cents(item.get("regularPrice"))
            or parse_euro_to_cents(item.get("oldPrice"))
        )

        unit_price_text = str(
            prices.get("priceByBaseUnit")
            or item.get("priceByBaseUnit")
            or item.get("unitPrice")
            or ""
        ).strip()

        desc_parts: list[str] = []
        for candidate in (item.get("description"), prices.get("description"), unit_price_text):
            if candidate and str(candidate).strip():
                text = str(candidate).strip()
                if text not in desc_parts:
                    desc_parts.append(text)
        conds = prices.get("conditions") or item.get("priceConditions") or []
        if isinstance(conds, list):
            for c in conds:
                c_str = str(c).strip()
                if c_str and c_str not in desc_parts:
                    desc_parts.append(c_str)
        description = " · ".join(desc_parts) or None

        parent = item.get("parentContent") if isinstance(item.get("parentContent"), dict) else {}
        parent_id = str(parent.get("id") or "")
        parent_legacy_id = str(parent.get("legacyId") or "")
        parent_meta = brochure_meta_by_id.get(parent_id) or brochure_meta_by_id.get(parent_legacy_id)

        page_num: int | None = None
        page_obj = parent.get("page")
        if isinstance(page_obj, dict) and str(page_obj.get("number", "")).isdigit():
            page_num = int(page_obj["number"])
        elif str(item.get("pageNumber", "")).isdigit():
            page_num = int(item["pageNumber"])

        valid_from = _parse_iso_date(item.get("validFrom")) or (
            parent_meta["valid_from"] if parent_meta else None
        )
        valid_until = _parse_iso_date(item.get("validUntil")) or (
            parent_meta["valid_until"] if parent_meta else None
        )

        ext_id = f"kaufda:{item.get('id') or item.get('offerId') or f'{chain}_{idx}'}"
        if ext_id in seen_ids:
            continue
        seen_ids.add(ext_id)

        offer = normalize_offer_pricing(
            FetchedOffer(
                external_id=ext_id[:128],
                chain=chain,
                title=title[:250],
                brand=brand[:120] if brand else None,
                description=description,
                category=_extract_category_name(item),
                price_cents=price_cents,
                regular_price_cents=reg_cents if reg_cents and reg_cents > price_cents else None,
                unit_price_text=unit_price_text[:120] or None,
                valid_from=valid_from,
                valid_until=valid_until,
                image_url=_extract_offer_image(item),
                page_number=page_num,
            )
        )
        offers_by_chain.setdefault(chain, []).append(offer)

    return offers_by_chain


def build_kaufda_brochures(
    primary_brochure_by_chain: dict[str, dict[str, Any]],
    offers_by_chain: dict[str, list[FetchedOffer]],
) -> list[FetchedBrochure]:
    """Combine brochure metadata with fetched offers per chain."""
    brochures: list[FetchedBrochure] = []
    seen_chains: set[str] = set()

    for chain, meta in primary_brochure_by_chain.items():
        chain_offers = offers_by_chain.get(chain, [])
        seen_chains.add(chain)
        brochures.append(
            FetchedBrochure(
                external_id=f"kaufda:{meta['content_id']}",
                chain=chain,
                chain_label=meta["chain_label"],
                title=meta["title"],
                source_provider="kaufda",
                valid_from=meta["valid_from"],
                valid_until=meta["valid_until"],
                viewer_url=meta["viewer_url"],
                cover_image_url=meta["cover_image_url"],
                offers=chain_offers,
            )
        )

    for chain, offers in offers_by_chain.items():
        if chain in seen_chains or not offers:
            continue
        label = get_chain_label(chain)
        brochures.append(
            FetchedBrochure(
                external_id=f"kaufda:offers:{chain}",
                chain=chain,
                chain_label=label,
                title=f"{label} Aktuelle Angebote (kaufDA)",
                source_provider="kaufda",
                valid_from=offers[0].valid_from,
                valid_until=offers[0].valid_until,
                viewer_url=f"https://www.kaufda.de/Geschaefte/{label.replace(' ', '-')}",
                offers=offers,
            )
        )

    return brochures


def _select_search_queries(chains: list[str], shelf_chains: set[str]) -> list[str]:
    """Select up to _MAX_SEARCH_CHAINS supermarket query names to fetch via /api/search."""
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

    # 1) Core German supermarket chains present in discovered local stores (in household priority order)
    for c in PRIORITY_GROCERY_ORDER:
        if c in chain_set:
            _add(c)
    # 2) Any remaining discovered local chains in distance order (e.g. dm, rossmann)
    for c in chains:
        _add(c)
    # 3) If no local stores were provided, use major grocery chains present on local shelf + defaults
    if not ordered:
        for c in _DEFAULT_SEARCH_CHAINS:
            if not shelf_chains or c in shelf_chains:
                _add(c)
        for c in _DEFAULT_SEARCH_CHAINS:
            _add(c)

    return ordered


class KaufdaProvider(BrochureProvider):
    """Fetches local German supermarket brochures & offers via kaufDA public JSON APIs."""

    name = "kaufda"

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
        # Round coordinates to ~1.1 km precision for privacy
        r_lat = round(lat, 2)
        r_lon = round(lon, 2)
        allowed = set(chains)

        close_client = client is None
        http = client or httpx.AsyncClient(
            timeout=14.0,
            headers=KAUFDA_HEADERS,
            follow_redirects=True,
        )
        try:
            blocked = False
            raw_brochures: list[dict[str, Any]] = []
            raw_offers: list[dict[str, Any]] = []

            # 1) Fetch local brochure shelf
            shelf_params = {
                "lat": f"{r_lat:.2f}",
                "lng": f"{r_lon:.2f}",
                "zip": postal_code,
                "page": "0",
                "size": "100",
            }
            try:
                s_resp = await http.get(KAUFDA_SHELF_URL, params=shelf_params)
                if s_resp.status_code in (401, 403, 429):
                    blocked = True
                elif s_resp.status_code == 200 and s_resp.text.lstrip().startswith("{"):
                    raw_brochures.extend(_extract_brochure_items(s_resp.json()))
            except (httpx.HTTPError, ValueError) as exc:
                logger.info("kaufDA shelf endpoint unavailable: %s", exc)

            if blocked:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="blocked",
                    message="kaufDA blockiert automatisierte Abrufe (HTTP 403/429). Bitte später erneut versuchen oder Angebote manuell importieren.",
                )

            brochure_meta_by_id, primary_by_chain = _parse_brochure_metadata(
                raw_brochures,
                allowed_chains=allowed,
                lat=lat,
                lon=lon,
                postal_code=postal_code,
                store_locations=store_locations,
            )

            # 2) Fetch current offers per local supermarket chain via /api/search (concurrent, bounded)
            queries = _select_search_queries(chains, set(primary_by_chain.keys()))
            sem = asyncio.Semaphore(5)

            async def _fetch_query(
                query: str, q_lat: float, q_lon: float
            ) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
                async with sem:
                    try:
                        resp = await http.get(
                            KAUFDA_SEARCH_URL,
                            params={
                                "lat": f"{round(q_lat, 2):.2f}",
                                "lng": f"{round(q_lon, 2):.2f}",
                                "query": query,
                                "offset": "0",
                                "limit": "100",
                            },
                        )
                        if resp.status_code in (401, 403, 429):
                            return True, [], []
                        if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                            data = resp.json()
                            return False, _extract_brochure_items(data), _extract_offer_items(data)
                    except (httpx.HTTPError, ValueError) as exc:
                        logger.info("kaufDA search query '%s' failed: %s", query, exc)
                    return False, [], []

            search_results = await asyncio.gather(*(_fetch_query(q, r_lat, r_lon) for q in queries))
            any_search_blocked = False
            for q_blocked, q_brochures, q_offers in search_results:
                if q_blocked:
                    any_search_blocked = True
                raw_brochures.extend(q_brochures)
                raw_offers.extend(q_offers)

            if any_search_blocked and not raw_brochures and not raw_offers:
                return ProviderFetchResult(
                    provider_name=self.name,
                    status="blocked",
                    message="kaufDA blockiert automatisierte Abrufe (HTTP 403/429). Bitte später erneut versuchen oder Angebote manuell importieren.",
                )

            brochure_meta_by_id, primary_by_chain = _parse_brochure_metadata(
                raw_brochures,
                allowed_chains=allowed,
                lat=lat,
                lon=lon,
                postal_code=postal_code,
                store_locations=store_locations,
            )
            offers_by_chain = parse_kaufda_offers(
                raw_offers,
                allowed_chains=allowed,
                brochure_meta_by_id=brochure_meta_by_id,
                lat=lat,
            )

            # 3) Retry zero-offer discovered chains at their own store coordinates (e.g. Combi in adjacent PLZ)
            if store_locations and not any_search_blocked:
                retry_tasks = []
                for chain in chains:
                    if offers_by_chain.get(chain):
                        continue
                    q = _CHAIN_SEARCH_QUERIES.get(chain)
                    s_loc = store_locations.get(chain)
                    if not q or not s_loc:
                        continue
                    s_zip, s_lat, s_lon = s_loc
                    if haversine_km(lat, lon, s_lat, s_lon) < 0.8 and (
                        not s_zip or s_zip == postal_code
                    ):
                        continue
                    retry_tasks.append((q, s_zip or postal_code, s_lat, s_lon))

                if retry_tasks:
                    retry_results = await asyncio.gather(
                        *(_fetch_query(q, s_lat, s_lon) for q, _sz, s_lat, s_lon in retry_tasks[:6])
                    )
                    added_any = False
                    for _blocked, q_brochures, q_offers in retry_results:
                        if q_brochures:
                            raw_brochures.extend(q_brochures)
                            added_any = True
                        if q_offers:
                            raw_offers.extend(q_offers)
                            added_any = True
                    if added_any:
                        brochure_meta_by_id, primary_by_chain = _parse_brochure_metadata(
                            raw_brochures,
                            allowed_chains=allowed,
                            lat=lat,
                            lon=lon,
                            postal_code=postal_code,
                            store_locations=store_locations,
                        )
                        offers_by_chain = parse_kaufda_offers(
                            raw_offers,
                            allowed_chains=allowed,
                            brochure_meta_by_id=brochure_meta_by_id,
                            lat=lat,
                        )

            brochures = build_kaufda_brochures(primary_by_chain, offers_by_chain)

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
