from __future__ import annotations

from datetime import date, timedelta

from app.services.brochure_providers.base import (
    FetchedBrochure,
    FetchedOffer,
    ProviderFetchResult,
    normalize_offer_pricing,
)
from app.services.geo_service import DiscoveredSupermarket

DEMO_ORIGIN_LAT = 50.9375
DEMO_ORIGIN_LON = 6.9603
DEMO_POSTAL_CODE = "50667"
DEMO_STREET = "Schildergasse"
DEMO_CITY = "Köln"


def get_demo_supermarkets() -> list[DiscoveredSupermarket]:
    """Return 5 realistic local German supermarkets at varied distances & shopping durations."""
    return [
        DiscoveredSupermarket(
            osm_id="demo/lidl_1",
            chain="lidl",
            chain_label="Lidl",
            name="Lidl Ehrenfeld",
            address="Venloer Str. 245, 50823 Köln",
            postal_code="50823",
            city="Köln",
            lat=50.9480,
            lon=6.9210,
            distance_km=1.9,
            drive_minutes=6.0,
            distance_source="demo",
            estimated_shop_minutes=15,
        ),
        DiscoveredSupermarket(
            osm_id="demo/rewe_1",
            chain="rewe",
            chain_label="REWE",
            name="REWE Center",
            address="Aachener Str. 82, 50674 Köln",
            postal_code="50674",
            city="Köln",
            lat=50.9362,
            lon=6.9295,
            distance_km=2.8,
            drive_minutes=8.5,
            distance_source="demo",
            estimated_shop_minutes=22,
        ),
        DiscoveredSupermarket(
            osm_id="demo/aldi_sued_1",
            chain="aldi_sued",
            chain_label="ALDI Süd",
            name="ALDI Süd Nippes",
            address="Neusser Str. 310, 50733 Köln",
            postal_code="50733",
            city="Köln",
            lat=50.9640,
            lon=6.9520,
            distance_km=3.9,
            drive_minutes=11.0,
            distance_source="demo",
            estimated_shop_minutes=15,
        ),
        DiscoveredSupermarket(
            osm_id="demo/edeka_1",
            chain="edeka",
            chain_label="EDEKA",
            name="EDEKA Engels",
            address="Dürener Str. 170, 50931 Köln",
            postal_code="50931",
            city="Köln",
            lat=50.9278,
            lon=6.9120,
            distance_km=4.8,
            drive_minutes=13.0,
            distance_source="demo",
            estimated_shop_minutes=24,
        ),
        DiscoveredSupermarket(
            osm_id="demo/kaufland_1",
            chain="kaufland",
            chain_label="Kaufland",
            name="Kaufland Köln-Niehl",
            address="Amsterdamer Str. 228, 50735 Köln",
            postal_code="50735",
            city="Köln",
            lat=50.9780,
            lon=6.9680,
            distance_km=7.4,
            drive_minutes=17.0,
            distance_source="demo",
            estimated_shop_minutes=30,
        ),
    ]


def get_demo_brochures_result() -> ProviderFetchResult:
    """Return realistic German weekly brochures & offers tailored to DEMO_PRODUCTS."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    saturday = monday + timedelta(days=5)

    def mk_offer(
        ext_id: str,
        chain: str,
        title: str,
        price_cents: int,
        reg_cents: int | None,
        *,
        brand: str | None = None,
        category: str | None = None,
        desc: str | None = None,
        unit_text: str | None = None,
        app: bool = False,
        app_cond: str | None = None,
        page: int = 1,
    ) -> FetchedOffer:
        return normalize_offer_pricing(
            FetchedOffer(
                external_id=f"demo:{ext_id}",
                chain=chain,
                title=title,
                brand=brand,
                description=desc,
                category=category,
                price_cents=price_cents,
                regular_price_cents=reg_cents,
                unit_price_text=unit_text,
                requires_app=app,
                app_condition=app_cond,
                valid_from=monday,
                valid_until=saturday,
                page_number=page,
            )
        )

    brochures = [
        FetchedBrochure(
            external_id="demo:brochure:lidl",
            chain="lidl",
            chain_label="Lidl",
            title="Lidl Wochenprospekt – Frische & Protein-Knaller",
            source_provider="demo",
            valid_from=monday,
            valid_until=saturday,
            viewer_url="https://www.lidl.de/c/billiger-montag/s10006071",
            offers=[
                mk_offer("lidl_skyr", "lidl", "Arla Skyr Natur 500 g", 119, 189, brand="Arla", category="Milchprodukte", unit_text="1 kg = 2,38 €", page=2),
                mk_offer("lidl_haehnchen", "lidl", "Bio Hähnchenbrustfilet 400 g", 449, 699, brand="Bio Organic", category="Fleisch & Fisch", unit_text="1 kg = 11,23 €", page=3),
                mk_offer("lidl_brokkoli", "lidl", "Bio Brokkoli frisch 500 g", 129, 229, category="Obst & Gemüse", unit_text="1 kg = 2,58 €", page=1),
                mk_offer("lidl_tomaten", "lidl", "Rispentomaten aromatisch 500 g", 119, 219, category="Obst & Gemüse", unit_text="1 kg = 2,38 €", page=1),
                mk_offer("lidl_eier", "lidl", "Bio Freilandeier Größe M 10 Stück", 279, 399, category="Milchprodukte & Eier", page=4),
                mk_offer("lidl_hafer", "lidl", "Bio Haferflocken Zart 500 g", 79, 119, brand="Crownfield", category="Frühstück", unit_text="1 kg = 1,58 €", page=5),
                mk_offer("lidl_beeren", "lidl", "TK Waldbeeren Mix 300 g", 179, 279, category="Tiefkühl", unit_text="1 kg = 5,97 €", app=True, app_cond="Lidl Plus App", desc="Nur mit Lidl Plus App", page=7),
                mk_offer("lidl_avocado", "lidl", "Avocado Essreif 2 Stück", 169, 299, category="Obst & Gemüse", page=1),
                mk_offer("lidl_frischkaese", "lidl", "Körniger Frischkäse Fit 200 g", 79, 119, brand="Milbona", category="Milchprodukte", unit_text="1 kg = 3,95 €", page=4),
                mk_offer("lidl_spueltabs", "lidl", "Geschirrspültabs All-in-One 40 Stück", 399, 599, brand="W5", category="Haushalt", page=12),
            ],
        ),
        FetchedBrochure(
            external_id="demo:brochure:rewe",
            chain="rewe",
            chain_label="REWE",
            title="REWE Dein Markt – Wochenangebote",
            source_provider="demo",
            valid_from=monday,
            valid_until=saturday,
            viewer_url="https://www.rewe.de/angebote/",
            offers=[
                mk_offer("rewe_lachs", "rewe", "Wildlachsfilet MSC 250 g", 379, 549, category="Fisch & Fleisch", unit_text="1 kg = 15,16 €", page=2),
                mk_offer("rewe_skyr", "rewe", "Arla Skyr Natur 500 g", 139, 189, brand="Arla", category="Milchprodukte", unit_text="1 kg = 2,78 €", page=3),
                mk_offer("rewe_spinat", "rewe", "Bio Babyspinat gewaschen 150 g", 129, 199, brand="REWE Bio", category="Obst & Gemüse", unit_text="1 kg = 8,60 €", page=1),
                mk_offer("rewe_paprika", "rewe", "Paprika Mix Ampel 500 g", 149, 249, category="Obst & Gemüse", unit_text="1 kg = 2,98 €", page=1),
                mk_offer("rewe_olivenoel", "rewe", "Olivenöl Extra Vergine 500 ml", 499, 649, category="Öle & Gewürze", unit_text="1 l = 9,98 €", app=True, app_cond="REWE Bonus App", desc="Mit REWE Bonus App", page=8),
                mk_offer("rewe_pesto", "rewe", "Pesto Genovese Basilikum 190 g", 169, 249, brand="Barilla", category="Pasta & Saucen", unit_text="1 kg = 8,89 €", page=6),
                mk_offer("rewe_bananen", "rewe", "Bio Fairtrade Bananen 1 kg", 169, 269, brand="REWE Bio", category="Obst & Gemüse", unit_text="1 kg = 1,69 €", page=1),
                mk_offer("rewe_chips", "rewe", "Kartoffelchips Ungarisch 175 g", 119, 199, brand="funny-frisch", category="Snacks", page=10),
            ],
        ),
        FetchedBrochure(
            external_id="demo:brochure:aldi_sued",
            chain="aldi_sued",
            chain_label="ALDI Süd",
            title="ALDI Süd – Angebote der Woche",
            source_provider="demo",
            valid_from=monday,
            valid_until=saturday,
            viewer_url="https://www.aldi-sued.de/de/angebote.html",
            offers=[
                mk_offer("aldi_tofu", "aldi_sued", "Bio Naturtofu 400 g", 169, 249, brand="MyVay", category="Vegetarisch & Vegan", unit_text="1 kg = 4,23 €", page=4),
                mk_offer("aldi_aepfel", "aldi_sued", "Äpfel Elstar regional 1 kg", 169, 279, category="Obst & Gemüse", unit_text="1 kg = 1,69 €", page=1),
                mk_offer("aldi_vollkornbrot", "aldi_sued", "Dinkel-Vollkornbrot geschnitten 500 g", 159, 249, category="Brot & Backwaren", unit_text="1 kg = 3,18 €", page=3),
                mk_offer("aldi_pasta", "aldi_sued", "Vollkorn Penne 500 g", 99, 169, category="Pasta & Saucen", unit_text="1 kg = 1,98 €", page=5),
                mk_offer("aldi_kichererbsen", "aldi_sued", "Bio Kichererbsen im Glas 400 g", 119, 169, category="Konserven & Vorrat", unit_text="1 kg = 2,98 €", page=6),
                mk_offer("aldi_linsen", "aldi_sued", "Bio Rote Linsen 500 g", 149, 229, category="Konserven & Vorrat", unit_text="1 kg = 2,98 €", page=6),
                mk_offer("aldi_brokkoli", "aldi_sued", "Bio Brokkoli 500 g", 149, 229, category="Obst & Gemüse", unit_text="1 kg = 2,98 €", page=1),
            ],
        ),
        FetchedBrochure(
            external_id="demo:brochure:edeka",
            chain="edeka",
            chain_label="EDEKA",
            title="EDEKA Wir lieben Lebensmittel – Aktuelle Angebote",
            source_provider="demo",
            valid_from=monday,
            valid_until=saturday,
            viewer_url="https://www.edeka.de/angebote.jsp",
            offers=[
                mk_offer("edeka_quinoa", "edeka", "Bio Quinoa Tricolore 400 g", 239, 329, brand="EDEKA Bio", category="Reis & Getreide", unit_text="1 kg = 5,98 €", page=5),
                mk_offer("edeka_lachs", "edeka", "Wildlachsfilet MSC 250 g", 429, 549, category="Fisch & Fleisch", unit_text="1 kg = 17,16 €", page=2),
                mk_offer("edeka_tomaten", "edeka", "Rispentomaten aromatisch 500 g", 149, 219, category="Obst & Gemüse", unit_text="1 kg = 2,98 €", page=1),
                mk_offer("edeka_wasser", "edeka", "Mineralwasser Medium 6 x 1,5 l", 279, 399, category="Getränke", unit_text="1 l = 0,31 €", page=9),
                mk_offer("edeka_pizza", "edeka", "Steinofenpizza Salami 350 g", 199, 349, brand="Dr. Oetker", category="Tiefkühl", page=7),
            ],
        ),
        FetchedBrochure(
            external_id="demo:brochure:kaufland",
            chain="kaufland",
            chain_label="Kaufland",
            title="Kaufland Prospekt – Mega-Wochenangebote",
            source_provider="demo",
            valid_from=monday,
            valid_until=saturday,
            viewer_url="https://filiale.kaufland.de/angebote/aktuelle-woche.html",
            offers=[
                mk_offer("kl_haehnchen", "kaufland", "Bio Hähnchenbrustfilet 400 g", 429, 699, category="Fleisch & Fisch", unit_text="1 kg = 10,73 €", page=2),
                mk_offer("kl_lachs", "kaufland", "Wildlachsfilet MSC 250 g", 349, 549, category="Fisch & Fleisch", unit_text="1 kg = 13,96 €", page=3),
                mk_offer("kl_skyr", "kaufland", "Arla Skyr Natur 500 g", 111, 189, brand="Arla", category="Milchprodukte", unit_text="1 kg = 2,22 €", app=True, app_cond="Kaufland Card", desc="Nur mit Kaufland Card", page=4),
                mk_offer("kl_eier", "kaufland", "Bio Freilandeier Größe M 10 Stück", 259, 399, category="Milchprodukte & Eier", page=4),
                mk_offer("kl_brokkoli", "kaufland", "Bio Brokkoli 500 g", 119, 229, category="Obst & Gemüse", unit_text="1 kg = 2,38 €", page=1),
                mk_offer("kl_olivenoel", "kaufland", "Olivenöl Extra Vergine 500 ml", 449, 649, category="Öle & Gewürze", unit_text="1 l = 8,98 €", page=8),
                mk_offer("kl_cola", "kaufland", "Cola Original 1,5 l", 89, 149, brand="Coca-Cola", category="Getränke", unit_text="1 l = 0,59 €", page=11),
                mk_offer("kl_pasta", "kaufland", "Vollkorn Penne 500 g", 89, 169, category="Pasta & Saucen", unit_text="1 kg = 1,78 €", page=6),
                mk_offer("kl_paprika", "kaufland", "Paprika Mix Ampel 500 g", 129, 249, category="Obst & Gemüse", unit_text="1 kg = 2,58 €", page=1),
            ],
        ),
    ]

    total = sum(len(b.offers) for b in brochures)
    return ProviderFetchResult(
        provider_name="demo",
        status="ok",
        message=f"Demo-Modus: {len(brochures)} regionale Prospekte mit {total} Angeboten geladen.",
        brochures=brochures,
    )
