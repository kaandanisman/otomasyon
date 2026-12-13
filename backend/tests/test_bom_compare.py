"""BOM comparison against hand-made BOMs (Sprint 4 acceptance metric)."""

from pathlib import Path

import pytest

from mcp_servers.eplan_reader.compare import compare_bom, compare_project, main

PROJECTS = Path(__file__).parent / "fixtures" / "projects"


def test_compare_statuses_and_rates() -> None:
    generated = [
        {"order_number": "SIE.3RV2011-1HA10", "qty": 2},
        {"order_number": "3RT2015-1BB41", "qty": 1},
        {"order_number": "3RT2015-1BB41", "qty": 1},  # repeated lines add up
        {"order_number": "6EP3334-8MB00-0AY0", "qty": 1},
        {"order_number": "", "description": "Kablo  kanalı", "qty": 4},
    ]
    reference = [
        {"order_number": "3rv2011-1ha10", "qty": 2},
        {"order_number": "3RT2015 1BB41", "qty": 2},
        {"order_number": "", "description": "kablo kanalı", "qty": 5},
        {"order_number": "5SY6106-7", "qty": 1},
    ]
    result = compare_bom(generated, reference)
    by_item = {r["key"]: r["status"] for r in result.rows}
    assert sorted(by_item.values()) == ["extra", "match", "match", "missing", "qty_diff"]
    assert result.summary() == {
        "reference_lines": 4,
        "match": 2,
        "qty_diff": 1,
        "missing": 1,
        "extra": 1,
        "match_rate": 0.5,
        "found_rate": 0.75,
    }


@pytest.mark.parametrize(
    ("project", "match", "reference"),
    [("konveyor", 6, 7), ("dolum", 8, 9), ("paketleme", 7, 7)],
)
def test_synthetic_projects(project: str, match: int, reference: int) -> None:
    summary = compare_project(PROJECTS / project).summary()
    assert (summary["match"], summary["reference_lines"]) == (match, reference)


def test_cli_reports_total(capsys: pytest.CaptureFixture[str]) -> None:
    folders = [str(PROJECTS / p) for p in ("konveyor", "dolum", "paketleme")]
    assert main(folders) == 0
    assert "TOPLAM: 21/23 birebir eşleşme (%91.3)" in capsys.readouterr().out
