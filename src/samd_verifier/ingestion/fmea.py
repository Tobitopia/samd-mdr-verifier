from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

import openpyxl

from samd_verifier.models import FMEARow

FMEA_COLUMN_PATTERNS: dict[str, list[str]] = {
    "hazard_id": [r"\bhazard[\s_-]?id\b", r"^id$", r"\brisk[\s_-]?#", r"\bfmea[\s_-]?id\b", r"^no\.?$"],
    "hazard": [r"failure[\s_-]?mode", r"hazard", r"use[\s_-]?error", r"risk[\s_-]?event"],
    "harm": [r"harm", r"clinical[\s_-]?effect", r"consequence", r"injury", r"effect"],
    "initial_severity": [r"initial[\s_-]?sev", r"^severity$", r"^sev$", r"^s$"],
    "initial_probability": [r"occurrence", r"\bp1\b", r"\bp2\b", r"prob", r"likelihood"],
    "mitigation": [r"mitigat", r"risk[\s_-]?control", r"control[\s_-]?measure", r"protective"],
    "verification_ref": [r"verif", r"test[\s_-]?(id|report|method|protocol)", r"evidence"],
    "residual_risk": [r"residual", r"post[\s_-]?mitigation", r"acceptability", r"final[\s_-]?risk"],
}

_UNACCEPTABLE_RE = re.compile(
    r"\b(?:unacceptable|not\s+acceptable|intolerable|reject(?:ed)?|fail(?:ed)?|high)\b"
)
_ACCEPTABLE_RE = re.compile(
    r"\b(?:acceptable|broadly\s+acceptable|tolerable|low|alarp|afap)\b"
)


def normalize_residual_acceptability(raw: str) -> str:
    """Safely normalize ISO 14971 residual risk acceptability using word boundaries.

    Checks negative terms ('unacceptable', 'not acceptable', 'intolerable') BEFORE
    positive terms so unacceptable rows are never misclassified as acceptable.
    """
    low = (raw or "").strip().lower()
    if not low:
        return "Unspecified"
    if _UNACCEPTABLE_RE.search(low):
        return "Unacceptable"
    if _ACCEPTABLE_RE.search(low):
        return "Acceptable"
    return "Unspecified"


def _load_xlsx_grid(raw_bytes: bytes) -> list[list[str]]:
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    chosen_sheet = wb.sheetnames[0]
    best_score = -1
    for name in wb.sheetnames:
        low = name.lower()
        score = sum(w for kw, w in [("fmea", 5), ("risk", 4), ("hazard", 3), ("analysis", 2)] if kw in low)
        if score > best_score:
            best_score = score
            chosen_sheet = name
    ws = wb[chosen_sheet]

    merged_values: dict[tuple[int, int], Any] = {}
    for mr in ws.merged_cells.ranges:
        top_left = ws.cell(mr.min_row, mr.min_col).value
        for r in range(mr.min_row, mr.max_row + 1):
            for c in range(mr.min_col, mr.max_col + 1):
                merged_values[(r, c)] = top_left

    rows_grid: list[list[str]] = []
    for r_idx in range(1, ws.max_row + 1):
        row_vals = [
            str(val).strip() if (val := merged_values.get((r_idx, c_idx), ws.cell(r_idx, c_idx).value)) is not None else ""
            for c_idx in range(1, ws.max_column + 1)
        ]
        if any(row_vals):
            rows_grid.append(row_vals)
    return rows_grid


def _load_csv_grid(raw_bytes: bytes) -> list[list[str]]:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    delimiter = "\t" if "\t" in text.splitlines()[0] else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]


def _detect_header_row(rows_grid: list[list[str]]) -> tuple[int, dict[str, int]]:
    header_idx = 0
    best_col_map: dict[str, int] = {}
    for idx in range(min(8, len(rows_grid))):
        col_map: dict[str, int] = {}
        for c_idx, cell in enumerate(rows_grid[idx]):
            low = cell.lower()
            for field, patterns in FMEA_COLUMN_PATTERNS.items():
                if field not in col_map and any(re.search(p, low) for p in patterns):
                    col_map[field] = c_idx
                    break
        if len(col_map) > len(best_col_map):
            best_col_map = col_map
            header_idx = idx
    return header_idx, best_col_map


def parse_fmea_spreadsheet(filename: str, raw_bytes: bytes) -> list[FMEARow]:
    """Parse Excel (.xlsx) or CSV/TSV FMEA risk tables with merged-cell fill & safe normalization.

    Never fabricates passing mitigations or acceptable residual risk defaults for blank cells.
    """
    ext = Path(filename).suffix.lower()
    rows_grid = _load_xlsx_grid(raw_bytes) if ext == ".xlsx" else _load_csv_grid(raw_bytes)
    if len(rows_grid) < 2:
        return []

    header_idx, col_map = _detect_header_row(rows_grid)
    if "hazard" not in col_map and "hazard_id" not in col_map:
        return []

    def cell_at(row: list[str], field: str) -> str:
        idx = col_map.get(field)
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    fmea_rows: list[FMEARow] = []
    for offset, row in enumerate(rows_grid[header_idx + 1 :], start=header_idx + 2):
        hazard = cell_at(row, "hazard")
        if not hazard and not cell_at(row, "harm"):
            continue
        raw_res = cell_at(row, "residual_risk")
        fmea_rows.append(
            FMEARow(
                row_number=offset,
                hazard_id=cell_at(row, "hazard_id") or f"ROW-{offset}",
                hazard=hazard,
                harm=cell_at(row, "harm"),
                initial_severity=cell_at(row, "initial_severity"),
                initial_probability=cell_at(row, "initial_probability"),
                mitigation=cell_at(row, "mitigation"),
                verification_ref=cell_at(row, "verification_ref"),
                residual_risk=raw_res,
                residual_acceptability=normalize_residual_acceptability(raw_res),
            )
        )
    return fmea_rows
