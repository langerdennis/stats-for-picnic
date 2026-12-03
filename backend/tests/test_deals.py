from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.services.brochure_providers import (
    FetchedOffer,
    KaufdaProvider,
    MarktguruProvider,
    detect_app_condition,
    normalize_offer_pricing,
    parse_euro_to_cents,
    parse_imported_offers,
)
from app.services.brochure_providers.kaufda_provider import (
    KAUFDA_SEARCH_URL,
    KAUFDA_SHELF_URL,
)
from app.services.brochure_providers.marktguru_provider import (
    MARKTGURU_HOME_URL,
    MARKTGURU_OFFERS_URL,
)
from app.services.deal_matcher import _violates_mismatch_guard
from app.services.geo_service import (
    KAUFDA_SHELF_FALLBACK_URL,
    NOMINATIM_SEARCH_URL,
    OSRM_TABLE_URL,
    OVERPASS_ENDPOINTS,
    PHOTON_SEARCH_URL,
    chain_in_allowed,
    enrich_with_osrm_routes,
    find_nearby_supermarkets,
    geocode_address,
    normalize_chain,
    resolve_chain_alias,
)


def test_chain_normalization_and_price_parsers() -> None:
    assert normalize_chain("Lidl Filiale 123", "Lidl")[:2] == ("lidl", "Lidl")
    assert normalize_chain("ALDI SÜD", None)[:2] == ("aldi_sued", "ALDI Süd")
    assert normalize_chain("E center Müller", "EDEKA")[:2] == ("edeka", "EDEKA")
    assert normalize_chain("Kaufland", "Kaufland")[2] == 30
    # Ensure words ending in 'hit' (e.g. 'Preishit Markt') don't falsely match HIT chain
    assert normalize_chain("Preishit Markt", None)[0] != "hit"
    assert normalize_chain("HIT Markt Köln", "HIT")[0] == "hit"

    # ALDI alias helpers align generic 'aldi' with regional 'aldi_sued' / 'aldi_nord'
    assert resolve_chain_alias("aldi", allowed_chains={"aldi_sued", "lidl"}) == ("aldi_sued", "ALDI Süd")
    assert resolve_chain_alias("aldi", allowed_chains={"aldi_nord", "lidl"}) == ("aldi_nord", "ALDI Nord")
    assert resolve_chain_alias("aldi", lat=50.94) == ("aldi_sued", "ALDI Süd")
    assert resolve_chain_alias("aldi", lat=52.52) == ("aldi_nord", "ALDI Nord")
    assert chain_in_allowed("aldi", {"aldi_sued"}) is True
    assert chain_in_allowed("aldi_nord", {"aldi"}) is True
    assert chain_in_allowed("rewe", {"lidl"}) is False

    assert parse_euro_to_cents("1,49 €") == 149
    assert parse_euro_to_cents("2.-") == 200
    assert parse_euro_to_cents(3.99) == 399
    assert parse_euro_to_cents("") is None

    req, cond = detect_app_condition("Nur mit Lidl Plus App", None)
    assert req is True
    assert cond == "Lidl Plus App"

    offer = normalize_offer_pricing(
        FetchedOffer(
            external_id="t1",
            chain="lidl",
            title="Arla Skyr Natur 500 g",
            price_cents=119,
            unit_price_text="1 kg = 2,38 €",
        )
    )
    assert offer.pack_weight_g == 500.0
    assert offer.normalized_unit == "kg"
    assert offer.normalized_price_cents_per_unit == 238

    # kaufDA leading euro sign format "(1kg = € 5.96)" and hyphenated weight "400-g-Packung"
    kaufda_offer = normalize_offer_pricing(
        FetchedOffer(
            external_id="t2",
            chain="edeka",
            title="Rispentomaten",
            description="400-g-Packung",
            price_cents=149,
            unit_price_text="(1kg = € 5.96)",
        )
    )
    assert kaufda_offer.pack_weight_g == 400.0
    assert kaufda_offer.normalized_unit == "kg"
    assert kaufda_offer.normalized_price_cents_per_unit == 596


def test_mismatch_guard_prevents_false_positives() -> None:
    assert _violates_mismatch_guard("Rispentomaten aromatisch", "Heinz Tomatenketchup 500ml") is True
    assert _violates_mismatch_guard("Rispentomaten aromatisch", "Rispentomaten frisch 500g") is False
    assert _violates_mismatch_guard("Bio Haferflocken Zart", "Oatly Haferdrink Barista 1l") is True


def test_import_provider_text_and_json() -> None:
    brochures = parse_imported_offers(
        """
        # Kommentar
        Lidl | Arla Skyr Natur 500 g | 1,09 € | 1,89 € | Lidl Plus
        REWE | Bio Brokkoli 500 g | 1,29 € | 2,29 €
        """
    )
    assert len(brochures) == 2
    by_chain = {b.chain: b for b in brochures}
    assert by_chain["lidl"].offers[0].price_cents == 109
    assert by_chain["lidl"].offers[0].requires_app is True
    assert by_chain["rewe"].offers[0].regular_price_cents == 229

    json_brochures = parse_imported_offers(
        '[{"supermarket":"ALDI Süd","title":"Bio Naturtofu 400 g","price":"1,49 €","regular_price":"2,49 €"}]'
    )
    assert len(json_brochures) == 1
    assert json_brochures[0].chain == "aldi_sued"
    assert json_brochures[0].offers[0].normalized_price_cents_per_unit == 372


@pytest.mark.asyncio
async def test_geo_service_geocode_overpass_and_osrm_mocked() -> None:
    with respx.mock:
        respx.get(NOMINATIM_SEARCH_URL).mock(
            return_value=httpx.Response(
                200,
                json=[
                    {
                        "lat": "50.9375",
                        "lon": "6.9603",
                        "display_name": "Schildergasse, 50667 Köln",
                        "address": {"postcode": "50667", "city": "Köln"},
                    }
                ],
            )
        )
        respx.post(OVERPASS_ENDPOINTS[0]).mock(
            return_value=httpx.Response(
                200,
                json={
                    "elements": [
                        {
                            "type": "node",
                            "id": 1001,
                            "lat": 50.945,
                            "lon": 6.950,
                            "tags": {
                                "shop": "discount",
                                "name": "Lidl",
                                "brand": "Lidl",
                                "addr:street": "Venloer Str.",
                                "addr:housenumber": "50",
                                "addr:postcode": "50672",
                                "addr:city": "Köln",
                            },
                        },
                        {
                            "type": "way",
                            "id": 2002,
                            "center": {"lat": 50.932, "lon": 6.940},
                            "tags": {"shop": "supermarket", "name": "REWE City"},
                        },
                    ]
                },
            )
        )
        respx.get(url__startswith=OSRM_TABLE_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "code": "Ok",
                    "distances": [[1650.0, 2400.0]],
                    "durations": [[300.0, 480.0]],
                },
            )
        )

        loc = await geocode_address("50667", street="Schildergasse")
        assert loc.postal_code == "50667"
        assert loc.city == "Köln"

        stores = await find_nearby_supermarkets(loc.lat, loc.lon, radius_km=5.0)
        assert len(stores) == 2
        enriched = await enrich_with_osrm_routes(loc.lat, loc.lon, stores)
        assert all(s.distance_source == "osrm" for s in enriched)
        assert enriched[0].distance_km == 1.65
        assert enriched[0].drive_minutes == 5.0


@pytest.mark.asyncio
async def test_geo_service_photon_and_kaufda_fallbacks() -> None:
    with respx.mock:
        # Nominatim returns 629 datacenter block -> Photon fallback resolves cleanly
        respx.get(NOMINATIM_SEARCH_URL).mock(return_value=httpx.Response(629, text="Blocked"))
        respx.get(PHOTON_SEARCH_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [6.9578, 50.9383]},
                            "properties": {
                                "countrycode": "DE",
                                "postcode": "50667",
                                "city": "Köln",
                                "name": "Köln",
                            },
                        }
                    ],
                },
            )
        )
        # All Overpass endpoints fail or return HTML error -> kaufDA shelf fallback recovers stores
        for ep in OVERPASS_ENDPOINTS:
            respx.post(ep).mock(return_value=httpx.Response(200, text="<html>Rate limited</html>"))
        respx.get(KAUFDA_SHELF_FALLBACK_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "contents": [
                        {
                            "contentType": "brochure",
                            "content": {
                                "contentId": "uuid-rewe-1",
                                "publisher": {"name": "REWE"},
                                "closestStore": {
                                    "id": "st-1",
                                    "name": "REWE City",
                                    "latitude": 50.940,
                                    "longitude": 6.955,
                                    "street": "Hohe Str.",
                                    "streetNumber": "12",
                                    "zip": "50667",
                                    "city": "Köln",
                                },
                            },
                        }
                    ]
                },
            )
        )

        loc = await geocode_address("50667")
        assert loc.postal_code == "50667"
        assert loc.city == "Köln"
        assert abs(loc.lat - 50.9383) < 0.001

        stores = await find_nearby_supermarkets(loc.lat, loc.lon, radius_km=5.0, postal_code="50667")
        assert len(stores) == 1
        assert stores[0].chain == "rewe"
        assert stores[0].address == "Hohe Str. 12, 50667 Köln"


@pytest.mark.asyncio
async def test_kaufda_and_marktguru_providers_mocked() -> None:
    with respx.mock:
        respx.get(KAUFDA_SHELF_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "contents": [
                        {
                            "contentType": "brochure",
                            "content": {
                                "contentId": "b-uuid-lidl",
                                "id": 42,
                                "title": "Lidl Prospekt KW49",
                                "publisher": {"name": "Lidl"},
                                "validFrom": "2026-12-01T00:00:00.000+0100",
                                "validUntil": "2026-12-06T23:59:59.000+0100",
                                "brochureImage": {"url": "https://img.kaufda.de/cover.jpg"},
                            },
                        }
                    ]
                },
            )
        )
        respx.get(KAUFDA_SEARCH_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "searchResults": {
                        "contents": {
                            "brochures": [],
                            "offers": [
                                {
                                    "id": "o-uuid-1",
                                    "title": "Skyr Natur 500 g",
                                    "brand": "Arla",
                                    "publisherName": "Lidl",
                                    "parentContent": {
                                        "id": "b-uuid-lidl",
                                        "page": {"number": 4},
                                    },
                                    "prices": {
                                        "mainPrice": 1.19,
                                        "secondaryPrice": 1.89,
                                        "priceByBaseUnit": "(1kg = € 2.38)",
                                        "conditions": ["Nur mit Lidl Plus"],
                                    },
                                    "offerImages": {
                                        "url": {"normal": "https://img.kaufda.de/o1.jpg"}
                                    },
                                    "categoryPaths": [[{"id": 1, "name": "Joghurt & Skyr"}]],
                                }
                            ],
                        }
                    }
                },
            )
        )
        k_res = await KaufdaProvider().fetch(
            postal_code="50667", lat=50.9375, lon=6.9603, chains=["lidl"]
        )
        assert k_res.status == "ok"
        assert len(k_res.brochures) == 1
        assert (
            k_res.brochures[0].viewer_url
            == "https://www.kaufda.de/webapp/viewer/b-uuid-lidl?lat=50.9375&lng=6.9603&zip=50667"
        )
        assert len(k_res.brochures[0].offers) == 1
        offer = k_res.brochures[0].offers[0]
        assert offer.title == "Arla Skyr Natur 500 g"
        assert offer.price_cents == 119
        assert offer.regular_price_cents == 189
        assert offer.normalized_price_cents_per_unit == 238
        assert offer.requires_app is True
        assert offer.page_number == 4
        assert offer.valid_from is not None

    with respx.mock:
        respx.get(KAUFDA_SHELF_URL).mock(return_value=httpx.Response(403, text="Forbidden"))
        blocked_res = await KaufdaProvider().fetch(
            postal_code="50667", lat=50.9375, lon=6.9603, chains=["lidl"]
        )
        assert blocked_res.status == "blocked"

    with respx.mock:
        # Simulate Marktguru 401 -> automatic key refresh from homepage -> 200 OK
        mg_route = respx.get(MARKTGURU_OFFERS_URL).mock(
            side_effect=[
                httpx.Response(401, json={"message": "Invalid or missing api key"}),
                httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": 9001,
                                "price": 1.49,
                                "oldPrice": None,
                                "referencePrice": 3.72,
                                "quantity": 1.0,
                                "volume": 0.4,
                                "unit": {"shortName": "kg"},
                                "product": {"name": "Erdnüsse in der Schale"},
                                "brand": {"name": "ALDI Süd"},
                                "advertisers": [{"name": "ALDI SÜD", "uniqueName": "aldi-sued"}],
                                "requiresLoyalityMembership": True,
                                "description": "400-g-Packung",
                                "validityDates": [
                                    {"from": "2026-11-29T23:00:00Z", "to": "2026-12-05T22:59:59Z"}
                                ],
                            }
                        ]
                    },
                ),
            ]
        )
        respx.get(MARKTGURU_HOME_URL).mock(
            return_value=httpx.Response(
                200,
                text='<script>{"apiKey":"fresh-api-key","clientKey":"fresh-client-key"}</script>',
            )
        )
        m_res = await MarktguruProvider().fetch(
            postal_code="50667", lat=50.9375, lon=6.9603, chains=["aldi_sued"]
        )
        assert mg_route.call_count == 2
        assert m_res.status == "ok"
        assert m_res.brochures[0].chain == "aldi_sued"
        assert m_res.brochures[0].viewer_url == "https://www.marktguru.de/rp/aldi-sued-prospekte"
        mg_offer = m_res.brochures[0].offers[0]
        assert mg_offer.title == "Erdnüsse in der Schale"
        assert mg_offer.price_cents == 149
        # referencePrice (3.72 €/kg) must NOT be misused as regular_price_cents
        assert mg_offer.regular_price_cents is None
        assert mg_offer.unit_price_text == "1 kg = 3,72 €"
        assert mg_offer.normalized_price_cents_per_unit == 372
        assert mg_offer.pack_weight_g == 400.0
        assert mg_offer.requires_app is True


def test_deals_api_demo_overview_weighting_and_interactions(client: TestClient) -> None:
    # Demo mode seeds supermarkets, brochures, and matches on startup
    resp = client.get("/api/v1/deals/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["demo_mode"] is True
    assert data["config"]["configured"] is True
    assert len(data["supermarkets"]) == 5
    assert data["total_brochures"] == 5
    assert data["total_offers"] >= 30
    assert data["total_matches"] >= 15

    # With 0 €/h time value and bike (0 € fuel), best supermarket MUST beat Picnic
    resp_bike = client.patch(
        "/api/v1/deals/settings",
        json={"transport_mode": "bike", "hourly_time_value_eur": 0.0},
    )
    assert resp_bike.status_code == 200
    bike_data = resp_bike.json()
    assert bike_data["recommended_choice"] == "supermarket"
    assert bike_data["recommended_supermarket"]["fuel_cost_cents"] == 0
    assert bike_data["recommended_supermarket"]["time_cost_cents"] == 0
    assert bike_data["recommended_supermarket"]["net_benefit_cents"] > 0

    # With very high time value (60 €/h) & expensive car fuel, Picnic baseline wins honestly
    resp_busy = client.patch(
        "/api/v1/deals/settings",
        json={
            "transport_mode": "car",
            "fuel_consumption": 9.5,
            "fuel_price_eur": 2.0,
            "hourly_time_value_eur": 60.0,
        },
    )
    assert resp_busy.status_code == 200
    busy_data = resp_busy.json()
    assert busy_data["recommended_choice"] == "picnic"
    assert busy_data["recommended_supermarket"]["fuel_cost_cents"] > 0
    assert busy_data["recommended_supermarket"]["time_cost_cents"] > 0

    # Toggle app prices off and verify app-only offers disappear from matches
    resp_no_app = client.patch("/api/v1/deals/settings", json={"include_app_prices": False})
    assert resp_no_app.status_code == 200
    for deal in resp_no_app.json()["top_deals"]:
        assert deal["requires_app"] is False

    # Override a store's shopping duration & disable it
    first_store_id = data["supermarkets"][0]["supermarket_id"]
    resp_store = client.patch(
        f"/api/v1/deals/stores/{first_store_id}",
        json={"estimated_shop_minutes": 35, "enabled": False},
    )
    assert resp_store.status_code == 200
    updated_store = next(
        s for s in resp_store.json()["supermarkets"] if s["supermarket_id"] == first_store_id
    )
    assert updated_store["enabled"] is False
    assert updated_store["estimated_shop_minutes"] == 35

    # Re-enable store and dismiss a match
    client.patch(f"/api/v1/deals/stores/{first_store_id}", json={"enabled": True})
    first_match_id = bike_data["top_deals"][0]["match_id"]
    resp_dismiss = client.patch(f"/api/v1/deals/matches/{first_match_id}/dismiss")
    assert resp_dismiss.status_code == 200
    assert all(d["match_id"] != first_match_id for d in resp_dismiss.json()["top_deals"])

    # Searchable offers endpoint: default returns ALL offers (including unmatched) & supports multi-token/umlaut search
    resp_all_offers = client.get("/api/v1/deals/offers")
    assert resp_all_offers.status_code == 200
    assert len(resp_all_offers.json()) >= 30

    resp_offers = client.get("/api/v1/deals/offers", params={"q": "Skyr", "only_matched": True})
    assert resp_offers.status_code == 200
    offers = resp_offers.json()
    assert len(offers) >= 1
    assert all("skyr" in o["title"].lower() for o in offers)

    # Search by chain name + umlaut normalization (e.g. "Haehnchen" matches "Hähnchen")
    resp_umlaut = client.get("/api/v1/deals/offers", params={"q": "Haehnchen"})
    assert resp_umlaut.status_code == 200
    assert len(resp_umlaut.json()) >= 1

    resp_chain_q = client.get("/api/v1/deals/offers", params={"q": "Lidl"})
    assert resp_chain_q.status_code == 200
    assert len(resp_chain_q.json()) >= 1
    assert all(o["chain"] == "lidl" for o in resp_chain_q.json())

    # Manual import endpoint
    resp_import = client.post(
        "/api/v1/deals/import",
        json={"raw_text": "PENNY | Bio Brokkoli 500 g | 0,99 € | 2,29 €"},
    )
    assert resp_import.status_code == 200
    imported = resp_import.json()
    assert any(b["chain"] == "penny" for b in imported["brochures"])

    # Shrinking radius immediately removes distant stores (Demo stores are at 1.9, 2.8, 3.9, 4.8, 7.4 km)
    resp_small = client.patch("/api/v1/deals/settings", json={"radius_km": 3.0})
    assert resp_small.status_code == 200
    small_data = resp_small.json()
    assert small_data["config"]["radius_km"] == 3.0
    non_manual = [s for s in small_data["supermarkets"] if s["distance_source"] != "manual"]
    assert len(non_manual) == 2
    assert all(s["distance_km"] <= 3.05 for s in non_manual)

    # Expanding radius restores all 5 demo stores
    resp_wide = client.patch("/api/v1/deals/settings", json={"radius_km": 10.0})
    assert resp_wide.status_code == 200
    wide_non_manual = [
        s for s in resp_wide.json()["supermarkets"] if s["distance_source"] != "manual"
    ]
    assert len(wide_non_manual) == 5


@pytest.mark.asyncio
async def test_nearest_branch_brochure_selection_and_adjacent_plz_combi_retry() -> None:
    # Wholesale B2B must not map to consumer EDEKA
    ws_chain, _, _ = normalize_chain("EDEKA Foodservice Handelshof", "EDEKA Foodservice")
    assert ws_chain != "edeka"
    assert ws_chain.startswith("wholesale_")

    # kaufDA: pick closest REWE brochure (1 km) over earlier distant REWE brochure (40 km) + localize URL
    with respx.mock:
        respx.get(KAUFDA_SHELF_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "contents": [
                        {
                            "contentType": "brochure",
                            "content": {
                                "contentId": "far-rewe-uuid",
                                "title": "Dein Markt",
                                "publisher": {"name": "REWE"},
                                "closestStore": {
                                    "latitude": 52.35,
                                    "longitude": 7.90,
                                    "zip": "49074",
                                    "city": "Osnabrück",
                                },
                            },
                        },
                        {
                            "contentType": "brochure",
                            "content": {
                                "contentId": "near-rewe-uuid",
                                "title": "Dein Markt",
                                "publisher": {"name": "REWE"},
                                "closestStore": {
                                    "latitude": 51.961,
                                    "longitude": 7.628,
                                    "zip": "48143",
                                    "city": "Münster",
                                },
                            },
                        },
                    ]
                },
            )
        )
        respx.get(KAUFDA_SEARCH_URL).mock(return_value=httpx.Response(200, json={"searchResults": {"contents": {"brochures": [], "offers": []}}}))
        k_res = await KaufdaProvider().fetch(
            postal_code="48143",
            lat=51.9613,
            lon=7.6264,
            chains=["rewe"],
            store_locations={"rewe": ("48143", 51.9610, 7.6280)},
        )
        assert len(k_res.brochures) == 1
        b = k_res.brochures[0]
        assert b.external_id == "kaufda:near-rewe-uuid"
        assert "Münster" in b.title
        assert b.viewer_url is not None
        assert "near-rewe-uuid" in b.viewer_url
        assert "lat=51.9610" in b.viewer_url
        assert "zip=48143" in b.viewer_url

    # Marktguru: Combi returns 0 offers for user PLZ 48653, retries with Combi store PLZ 48249
    with respx.mock:
        respx.get(MARKTGURU_OFFERS_URL, params__contains={"zipCode": "48653"}).mock(
            return_value=httpx.Response(200, json={"results": []})
        )
        respx.get(MARKTGURU_OFFERS_URL, params__contains={"zipCode": "48249"}).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 7711,
                            "price": 1.49,
                            "oldPrice": 2.29,
                            "volume": 0.5,
                            "quantity": 1,
                            "unit": {"shortName": "kg"},
                            "product": {"name": "Bio Brokkoli"},
                            "advertisers": [{"name": "Combi", "uniqueName": "combi"}],
                        }
                    ]
                },
            )
        )
        m_res = await MarktguruProvider().fetch(
            postal_code="48653",
            lat=51.94,
            lon=7.17,
            chains=["combi"],
            store_locations={"combi": ("48249", 51.8275, 7.2777)},
        )
        assert m_res.status == "ok"
        assert len(m_res.brochures) == 1
        assert m_res.brochures[0].chain == "combi"
        assert len(m_res.brochures[0].offers) == 1

