"""pricing_db: import keeps source and date; lookup returns the newest price."""

from datetime import date
from pathlib import Path

import pytest

from app.db import get_sessionmaker
from mcp_servers.pricing_db import import_file, import_rows, lookup

PRICES = Path(__file__).parent / "fixtures" / "projects" / "fiyat_listesi.csv"


def test_import_and_lookup() -> None:
    with get_sessionmaker().begin() as s:
        report = import_file(s, PRICES, source="Distribütör listesi 2026/10")
        assert report.imported == 8 and report.skipped == []
    with get_sessionmaker()() as s:
        found, missing = lookup(s, ["SIE.3RT2015-1BB41", "YOK-123"])
    assert found == {
        "order_number": "SIE.3RT2015-1BB41",
        "found": True,
        "matched_order_number": "3RT2015-1BB41",
        "manufacturer": "Siemens",
        "description": "Kontaktör 3 kW",
        "unit_price": 52.10,
        "currency": "EUR",
        "price_source": "pricing_db: Distribütör listesi 2026/10",
        "price_date": "2026-10-01",
        "price_status": "verified",
    }
    assert missing == {"order_number": "YOK-123", "found": False}


def test_newest_price_wins_and_incomplete_rows_are_refused() -> None:
    with get_sessionmaker().begin() as s:
        report = import_rows(
            s,
            [
                {
                    "order_number": "A-1",
                    "unit_price": "10",
                    "currency": "EUR",
                    "price_date": "2026-01-01",
                },
                {
                    "order_number": "A 1",
                    "unit_price": "12,50",
                    "currency": "eur",
                    "price_date": "01.06.2026",
                },
                {"order_number": "B-2", "unit_price": "7"},  # no currency, no date
                {
                    "order_number": "",
                    "unit_price": "1",
                    "currency": "EUR",
                    "price_date": "2026-01-01",
                },
            ],
            source="test",
        )
    assert report.imported == 2 and len(report.skipped) == 2
    assert "para birimi" in report.skipped[0] and "tarih" in report.skipped[0]
    with get_sessionmaker()() as s:
        [a] = lookup(s, ["A1"])
    assert a["unit_price"] == 12.5 and a["price_date"] == "2026-06-01" and a["currency"] == "EUR"


def test_defaults_and_source_required() -> None:
    with get_sessionmaker().begin() as s:
        report = import_rows(
            s,
            [{"order_number": "C-3", "unit_price": "3"}],
            source="teklif 42",
            default_currency="TRY",
            default_date=date(2026, 12, 1),
        )
        assert report.imported == 1
        with pytest.raises(ValueError, match="kaynağı"):
            import_rows(s, [], source=" ")


def test_import_api(client) -> None:  # type: ignore[no-untyped-def]
    r = client.post(
        "/api/prices/import",
        data={"source": "Liste A"},
        files={"file": ("fiyat.csv", PRICES.read_bytes(), "text/csv")},
    )
    assert r.status_code == 200 and r.json() == {"imported": 8, "skipped": []}
    assert client.get("/api/prices/stats").json() == {
        "entries": 8,
        "newest_price_date": "2026-10-01",
    }
    bad = client.post(
        "/api/prices/import",
        data={"source": "x"},
        files={"file": ("x.csv", b"a;b\n1;2\n", "text/csv")},
    )
    assert bad.status_code == 422
