from __future__ import annotations

import asyncio
import json
import logging

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Brochure, BrochureOffer, LocalSupermarket, SyncRun, utcnow
from app.services.brochure_providers import (
    DEMO_CITY,
    DEMO_ORIGIN_LAT,
    DEMO_ORIGIN_LON,
    DEMO_POSTAL_CODE,
    DEMO_STREET,
    FetchedBrochure,
    KaufdaProvider,
    MarktguruProvider,
    ProviderFetchResult,
    get_demo_brochures_result,
    get_demo_supermarkets,
    parse_imported_offers,
)
from app.services.deal_matcher import match_all_brochure_offers
from app.services.geo_service import (
    DiscoveredSupermarket,
    enrich_with_osrm_routes,
    find_nearby_supermarkets,
    geocode_address,
    normalize_chain,
)
from app.services.settings_store import (
    KEY_DEALS_CITY,
    KEY_DEALS_LAST_SYNC_AT,
    KEY_DEALS_LAT,
    KEY_DEALS_LON,
    KEY_DEALS_POSTAL_CODE,
    KEY_DEALS_PROVIDER_STATUS_JSON,
    KEY_DEALS_RADIUS_KM,
    KEY_DEALS_STREET,
    get_effective_deals_config,
    is_demo_mode,
    set_setting,
)

logger = logging.getLogger("stats_for_picnic.deals")


class DealsServiceError(Exception):
    """Raised when deals synchronization or import fails."""


def _upsert_supermarkets(
    db: Session,
    discovered: list[DiscoveredSupermarket],
    *,
    replace_existing: bool = True,
) -> list[LocalSupermarket]:
    existing_by_osm: dict[str, LocalSupermarket] = {
        s.osm_id: s for s in db.scalars(select(LocalSupermarket)) if s.osm_id
    }
    preserved_overrides = {
        osm_id: (s.enabled, s.estimated_shop_minutes)
        for osm_id, s in existing_by_osm.items()
    }

    if replace_existing:
        db.execute(delete(LocalSupermarket))
        db.flush()

    saved: list[LocalSupermarket] = []
    for d in discovered:
        enabled, shop_min = preserved_overrides.get(d.osm_id, (True, d.estimated_shop_minutes))
        row = LocalSupermarket(
            osm_id=d.osm_id,
            chain=d.chain,
            chain_label=d.chain_label,
            name=d.name,
            address=d.address,
            postal_code=d.postal_code,
            city=d.city,
            lat=d.lat,
            lon=d.lon,
            distance_km=d.distance_km,
            drive_minutes=d.drive_minutes,
            distance_source=d.distance_source,
            estimated_shop_minutes=shop_min,
            enabled=enabled,
            updated_at=utcnow(),
        )
        db.add(row)
        saved.append(row)

    db.commit()
    return saved


def _persist_brochures(
    db: Session,
    brochures: list[FetchedBrochure],
    *,
    replace_providers: set[str],
) -> tuple[int, int]:
    """Replace brochures for the given provider names and insert freshly fetched brochures & offers."""
    if replace_providers:
        db.execute(delete(Brochure).where(Brochure.source_provider.in_(replace_providers)))
        db.flush()

    store_by_chain: dict[str, LocalSupermarket] = {}
    for s in db.scalars(select(LocalSupermarket).order_by(LocalSupermarket.distance_km.asc())):
        store_by_chain.setdefault(s.chain, s)

    inserted_brochures = 0
    inserted_offers = 0
    seen_ext_brochures: set[str] = set()
    seen_offer_keys_global: set[tuple[str, str, int]] = set()
    chains_with_brochure: set[str] = set()

    for fb in brochures:
        if fb.external_id in seen_ext_brochures:
            continue
        seen_ext_brochures.add(fb.external_id)

        # Deduplicate offers across providers for the same chain by normalized (chain, title, price_cents)
        dedup_offers = []
        for fo in fb.offers:
            key = (fo.chain, fo.title.lower().strip(), fo.price_cents)
            if key in seen_offer_keys_global:
                continue
            seen_offer_keys_global.add(key)
            dedup_offers.append(fo)

        # Skip redundant empty secondary brochure if this chain already has a brochure stored
        if not dedup_offers and fb.chain in chains_with_brochure:
            continue

        store = store_by_chain.get(fb.chain)
        if store is None and fb.chain == "aldi":
            store = store_by_chain.get("aldi_sued") or store_by_chain.get("aldi_nord")

        b_row = Brochure(
            external_id=fb.external_id[:128],
            chain=fb.chain,
            chain_label=fb.chain_label,
            supermarket_id=store.id if store else None,
            title=fb.title[:255],
            valid_from=fb.valid_from,
            valid_until=fb.valid_until,
            source_provider=fb.source_provider,
            viewer_url=fb.viewer_url[:512] if fb.viewer_url else None,
            cover_image_url=fb.cover_image_url[:512] if fb.cover_image_url else None,
            offer_count=len(dedup_offers),
            fetched_at=utcnow(),
        )
        db.add(b_row)
        db.flush()
        inserted_brochures += 1
        chains_with_brochure.add(fb.chain)

        for fo in dedup_offers:
            db.add(
                BrochureOffer(
                    brochure_id=b_row.id,
                    external_id=fo.external_id[:128],
                    chain=fo.chain,
                    title=fo.title[:255],
                    brand=fo.brand[:128] if fo.brand else None,
                    description=fo.description,
                    category=fo.category[:128] if fo.category else None,
                    price_cents=fo.price_cents,
                    regular_price_cents=fo.regular_price_cents,
                    unit_price_text=fo.unit_price_text[:128] if fo.unit_price_text else None,
                    normalized_unit=fo.normalized_unit,
                    normalized_price_cents_per_unit=fo.normalized_price_cents_per_unit,
                    pack_weight_g=fo.pack_weight_g,
                    requires_app=fo.requires_app,
                    app_condition=fo.app_condition[:128] if fo.app_condition else None,
                    valid_from=fo.valid_from,
                    valid_until=fo.valid_until,
                    image_url=fo.image_url[:512] if fo.image_url else None,
                    page_number=fo.page_number,
                )
            )
            inserted_offers += 1

    db.commit()
    return inserted_brochures, inserted_offers


def _save_provider_diagnostics(db: Session, results: list[ProviderFetchResult]) -> None:
    payload = [
        {
            "provider_name": r.provider_name,
            "status": r.status,
            "message": r.message,
            "brochure_count": len(r.brochures),
            "offer_count": sum(len(b.offers) for b in r.brochures),
            "fetched_at": r.fetched_at.isoformat(),
        }
        for r in results
    ]
    set_setting(db, KEY_DEALS_PROVIDER_STATUS_JSON, json.dumps(payload, ensure_ascii=False))
    set_setting(db, KEY_DEALS_LAST_SYNC_AT, utcnow().isoformat())


def seed_demo_deals_data(db: Session) -> None:
    """Idempotently seed realistic German demo supermarkets, brochures, and offer matches."""
    existing_demo_stores = list(
        db.scalars(select(LocalSupermarket).where(LocalSupermarket.distance_source == "demo"))
    )
    existing_demo_brochures = list(
        db.scalars(select(Brochure).where(Brochure.source_provider == "demo"))
    )
    if existing_demo_stores and existing_demo_brochures:
        return

    cfg = get_effective_deals_config(db)
    if not cfg["postal_code"]:
        set_setting(db, KEY_DEALS_POSTAL_CODE, DEMO_POSTAL_CODE)
        set_setting(db, KEY_DEALS_STREET, DEMO_STREET)
        set_setting(db, KEY_DEALS_CITY, DEMO_CITY)
        set_setting(db, KEY_DEALS_LAT, str(DEMO_ORIGIN_LAT))
        set_setting(db, KEY_DEALS_LON, str(DEMO_ORIGIN_LON))
        set_setting(db, KEY_DEALS_RADIUS_KM, "8.0")

    _upsert_supermarkets(db, get_demo_supermarkets(), replace_existing=True)
    demo_res = get_demo_brochures_result()
    _persist_brochures(db, demo_res.brochures, replace_providers={"demo"})
    _save_provider_diagnostics(db, [demo_res])

    # Run deterministic Stage-1 matching synchronously (no network needed in demo seed)
    import asyncio

    try:
        asyncio.get_running_loop()
        # If called inside a running loop (e.g., lifespan), run deterministic matching inline
        _match_offers_sync_deterministic(db)
    except RuntimeError:
        asyncio.run(match_all_brochure_offers(db, use_llm=False))


def _match_offers_sync_deterministic(db: Session) -> int:
    """Synchronous deterministic matcher for startup seeding inside an active event loop."""
    from app.models import OfferMatch
    from app.services.deal_matcher import (
        build_purchase_profile,
        compute_savings_for_match,
        match_offer_deterministic,
    )

    profile = build_purchase_profile(db, include_ignored=False, use_cart_boost=True)
    if not profile:
        return 0
    offers = list(db.scalars(select(BrochureOffer)))
    if not offers:
        return 0

    dismissed_pairs = {
        (m.offer_id, m.picnic_id)
        for m in db.scalars(select(OfferMatch).where(OfferMatch.dismissed.is_(True)))
    }
    db.execute(delete(OfferMatch).where(OfferMatch.dismissed.is_(False)))
    db.flush()

    count = 0
    for offer in offers:
        res = match_offer_deterministic(offer, profile)
        if res is None:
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
        count += 1
    db.commit()
    return count


def clear_demo_deals_data(db: Session) -> None:
    """Remove seeded demo supermarkets & brochures when leaving demo mode."""
    db.execute(delete(Brochure).where(Brochure.source_provider == "demo"))
    db.execute(delete(LocalSupermarket).where(LocalSupermarket.distance_source == "demo"))
    db.commit()


async def configure_deals_location(
    db: Session,
    *,
    postal_code: str,
    street: str = "",
    city: str = "",
    radius_km: float = 8.0,
    sync_brochures: bool = True,
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Geocode user address (PLZ + optional street), discover nearby supermarkets & optionally sync brochures."""
    if is_demo_mode(db):
        set_setting(db, KEY_DEALS_POSTAL_CODE, postal_code.strip())
        set_setting(db, KEY_DEALS_STREET, street.strip())
        set_setting(db, KEY_DEALS_CITY, city.strip() or DEMO_CITY)
        set_setting(db, KEY_DEALS_LAT, str(DEMO_ORIGIN_LAT))
        set_setting(db, KEY_DEALS_LON, str(DEMO_ORIGIN_LON))
        set_setting(db, KEY_DEALS_RADIUS_KM, f"{radius_km:.1f}")
        demo_stores = [s for s in get_demo_supermarkets() if s.distance_km <= radius_km + 0.05]
        _upsert_supermarkets(db, demo_stores, replace_existing=True)
        if sync_brochures:
            await sync_brochures_and_match(db, client=client)
        return {
            "status": "ok",
            "postal_code": postal_code.strip(),
            "city": city.strip() or DEMO_CITY,
            "supermarkets_found": len(demo_stores),
        }

    prev_plz = str(get_effective_deals_config(db).get("postal_code") or "").strip()
    loc = await geocode_address(postal_code, street=street, city=city, client=client)
    set_setting(db, KEY_DEALS_POSTAL_CODE, loc.postal_code)
    set_setting(db, KEY_DEALS_STREET, loc.street)
    set_setting(db, KEY_DEALS_CITY, loc.city)
    set_setting(db, KEY_DEALS_LAT, f"{loc.lat:.6f}")
    set_setting(db, KEY_DEALS_LON, f"{loc.lon:.6f}")
    set_setting(db, KEY_DEALS_RADIUS_KM, f"{radius_km:.1f}")

    stores = await find_nearby_supermarkets(
        loc.lat,
        loc.lon,
        radius_km=radius_km,
        postal_code=loc.postal_code,
        client=client,
    )
    if stores:
        stores = await enrich_with_osrm_routes(loc.lat, loc.lon, stores, client=client)
        # Strictly enforce user's chosen radius on actual road distance
        stores = [s for s in stores if s.distance_km <= radius_km + 0.05]
    _upsert_supermarkets(db, stores, replace_existing=True)

    # Clear stale cached online brochures when postal code changes or chains drop out of radius
    remaining_chains = {s.chain for s in stores}
    if prev_plz and prev_plz != loc.postal_code:
        db.execute(delete(Brochure).where(Brochure.source_provider.in_({"kaufda", "marktguru"})))
        db.commit()
    elif remaining_chains:
        db.execute(
            delete(Brochure).where(
                Brochure.source_provider.in_({"kaufda", "marktguru"}),
                Brochure.chain.notin_(remaining_chains),
            )
        )
        db.commit()
    else:
        db.execute(delete(Brochure).where(Brochure.source_provider.in_({"kaufda", "marktguru"})))
        db.commit()

    sync_info: dict[str, object] = {}
    if sync_brochures and stores:
        sync_info = await sync_brochures_and_match(db, client=client)

    return {
        "status": "ok",
        "postal_code": loc.postal_code,
        "city": loc.city,
        "supermarkets_found": len(stores),
        **sync_info,
    }


async def apply_radius_change(
    db: Session,
    new_radius_km: float,
    *,
    client: httpx.AsyncClient | None = None,
) -> None:
    """Apply a live radius update: immediately prune stores when shrinking, or re-discover when widening."""
    cfg = get_effective_deals_config(db)
    old_radius_km = float(cfg["radius_km"])  # type: ignore[arg-type]
    set_setting(db, KEY_DEALS_RADIUS_KM, f"{new_radius_km:.1f}")

    if not cfg["configured"]:
        return

    if is_demo_mode(db):
        demo_stores = [s for s in get_demo_supermarkets() if s.distance_km <= new_radius_km + 0.05]
        _upsert_supermarkets(db, demo_stores, replace_existing=True)
        return

    if new_radius_km <= old_radius_km + 0.05:
        # Shrinking radius: immediately remove non-manual stores outside the new radius & stale brochures
        db.execute(
            delete(LocalSupermarket).where(
                LocalSupermarket.distance_source != "manual",
                LocalSupermarket.distance_km > new_radius_km + 0.05,
            )
        )
        db.flush()
        remaining_chains = {s.chain for s in db.scalars(select(LocalSupermarket))}
        if remaining_chains:
            db.execute(
                delete(Brochure).where(
                    Brochure.source_provider.in_({"kaufda", "marktguru"}),
                    Brochure.chain.notin_(remaining_chains),
                )
            )
        else:
            db.execute(delete(Brochure).where(Brochure.source_provider.in_({"kaufda", "marktguru"})))
        db.commit()
    else:
        # Expanding radius: re-discover newly reachable supermarkets & brochures
        await configure_deals_location(
            db,
            postal_code=str(cfg["postal_code"]),
            street=str(cfg["street"]),
            city=str(cfg["city"]),
            radius_km=new_radius_km,
            sync_brochures=True,
            client=client,
        )


async def sync_brochures_and_match(
    db: Session,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, object]:
    """Fetch online brochures for discovered nearby supermarkets and match against purchase behavior."""
    run = SyncRun(source="deals", status="running", started_at=utcnow())
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        cfg = get_effective_deals_config(db)
        use_cart_boost = bool(cfg["use_cart_boost"])

        if is_demo_mode(db):
            if not list(db.scalars(select(LocalSupermarket))):
                radius_km = float(cfg["radius_km"])  # type: ignore[arg-type]
                demo_stores = [
                    s for s in get_demo_supermarkets() if s.distance_km <= radius_km + 0.05
                ]
                _upsert_supermarkets(db, demo_stores, replace_existing=True)
            demo_res = get_demo_brochures_result()
            b_cnt, o_cnt = _persist_brochures(db, demo_res.brochures, replace_providers={"demo"})
            _save_provider_diagnostics(db, [demo_res])
            m_cnt = await match_all_brochure_offers(
                db, use_llm=False, use_cart_boost=use_cart_boost, client=client
            )
            run.status = "ok"
            run.summary = f"Demo: {b_cnt} Prospekte, {o_cnt} Angebote, {m_cnt} Treffer"
            run.finished_at = utcnow()
            db.commit()
            return {"brochures": b_cnt, "offers": o_cnt, "matches": m_cnt}

        if not cfg["configured"]:
            raise DealsServiceError("Bitte zuerst Postleitzahl/Standort speichern.")

        stores = list(
            db.scalars(
                select(LocalSupermarket)
                .where(LocalSupermarket.enabled.is_(True))
                .order_by(LocalSupermarket.distance_km.asc())
            )
        )
        chains = list(dict.fromkeys(s.chain for s in stores))
        store_locations: dict[str, tuple[str | None, float, float]] = {}
        for s in stores:
            store_locations.setdefault(s.chain, (s.postal_code, s.lat, s.lon))

        postal_code = str(cfg["postal_code"])
        lat = float(cfg["lat"])  # type: ignore[arg-type]
        lon = float(cfg["lon"])  # type: ignore[arg-type]

        providers = [KaufdaProvider(), MarktguruProvider()]
        results: list[ProviderFetchResult] = list(
            await asyncio.gather(
                *(
                    provider.fetch(
                        postal_code=postal_code,
                        lat=lat,
                        lon=lon,
                        chains=chains,
                        store_locations=store_locations,
                        client=client,
                    )
                    for provider in providers
                )
            )
        )
        fetched_brochures: list[FetchedBrochure] = []
        replace_set: set[str] = set()

        for provider, res in zip(providers, results, strict=True):
            if res.brochures:
                fetched_brochures.extend(res.brochures)
                replace_set.add(provider.name)

        # Preserve existing cached online brochures if all live providers were temporarily blocked/failed
        if replace_set:
            b_cnt, o_cnt = _persist_brochures(
                db, fetched_brochures, replace_providers=replace_set
            )
        else:
            b_cnt = len(list(db.scalars(select(Brochure))))
            o_cnt = len(list(db.scalars(select(BrochureOffer))))

        _save_provider_diagnostics(db, results)
        m_cnt = await match_all_brochure_offers(
            db, use_llm=True, use_cart_boost=use_cart_boost, client=client
        )

        run.status = "ok" if fetched_brochures else "warning"
        run.summary = f"{b_cnt} Prospekte, {o_cnt} Angebote, {m_cnt} Treffer"
        run.finished_at = utcnow()
        db.commit()
        return {
            "brochures": b_cnt,
            "offers": o_cnt,
            "matches": m_cnt,
            "providers": [r.status for r in results],
        }
    except Exception as exc:
        run.status = "error"
        run.error = str(exc)[:500]
        run.finished_at = utcnow()
        db.commit()
        raise


async def import_manual_offers(
    db: Session,
    raw_text: str,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, int]:
    """Import user-supplied brochure offers (JSON or pipe-separated lines) and re-run matching."""
    brochures = parse_imported_offers(raw_text)
    if not brochures:
        raise DealsServiceError(
            "Keine gültigen Angebote erkannt. Format z. B.: Lidl | Arla Skyr Natur 500 g | 1,29 € | 1,89 €"
        )

    # Ensure there is a LocalSupermarket entry for every imported chain so it appears in the ranking
    existing_chains = {s.chain for s in db.scalars(select(LocalSupermarket))}
    cfg = get_effective_deals_config(db)
    base_lat = float(cfg["lat"]) if cfg["lat"] is not None else DEMO_ORIGIN_LAT
    base_lon = float(cfg["lon"]) if cfg["lon"] is not None else DEMO_ORIGIN_LON

    for b in brochures:
        if b.chain not in existing_chains:
            _, label, default_shop = normalize_chain(b.chain_label, b.chain_label)
            db.add(
                LocalSupermarket(
                    osm_id=f"manual/{b.chain}",
                    chain=b.chain,
                    chain_label=label,
                    name=f"{label} (manuell)",
                    address="Aus manuellem Angebots-Import",
                    lat=base_lat,
                    lon=base_lon,
                    distance_km=2.5,
                    drive_minutes=7.0,
                    distance_source="manual",
                    estimated_shop_minutes=default_shop,
                    enabled=True,
                    updated_at=utcnow(),
                )
            )
            existing_chains.add(b.chain)
    db.commit()

    b_cnt, o_cnt = _persist_brochures(db, brochures, replace_providers={"import"})
    use_cart_boost = bool(cfg["use_cart_boost"])
    m_cnt = await match_all_brochure_offers(
        db, use_llm=not is_demo_mode(db), use_cart_boost=use_cart_boost, client=client
    )
    set_setting(db, KEY_DEALS_LAST_SYNC_AT, utcnow().isoformat())
    return {"brochures": b_cnt, "offers": o_cnt, "matches": m_cnt}
