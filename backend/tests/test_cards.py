"""Agent card schema, loader and startup validation."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agents.cards import CardLoadError, load_registry
from app.config import get_settings
from app.main import create_app
from tests.conftest import FIXTURE_CARDS, fake_card_fields, write_card


def test_repository_cards_are_valid() -> None:
    registry = load_registry(get_settings().cards_dir)
    assert {c.id for c in registry.all()} >= {
        "proje-muduru",
        "proje-okuyucu",
        "arastirmaci",
        "fiyatlandirma",
        "plc-yazilim",
        "hmi-tasarim",
    }
    assert "pricing.quote" in registry.capabilities()


def test_fixture_registry(tmp_path: Path) -> None:
    registry = load_registry(FIXTURE_CARDS)
    assert [c.id for c in registry.all()] == ["ajan-a", "ajan-b", "ajan-c"]
    assert [c.id for c in registry.agents_for("bom.extract")] == ["ajan-b"]


@pytest.mark.parametrize(
    "fields, expected",
    [
        ({"capabilities": ["BOM Extract"]}, "capabilities.0"),
        ({"capabilities": []}, "capabilities"),
        ({"capabilitys": ["a.b"]}, "capabilitys"),  # typo -> extra field
        ({"writes": ["bomm"]}, "writes.0"),
        ({"workers": -1}, "workers"),
        ({"runtime": "gpt"}, "runtime"),
        ({"runtime": "claude"}, "system_prompt dosyası olmalı"),
        ({"runtime": "claude", "system_prompt": "x.md", "tools": ["eplan.read"]}, "eplan.read"),
        ({"capabilities": ["a.b", "a.b"]}, "tekrar"),
        ({"system_prompt": "prompts/yok.md"}, "system_prompt"),
    ],
)
def test_invalid_card_reports_file_and_field(
    tmp_path: Path, fields: dict[str, object], expected: str
) -> None:
    base = fake_card_fields("bozuk", ["a.b"])
    base.pop("capabilities")
    write_card(tmp_path, **{"capabilities": ["a.b"], **base, **fields})
    with pytest.raises(CardLoadError) as exc:
        load_registry(tmp_path)
    message = str(exc.value)
    assert "bozuk.yaml" in message and expected in message


def test_all_problems_are_reported_together(tmp_path: Path) -> None:
    write_card(tmp_path, **fake_card_fields("bir", ["Yanlış"]))
    (tmp_path / "iki.yaml").write_text("id: iki\nname: [kırık", encoding="utf-8")
    (tmp_path / "uc.yaml").write_text("- liste", encoding="utf-8")
    with pytest.raises(CardLoadError) as exc:
        load_registry(tmp_path)
    assert len(exc.value.problems) == 3
    assert {p.split(":")[0] for p in exc.value.problems} == {"bir.yaml", "iki.yaml", "uc.yaml"}


def test_card_id_must_match_file_name(tmp_path: Path) -> None:
    path = write_card(tmp_path, **fake_card_fields("dogru", ["a.b"]))
    path.rename(tmp_path / "yanlis.yaml")
    with pytest.raises(CardLoadError, match="dosya adı"):
        load_registry(tmp_path)


def test_existing_prompt_file_is_accepted(tmp_path: Path) -> None:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "x.md").write_text("Sen bir ajansın.", encoding="utf-8")
    write_card(tmp_path / "cards", **fake_card_fields("x", ["a.b"]), system_prompt="prompts/x.md")
    assert load_registry(tmp_path / "cards").get("x").system_prompt == "prompts/x.md"


def test_app_refuses_to_start_with_a_broken_card(tmp_path: Path) -> None:
    write_card(tmp_path, **fake_card_fields("bozuk", ["Geçersiz Yetenek"]))
    with (
        pytest.raises(CardLoadError, match=r"bozuk\.yaml"),
        TestClient(create_app(cards_dir=tmp_path)),
    ):
        pass
