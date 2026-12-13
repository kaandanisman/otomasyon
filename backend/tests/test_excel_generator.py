"""generators/excel: golden cell dump + real recalculation in LibreOffice."""

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.models import ProjectSection
from app.schemas.project_file import validate_section
from generators.excel import build_quote_workbook, write_quote

GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "golden" / "excel"
STAMP = datetime(2026, 12, 13, 9, 0)

BOM = validate_section(
    ProjectSection.bom,
    {
        "items": [
            {
                "item_no": 1,
                "order_number": "3RT2015-1BB41",
                "manufacturer": "Siemens",
                "description": "Kontaktör",
                "qty": 2,
                "unit_price": 52.10,
                "currency": "EUR",
                "price_source": "pricing_db: Liste A",
                "price_date": "2026-10-01",
                "price_status": "verified",
            },
            {
                "item_no": 2,
                "order_number": "PN7092",
                "manufacturer": "ifm",
                "description": "Basınç sensörü",
                "qty": 3,
                "unit_price": 4200,
                "currency": "TRY",
                "price_source": "https://example.com/pn7092",
                "price_date": "2026-12-01",
                "price_status": "web_estimate",
            },
            {"item_no": 3, "order_number": "LMT100", "description": "Seviye sensörü", "qty": 1},
            {
                "item_no": 4,
                "order_number": "X-9",
                "description": "Kuru bilinmeyen",
                "qty": 1,
                "unit_price": 10,
                "currency": "GBP",
                "price_source": "teklif 7",
                "price_date": "2026-11-01",
                "price_status": "verified",
            },
        ]
    },
)
QUOTE = validate_section(
    ProjectSection.quote,
    {
        "currency": "EUR",
        "exchange_rates": {"TRY": 0.025},
        "labor_hours": {"Mühendislik": 16, "Devreye alma": 8},
        "labor_rates": {"*": 65},
        "margin_percent": 20,
        "valid_days": 30,
    },
)
META = {"project_name": "Dolum hattı", "customer": "ACME"}


def dump(wb: Workbook) -> dict[str, Any]:
    return {
        ws.title: {
            cell.coordinate: cell.value if not hasattr(cell.value, "isoformat") else str(cell.value)
            for row in ws.iter_rows()
            for cell in row
            if cell.value is not None
        }
        for ws in wb.worksheets
    }


def test_golden_cells() -> None:
    cells = dump(build_quote_workbook(bom=BOM, quote=QUOTE, meta=META, generated_at=STAMP))
    golden = GOLDEN / "quote_basic.json"
    if os.environ.get("UPDATE_GOLDEN"):
        golden.write_text(json.dumps(cells, ensure_ascii=False, indent=1) + "\n", "utf-8")
    assert cells == json.loads(golden.read_text("utf-8"))


def test_status_and_formulas() -> None:
    wb = build_quote_workbook(bom=BOM, quote=QUOTE, meta=META, generated_at=STAMP)
    material = wb["Malzeme"]
    assert [material.cell(r, 14).value for r in range(2, 6)] == [
        "Doğrulandı",
        "Doğrulanmadı",
        "Fiyat yok",
        "Doğrulandı",
    ]
    # Totals are formulas, never numbers.
    assert material["K6"].value == "=SUM(K2:K5)"
    assert wb["Özet"]["B12"].value == "=B9+B11"


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice yok")
def test_libreoffice_recalculates_totals(tmp_path: Path) -> None:
    source = write_quote(
        tmp_path / "teklif.xlsx", bom=BOM, quote=QUOTE, meta=META, generated_at=STAMP
    )
    out = tmp_path / "out"
    subprocess.run(
        [
            "soffice",
            "--headless",
            "--calc",
            "--convert-to",
            "xlsx",
            "--outdir",
            str(out),
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=120,
        env={**os.environ, "HOME": str(tmp_path)},
    )
    wb = load_workbook(out / "teklif.xlsx", data_only=True)
    summary = wb["Özet"]
    material_total = 2 * 52.10 + 3 * 4200 * 0.025 + 0 + 0  # GBP has no rate -> 0
    labor_total = (16 + 8) * 65
    assert summary["B7"].value == pytest.approx(material_total)
    assert summary["B8"].value == pytest.approx(labor_total)
    assert summary["B12"].value == pytest.approx((material_total + labor_total) * 1.2)
    assert summary["B14"].value == 1  # web estimate
    assert summary["B15"].value == 1  # no price
    assert summary["B16"].value == 1  # GBP rate missing
