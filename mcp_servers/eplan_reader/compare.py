"""Compare an office-generated BOM with a hand-made one (Sprint 4 acceptance check).

Lines are matched by order key (manufacturer prefix, spaces and case ignored); lines
without an order number are matched by their normalised description. Each reference line
is `match` (same quantity), `qty_diff`, or `missing`; generated-only lines are `extra`.

    uv run --project backend python -m mcp_servers.eplan_reader.compare projeler/*

A project folder holds the EPLAN parts list(s) and the hand BOM, named `elle_bom.*`.
"""

import argparse
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp_servers.eplan_reader.reader import ReadError, inspect_file, order_key, read_parts_list

REFERENCE_STEM = "elle_bom"
QTY_TOLERANCE = 1e-6


def _key(line: Mapping[str, Any]) -> str:
    number = str(line.get("order_number") or "").strip()
    if number:
        return order_key(number)
    text = re.sub(r"\s+", " ", str(line.get("description") or "").casefold()).strip()
    return f"desc:{text}"


def _totals(lines: Iterable[Mapping[str, Any]]) -> dict[str, tuple[float, str]]:
    totals: dict[str, tuple[float, str]] = {}
    for line in lines:
        key = _key(line)
        if key == "desc:":
            continue
        qty = float(line.get("qty") or 0)
        label = str(line.get("order_number") or line.get("description") or "")
        previous = totals.get(key)
        totals[key] = ((previous[0] if previous else 0.0) + qty, previous[1] if previous else label)
    return totals


@dataclass
class BomComparison:
    rows: list[dict[str, Any]] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r["status"] == status)

    @property
    def reference_lines(self) -> int:
        return sum(1 for r in self.rows if r["status"] != "extra")

    @property
    def match_rate(self) -> float:
        """Reference lines found with the same quantity."""
        return self.count("match") / self.reference_lines if self.reference_lines else 0.0

    @property
    def found_rate(self) -> float:
        """Reference lines found at all (quantity may differ)."""
        found = self.count("match") + self.count("qty_diff")
        return found / self.reference_lines if self.reference_lines else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "reference_lines": self.reference_lines,
            "match": self.count("match"),
            "qty_diff": self.count("qty_diff"),
            "missing": self.count("missing"),
            "extra": self.count("extra"),
            "match_rate": round(self.match_rate, 4),
            "found_rate": round(self.found_rate, 4),
        }


def compare_bom(
    generated: Iterable[Mapping[str, Any]], reference: Iterable[Mapping[str, Any]]
) -> BomComparison:
    ours, theirs = _totals(generated), _totals(reference)
    result = BomComparison()
    for key, (qty, label) in theirs.items():
        if key not in ours:
            status, got = "missing", None
        else:
            got = ours[key][0]
            status = "match" if abs(got - qty) <= QTY_TOLERANCE else "qty_diff"
        result.rows.append(
            {
                "key": key,
                "item": label,
                "status": status,
                "reference_qty": qty,
                "generated_qty": got,
            }
        )
    for key, (qty, label) in ours.items():
        if key not in theirs:
            result.rows.append(
                {
                    "key": key,
                    "item": label,
                    "status": "extra",
                    "reference_qty": None,
                    "generated_qty": qty,
                }
            )
    return result


def project_files(folder: Path) -> tuple[list[Path], Path]:
    """(EPLAN parts lists, hand BOM) of a project folder."""
    references = sorted(p for p in folder.iterdir() if p.stem.casefold() == REFERENCE_STEM)
    if len(references) != 1:
        raise ReadError(f"{folder.name}: tam olarak bir '{REFERENCE_STEM}.*' dosyası olmalı")
    parts = [
        p
        for p in sorted(folder.iterdir())
        if p.is_file() and p != references[0] and inspect_file(p)["kind"] == "parts_list"
    ]
    if not parts:
        raise ReadError(f"{folder.name}: parça listesi bulunamadı")
    return parts, references[0]


def compare_project(folder: Path) -> BomComparison:
    """Read the folder's parts lists like the office does and compare with its hand BOM."""
    parts, reference = project_files(folder)
    generated = [line for p in parts for line in read_parts_list(p)["bom"]]
    return compare_bom(generated, read_parts_list(reference)["bom"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Üretilen BOM'u elle hazırlanan BOM ile karşılaştırır"
    )
    parser.add_argument("folders", nargs="+", type=Path, help="proje klasörleri")
    parser.add_argument("--detay", action="store_true", help="eşleşmeyen satırları listele")
    args = parser.parse_args(argv)
    matched = reference = 0
    for folder in args.folders:
        comparison = compare_project(folder)
        s = comparison.summary()
        matched += s["match"]
        reference += s["reference_lines"]
        print(
            f"{folder.name}: {s['match']}/{s['reference_lines']} birebir "
            f"(%{100 * s['match_rate']:.1f}), "
            f"bulunan %{100 * s['found_rate']:.1f}; miktar farkı {s['qty_diff']}, "
            f"eksik {s['missing']}, fazla {s['extra']}"
        )
        if args.detay:
            for row in comparison.rows:
                if row["status"] != "match":
                    print(
                        f"    {row['status']:<8} {row['item']:<30} "
                        f"elle={row['reference_qty']} üretilen={row['generated_qty']}"
                    )
    if reference:
        print(f"TOPLAM: {matched}/{reference} birebir eşleşme (%{100 * matched / reference:.1f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
