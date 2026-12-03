from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import LocalSupermarket, OfferMatch
from app.schemas import (
    BrochureOfferOut,
    DealsImportRequest,
    DealsLocationRequest,
    DealsOverviewResponse,
    DealsStorePatchRequest,
    DealsWeightingPatchRequest,
)
from app.services.deal_ranker import compute_deals_overview, list_brochure_offers
from app.services.deals_service import (
    DealsServiceError,
    apply_radius_change,
    configure_deals_location,
    import_manual_offers,
    sync_brochures_and_match,
)
from app.services.geo_service import GeoServiceError
from app.services.settings_store import (
    KEY_DEALS_DEFAULT_SHOP_MINUTES,
    KEY_DEALS_FUEL_CONSUMPTION,
    KEY_DEALS_FUEL_PRICE_EUR,
    KEY_DEALS_INCLUDE_APP_PRICES,
    KEY_DEALS_MINUTES_PER_ITEM,
    KEY_DEALS_TIME_VALUE_EUR_H,
    KEY_DEALS_TRANSPORT_MODE,
    KEY_DEALS_USE_CART_BOOST,
    KEY_DEALS_WEAR_EUR_PER_KM,
    set_setting,
)

router = APIRouter(prefix="/api/v1/deals", tags=["deals"])


@router.get("/overview", response_model=DealsOverviewResponse)
def get_deals_overview(db: Session = Depends(get_db)) -> DealsOverviewResponse:
    return compute_deals_overview(db)


@router.get("/offers", response_model=list[BrochureOfferOut])
def get_deals_offers(
    chain: str | None = Query(default=None),
    q: str = Query(default=""),
    only_matched: bool = Query(default=False),
    only_healthy: bool = Query(default=False),
    hide_app_only: bool = Query(default=False),
    limit: int = Query(default=120, ge=1, le=300),
    db: Session = Depends(get_db),
) -> list[BrochureOfferOut]:
    return list_brochure_offers(
        db,
        chain=chain,
        q=q,
        only_matched=only_matched,
        only_healthy=only_healthy,
        hide_app_only=hide_app_only,
        limit=limit,
    )


@router.post("/location", response_model=DealsOverviewResponse)
async def save_deals_location(
    body: DealsLocationRequest,
    db: Session = Depends(get_db),
) -> DealsOverviewResponse:
    try:
        await configure_deals_location(
            db,
            postal_code=body.postal_code,
            street=body.street,
            city=body.city,
            radius_km=body.radius_km,
            sync_brochures=body.sync_brochures,
        )
    except (GeoServiceError, DealsServiceError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return compute_deals_overview(db)


@router.post("/sync", response_model=DealsOverviewResponse)
async def trigger_deals_sync(db: Session = Depends(get_db)) -> DealsOverviewResponse:
    try:
        await sync_brochures_and_match(db)
    except (GeoServiceError, DealsServiceError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return compute_deals_overview(db)


@router.patch("/settings", response_model=DealsOverviewResponse)
async def update_deals_settings(
    body: DealsWeightingPatchRequest,
    db: Session = Depends(get_db),
) -> DealsOverviewResponse:
    if body.transport_mode is not None:
        set_setting(db, KEY_DEALS_TRANSPORT_MODE, body.transport_mode)
    if body.fuel_consumption is not None:
        set_setting(db, KEY_DEALS_FUEL_CONSUMPTION, f"{body.fuel_consumption:.2f}")
    if body.fuel_price_eur is not None:
        set_setting(db, KEY_DEALS_FUEL_PRICE_EUR, f"{body.fuel_price_eur:.2f}")
    if body.wear_eur_per_km is not None:
        set_setting(db, KEY_DEALS_WEAR_EUR_PER_KM, f"{body.wear_eur_per_km:.2f}")
    if body.hourly_time_value_eur is not None:
        set_setting(db, KEY_DEALS_TIME_VALUE_EUR_H, f"{body.hourly_time_value_eur:.1f}")
    if body.default_shop_minutes is not None:
        set_setting(db, KEY_DEALS_DEFAULT_SHOP_MINUTES, str(body.default_shop_minutes))
    if body.minutes_per_item is not None:
        set_setting(db, KEY_DEALS_MINUTES_PER_ITEM, f"{body.minutes_per_item:.1f}")
    if body.include_app_prices is not None:
        set_setting(db, KEY_DEALS_INCLUDE_APP_PRICES, "true" if body.include_app_prices else "false")
    if body.use_cart_boost is not None:
        set_setting(db, KEY_DEALS_USE_CART_BOOST, "true" if body.use_cart_boost else "false")
    if body.radius_km is not None:
        try:
            await apply_radius_change(db, body.radius_km)
        except (GeoServiceError, DealsServiceError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return compute_deals_overview(db)


@router.patch("/stores/{store_id}", response_model=DealsOverviewResponse)
def patch_deals_store(
    store_id: int,
    body: DealsStorePatchRequest,
    db: Session = Depends(get_db),
) -> DealsOverviewResponse:
    store = db.get(LocalSupermarket, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Supermarkt nicht gefunden.")
    if body.enabled is not None:
        store.enabled = body.enabled
    if body.estimated_shop_minutes is not None:
        store.estimated_shop_minutes = body.estimated_shop_minutes
    db.commit()
    return compute_deals_overview(db)


@router.patch("/matches/{match_id}/dismiss", response_model=DealsOverviewResponse)
def dismiss_offer_match(
    match_id: int,
    db: Session = Depends(get_db),
) -> DealsOverviewResponse:
    match = db.get(OfferMatch, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Angebots-Zuordnung nicht gefunden.")
    match.dismissed = True
    db.commit()
    return compute_deals_overview(db)


@router.post("/import", response_model=DealsOverviewResponse)
async def import_deals(
    body: DealsImportRequest,
    db: Session = Depends(get_db),
) -> DealsOverviewResponse:
    try:
        await import_manual_offers(db, body.raw_text)
    except (DealsServiceError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return compute_deals_overview(db)
