"""BOM + quote sections -> quote workbook (Malzeme / İşçilik / Özet / Parametreler).

Deterministic: the same input always gives the same cells. Every total is an Excel
formula, never a number computed here, so whoever edits a price or a rate in Excel gets
correct totals. Prices without a verified source are marked "Doğrulanmadı" (CLAUDE.md
rule 5); lines without a price are marked "Fiyat yok" and counted on the summary.
"""

from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

DEFAULT_LABOR = {
    "Mühendislik": 0.0,
    "Yazılım (PLC/HMI)": 0.0,
    "Pano montajı": 0.0,
    "Devreye alma": 0.0,
}
STATUS_TEXT = {
    "verified": "Doğrulandı",
    "web_estimate": "Doğrulanmadı",  # a web estimate is not a verified price
    "missing": "Fiyat yok",
}
STATUS_FILL = {
    "Doğrulandı": None,
    "Doğrulanmadı": PatternFill("solid", fgColor="FFF2CC"),
    "Fiyat yok": PatternFill("solid", fgColor="F8CBAD"),
}
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
MONEY = "#,##0.00"

MATERIAL_HEADERS = [
    "Sıra",
    "Sipariş no",
    "Üretici",
    "Açıklama",
    "Adet",
    "Birim",
    "Birim fiyat",
    "Para birimi",
    "Kur",
    "Birim fiyat (teklif)",
    "Tutar (teklif)",
    "Fiyat kaynağı",
    "Fiyat tarihi",
    "Durum",
]
FIRST_ROW = 2  # data starts below the header row


def build_quote_workbook(
    *,
    bom: dict[str, Any],
    quote: dict[str, Any],
    meta: dict[str, Any] | None = None,
    generated_at: datetime | None = None,
) -> Workbook:
    meta = meta or {}
    currency = str(quote.get("currency") or "EUR")
    wb = Workbook()
    summary = wb.active
    assert summary is not None
    summary.title = "Özet"
    material = wb.create_sheet("Malzeme")
    labor = wb.create_sheet("İşçilik")
    params = wb.create_sheet("Parametreler")

    rates_end = _parameters(params, quote, bom, currency)
    material_last = _material(material, bom.get("items", []), rates_end)
    labor_last = _labor(labor, quote)
    _summary(summary, meta, quote, currency, material_last, labor_last, generated_at)

    stamp = generated_at or datetime(2000, 1, 1)
    wb.properties.creator = "Dijital Otomasyon Ofisi"
    wb.properties.created = stamp
    wb.properties.modified = stamp
    return wb


def write_quote(path: Path, **kwargs: Any) -> Path:
    build_quote_workbook(**kwargs).save(path)
    return path


# ------------------------------------------------------------------- sheets


def _parameters(ws: Worksheet, quote: dict[str, Any], bom: dict[str, Any], currency: str) -> int:
    ws["A1"] = "Teklif para birimi"
    ws["B1"] = currency
    ws["A2"] = "Marj %"
    ws["B2"] = float(quote.get("margin_percent") or 0)
    ws["A4"] = "Para birimi"
    ws["B4"] = f"Kur (1 birim = ? {currency})"
    _header(ws, 4, 2)
    rates: dict[str, float] = {currency: 1.0}
    for code, rate in sorted((quote.get("exchange_rates") or {}).items()):
        rates[code.upper()] = float(rate)
    used = sorted(
        {str(i.get("currency")).upper() for i in bom.get("items", []) if i.get("currency")}
    )
    for code in used:
        rates.setdefault(code, 0.0)  # unknown rate: 0, flagged on the summary
    row = 5
    for code in [currency, *sorted(c for c in rates if c != currency)]:
        ws.cell(row, 1, code)
        ws.cell(row, 2, rates[code])
        row += 1
    _widths(ws, [22, 26])
    return row - 1


def _material(ws: Worksheet, items: list[dict[str, Any]], rates_end: int) -> int:
    for col, title in enumerate(MATERIAL_HEADERS, start=1):
        ws.cell(1, col, title)
    _header(ws, 1, len(MATERIAL_HEADERS))
    rates = f"Parametreler!$A$5:$B${rates_end}"
    row = FIRST_ROW
    for index, item in enumerate(sorted(items, key=lambda i: i.get("item_no", 0)), start=1):
        status = STATUS_TEXT.get(str(item.get("price_status", "missing")), "Doğrulanmadı")
        if item.get("unit_price") is not None and not item.get("price_source"):
            status = "Doğrulanmadı"
        ws.cell(row, 1, item.get("item_no", index))
        ws.cell(row, 2, item.get("order_number") or "")
        ws.cell(row, 3, item.get("manufacturer") or "")
        ws.cell(row, 4, item.get("description") or "")
        ws.cell(row, 5, float(item.get("qty", 0)))
        ws.cell(row, 6, item.get("unit") or "adet")
        price = item.get("unit_price")
        ws.cell(row, 7, float(price) if price is not None else None)
        ws.cell(row, 8, (item.get("currency") or "").upper() or None)
        ws.cell(row, 9, f'=IF(H{row}="",1,IFERROR(VLOOKUP(H{row},{rates},2,FALSE),0))')
        ws.cell(row, 10, f'=IF(G{row}="",0,G{row}*I{row})')
        ws.cell(row, 11, f"=E{row}*J{row}")
        ws.cell(row, 12, item.get("price_source") or "")
        ws.cell(row, 13, item.get("price_date") or "")
        ws.cell(row, 14, status)
        fill = STATUS_FILL.get(status)
        for col in range(1, len(MATERIAL_HEADERS) + 1):
            cell = ws.cell(row, col)
            cell.border = BORDER
            if fill is not None:
                cell.fill = fill
        for col in (7, 10, 11):
            ws.cell(row, col).number_format = MONEY
        row += 1
    last = max(row - 1, FIRST_ROW)
    total_row = last + 1
    ws.cell(total_row, 10, "Toplam")
    ws.cell(total_row, 11, f"=SUM(K{FIRST_ROW}:K{last})")
    ws.cell(total_row, 10).font = Font(bold=True)
    ws.cell(total_row, 11).font = Font(bold=True)
    ws.cell(total_row, 11).number_format = MONEY
    ws.freeze_panes = "A2"
    _widths(ws, [6, 22, 16, 40, 8, 8, 12, 10, 8, 16, 16, 34, 12, 14])
    return last


def _labor(ws: Worksheet, quote: dict[str, Any]) -> int:
    headers = ["Kalem", "Saat", "Saat ücreti", "Tutar"]
    for col, title in enumerate(headers, start=1):
        ws.cell(1, col, title)
    _header(ws, 1, len(headers))
    hours = dict(DEFAULT_LABOR)
    hours.update({k: float(v) for k, v in (quote.get("labor_hours") or {}).items()})
    rates = {k: float(v) for k, v in (quote.get("labor_rates") or {}).items()}
    row = FIRST_ROW
    for name, value in hours.items():
        ws.cell(row, 1, name)
        ws.cell(row, 2, value)
        ws.cell(row, 3, rates.get(name, rates.get("*", 0.0)))
        ws.cell(row, 4, f"=B{row}*C{row}")
        for col in (3, 4):
            ws.cell(row, col).number_format = MONEY
        for col in range(1, 5):
            ws.cell(row, col).border = BORDER
        row += 1
    last = row - 1
    ws.cell(last + 1, 3, "Toplam").font = Font(bold=True)
    ws.cell(last + 1, 4, f"=SUM(D{FIRST_ROW}:D{last})").font = Font(bold=True)
    ws.cell(last + 1, 4).number_format = MONEY
    _widths(ws, [28, 10, 14, 16])
    return last


def _summary(
    ws: Worksheet,
    meta: dict[str, Any],
    quote: dict[str, Any],
    currency: str,
    material_last: int,
    labor_last: int,
    generated_at: datetime | None,
) -> None:
    ws["A1"] = "Teklif özeti"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Proje"
    ws["B2"] = meta.get("project_name") or ""
    ws["A3"] = "Müşteri"
    ws["B3"] = meta.get("customer") or ""
    ws["A4"] = "Tarih"
    ws["B4"] = generated_at.date().isoformat() if generated_at else ""
    ws["A5"] = "Para birimi"
    ws["B5"] = "=Parametreler!B1"
    rows = [
        ("Malzeme toplamı", f"=SUM(Malzeme!K{FIRST_ROW}:K{material_last})"),
        ("İşçilik toplamı", f"=SUM('İşçilik'!D{FIRST_ROW}:D{labor_last})"),
        ("Ara toplam", "=B7+B8"),
        ("Marj %", "=Parametreler!B2"),
        ("Marj tutarı", "=B9*B10/100"),
        ("Teklif toplamı", "=B9+B11"),
    ]
    for offset, (label, formula) in enumerate(rows):
        ws.cell(7 + offset, 1, label)
        ws.cell(7 + offset, 2, formula).number_format = MONEY
    ws["B10"].number_format = "0.0"
    ws["A12"].font = Font(bold=True)
    ws["B12"].font = Font(bold=True)
    ws["A14"] = "Doğrulanmamış fiyatlı kalem"
    ws["B14"] = f'=COUNTIF(Malzeme!N{FIRST_ROW}:N{material_last},"Doğrulanmadı")'
    ws["A15"] = "Fiyatı olmayan kalem"
    ws["B15"] = f'=COUNTIF(Malzeme!N{FIRST_ROW}:N{material_last},"Fiyat yok")'
    ws["A16"] = "Kuru eksik kalem"
    ws["B16"] = f"=COUNTIF(Malzeme!I{FIRST_ROW}:I{material_last},0)"
    if quote.get("valid_days"):
        ws["A18"] = "Geçerlilik"
        ws["B18"] = f"{int(quote['valid_days'])} gün"
    if quote.get("notes"):
        ws["A19"] = "Notlar"
        ws["B19"] = str(quote["notes"])
        ws["B19"].alignment = Alignment(wrap_text=True, vertical="top")
    _widths(ws, [30, 50])
    ws["A21"] = (
        f"Tutarlar {currency} cinsindendir. Sarı satırlar doğrulanmamış fiyat, kırmızı "
        "satırlar fiyatı olmayan kalemdir; teklif göndermeden önce kontrol edin."
    )


# ------------------------------------------------------------------ helpers


def _header(ws: Worksheet, row: int, columns: int) -> None:
    for col in range(1, columns + 1):
        cell = ws.cell(row, col)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(vertical="center")


def _widths(ws: Worksheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
