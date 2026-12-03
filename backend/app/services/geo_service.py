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
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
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
    ("edeka", "EDEKA", 22, ("edeka", "e center", "ecenter", "e-center", "marktkauf", "np-markt", "trinkgut")),
    ("kaufland", "Kaufland", 30, ("kaufland",)),
    ("penny", "PENNY", 15, ("penny",)),
    ("netto", "Netto Marken-Discount", 15, ("netto marken", "netto-marken", "netto")),
    ("norma", "NORMA", 15, ("norma",)),
    ("globus", "Globus", 32, ("globus",)),
    ("hit", "HIT", 24, ("hit markt", "hit ")),
    ("tegut", "tegut...", 20, ("tegut",)),
    ("famila", "famila", 26, ("famila",)),
    ("combi", "Combi", 20, ("combi",)),
    ("alnatura", "Alnatura", 18, ("alnatura",)),
    ("denns", "Denn's BioMarkt", 18, ("denn's", "denns")),
    ("dm", "dm-drogerie markt", 12, ("dm-drogerie", "dm drogerie")),
    ("rossmann", "ROSSMANN", 12, ("rossmann",)),
    ("mueller", "Müller", 15, ("müller", "mueller")),
]

# Well-known major German food supermarket chains prioritized for brochure lookups
MAJOR_GROCERY_CHAINS: set[str] = {
    "lidl",
    "rewe",
    "edeka",
    "aldi_sued",
    "aldi_nord",
    "aldi",
    "kaufland",
    "penny",
    "netto",
    "norma",
    "globus",
    "hit",
    "tegut",
    "famila",
    "combi",
    "alnatura",
    "denns",
}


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


async def geocode_address(
    postal_code: str,
    street: str = "",
    city: str = "",
    *,
    country_code: str = "de",
    client: httpx.AsyncClient | None = None,
) -> GeocodedLocation:
    """Resolve German postal code + optional street via OpenStreetMap Nominatim."""
    clean_plz = re.sub(r"\s+", "", postal_code or "").strip()
    clean_street = (street or "").strip()
    clean_city = (city or "").strip()
    if not clean_plz:
        raise GeoServiceError("Bitte eine gültige Postleitzahl eingeben.")

    close_client = client is None
    http = client or httpx.AsyncClient(timeout=12.0, headers={"User-Agent": USER_AGENT})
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
        for params in queries:
            try:
                resp = await http.get(NOMINATIM_SEARCH_URL, params=params)
                resp.raise_for_status()
                items = resp.json()
                if isinstance(items, list) and items:
                    hit = items[0]
                    break
            except httpx.HTTPError as exc:
                logger.warning("Nominatim request failed: %s", exc)
                raise GeoServiceError(
                    "Adress-Auflösung (OpenStreetMap Nominatim) ist momentan nicht erreichbar."
                ) from exc

        if hit is None:
            raise GeoServiceError(
                f"Standort für PLZ '{clean_plz}' konnte nicht gefunden werden. Bitte Postleitzahl prüfen."
            )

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


async def find_nearby_supermarkets(
    lat: float,
    lon: float,
    radius_km: float = 8.0,
    *,
    max_per_chain: int = 1,
    max_total: int = 18,
    client: httpx.AsyncClient | None = None,
) -> list[DiscoveredSupermarket]:
    """Query OpenStreetMap Overpass API for supermarkets within radius_km."""
    radius_m = int(max(1000, min(25000, round(radius_km * 1000))))
    overpass_query = (
        f"[out:json][timeout:18];"
        f"("
        f'node["shop"~"^(supermarket|discount)$"](around:{radius_m},{lat:.5f},{lon:.5f});'
        f'way["shop"~"^(supermarket|discount)$"](around:{radius_m},{lat:.5f},{lon:.5f});'
        f");"
        f"out center tags;"
    )

    close_client = client is None
    http = client or httpx.AsyncClient(timeout=20.0, headers={"User-Agent": USER_AGENT})
    raw_elements: list[dict[str, Any]] = []
    last_err: Exception | None = None
    try:
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                resp = await http.post(endpoint, data={"data": overpass_query})
                resp.raise_for_status()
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
            raise GeoServiceError(
                "Supermarkt-Umkreissuche (Overpass API) ist momentan überlastet. Bitte später erneut versuchen."
            ) from last_err
    finally:
        if close_client:
            await http.aclose()

    candidates: list[DiscoveredSupermarket] = []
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
        # Normalize generic "aldi" north/south by approximate German ALDI equator (lat ~ 51.3)
        if chain == "aldi":
            if float(el_lat) >= 51.35:
                chain, chain_label = "aldi_nord", "ALDI Nord"
            else:
                chain, chain_label = "aldi_sued", "ALDI Süd"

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
