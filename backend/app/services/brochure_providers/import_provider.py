from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any

from app.services.brochure_providers.base import (
    FetchedBrochure,
    FetchedOffer,
    normalize_offer_pricing,
    parse_euro_to_cents,
)
from app.services.geo_service import normalize_chain


def _default_week_bounds() -> tuple[date, date]:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    saturday = monday + timedelta(days=5)
    return monday, saturday


def parse_imported_offers(raw_text: str) -> list[FetchedBrochure]:
    """Parse user-imported offers from JSON or pipe/semicolon-delimited text lines.

    Supported text line format:
        Supermarkt | Produktname (z. B. 500 g) | Angebotspreis | [Streichpreis] | [Hinweis/App]
    Example:
        Lidl | Arla Skyr Natur 500 g | 1,29 € | 1,89 € | Lidl Plus
    """
    text = (raw_text or "").strip()
    if not text:
        return []

    valid_from, valid_until = _default_week_bounds()
    offers_by_chain: dict[str, list[FetchedOffer]] = {}
    chain_labels: dict[str, str] = {}

    if text.startswith("[") or text.startswith("{"):
        parsed = json.loads(text)
        items: list[dict[str, Any]]
        if isinstance(parsed, list):
            items = [x for x in parsed if isinstance(x, dict)]
        elif isinstance(parsed, dict) and isinstance(parsed.get("offers"), list):
            items = [x for x in parsed["offers"] if isinstance(x, dict)]
        else:
            items = []

        for idx, item in enumerate(items):
            store_name = str(
                item.get("supermarket") or item.get("chain") or item.get("store") or ""
            ).strip()
            title = str(item.get("title") or item.get("name") or "").strip()
            price_cents = (
                int(item["price_cents"])
                if isinstance(item.get("price_cents"), int)
                else parse_euro_to_cents(item.get("price"))
            )
            if not store_name or not title or not price_cents:
                continue
            chain, chain_label, _ = normalize_chain(store_name, store_name)
            chain_labels[chain] = chain_label
            reg_cents = (
                int(item["regular_price_cents"])
                if isinstance(item.get("regular_price_cents"), int)
                else parse_euro_to_cents(item.get("regular_price") or item.get("old_price"))
            )
            digest = hashlib.sha1(f"{chain}:{title}:{price_cents}:{idx}".encode()).hexdigest()[:12]
            offer = normalize_offer_pricing(
                FetchedOffer(
                    external_id=f"import:{digest}",
                    chain=chain,
                    title=title[:250],
                    brand=str(item.get("brand") or "")[:120] or None,
                    description=str(item.get("description") or item.get("condition") or "") or None,
                    category=str(item.get("category") or "")[:120] or None,
                    price_cents=price_cents,
                    regular_price_cents=reg_cents if reg_cents and reg_cents > price_cents else None,
                    unit_price_text=str(item.get("unit_price") or "")[:120] or None,
                    valid_from=valid_from,
                    valid_until=valid_until,
                )
            )
            offers_by_chain.setdefault(chain, []).append(offer)
    else:
        for idx, raw_line in enumerate(text.splitlines()):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            sep = "|" if "|" in line else ";"
            parts = [p.strip() for p in line.split(sep)]
            if len(parts) < 3:
                continue
            store_name, title, raw_price = parts[0], parts[1], parts[2]
            price_cents = parse_euro_to_cents(raw_price)
            if not store_name or not title or not price_cents:
                continue
            reg_cents = parse_euro_to_cents(parts[3]) if len(parts) >= 4 else None
            note = parts[4] if len(parts) >= 5 else (parts[3] if len(parts) == 4 and not reg_cents else None)
            chain, chain_label, _ = normalize_chain(store_name, store_name)
            chain_labels[chain] = chain_label
            digest = hashlib.sha1(f"{chain}:{title}:{price_cents}:{idx}".encode()).hexdigest()[:12]
            offer = normalize_offer_pricing(
                FetchedOffer(
                    external_id=f"import:{digest}",
                    chain=chain,
                    title=title[:250],
                    description=note,
                    price_cents=price_cents,
                    regular_price_cents=reg_cents if reg_cents and reg_cents > price_cents else None,
                    valid_from=valid_from,
                    valid_until=valid_until,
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
                external_id=f"import:{chain}",
                chain=chain,
                chain_label=label,
                title=f"{label} Importierte Angebote",
                source_provider="import",
                valid_from=valid_from,
                valid_until=valid_until,
                offers=offers,
            )
        )
    return brochures
