"""Read EPLAN exports into structured data (no LLM, no database).

EPLAN reports can be exported in many shapes, so the reader is tolerant:
- tables: CSV (`;`, `,` or tab; UTF-8 or Windows-1252) and XLSX (first sheet whose header
  row it recognises),
- XML: the labeling export (`<Label><Property><PropertyName/><PropertyValue/>`), attribute
  style (`<Property Name=".." Value=".."/>`) and plain record elements (`<Part><X>..</X>`).

Column names are matched against German, English and Turkish aliases. Anything the
reader cannot map is reported in `warnings` instead of being guessed silently.
"""

import csv
import io
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

# ----------------------------------------------------------------------- aliases


def _key(text: str) -> str:
    """Comparable form of a column name: lower case, no accents/punctuation/spaces."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text.lower())


def aliases(*names: str) -> frozenset[str]:
    return frozenset(_key(n) for n in names)


PART_COLUMNS: dict[str, frozenset[str]] = {
    "device_tag": aliases(
        "BMK",
        "Betriebsmittelkennzeichen",
        "Device tag",
        "DT",
        "Device",
        "Gerät",
        "Cihaz",
        "Cihaz etiketi",
        "Etiket",
        "Betriebsmittel",
        "Full DT",
        "BMK (vollständig)",
        "Device tag (full)",
        "Kennzeichen",
    ),
    "part_number": aliases(
        "Artikelnummer",
        "Part number",
        "Artikel",
        "Part",
        "Parça no",
        "Parça numarası",
        "Malzeme no",
        "Artikelnr",
        "Article number",
    ),
    "order_number": aliases(
        "Bestellnummer",
        "Order number",
        "Bestell-Nr",
        "Bestellnr",
        "Sipariş no",
        "Sipariş numarası",
        "Order no",
        "Typnummer",
        "Type number",
        "Tip no",
        "MLFB",
    ),
    "manufacturer": aliases(
        "Hersteller",
        "Manufacturer",
        "Üretici",
        "Firma",
        "Lieferant",
        "Supplier",
        "Hersteller (Kurzname)",
        "Marka",
    ),
    "description": aliases(
        "Bezeichnung",
        "Bezeichnung1",
        "Designation",
        "Description",
        "Açıklama",
        "Artikelbezeichnung",
        "Part description",
        "Tanım",
        "Funktionstext",
        "Function text",
    ),
    "qty": aliases("Menge", "Anzahl", "Quantity", "Qty", "Adet", "Miktar", "Stück", "Count"),
    "unit": aliases("Einheit", "Mengeneinheit", "Unit", "Birim"),
}

PLC_COLUMNS: dict[str, frozenset[str]] = {
    "address": aliases(
        "SPS-Adresse",
        "PLC address",
        "Adresse",
        "Address",
        "Adres",
        "PLC adresi",
        "E/A-Adresse",
        "I/O address",
        "Operand",
    ),
    "symbol": aliases(
        "Symbolische Adresse",
        "Symbolic address",
        "Symbol",
        "Sembol",
        "Sembolik adres",
        "Tag",
        "Variable",
        "Değişken",
        "Name",
    ),
    "device_tag": PART_COLUMNS["device_tag"],
    "description": aliases(
        "Funktionstext",
        "Function text",
        "Açıklama",
        "Description",
        "Kommentar",
        "Comment",
        "Yorum",
        "Bezeichnung",
    ),
    "data_type": aliases("Datentyp", "Data type", "Veri tipi", "Type", "Typ"),
    "channel": aliases("Kanal", "Channel", "Kanal no"),
}

# EPLAN part numbers start with a manufacturer prefix: "SIE.3RT2015-1BB41".
MANUFACTURER_PREFIXES: dict[str, str] = {
    "SIE": "Siemens",
    "PXC": "Phoenix Contact",
    "RIT": "Rittal",
    "WAG": "WAGO",
    "SEW": "SEW-Eurodrive",
    "FES": "Festo",
    "SICK": "SICK",
    "SIC": "SICK",
    "IFM": "ifm",
    "MUR": "Murrelektronik",
    "SCH": "Schneider Electric",
    "SE": "Schneider Electric",
    "ABB": "ABB",
    "PIL": "Pilz",
    "EAT": "Eaton",
    "LAP": "Lapp",
    "WEI": "Weidmüller",
    "WEID": "Weidmüller",
    "OMR": "Omron",
    "DAN": "Danfoss",
    "BAL": "Balluff",
    "PEP": "Pepperl+Fuchs",
    "PF": "Pepperl+Fuchs",
    "BUR": "Bürkert",
    "TUR": "Turck",
}


class ReadError(Exception):
    """The file cannot be read as the requested kind (message is shown to the agent)."""


@dataclass
class Table:
    columns: list[str]
    rows: list[dict[str, str]]  # one dict per data row, keyed by column name
    source: str
    row_offset: int = 2  # file row number of rows[0] (for "file#row" references)
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ table input


def read_table(path: Path, hint: dict[str, frozenset[str]] | None = None) -> Table:
    """Any supported file as a table. `hint` helps find the header row of spreadsheets."""
    suffix = path.suffix.lower()
    if suffix in (".csv", ".txt", ".tsv"):
        return _read_csv(path)
    if suffix in (".xlsx", ".xlsm"):
        return _read_xlsx(path, hint or {**PART_COLUMNS, **PLC_COLUMNS})
    if suffix == ".xml":
        return _read_xml(path)
    raise ReadError(
        f"{path.name}: desteklenmeyen dosya türü ({suffix or 'uzantısız'}); "
        "desteklenen: .xml, .csv, .txt, .tsv, .xlsx, .xlsm"
    )


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _read_csv(path: Path) -> Table:
    text = _decode(path.read_bytes())
    sample = text[:4096]
    try:
        dialect: Any = csv.Sniffer().sniff(sample, delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.reader(io.StringIO(text), dialect)
    lines = [row for row in reader]
    header_index = next(
        (i for i, row in enumerate(lines) if sum(1 for c in row if c.strip()) >= 2), 0
    )
    if not lines:
        return Table(columns=[], rows=[], source=path.name)
    columns = [c.strip() for c in lines[header_index]]
    rows = [
        {col: (row[i].strip() if i < len(row) else "") for i, col in enumerate(columns) if col}
        for row in lines[header_index + 1 :]
        if any(cell.strip() for cell in row)
    ]
    return Table(
        columns=[c for c in columns if c], rows=rows, source=path.name, row_offset=header_index + 2
    )


def _read_xlsx(path: Path, hint: dict[str, frozenset[str]]) -> Table:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for broken files
        raise ReadError(f"{path.name}: Excel dosyası açılamadı ({exc})") from exc
    known = frozenset().union(*hint.values())
    best: Table | None = None
    best_score = -1
    for sheet in workbook.worksheets:
        values = [
            ["" if v is None else str(v).strip() for v in row]
            for row in sheet.iter_rows(values_only=True)
        ]
        for index, row in enumerate(values[:30]):
            score = sum(1 for cell in row if _key(cell) in known)
            if score > best_score:
                columns = row
                rows = [
                    {col: (r[i] if i < len(r) else "") for i, col in enumerate(columns) if col}
                    for r in values[index + 1 :]
                    if any(r)
                ]
                best = Table(
                    columns=[c for c in columns if c],
                    rows=rows,
                    source=f"{path.name}:{sheet.title}",
                    row_offset=index + 2,
                )
                best_score = score
    workbook.close()
    if best is None:
        return Table(columns=[], rows=[], source=path.name)
    return best


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _read_xml(path: Path) -> Table:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ReadError(f"{path.name}: XML okunamadı ({exc})") from exc

    records: list[dict[str, str]] = []
    # 1) Labeling export: an element with <Property> children is a record; a record
    #    split over several <Label>s in one <Line> is merged per line.
    for element in root.iter():
        props = _properties(element)
        if len(props) >= 2:
            records.append(props)
    if not records:
        for line in root.iter():
            if _local(line.tag) != "Line":
                continue
            merged: dict[str, str] = {}
            for label in line:
                merged.update(_properties(label))
            if len(merged) >= 2:
                records.append(merged)
    # 2) Plain records: repeated elements whose children are simple text fields.
    if not records:
        for element in root.iter():
            children = list(element)
            if len(children) >= 2 and all(len(c) == 0 for c in children):
                record = {_local(c.tag): (c.text or "").strip() for c in children}
                record.update({k: v for k, v in element.attrib.items()})
                records.append(record)
            elif not children and len(element.attrib) >= 2:
                records.append(dict(element.attrib))
    columns: list[str] = []
    for record in records:
        for name in record:
            if name not in columns:
                columns.append(name)
    return Table(columns=columns, rows=records, source=path.name, row_offset=1)


def _properties(element: ET.Element) -> dict[str, str]:
    result: dict[str, str] = {}
    for child in element:
        if _local(child.tag) != "Property":
            continue
        name = child.get("Name") or child.get("PropertyName") or child.findtext("PropertyName")
        if name is None:
            for sub in child:
                if _local(sub.tag) == "PropertyName":
                    name = sub.text
        value = child.get("Value") or child.get("PropertyValue")
        if value is None:
            value = child.findtext("PropertyValue")
        if value is None:
            for sub in child:
                if _local(sub.tag) == "PropertyValue":
                    value = sub.text
        if name:
            result[name.strip()] = (value or "").strip()
    return result


# -------------------------------------------------------------------- mapping


def map_columns(columns: Iterable[str], spec: dict[str, frozenset[str]]) -> dict[str, str]:
    """canonical field -> column name, first match wins (spec order = priority)."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    cols = list(columns)
    for canonical, aliases in spec.items():
        for col in cols:
            if col not in used and _key(col) in aliases:
                mapping[canonical] = col
                used.add(col)
                break
    return mapping


def _number(value: str) -> float | None:
    text = value.strip().replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")  # 1.234,5 (German)
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        match = re.match(r"^(\d+(?:\.\d+)?)", text)
        return float(match.group(1)) if match else None


def split_part_number(part_number: str) -> tuple[str | None, str]:
    """ "SIE.3RT2015-1BB41" -> ("Siemens", "3RT2015-1BB41")."""
    prefix, dot, rest = part_number.partition(".")
    if dot and rest and prefix.upper() in MANUFACTURER_PREFIXES:
        return MANUFACTURER_PREFIXES[prefix.upper()], rest
    return None, part_number


def order_key(order_number: str) -> str:
    """Normalised order number for matching: no manufacturer prefix, spaces or punctuation."""
    _, number = split_part_number(order_number.strip())
    return re.sub(r"[^A-Z0-9]", "", number.upper())


# ------------------------------------------------------------------ parts list


def read_parts_list(path: Path) -> dict[str, Any]:
    """Parts list -> BOM lines aggregated per part, plus the per-device rows."""
    table = read_table(path, PART_COLUMNS)
    mapping = map_columns(table.columns, PART_COLUMNS)
    warnings = list(table.warnings)
    if "part_number" not in mapping and "order_number" not in mapping:
        raise ReadError(
            f"{table.source}: parça listesi tanınmadı; sipariş/parça numarası sütunu yok. "
            f"Sütunlar: {', '.join(table.columns) or '-'}"
        )
    unmapped = [c for c in table.columns if c not in mapping.values()]
    if unmapped:
        warnings.append("Kullanılmayan sütunlar: " + ", ".join(unmapped))

    def get(row: dict[str, str], name: str) -> str:
        column = mapping.get(name)
        return row.get(column, "").strip() if column else ""

    devices: list[dict[str, Any]] = []
    lines: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(table.rows):
        part = get(row, "part_number")
        order = get(row, "order_number")
        prefix_manufacturer, number_from_part = split_part_number(part) if part else (None, "")
        order_number = order or number_from_part
        reference = f"{table.source}#{index + table.row_offset}"
        if not order_number:
            if any(v for v in row.values()):
                warnings.append(f"{reference}: sipariş numarası yok, atlandı")
            continue
        manufacturer = get(row, "manufacturer") or prefix_manufacturer
        qty_text = get(row, "qty")
        qty = _number(qty_text) if qty_text else 1.0
        if qty is None or qty <= 0:
            warnings.append(f"{reference}: miktar okunamadı ({qty_text!r}), 1 kabul edildi")
            qty = 1.0
        tag = get(row, "device_tag")
        description = get(row, "description")
        devices.append(
            {
                "device_tag": tag or None,
                "order_number": order_number,
                "part_number": part or None,
                "manufacturer": manufacturer,
                "description": description,
                "qty": qty,
                "source": reference,
            }
        )
        key = order_key(order_number)
        line = lines.get(key)
        if line is None:
            lines[key] = {
                "order_number": order_number,
                "manufacturer": manufacturer,
                "description": description,
                "qty": qty,
                "unit": get(row, "unit") or "adet",
                "device_tags": [tag] if tag else [],
                "sources": [reference],
            }
        else:
            line["qty"] += qty
            if tag and tag not in line["device_tags"]:
                line["device_tags"].append(tag)
            line["sources"].append(reference)
            line["manufacturer"] = line["manufacturer"] or manufacturer
            line["description"] = line["description"] or description
    return {
        "file": path.name,
        "columns": mapping,
        "bom": list(lines.values()),
        "devices": devices,
        "warnings": warnings,
    }


# ------------------------------------------------------------- PLC assignment

_ADDRESS = re.compile(
    r"^%?(?P<area>P?[IEQA])(?P<size>[BWD]?)\s*(?P<byte>\d+)(?:\.(?P<bit>\d+))?$", re.IGNORECASE
)


def normalise_address(address: str) -> tuple[str, str] | None:
    """German/IEC PLC address -> (IEC address, I/O type). "E0.3" -> ("%I0.3", "DI")."""
    match = _ADDRESS.match(address.strip().replace(" ", ""))
    if not match:
        return None
    area = match.group("area").upper().lstrip("P")
    size = match.group("size").upper()
    byte, bit = match.group("byte"), match.group("bit")
    is_input = area in ("I", "E")
    letter = "I" if is_input else "Q"
    if bit is not None and not size:
        return f"%{letter}{byte}.{bit}", "DI" if is_input else "DO"
    if size in ("W", "D") and bit is None:
        return f"%{letter}{size}{byte}", "AI" if is_input else "AO"
    if size == "B" and bit is None:
        return f"%{letter}B{byte}", "DI" if is_input else "DO"
    return None


def read_plc_assignment(path: Path) -> dict[str, Any]:
    """PLC assignment list -> I/O list items (IEC addresses, DI/DO/AI/AO)."""
    table = read_table(path, PLC_COLUMNS)
    mapping = map_columns(table.columns, PLC_COLUMNS)
    warnings = list(table.warnings)
    if "address" not in mapping:
        raise ReadError(
            f"{table.source}: PLC atama listesi tanınmadı; adres sütunu yok. "
            f"Sütunlar: {', '.join(table.columns) or '-'}"
        )

    def get(row: dict[str, str], name: str) -> str:
        column = mapping.get(name)
        return row.get(column, "").strip() if column else ""

    items: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for index, row in enumerate(table.rows):
        reference = f"{table.source}#{index + table.row_offset}"
        raw = get(row, "address")
        if not raw:
            continue
        normalised = normalise_address(raw)
        if normalised is None:
            warnings.append(f"{reference}: adres anlaşılamadı ({raw!r}), atlandı")
            continue
        address, io_type = normalised
        symbol = get(row, "symbol")
        device = get(row, "device_tag")
        description = get(row, "description")
        tag = symbol or _tag_from(device, address)
        if not symbol and not device and not description:
            continue  # spare channel
        if address in seen:
            warnings.append(f"{reference}: {address} adresi tekrar kullanılmış ({seen[address]})")
        seen[address] = tag
        items.append(
            {
                "tag": tag,
                "address": address,
                "type": io_type,
                "device": device or None,
                "description": description,
                "data_type": get(row, "data_type") or None,
                "source": reference,
            }
        )
    return {"file": path.name, "columns": mapping, "items": items, "warnings": warnings}


def _tag_from(device: str, address: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", device).strip("_") if device else ""
    return base or "IO_" + re.sub(r"[^A-Za-z0-9]+", "_", address).strip("_")


# --------------------------------------------------------------------- inspect


def inspect_file(path: Path, max_rows: int = 5) -> dict[str, Any]:
    """What a file looks like and what it probably is (for agents choosing a reader)."""
    try:
        table = read_table(path)
    except ReadError as exc:
        return {"file": path.name, "kind": "unknown", "error": str(exc)}
    parts = map_columns(table.columns, PART_COLUMNS)
    plc = map_columns(table.columns, PLC_COLUMNS)
    if "address" in plc:
        kind = "plc_assignment"
    elif "part_number" in parts or "order_number" in parts:
        kind = "parts_list"
    else:
        kind = "unknown"
    return {
        "file": path.name,
        "kind": kind,
        "columns": table.columns,
        "row_count": len(table.rows),
        "sample": table.rows[:max_rows],
    }
