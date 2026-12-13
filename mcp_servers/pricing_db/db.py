"""Price list storage: import from spreadsheets, look up by order number.

Every stored price has a source and a date (CLAUDE.md rule 5); rows without either are
refused at import, never stored half-known.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PriceEntry
from mcp_servers.eplan_reader.reader import aliases, map_columns, order_key, read_table

PRICE_COLUMNS = {
    "order_number": aliases(
        "Bestellnummer",
        "Order number",
        "Sipariş no",
        "Sipariş numarası",
        "Artikelnummer",
        "Part number",
        "Parça no",
        "MLFB",
        "Order no",
    ),
    "manufacturer": aliases("Hersteller", "Manufacturer", "Üretici", "Marka"),
    "description": aliases("Bezeichnung", "Description", "Açıklama", "Designation"),
    "unit_price": aliases(
        "Preis",
        "Einzelpreis",
        "Price",
        "Unit price",
        "Birim fiyat",
        "Fiyat",
        "Liste fiyatı",
        "Net price",
        "Net fiyat",
    ),
    "currency": aliases("Währung", "Currency", "Para birimi", "Döviz"),
    "price_date": aliases("Datum", "Date", "Tarih", "Price date", "Fiyat tarihi", "Gültig ab"),
}


@dataclass
class ImportReport:
    imported: int = 0
    skipped: list[str] = field(default_factory=list)


def _decimal(text: str) -> Decimal | None:
    value = text.strip().replace(" ", "").replace("€", "").replace("$", "").replace("₺", "")
    if "," in value and "." in value:
        value = value.replace(".", "").replace(",", ".")
    else:
        value = value.replace(",", ".")
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number >= 0 else None


def _date(text: str) -> date | None:
    value = text.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def import_rows(
    s: Session,
    rows: Iterable[dict[str, str]],
    *,
    source: str,
    default_currency: str | None = None,
    default_date: date | None = None,
    reference: str = "",
) -> ImportReport:
    """Insert normalised price rows (canonical keys, see PRICE_COLUMNS)."""
    if not source.strip():
        raise ValueError("Fiyat kaynağı (source) boş olamaz")
    report = ImportReport()
    for index, row in enumerate(rows, start=1):
        where = f"{reference}#{index}" if reference else f"satır {index}"
        order_number = row.get("order_number", "").strip()
        price = _decimal(row.get("unit_price", ""))
        currency = (row.get("currency") or default_currency or "").strip().upper()
        price_date = _date(row.get("price_date", "")) or default_date
        missing = [
            name
            for name, value in (
                ("sipariş no", order_number),
                ("fiyat", price),
                ("para birimi", currency),
                ("tarih", price_date),
            )
            if not value and value != Decimal(0)
        ]
        if missing:
            report.skipped.append(f"{where}: eksik {', '.join(missing)}")
            continue
        assert price is not None and price_date is not None
        s.add(
            PriceEntry(
                order_key=order_key(order_number),
                order_number=order_number,
                manufacturer=row.get("manufacturer") or None,
                description=row.get("description") or None,
                unit_price=price,
                currency=currency,
                source=source.strip(),
                price_date=price_date,
            )
        )
        report.imported += 1
    s.flush()
    return report


def import_file(
    s: Session,
    path: Path,
    *,
    source: str | None = None,
    default_currency: str | None = None,
    default_date: date | None = None,
) -> ImportReport:
    table = read_table(path, PRICE_COLUMNS)
    mapping = map_columns(table.columns, PRICE_COLUMNS)
    missing = [c for c in ("order_number", "unit_price") if c not in mapping]
    if missing:
        raise ValueError(
            f"{table.source}: fiyat listesi tanınmadı, eksik sütun(lar): {', '.join(missing)}. "
            f"Sütunlar: {', '.join(table.columns)}"
        )
    rows = [{name: row.get(col, "") for name, col in mapping.items()} for row in table.rows]
    return import_rows(
        s,
        rows,
        source=source or path.name,
        default_currency=default_currency,
        default_date=default_date,
        reference=table.source,
    )


def lookup(s: Session, order_numbers: Iterable[str]) -> list[dict[str, Any]]:
    """Newest price per order number (by price date, then import time)."""
    results: list[dict[str, Any]] = []
    for order_number in order_numbers:
        key = order_key(order_number)
        entry = s.scalars(
            select(PriceEntry)
            .where(PriceEntry.order_key == key)
            .order_by(PriceEntry.price_date.desc(), PriceEntry.created_at.desc())
            .limit(1)
        ).first()
        if entry is None:
            results.append({"order_number": order_number, "found": False})
            continue
        results.append(
            {
                "order_number": order_number,
                "found": True,
                "matched_order_number": entry.order_number,
                "manufacturer": entry.manufacturer,
                "description": entry.description,
                "unit_price": float(entry.unit_price),
                "currency": entry.currency,
                "price_source": f"pricing_db: {entry.source}",
                "price_date": entry.price_date.isoformat(),
                "price_status": "verified",
            }
        )
    return results


def stats(s: Session) -> dict[str, Any]:
    count, newest = s.execute(select(func.count(), func.max(PriceEntry.price_date))).one()
    return {"entries": count, "newest_price_date": newest.isoformat() if newest else None}
