from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import httpx

from app.models import utcnow

ProviderStatus = Literal["ok", "partial", "empty", "blocked", "error"]

_APP_CONDITION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\blidl\s*plus\b", re.IGNORECASE), "Lidl Plus App"),
    (re.compile(r"\bkaufland\s*card\b", re.IGNORECASE), "Kaufland Card"),
    (re.compile(r"\brewe\s*bonus\b", re.IGNORECASE), "REWE Bonus App"),
    (re.compile(r"\bedeka\s*app\b", re.IGNORECASE), "EDEKA App"),
    (re.compile(r"\bpenny\s*app\b", re.IGNORECASE), "PENNY App"),
    (re.compile(r"\bnetto\s*(plus\s*)?app\b", re.IGNORECASE), "Netto App"),
    (re.compile(r"\bmit\s*(der\s*)?app\b|\bapp[-\s]?preis\b|\bnur\s+mit\s+app\b", re.IGNORECASE), "Händler-App"),
    (re.compile(r"\bcoupon\b|\bdeutschlandcard\b|\bpayback\b", re.IGNORECASE), "Coupon / Bonusprogramm"),
]

_UNIT_PRICE_RE = re.compile(
    r"(?:(?P<qty>100|1000|1)\s*(?P<unit>kg|g|l|ml|stück|stk|st\.?)\s*[=:]\s*€?\s*(?P<price>\d+[.,]\d{1,2})\s*€?)"
    r"|(?:€?\s*(?P<price2>\d+[.,]\d{1,2})\s*€?\s*/\s*(?P<qty2>100|1000|1)?\s*(?P<unit2>kg|g|l|ml|stück|stk|st\.?))",
    re.IGNORECASE,
)

_PACK_WEIGHT_RE = re.compile(
    r"(?:(?P<mult>\d+)\s*[x×]\s*)?(?P<val>\d+(?:[.,]\d+)?)\s*-?\s*(?P<unit>kg|g|ml|l|liter)\b",
    re.IGNORECASE,
)

_PACK_PCS_RE = re.compile(
    r"(?P<val>\d+)\s*(?:stück|stk\.?|er[-\s]?pack|beutel|rollen|tabs)\b",
    re.IGNORECASE,
)


@dataclass
class FetchedOffer:
    external_id: str
    chain: str
    title: str
    price_cents: int
    brand: str | None = None
    description: str | None = None
    category: str | None = None
    regular_price_cents: int | None = None
    unit_price_text: str | None = None
    normalized_unit: str | None = None
    normalized_price_cents_per_unit: int | None = None
    pack_weight_g: float | None = None
    requires_app: bool = False
    app_condition: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    image_url: str | None = None
    page_number: int | None = None


@dataclass
class FetchedBrochure:
    external_id: str
    chain: str
    chain_label: str
    title: str
    source_provider: str
    valid_from: date | None = None
    valid_until: date | None = None
    viewer_url: str | None = None
    cover_image_url: str | None = None
    offers: list[FetchedOffer] = field(default_factory=list)


@dataclass
class ProviderFetchResult:
    provider_name: str
    status: ProviderStatus
    message: str
    brochures: list[FetchedBrochure] = field(default_factory=list)
    fetched_at: datetime = field(default_factory=utcnow)


def parse_euro_to_cents(raw: object) -> int | None:
    """Parse a German or international price value (e.g. '1,49 €', 1.49, '1.-') into cents."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        # Heuristic: integer prices from APIs might be euros if small or already float-like;
        # callers pass floats/strings for euros. Treat int as euros unless handled explicitly.
        return raw * 100 if raw < 200 else raw
    if isinstance(raw, float):
        if raw <= 0 or raw > 500:
            return None
        return int(round(raw * 100))
    text = str(raw).strip()
    if not text:
        return None
    # Handle German "1.-" or "2,--"
    dash_match = re.search(r"(\d+)\s*[.,]\s*[-–—]+", text)
    if dash_match:
        return int(dash_match.group(1)) * 100
    m = re.search(r"(\d+)[.,](\d{1,2})", text)
    if m:
        euros = int(m.group(1))
        cents_str = m.group(2).ljust(2, "0")
        val = euros * 100 + int(cents_str)
        return val if 1 <= val <= 50000 else None
    return None


def detect_app_condition(*texts: str | None) -> tuple[bool, str | None]:
    """Detect whether an offer requires a supermarket loyalty app or coupon."""
    combined = " ".join(t for t in texts if t)
    if not combined:
        return False, None
    for pattern, label in _APP_CONDITION_PATTERNS:
        if pattern.search(combined):
            return True, label
    return False, None


def extract_pack_weight_g(*texts: str | None) -> tuple[float | None, str | None]:
    """Extract total pack weight/volume in grams/ml and base unit ('kg' or 'l' or 'pcs')."""
    combined = " ".join(t for t in texts if t)
    if not combined:
        return None, None
    m = _PACK_WEIGHT_RE.search(combined)
    if m:
        mult = int(m.group("mult") or 1)
        val = float(m.group("val").replace(",", "."))
        unit = m.group("unit").lower()
        if unit == "kg":
            return round(mult * val * 1000.0, 1), "kg"
        if unit == "g":
            return round(mult * val, 1), "kg"
        if unit in ("l", "liter"):
            return round(mult * val * 1000.0, 1), "l"
        if unit == "ml":
            return round(mult * val, 1), "l"
    pcs = _PACK_PCS_RE.search(combined)
    if pcs:
        return float(int(pcs.group("val"))), "pcs"
    return None, None


def normalize_offer_pricing(offer: FetchedOffer) -> FetchedOffer:
    """Populate normalized_unit, normalized_price_cents_per_unit, pack_weight_g, and app flags."""
    if not offer.requires_app:
        req, cond = detect_app_condition(offer.title, offer.description, offer.app_condition)
        offer.requires_app = req
        offer.app_condition = cond

    # 1) Try parsing explicit unit_price_text (e.g. "1 kg = 3,98 €" or "100 g = 0,49 €")
    unit_sources = " ".join(t for t in (offer.unit_price_text, offer.description) if t)
    if unit_sources and offer.normalized_price_cents_per_unit is None:
        m = _UNIT_PRICE_RE.search(unit_sources)
        if m:
            raw_price = m.group("price") or m.group("price2")
            raw_qty = m.group("qty") or m.group("qty2") or "1"
            raw_unit = (m.group("unit") or m.group("unit2") or "").lower()
            p_cents = parse_euro_to_cents(raw_price)
            qty = float(raw_qty)
            if p_cents and qty > 0:
                if raw_unit == "kg":
                    offer.normalized_unit = "kg"
                    offer.normalized_price_cents_per_unit = int(round(p_cents / qty))
                elif raw_unit == "g":
                    offer.normalized_unit = "kg"
                    offer.normalized_price_cents_per_unit = int(round(p_cents * (1000.0 / qty)))
                elif raw_unit == "l":
                    offer.normalized_unit = "l"
                    offer.normalized_price_cents_per_unit = int(round(p_cents / qty))
                elif raw_unit == "ml":
                    offer.normalized_unit = "l"
                    offer.normalized_price_cents_per_unit = int(round(p_cents * (1000.0 / qty)))
                elif raw_unit.startswith("st"):
                    offer.normalized_unit = "pcs"
                    offer.normalized_price_cents_per_unit = int(round(p_cents / qty))

    # 2) Extract pack weight/volume from title/description
    weight_or_pcs, base_unit = extract_pack_weight_g(offer.title, offer.description)
    if base_unit in ("kg", "l") and weight_or_pcs and weight_or_pcs > 0:
        if offer.pack_weight_g is None:
            offer.pack_weight_g = weight_or_pcs
        if offer.normalized_price_cents_per_unit is None and offer.price_cents > 0:
            offer.normalized_unit = base_unit
            offer.normalized_price_cents_per_unit = int(
                round(offer.price_cents * (1000.0 / weight_or_pcs))
            )
    elif (
        base_unit == "pcs"
        and weight_or_pcs
        and weight_or_pcs > 0
        and offer.normalized_price_cents_per_unit is None
        and offer.price_cents > 0
    ):
        offer.normalized_unit = "pcs"
        offer.normalized_price_cents_per_unit = int(round(offer.price_cents / weight_or_pcs))

    return offer


class BrochureProvider(ABC):
    name: str = "base"

    @abstractmethod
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
        """Fetch current brochures & offers near the given location."""
