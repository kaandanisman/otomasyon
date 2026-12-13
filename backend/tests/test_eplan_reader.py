"""eplan_reader against three synthetic projects in different export styles."""

from pathlib import Path

import pytest

from mcp_servers.eplan_reader import (
    ReadError,
    inspect_file,
    normalise_address,
    order_key,
    read_parts_list,
    read_plc_assignment,
)

PROJECTS = Path(__file__).parent / "fixtures" / "projects"


def bom_by_order(result: dict) -> dict:  # type: ignore[type-arg]
    return {line["order_number"]: line for line in result["bom"]}


def test_xml_labeling_export_german() -> None:
    result = read_parts_list(PROJECTS / "konveyor" / "teileliste.xml")
    bom = bom_by_order(result)
    assert len(bom) == 8  # 10 rows, two parts used twice
    q = bom["3RV2011-1HA10"]
    assert q["qty"] == 2 and q["manufacturer"] == "Siemens"
    assert q["device_tags"] == ["=A1+S1-Q1", "=A1+S1-Q2"]
    assert q["sources"][0] == "teileliste.xml#1"
    assert bom["3031212"]["qty"] == 24 and bom["3031212"]["manufacturer"] == "Phoenix Contact"
    assert bom["8006500"]["manufacturer"] == "Rittal"
    assert result["columns"]["part_number"] == "Artikelnummer"
    assert len(result["devices"]) == 10


def test_csv_english_with_missing_order_number() -> None:
    result = read_parts_list(PROJECTS / "dolum" / "parts_list.csv")
    bom = bom_by_order(result)
    assert len(bom) == 8
    assert bom["6SL3210-1KE12-3UF2"]["qty"] == 3
    # Explicit manufacturer column wins over the prefix.
    assert bom["PN7092"]["manufacturer"] == "ifm electronic"
    assert any("sipariş numarası yok" in w and "#8" in w for w in result["warnings"])


def test_xlsx_turkish_with_title_rows() -> None:
    result = read_parts_list(PROJECTS / "paketleme" / "malzeme_listesi.xlsx")
    bom = bom_by_order(result)
    assert len(bom) == 7 and bom["GV2ME10"]["qty"] == 4
    assert bom["GV2ME10"]["sources"] == ["malzeme_listesi.xlsx:Malzeme#5"]
    assert result["columns"] == {
        "device_tag": "Cihaz etiketi",
        "part_number": "Parça no",
        "manufacturer": "Üretici",
        "description": "Açıklama",
        "qty": "Adet",
    }


def test_plc_assignment_german_csv_cp1252() -> None:
    result = read_plc_assignment(PROJECTS / "konveyor" / "sps_zuordnung.csv")
    items = {i["address"]: i for i in result["items"]}
    assert list(items) == ["%I0.0", "%I0.1", "%I0.2", "%Q0.0", "%Q0.1", "%IW64"]  # spare skipped
    assert items["%Q0.0"]["type"] == "DO" and items["%Q0.0"]["description"] == "Förderband 1 Motor"
    assert items["%IW64"]["type"] == "AI" and items["%IW64"]["tag"] == "B1_Hiz"
    assert items["%I0.0"]["source"] == "sps_zuordnung.csv#2"


def test_plc_assignment_xlsx_and_plain_xml() -> None:
    dolum = read_plc_assignment(PROJECTS / "dolum" / "plc_assignment.xlsx")
    types = {i["tag"]: i["type"] for i in dolum["items"]}
    assert types == {
        "Pump1_Running": "DI",
        "Tank_High": "DI",
        "Pump1_Start": "DO",
        "Pressure_1": "AI",
        "Pressure_2": "AI",
        "Valve_Set": "AO",
    }
    paket = read_plc_assignment(PROJECTS / "paketleme" / "io_atama.xml")
    assert [i["address"] for i in paket["items"]] == ["%I0.0", "%I0.1", "%I0.7", "%Q0.0", "%Q0.1"]
    assert any("X9.9" in w for w in paket["warnings"])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("E0.3", ("%I0.3", "DI")),
        ("%I 1.7", ("%I1.7", "DI")),
        ("A2.0", ("%Q2.0", "DO")),
        ("PEW256", ("%IW256", "AI")),
        ("%QW64", ("%QW64", "AO")),
        ("AW80", ("%QW80", "AO")),
        ("M0.0", None),
        ("I0.9x", None),
    ],
)
def test_normalise_address(raw: str, expected: tuple[str, str] | None) -> None:
    assert normalise_address(raw) == expected


def test_order_key() -> None:
    assert order_key("SIE.6ES7 221-1BH32-0XB0") == order_key("6ES7221-1BH32-0XB0")


def test_inspect_and_errors(tmp_path: Path) -> None:
    assert inspect_file(PROJECTS / "dolum" / "parts_list.csv")["kind"] == "parts_list"
    assert inspect_file(PROJECTS / "konveyor" / "sps_zuordnung.csv")["kind"] == "plc_assignment"
    other = tmp_path / "notlar.csv"
    other.write_text("a;b\n1;2\n", encoding="utf-8")
    assert inspect_file(other)["kind"] == "unknown"
    with pytest.raises(ReadError, match="tanınmadı"):
        read_parts_list(other)
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF")
    with pytest.raises(ReadError, match="desteklenmeyen"):
        read_parts_list(pdf)
