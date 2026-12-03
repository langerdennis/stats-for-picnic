from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("stats_for_picnic.geo")

USER_AGENT = "StatsForPicnic/0.4 (self-hosted grocery analytics; https://github.com/langerdennis/stats-for-picnic)"

NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_SEARCH_URL = "https://photon.komoot.io/api/"
KAUFDA_SHELF_FALLBACK_URL = "https://www.kaufda.de/api/shelf"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
OSRM_TABLE_URL = "https://router.project-osrm.org/table/v1/driving"


# Canonical chain registry: (chain_key, display_label, default_shop_minutes, match_patterns)
CHAIN_CATALOG: list[tuple[str, str, int, tuple[str, ...]]] = [
    ("aldi_sued", "ALDI Süd", 15, ("aldi süd", "aldi sued", "aldi-süd", "aldi-sued")),
    ("aldi_nord", "ALDI Nord", 15, ("aldi nord", "aldi-nord")),
    ("aldi", "ALDI", 15, ("aldi",)),
    ("lidl", "Lidl", 15, ("lidl",)),
    ("rewe", "REWE", 22, ("rewe", "nahkauf")),
    (
        "edeka",
        "EDEKA",
        22,
        ("edeka", "e center", "ecenter", "e-center", "marktkauf", "np-markt", "trinkgut", "nah & gut", "nah und gut", "diska"),
    ),
    ("kaufland", "Kaufland", 30, ("kaufland",)),
    ("penny", "PENNY", 15, ("penny",)),
    ("netto", "Netto Marken-Discount", 15, ("netto marken", "netto-marken", "netto")),
    ("norma", "NORMA", 15, ("norma",)),
    ("globus", "Globus", 32, ("globus",)),
    ("hit", "HIT", 24, (" hit markt", " hit ")),
    ("tegut", "tegut...", 20, ("tegut",)),
    ("famila", "famila", 26, ("famila",)),
    ("combi", "Combi", 20, ("combi",)),
    ("alnatura", "Alnatura", 18, ("alnatura",)),
    ("denns", "Denn's BioMarkt", 18, ("denn's", "denns")),
    ("dm", "dm-drogerie markt", 12, ("dm-drogerie", "dm drogerie")),
    ("rossmann", "ROSSMANN", 12, ("rossmann",)),
    ("mueller", "Müller", 15, ("müller", "mueller")),
]

_CHAIN_LABEL_BY_KEY: dict[str, str] = {key: label for key, label, _, _ in CHAIN_CATALOG}

# Core German supermarket chains ordered by household coverage for brochure queries
PRIORITY_GROCERY_ORDER: tuple[str, ...] = (
    "rewe",
    "lidl",
    "edeka",
    "aldi_sued",
    "aldi_nord",
    "aldi",
    "kaufland",
    "penny",
    "netto",
    "combi",
    "famila",
    "norma",
    "globus",
    "hit",
    "denns",
    "alnatura",
    "tegut",
)

# B2B / wholesale names that must NOT be grouped into consumer retail chains (e.g. EDEKA Foodservice)
_WHOLESALE_EXCLUSION_PATTERNS: tuple[str, ...] = (
    "foodservice",
    "handelshof",
    "großmarkt",
    "grossmarkt",
    "c+c",
    "c&c",
    "cash & carry",
    "cash and carry",
    "metro gastro",
    "selgros",
)

# Well-known major German food supermarket chains prioritized for brochure lookups
MAJOR_GROCERY_CHAINS: set[str] = set(PRIORITY_GROCERY_ORDER)


class GeoServiceError(Exception):
    """Raised when geocoding or supermarket discovery fails."""


@dataclass(frozen=True)
class GeocodedLocation:
    lat: float
    lon: float
    postal_code: str
    city: str
    street: str
    display_name: str


@dataclass
class DiscoveredSupermarket:
    osm_id: str
    chain: str
    chain_label: str
    name: str
    address: str | None
    postal_code: str | None
    city: str | None
    lat: float
    lon: float
    distance_km: float = 0.0
    drive_minutes: float = 0.0
    distance_source: str = "haversine"
    estimated_shop_minutes: int = 20


def normalize_chain(name: str | None, brand: str | None = None) -> tuple[str, str, int]:
    """Map an arbitrary store/advertiser name to (chain_key, chain_label, default_shop_minutes)."""
    combined = f" {(brand or '').strip()} {(name or '').strip()} ".lower()
    combined = re.sub(r"\s+", " ", combined)

    # Do not map B2B wholesale chains (e.g. "EDEKA Foodservice", "Handelshof") to consumer supermarkets
    if any(pat in combined for pat in _WHOLESALE_EXCLUSION_PATTERNS):
        clean_ws = (brand or name or "Großhandel").strip()
        slug_ws = re.sub(r"[^a-z0-9]+", "_", clean_ws.lower()).strip("_") or "wholesale"
        return f"wholesale_{slug_ws}"[:48], clean_ws[:120], 30

    # Exact short brand checks first (e.g. "dm", "hit")
    stripped_brand = (brand or name or "").strip().lower()
    if stripped_brand == "dm":
        return "dm", "dm-drogerie markt", 12
    if stripped_brand == "hit":
        return "hit", "HIT", 24

    for key, label, shop_min, patterns in CHAIN_CATALOG:
        for pat in patterns:
            if pat in combined:
                return key, label, shop_min

    clean_name = (brand or name or "Supermarkt").strip()
    slug = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "other"
    return slug[:48], clean_name[:120], 20


def get_chain_label(chain: str) -> str:
    """Return canonical German display label for a chain key."""
    return _CHAIN_LABEL_BY_KEY.get(chain, chain.replace("_", " ").title())


def resolve_chain_alias(
    chain: str,
    chain_label: str | None = None,
    *,
    allowed_chains: set[str] | None = None,
    lat: float | None = None,
) -> tuple[str, str]:
    """Align generic 'aldi' with regional 'aldi_sued'/'aldi_nord' based on local stores or latitude."""
    label = chain_label or get_chain_label(chain)
    if chain == "aldi":
        if allowed_chains:
            if "aldi_sued" in allowed_chains and "aldi_nord" not in allowed_chains:
                return "aldi_sued", "ALDI Süd"
            if "aldi_nord" in allowed_chains and "aldi_sued" not in allowed_chains:
                return "aldi_nord", "ALDI Nord"
        if lat is not None:
            if lat >= 51.35:
                return "aldi_nord", "ALDI Nord"
            return "aldi_sued", "ALDI Süd"
    return chain, label


def chain_in_allowed(chain: str, allowed_chains: set[str]) -> bool:
    """Return True if chain matches allowed_chains (accounting for aldi <-> aldi_sued/aldi_nord)."""
    if not allowed_chains:
        return True
    if chain in allowed_chains:
        return True
    if chain == "aldi" and ("aldi_sued" in allowed_chains or "aldi_nord" in allowed_chains):
        return True
    return chain in ("aldi_sued", "aldi_nord") and "aldi" in allowed_chains


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS84 points in kilometers."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


def estimate_road_distance_and_minutes(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> tuple[float, float]:
    """Estimate road distance (km) and driving time (minutes) via detour factor."""
    straight = haversine_km(lat1, lon1, lat2, lon2)
    road_km = max(0.2, round(straight * 1.28, 2))
    # Urban/suburban average ~34 km/h plus 2 minutes parking/traffic overhead
    minutes = round((road_km / 34.0) * 60.0 + 2.0, 1)
    return road_km, minutes


async def _geocode_via_photon(
    http: httpx.AsyncClient,
    *,
    clean_plz: str,
    clean_street: str,
    clean_city: str,
    country_code: str,
) -> GeocodedLocation | None:
    """Fallback geocoder via Komoot Photon (OSM-based, no strict datacenter 629 blocks)."""
    country_name = "Deutschland" if country_code.lower() == "de" else country_code.upper()
    queries: list[str] = []
    if clean_street:
        queries.append(" ".join(p for p in (clean_street, clean_plz, clean_city, country_name) if p))
    queries.append(" ".join(p for p in (clean_plz, clean_city, country_name) if p))

    target_cc = country_code.upper()
    for q in queries:
        try:
            resp = await http.get(
                PHOTON_SEARCH_URL,
                params={"q": q, "limit": "5", "lang": "de"},
                timeout=10.0,
            )
            resp.raise_for_status()
            payload = resp.json()
            features = payload.get("features") if isinstance(payload, dict) else None
            if not isinstance(features, list) or not features:
                continue

            # Prefer features matching target country and exact postal code
            def _rank(feat: dict[str, Any]) -> tuple[int, int]:
                props = feat.get("properties") or {}
                cc_match = 1 if str(props.get("countrycode") or "").upper() == target_cc else 0
                plz_match = 1 if str(props.get("postcode") or "").strip() == clean_plz else 0
                return (cc_match, plz_match)

            valid_feats = [
                f
                for f in features
                if isinstance(f, dict)
                and isinstance((f.get("geometry") or {}).get("coordinates"), list)
                and len((f.get("geometry") or {}).get("coordinates", [])) >= 2
            ]
            if not valid_feats:
                continue
            valid_feats.sort(key=_rank, reverse=True)
            best = valid_feats[0]
            props = best.get("properties") or {}
            if target_cc and str(props.get("countrycode") or "").upper() not in ("", target_cc):
                continue

            lon_val, lat_val = best["geometry"]["coordinates"][:2]
            resolved_city = str(
                props.get("city")
                or props.get("town")
                or props.get("village")
                or props.get("county")
                or props.get("name")
                or clean_city
                or ""
            ).strip()
            resolved_plz = str(props.get("postcode") or clean_plz).strip()
            display_parts = [p for p in (clean_street, f"{resolved_plz} {resolved_city}".strip()) if p]
            return GeocodedLocation(
                lat=float(lat_val),
                lon=float(lon_val),
                postal_code=resolved_plz,
                city=resolved_city,
                street=clean_street,
                display_name=", ".join(display_parts) or f"{resolved_plz} {resolved_city}".strip(),
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.info("Photon geocoding fallback failed for '%s': %s", q, exc)
    return None


async def geocode_address(
    postal_code: str,
    street: str = "",
    city: str = "",
    *,
    country_code: str = "de",
    client: httpx.AsyncClient | None = None,
) -> GeocodedLocation:
    """Resolve German postal code + optional street via Nominatim with Komoot Photon fallback."""
    clean_plz = re.sub(r"\s+", "", postal_code or "").strip()
    clean_street = (street or "").strip()
    clean_city = (city or "").strip()
    if not clean_plz:
        raise GeoServiceError("Bitte eine gültige Postleitzahl eingeben.")

    close_client = client is None
    http = client or httpx.AsyncClient(timeout=10.0, headers={"User-Agent": USER_AGENT})
    try:
        queries: list[dict[str, str]] = []
        if clean_street:
            params: dict[str, str] = {
                "street": clean_street,
                "postalcode": clean_plz,
                "countrycodes": country_code.lower(),
                "format": "jsonv2",
                "addressdetails": "1",
                "limit": "1",
            }
            if clean_city:
                params["city"] = clean_city
            queries.append(params)
        # Fallback to postal code + optional city
        fallback_params: dict[str, str] = {
            "postalcode": clean_plz,
            "countrycodes": country_code.lower(),
            "format": "jsonv2",
            "addressdetails": "1",
            "limit": "1",
        }
        if clean_city:
            fallback_params["city"] = clean_city
        queries.append(fallback_params)

        hit: dict[str, Any] | None = None
        nominatim_failed = False
        for params in queries:
            try:
                resp = await http.get(NOMINATIM_SEARCH_URL, params=params)
                resp.raise_for_status()
                items = resp.json()
                if isinstance(items, list) and items:
                    hit = items[0]
                    break
            except (httpx.HTTPError, ValueError) as exc:
                nominatim_failed = True
                logger.warning("Nominatim request failed (%s); will try Photon fallback.", exc)
                break

        if hit is not None:
            addr = hit.get("address") or {}
            resolved_city = (
                addr.get("city")
                or addr.get("town")
                or addr.get("village")
                or addr.get("municipality")
                or clean_city
                or ""
            )
            resolved_plz = str(addr.get("postcode") or clean_plz)
            return GeocodedLocation(
                lat=float(hit["lat"]),
                lon=float(hit["lon"]),
                postal_code=resolved_plz,
                city=str(resolved_city),
                street=clean_street,
                display_name=str(hit.get("display_name") or f"{resolved_plz} {resolved_city}").strip(),
            )

        photon_loc = await _geocode_via_photon(
            http,
            clean_plz=clean_plz,
            clean_street=clean_street,
            clean_city=clean_city,
            country_code=country_code,
        )
        if photon_loc is not None:
            return photon_loc

        if nominatim_failed:
            raise GeoServiceError(
                "Adress-Auflösung (Nominatim & Photon) ist momentan nicht erreichbar."
            )
        raise GeoServiceError(
            f"Standort für PLZ '{clean_plz}' konnte nicht gefunden werden. Bitte Postleitzahl prüfen."
        )
    finally:
        if close_client:
            await http.aclose()


def _format_osm_address(tags: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    street = tags.get("addr:street")
    housenumber = tags.get("addr:housenumber")
    postcode = tags.get("addr:postcode")
    city = tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village")
    parts: list[str] = []
    if street:
        parts.append(f"{street} {housenumber}".strip() if housenumber else str(street))
    city_part = " ".join(p for p in (postcode, city) if p)
    if city_part:
        parts.append(city_part)
    return (", ".join(parts) if parts else None), (str(postcode) if postcode else None), (
        str(city) if city else None
    )


async def _discover_supermarkets_via_kaufda_shelf(
    http: httpx.AsyncClient,
    lat: float,
    lon: float,
    radius_km: float,
    postal_code: str = "",
) -> list[DiscoveredSupermarket]:
    """Fallback supermarket discovery from kaufDA /api/shelf closestStore records if Overpass fails."""
    params: dict[str, str] = {
        "lat": f"{round(lat, 2):.2f}",
        "lng": f"{round(lon, 2):.2f}",
        "page": "0",
        "size": "100",
    }
    if postal_code:
        params["zip"] = postal_code
    try:
        resp = await http.get(
            KAUFDA_SHELF_FALLBACK_URL,
            params=params,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept": "application/json",
                "Accept-Language": "de-DE,de;q=0.9",
            },
            timeout=10.0,
        )
        if resp.status_code != 200 or not resp.text.lstrip().startswith("{"):
            return []
        payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.info("kaufDA shelf supermarket fallback failed: %s", exc)
        return []

    contents = payload.get("contents")
    if not isinstance(contents, list):
        return []

    candidates: list[DiscoveredSupermarket] = []
    seen_ids: set[str] = set()
    for entry in contents:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content") if isinstance(entry.get("content"), dict) else entry
        pub = content.get("publisher") or {}
        pub_name = str(pub.get("name") or "").strip()
        closest = content.get("closestStore")
        if not pub_name or not isinstance(closest, dict):
            continue
        c_lat = closest.get("latitude")
        c_lon = closest.get("longitude")
        if c_lat is None or c_lon is None:
            continue

        chain, chain_label, default_shop_min = normalize_chain(
            str(closest.get("name") or pub_name), pub_name
        )
        chain, chain_label = resolve_chain_alias(chain, chain_label, lat=float(c_lat))
        if chain not in MAJOR_GROCERY_CHAINS and chain not in ("dm", "rossmann", "mueller"):
            continue

        road_km, drive_min = estimate_road_distance_and_minutes(lat, lon, float(c_lat), float(c_lon))
        if road_km > radius_km * 1.45:
            continue

        store_id = f"kaufda/{chain}/{closest.get('id') or f'{float(c_lat):.4f}_{float(c_lon):.4f}'}"
        if store_id in seen_ids:
            continue
        seen_ids.add(store_id)

        street_part = " ".join(
            str(p).strip()
            for p in (closest.get("street"), closest.get("streetNumber"))
            if p and str(p).strip()
        )
        zip_code = str(closest.get("zip") or "").strip() or None
        city = str(closest.get("city") or "").strip() or None
        city_part = " ".join(p for p in (zip_code, city) if p)
        address = ", ".join(p for p in (street_part, city_part) if p) or None

        candidates.append(
            DiscoveredSupermarket(
                osm_id=store_id[:64],
                chain=chain,
                chain_label=chain_label,
                name=str(closest.get("name") or chain_label)[:250],
                address=address,
                postal_code=zip_code,
                city=city,
                lat=float(c_lat),
                lon=float(c_lon),
                distance_km=road_km,
                drive_minutes=drive_min,
                distance_source="haversine",
                estimated_shop_minutes=default_shop_min,
            )
        )
    return candidates


async def find_nearby_supermarkets(
    lat: float,
    lon: float,
    radius_km: float = 8.0,
    *,
    postal_code: str = "",
    max_per_chain: int = 1,
    max_total: int = 18,
    client: httpx.AsyncClient | None = None,
) -> list[DiscoveredSupermarket]:
    """Query OpenStreetMap Overpass mirrors (with kaufDA store fallback) for supermarkets within radius_km."""
    radius_m = int(max(1000, min(25000, round(radius_km * 1000))))
    overpass_query = (
        f"[out:json][timeout:15];"
        f"("
        f'node["shop"~"^(supermarket|discount)$"](around:{radius_m},{lat:.5f},{lon:.5f});'
        f'way["shop"~"^(supermarket|discount)$"](around:{radius_m},{lat:.5f},{lon:.5f});'
        f");"
        f"out center tags;"
    )

    close_client = client is None
    http = client or httpx.AsyncClient(timeout=14.0, headers={"User-Agent": USER_AGENT})
    raw_elements: list[dict[str, Any]] = []
    last_err: Exception | None = None
    candidates: list[DiscoveredSupermarket] = []
    try:
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                resp = await http.post(
                    endpoint,
                    data={"data": overpass_query},
                    timeout=httpx.Timeout(10.0, connect=4.0),
                )
                resp.raise_for_status()
                if not resp.text.lstrip().startswith("{"):
                    raise ValueError("Overpass returned non-JSON response")
                payload = resp.json()
                elements = payload.get("elements")
                if isinstance(elements, list):
                    raw_elements = elements
                    last_err = None
                    break
            except (httpx.HTTPError, ValueError) as exc:
                last_err = exc
                logger.warning("Overpass endpoint %s failed: %s", endpoint, exc)

        if last_err is not None and not raw_elements:
            fallback_candidates = await _discover_supermarkets_via_kaufda_shelf(
                http, lat, lon, radius_km, postal_code=postal_code
            )
            if fallback_candidates:
                logger.info(
                    "Overpass unavailable; recovered %d nearby supermarkets from kaufDA shelf.",
                    len(fallback_candidates),
                )
                candidates = fallback_candidates
            else:
                raise GeoServiceError(
                    "Supermarkt-Umkreissuche (Overpass API) ist momentan überlastet. Bitte später erneut versuchen."
                ) from last_err
    finally:
        if close_client:
            await http.aclose()

    for el in raw_elements:
        tags = el.get("tags") or {}
        name = (tags.get("name") or tags.get("brand") or "").strip()
        brand = (tags.get("brand") or tags.get("operator") or "").strip()
        if not name:
            continue
        el_lat = el.get("lat")
        el_lon = el.get("lon")
        if el_lat is None or el_lon is None:
            center = el.get("center") or {}
            el_lat = center.get("lat")
            el_lon = center.get("lon")
        if el_lat is None or el_lon is None:
            continue

        chain, chain_label, default_shop_min = normalize_chain(name, brand)
        chain, chain_label = resolve_chain_alias(chain, chain_label, lat=float(el_lat))

        road_km, drive_min = estimate_road_distance_and_minutes(lat, lon, float(el_lat), float(el_lon))
        if road_km > radius_km * 1.45:
            continue

        address, postcode, city = _format_osm_address(tags)
        osm_id = f"{el.get('type', 'node')}/{el.get('id')}"
        candidates.append(
            DiscoveredSupermarket(
                osm_id=osm_id,
                chain=chain,
                chain_label=chain_label,
                name=name[:250],
                address=address,
                postal_code=postcode,
                city=city,
                lat=float(el_lat),
                lon=float(el_lon),
                distance_km=road_km,
                drive_minutes=drive_min,
                distance_source="haversine",
                estimated_shop_minutes=default_shop_min,
            )
        )

    # Sort by distance ascending and keep nearest branch(es) per chain
    candidates.sort(key=lambda s: (s.chain not in MAJOR_GROCERY_CHAINS, s.distance_km))
    selected: list[DiscoveredSupermarket] = []
    chain_counts: dict[str, int] = {}
    for store in candidates:
        if chain_counts.get(store.chain, 0) >= max_per_chain:
            continue
        chain_counts[store.chain] = chain_counts.get(store.chain, 0) + 1
        selected.append(store)
        if len(selected) >= max_total:
            break

    selected.sort(key=lambda s: s.distance_km)
    return selected


async def enrich_with_osrm_routes(
    origin_lat: float,
    origin_lon: float,
    stores: list[DiscoveredSupermarket],
    *,
    client: httpx.AsyncClient | None = None,
) -> list[DiscoveredSupermarket]:
    """Compute road distance & driving duration for all stores in a single OSRM Table call."""
    if not stores:
        return stores

    coords = [f"{origin_lon:.5f},{origin_lat:.5f}"] + [
        f"{s.lon:.5f},{s.lat:.5f}" for s in stores
    ]
    dest_indices = ";".join(str(i) for i in range(1, len(stores) + 1))
    url = f"{OSRM_TABLE_URL}/{';'.join(coords)}"
    params = {
        "sources": "0",
        "destinations": dest_indices,
        "annotations": "distance,duration",
    }

    close_client = client is None
    http = client or httpx.AsyncClient(timeout=10.0, headers={"User-Agent": USER_AGENT})
    try:
        resp = await http.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        distances = (data.get("distances") or [[]])[0]
        durations = (data.get("durations") or [[]])[0]
        if len(distances) == len(stores) and len(durations) == len(stores):
            for store, dist_m, dur_s in zip(stores, distances, durations, strict=True):
                if dist_m is not None and dur_s is not None:
                    store.distance_km = max(0.1, round(float(dist_m) / 1000.0, 2))
                    store.drive_minutes = max(1.0, round(float(dur_s) / 60.0, 1))
                    store.distance_source = "osrm"
    except (httpx.HTTPError, ValueError, IndexError, KeyError) as exc:
        logger.info("OSRM routing unavailable; keeping Haversine road estimates: %s", exc)
    finally:
        if close_client:
            await http.aclose()

    stores.sort(key=lambda s: s.distance_km)
    return stores
