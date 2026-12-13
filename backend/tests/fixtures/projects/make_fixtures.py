"""Generate the synthetic test projects (run once; outputs are committed).

    cd backend && uv run python tests/fixtures/projects/make_fixtures.py

Each project imitates a different EPLAN export style. `elle_bom.*` is the hand-made BOM
the office's BOM is compared against; it differs on purpose (a missing line, a quantity),
like real hand-made lists do. Real projects replace these once the user provides them.
"""

import csv
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook

HERE = Path(__file__).parent

# (BMK, part number with EPLAN prefix, description, qty per row)
KONVEYOR = [
    ("=A1+S1-Q1", "SIE.3RV2011-1HA10", "Motor koruma şalteri 5,5-8 A", 1),
    ("=A1+S1-Q2", "SIE.3RV2011-1HA10", "Motor koruma şalteri 5,5-8 A", 1),
    ("=A1+S1-K1", "SIE.3RT2015-1BB41", "Kontaktör 3 kW 24 V DC", 1),
    ("=A1+S1-K2", "SIE.3RT2015-1BB41", "Kontaktör 3 kW 24 V DC", 1),
    ("=A1+S1-A1", "SIE.6ES7215-1AG40-0XB0", "CPU 1215C DC/DC/DC", 1),
    ("=A1+S1-A2", "SIE.6ES7221-1BH32-0XB0", "SM 1221 DI16", 1),
    ("=A1+S1-T1", "SIE.6EP3334-8MB00-0AY0", "SITOP PSU 24 V 10 A", 1),
    ("=A1+S1-X1", "PXC.3031212", "Klemens ST 2,5", 24),
    ("=A1+S1-F1", "SIE.5SY6106-7", "Sigorta otomatı C6 1P", 2),
    ("=A1+S1-U1", "RIT.8006500", "Pano AE 800x600x300", 1),
]

DOLUM = [
    ("-K10", "SIE.6ES7511-1AK02-0AB0", "", "CPU 1511-1 PN", 1),
    ("-K11", "SIE.6ES7521-1BH00-0AB0", "", "DI 16x24VDC BA", 2),
    ("-K12", "SIE.6ES7522-1BH01-0AB0", "", "DQ 16x24VDC/0.5A BA", 1),
    ("-K13", "SIE.6ES7531-7KF00-0AB0", "", "AI 8xU/I/RTD/TC ST", 1),
    ("-U20", "SIE.6SL3210-1KE12-3UF2", "", "SINAMICS G120C 0,75 kW", 3),
    ("-B30", "IFM.PN7092", "ifm electronic", "Basınç sensörü 0..10 bar", 2),
    ("-B31", "", "", "Seviye sensörü (sipariş no yok)", 1),
    ("-X1", "PXC.3209510", "", "Klemens PT 2,5", 40),
    ("-HMI", "SIE.6AV2128-3GB06-0AX1", "", "TP700 Unified Comfort", 1),
]

PAKETLEME = [
    ("-Q1", "SCH.GV2ME10", "Schneider Electric", "Motor koruma 4-6,3 A", 4),
    ("-K1", "SCH.LC1D09BD", "Schneider Electric", "Kontaktör 9 A 24 V DC", 4),
    ("-A1", "SIE.6ES7214-1AG40-0XB0", "Siemens", "CPU 1214C DC/DC/DC", 1),
    ("-A2", "SIE.6ES7223-1BL32-0XB0", "Siemens", "SM 1223 DI16/DQ16", 1),
    ("-S1", "PIL.750104", "Pilz", "PNOZ s4 24 V DC", 1),
    ("-B1", "SIC.1040763", "SICK", "Fotosel WL4S", 6),
    ("-T1", "PXC.2904600", "Phoenix Contact", "QUINT4-PS 24 V 5 A", 1),
]


def konveyor() -> None:
    folder = HERE / "konveyor"
    folder.mkdir(exist_ok=True)
    # EPLAN labeling XML export (German property names).
    labels = []
    for tag, part, desc, qty in KONVEYOR:
        props = [
            ("Betriebsmittelkennzeichen", tag),
            ("Artikelnummer", part),
            ("Bezeichnung", desc),
            ("Menge", str(qty)),
        ]
        body = "".join(
            f"<Property><PropertyName>{escape(n)}</PropertyName>"
            f"<PropertyValue>{escape(v)}</PropertyValue></Property>"
            for n, v in props
        )
        labels.append(f"      <Line><Label>{body}</Label></Line>")
    (folder / "teileliste.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<EplanLabelling version="1.0">\n'
        '  <Document source="Konveyor.elk">\n    <Page>\n'
        + "\n".join(labels)
        + "\n    </Page>\n  </Document>\n</EplanLabelling>\n",
        encoding="utf-8",
    )
    rows = [
        ("E0.0", "S1_Start", "=A1+S1-S1", "Start-Taster"),
        ("E0.1", "S2_Stop", "=A1+S1-S2", "Stopp-Taster"),
        ("E0.2", "Q1_OK", "=A1+S1-Q1", "Motorschutz 1 OK"),
        ("E0.3", "", "", ""),  # spare
        ("A0.0", "K1_Motor1", "=A1+S1-K1", "Förderband 1 Motor"),
        ("A0.1", "K2_Motor2", "=A1+S1-K2", "Förderband 2 Motor"),
        ("EW64", "B1_Hiz", "=A1+S1-B1", "Geschwindigkeit 4-20 mA"),
    ]
    with (folder / "sps_zuordnung.csv").open("w", encoding="cp1252", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["SPS-Adresse", "Symbolische Adresse", "BMK", "Funktionstext"])
        w.writerows(rows)
    # Hand-made BOM: the PSU line is missing, terminals counted as 25.
    with (folder / "elle_bom.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Sipariş no", "Açıklama", "Adet"])
        w.writerows(
            [
                ("3RV2011-1HA10", "Motor koruma", 2),
                ("3RT2015-1BB41", "Kontaktör", 2),
                ("6ES7215-1AG40-0XB0", "CPU 1215C", 1),
                ("6ES7 221-1BH32-0XB0", "DI16", 1),
                ("3031212", "Klemens", 25),
                ("5SY6106-7", "C6", 2),
                ("8006500", "Pano", 1),
            ]
        )


def dolum() -> None:
    folder = HERE / "dolum"
    folder.mkdir(exist_ok=True)
    with (folder / "parts_list.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=",")
        w.writerow(["Device tag", "Part number", "Manufacturer", "Designation", "Quantity"])
        for tag, part, manufacturer, desc, qty in DOLUM:
            w.writerow([tag, part, manufacturer, desc, qty])
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "PLC"
    ws.append(["PLC address", "Symbolic address", "Device tag", "Function text", "Data type"])
    for row in [
        ("%I0.0", "Pump1_Running", "-U20", "Pompa 1 çalışıyor", "Bool"),
        ("%I0.1", "Tank_High", "-B31", "Tank dolu", "Bool"),
        ("%Q0.0", "Pump1_Start", "-U20", "Pompa 1 başlat", "Bool"),
        ("%IW256", "Pressure_1", "-B30", "Basınç 1", "Int"),
        ("%IW258", "Pressure_2", "-B30", "Basınç 2", "Int"),
        ("%QW256", "Valve_Set", "", "Oransal valf", "Int"),
    ]:
        ws.append(list(row))
    wb.save(folder / "plc_assignment.xlsx")
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Order number", "Description", "Qty"])
    hand: list[tuple[str, str, int]] = [
        ("6ES7511-1AK02-0AB0", "CPU 1511", 1),
        ("6ES7521-1BH00-0AB0", "DI16", 2),
        ("6ES7522-1BH01-0AB0", "DQ16", 1),
        ("6ES7531-7KF00-0AB0", "AI8", 1),
        ("6SL3210-1KE12-3UF2", "G120C", 3),
        ("PN7092", "Basınç", 2),
        ("3209510", "PT 2,5", 40),
        ("6AV2128-3GB06-0AX1", "TP700", 1),
        ("LMT100", "Seviye sensörü", 1),
    ]
    for line in hand:
        ws.append(list(line))
    wb.save(folder / "elle_bom.xlsx")


def paketleme() -> None:
    folder = HERE / "paketleme"
    folder.mkdir(exist_ok=True)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Malzeme"
    ws.append(["Paketleme makinesi — malzeme listesi"])
    ws.append(["Proje: PKT-2026-07"])
    ws.append([])
    ws.append(["Cihaz etiketi", "Parça no", "Üretici", "Açıklama", "Adet"])
    for tag, part, manufacturer, desc, qty in PAKETLEME:
        ws.append([tag, part, manufacturer, desc, qty])
    wb.save(folder / "malzeme_listesi.xlsx")
    records = [
        ("I0.0", "Fotosel_1", "-B1", "Ürün var"),
        ("I0.1", "Fotosel_2", "-B1", "Kutu var"),
        ("I0.7", "Acil_Stop_OK", "-S1", "Acil stop rölesi OK"),
        ("Q0.0", "Bant_Motor", "-K1", "Bant motoru"),
        ("Q0.1", "Itici", "", "Pnömatik itici"),
        ("X9.9", "Hatali", "", "Geçersiz adres"),
    ]
    body = "\n".join(
        f"  <Signal><Address>{a}</Address><Symbol>{s}</Symbol><DT>{d}</DT>"
        f"<Comment>{escape(c)}</Comment></Signal>"
        for a, s, d, c in records
    )
    (folder / "io_atama.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<PlcAssignment>\n{body}\n</PlcAssignment>\n',
        encoding="utf-8",
    )
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Sipariş no", "Açıklama", "Adet"])
    for row in [
        ("GV2ME10", "Motor koruma", 4),
        ("LC1D09BD", "Kontaktör", 4),
        ("6ES7214-1AG40-0XB0", "CPU 1214C", 1),
        ("6ES7223-1BL32-0XB0", "SM1223", 1),
        ("750104", "PNOZ", 1),
        ("1040763", "WL4S", 6),
        ("2904600", "QUINT4", 1),
    ]:
        ws.append(list(row))
    wb.save(folder / "elle_bom.xlsx")


def prices() -> None:
    with (HERE / "fiyat_listesi.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Sipariş no", "Üretici", "Açıklama", "Birim fiyat", "Para birimi", "Tarih"])
        w.writerows(
            [
                ("3RV2011-1HA10", "Siemens", "Motor koruma 5,5-8 A", "68,40", "EUR", "2026-10-01"),
                ("3RT2015-1BB41", "Siemens", "Kontaktör 3 kW", "52,10", "EUR", "2026-10-01"),
                ("6ES7215-1AG40-0XB0", "Siemens", "CPU 1215C", "512,00", "EUR", "2026-10-01"),
                ("6ES7221-1BH32-0XB0", "Siemens", "SM 1221", "198,50", "EUR", "2026-10-01"),
                ("6EP3334-8MB00-0AY0", "Siemens", "SITOP 10 A", "241,00", "EUR", "2026-09-15"),
                ("3031212", "Phoenix Contact", "ST 2,5", "0,92", "EUR", "2026-08-20"),
                ("5SY6106-7", "Siemens", "C6 1P", "9,80", "EUR", "2026-10-01"),
                ("8006500", "Rittal", "AE 800x600x300", "389,00", "EUR", "2026-07-01"),
            ]
        )


if __name__ == "__main__":
    konveyor()
    dolum()
    paketleme()
    prices()
    print("ok")
