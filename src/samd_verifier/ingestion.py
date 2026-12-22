from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import tomllib
from pathlib import Path
from typing import Any, Optional

import docx
import openpyxl
import pymupdf

from samd_verifier.models import DocumentPage, FMEARow, ParsedDocument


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
    """Safely normalize ISO 14971 residual risk acceptability.

    Crucially checks negative prefixes ('unacceptable', 'not acceptable', 'intolerable')
    BEFORE checking 'acceptable' using word boundaries so words like 'follow-up' or
    'highlighted' are never misclassified.
    """
    low = (raw or "").strip().lower()
    if not low:
        return "Unspecified"
    if _UNACCEPTABLE_RE.search(low):
        return "Unacceptable"
    if _ACCEPTABLE_RE.search(low):
        return "Acceptable"
    return "Unspecified"


def parse_fmea_spreadsheet(filename: str, raw_bytes: bytes) -> list[FMEARow]:
    """Parse real Excel (.xlsx) or CSV/TSV FMEA risk tables with merged-cell fill & safe normalization.

    Never fabricates passing mitigations or acceptable residual risk defaults for blank cells.
    """
    ext = Path(filename).suffix.lower()
    rows_grid: list[list[str]] = []

    if ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        # Pick the sheet most likely to contain risk/FMEA data
        chosen_sheet = wb.sheetnames[0]
        best_score = -1
        for name in wb.sheetnames:
            low = name.lower()
            score = sum(
                w for kw, w in [("fmea", 5), ("risk", 4), ("hazard", 3), ("analysis", 2)] if kw in low
            )
            if score > best_score:
                best_score = score
                chosen_sheet = name
        ws = wb[chosen_sheet]

        # Build merged-cell lookup so multi-row merged hazards are properly propagated downward
        merged_values: dict[tuple[int, int], Any] = {}
        for mr in ws.merged_cells.ranges:
            top_left_val = ws.cell(mr.min_row, mr.min_col).value
            for r in range(mr.min_row, mr.max_row + 1):
                for c in range(mr.min_col, mr.max_col + 1):
                    merged_values[(r, c)] = top_left_val

        for r_idx in range(1, ws.max_row + 1):
            row_vals: list[str] = []
            for c_idx in range(1, ws.max_column + 1):
                val = merged_values.get((r_idx, c_idx), ws.cell(r_idx, c_idx).value)
                row_vals.append(str(val).strip() if val is not None else "")
            if any(row_vals):
                rows_grid.append(row_vals)
    else:
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            return []
        delimiter = "\t" if "\t" in text.splitlines()[0] else ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows_grid = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]

    if len(rows_grid) < 2:
        return []

    # Detect header row within first 8 rows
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

    if "hazard" not in best_col_map and "hazard_id" not in best_col_map:
        return []

    def cell_at(row: list[str], field: str) -> str:
        idx = best_col_map.get(field)
        if idx is None or idx >= len(row):
            return ""
        return row[idx].strip()

    fmea_rows: list[FMEARow] = []
    for offset, row in enumerate(rows_grid[header_idx + 1 :], start=header_idx + 2):
        hazard = cell_at(row, "hazard")
        hid = cell_at(row, "hazard_id") or f"ROW-{offset}"
        if not hazard and not cell_at(row, "harm"):
            continue
        raw_res = cell_at(row, "residual_risk")
        fmea_rows.append(
            FMEARow(
                row_number=offset,
                hazard_id=hid,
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


def _reflow_pdf_block(raw: str) -> str:
    """Clean hard mid-sentence line wraps from PDF prose while keeping bullets & headings intact."""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return ""
    merged: list[str] = []
    for ln in lines:
        is_bullet = bool(re.match(r"^(?:[●•▪◦\-*]|\d+[.)]|[A-Z]{1,3}\.)\s+", ln))
        if not merged or is_bullet:
            merged.append(ln)
        elif merged[-1].endswith("-"):
            merged[-1] = merged[-1][:-1] + ln
        elif merged[-1][-1:] in ".!?:;" and len(ln) < 70 and ln[0].isupper():
            merged.append(ln)
        else:
            merged[-1] = merged[-1] + " " + ln
    return "\n".join(merged)


def _rows_to_markdown(rows: list[list[Any]]) -> str:
    """Fast pure-Python Markdown table formatter over PyMuPDF tbl.extract() rows."""
    cleaned: list[list[str]] = []
    for r in rows:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip().replace("|", "/") for c in r]
        if any(cells):
            cleaned.append(cells)
    if len(cleaned) < 2:
        return ""
    width = max(len(r) for r in cleaned)
    norm = [r + [""] * (width - len(r)) for r in cleaned]
    lines = ["| " + " | ".join(norm[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for row in norm[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _extract_pdf_page_structured(page: pymupdf.Page) -> str:
    """Extract PDF page text preserving bordered multi-column tables as Markdown and reflowing prose."""
    tables_info: list[tuple[pymupdf.Rect, str]] = []
    try:
        drawings = page.get_drawings()
        if 6 <= len(drawings) <= 400:
            found = page.find_tables(strategy="lines_strict")
            for tbl in found.tables:
                if tbl.col_count >= 2 and tbl.row_count >= 2:
                    md = _rows_to_markdown(tbl.extract())
                    if md:
                        tables_info.append((pymupdf.Rect(tbl.bbox), md))
    except Exception:
        tables_info = []

    items: list[tuple[float, str]] = []
    for rect, md in tables_info:
        items.append((rect.y0, md))

    # Extract prose text blocks outside detected table bounding boxes
    for block in page.get_text("blocks"):
        if len(block) < 5 or block[6] != 0:  # 0 = text block
            continue
        b_rect = pymupdf.Rect(block[:4])
        # Skip blocks that overlap >40% with an already-extracted table
        overlaps_table = False
        b_area = max(b_rect.get_area(), 1.0)
        for t_rect, _ in tables_info:
            inter = b_rect & t_rect
            if not inter.is_empty and (inter.get_area() / b_area) > 0.40:
                overlaps_table = True
                break
        if overlaps_table:
            continue
        cleaned = _reflow_pdf_block(str(block[4]))
        if cleaned:
            items.append((b_rect.y0, cleaned))

    if not items:
        return _reflow_pdf_block(page.get_text("text"))

    items.sort(key=lambda pair: pair[0])
    return "\n\n".join(text for _, text in items).strip()


def parse_document_bytes(filename: str, raw_bytes: bytes) -> ParsedDocument:
    """Parse PDF (table-aware + clean prose reflow), DOCX, XLSX, CSV, Markdown, text, or manifest."""
    ext = Path(filename).suffix.lower()
    lower_name = Path(filename).name.lower()
    pages: list[DocumentPage] = []
    scanned_pages: list[int] = []

    if ext == ".pdf":
        doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
        for idx, page in enumerate(doc, start=1):
            text = _extract_pdf_page_structured(page)
            is_scanned = len(text) < 40
            if is_scanned:
                scanned_pages.append(idx)
            pages.append(
                DocumentPage(
                    source_file=filename,
                    page_number=idx,
                    text=text,
                    char_count=len(text),
                    is_scanned_warning=is_scanned,
                )
            )
        doc.close()
        file_type = "pdf"

    elif ext == ".docx":
        d = docx.Document(io.BytesIO(raw_bytes))
        blocks: list[str] = []
        for p in d.paragraphs:
            if p.text.strip():
                blocks.append(p.text.strip())
        for table in d.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    blocks.append(" | ".join(cells))
        full_text = "\n".join(blocks)
        # Split long Word docs into logical ~3,500-char pages so quotes remain cleanly located
        chunk_size = 3500
        if not full_text:
            pages.append(DocumentPage(source_file=filename, page_number=1, text="", char_count=0))
        else:
            for i in range(0, len(full_text), chunk_size):
                chunk = full_text[i : i + chunk_size]
                pages.append(
                    DocumentPage(
                        source_file=filename,
                        page_number=(i // chunk_size) + 1,
                        text=chunk,
                        char_count=len(chunk),
                    )
                )
        file_type = "docx"

    elif ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        for s_idx, sname in enumerate(wb.sheetnames, start=1):
            ws = wb[sname]
            lines = [f"[Sheet: {sname}]"]
            for row in ws.iter_rows(values_only=True):
                vals = [str(c).strip() if c is not None else "" for c in row]
                if any(vals):
                    lines.append(" | ".join(vals))
            sheet_text = "\n".join(lines)
            pages.append(
                DocumentPage(
                    source_file=filename,
                    page_number=s_idx,
                    text=sheet_text,
                    char_count=len(sheet_text),
                )
            )
        file_type = "xlsx"

    elif lower_name in {"requirements.txt", "package.json", "package.resolved", "pyproject.toml"}:
        text = raw_bytes.decode("utf-8", errors="replace")
        pages.append(DocumentPage(source_file=filename, page_number=1, text=text, char_count=len(text)))
        file_type = "dependency"

    elif ext in {".csv", ".tsv"}:
        text = raw_bytes.decode("utf-8", errors="replace")
        pages.append(DocumentPage(source_file=filename, page_number=1, text=text, char_count=len(text)))
        file_type = "csv"

    elif ext in {".md", ".markdown"}:
        text = raw_bytes.decode("utf-8", errors="replace")
        pages.append(DocumentPage(source_file=filename, page_number=1, text=text, char_count=len(text)))
        file_type = "markdown"

    else:
        text = raw_bytes.decode("utf-8", errors="replace")
        pages.append(DocumentPage(source_file=filename, page_number=1, text=text, char_count=len(text)))
        file_type = "text"

    total_chars = sum(p.char_count for p in pages)
    return ParsedDocument(
        filename=filename,
        file_type=file_type,
        page_count=len(pages),
        total_chars=total_chars,
        scanned_pages=scanned_pages,
        pages=pages,
    )


_DOSSIER_CACHE: dict[tuple[str, tuple[tuple[str, int, int], ...]], tuple[list[ParsedDocument], dict[str, bytes]]] = {}


def load_dossier_from_directory(folder: Path) -> tuple[list[ParsedDocument], dict[str, bytes]]:
    """Ingest all supported files from a directory (recursively) in deterministic sorted order."""
    supported = {".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".md", ".txt", ".json", ".toml", ".resolved"}
    resolved = Path(folder).resolve()
    candidate_paths: list[Path] = []
    for p in sorted(resolved.rglob("*")):
        rel_parts = p.relative_to(resolved).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if p.is_file() and p.suffix.lower() in supported:
            candidate_paths.append(p)

    fingerprint = tuple(
        (p.relative_to(resolved).as_posix(), p.stat().st_size, p.stat().st_mtime_ns)
        for p in candidate_paths
    )
    cache_key = (str(resolved), fingerprint)
    if cache_key in _DOSSIER_CACHE:
        return _DOSSIER_CACHE[cache_key]

    docs: list[ParsedDocument] = []
    raw_map: dict[str, bytes] = {}
    for path in candidate_paths:
        rel_key = path.relative_to(resolved).as_posix()
        raw = path.read_bytes()
        raw_map[rel_key] = raw
        docs.append(parse_document_bytes(rel_key, raw))

    _DOSSIER_CACHE[cache_key] = (docs, raw_map)
    return docs, raw_map


class DossierIndex:
    """In-memory SQLite FTS5 page-level search index over a parsed dossier (0 API cost, <5ms)."""

    def __init__(self, documents: list[ParsedDocument]) -> None:
        self.documents = documents
        self._page_map: dict[tuple[str, int], DocumentPage] = {}
        self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE pages (
                source_file TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                text TEXT NOT NULL,
                PRIMARY KEY (source_file, page_number)
            );
            CREATE VIRTUAL TABLE pages_fts USING fts5(
                source_file,
                page_number UNINDEXED,
                text,
                tokenize = 'porter unicode61'
            );
            """
        )
        rows: list[tuple[str, int, str]] = []
        for doc in documents:
            for page in doc.pages:
                self._page_map[(page.source_file, page.page_number)] = page
                if page.text.strip():
                    rows.append((page.source_file, page.page_number, page.text))
        self._conn.executemany(
            "INSERT OR REPLACE INTO pages (source_file, page_number, text) VALUES (?, ?, ?)", rows
        )
        self._conn.executemany(
            "INSERT INTO pages_fts (source_file, page_number, text) VALUES (?, ?, ?)", rows
        )

    def get_page(self, source_file: str, page_number: int) -> Optional[DocumentPage]:
        return self._page_map.get((source_file, page_number))

    def search_pages(self, query: str, limit: int = 5, max_per_file: int = 2) -> list[DocumentPage]:
        """BM25 search with per-file diversity cap so one giant PDF doesn't crowd out other binders."""
        tokens = re.findall(r"[A-Za-z0-9]{2,}", query)
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:18])
        rows = self._conn.execute(
            """
            SELECT p.source_file, p.page_number, p.text, bm25(pages_fts) AS rank
            FROM pages_fts
            JOIN pages p ON p.source_file = pages_fts.source_file AND p.page_number = pages_fts.page_number
            WHERE pages_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_query, limit * 4),
        ).fetchall()

        selected: list[DocumentPage] = []
        per_file_count: dict[str, int] = {}
        for r in rows:
            sf = r["source_file"]
            if per_file_count.get(sf, 0) >= max_per_file:
                continue
            page = self._page_map.get((sf, int(r["page_number"])))
            if page:
                selected.append(page)
                per_file_count[sf] = per_file_count.get(sf, 0) + 1
            if len(selected) >= limit:
                break
        return selected

    def build_dossier_map(self, max_files: int = 30) -> str:
        """Build a compact table-of-contents of all ingested dossier files for targeted lookups."""
        lines: list[str] = []
        for doc in self.documents[:max_files]:
            preview = ""
            for page in doc.pages:
                for raw_ln in page.text.splitlines():
                    cleaned = re.sub(r"\s+", " ", raw_ln).strip()
                    if len(cleaned) >= 8:
                        preview = cleaned[:110]
                        break
                if preview:
                    break
            suffix = f" — {preview}" if preview else ""
            lines.append(f"- {doc.filename} ({doc.file_type}, {doc.page_count}p){suffix}")
        if len(self.documents) > max_files:
            lines.append(f"- ... (+{len(self.documents) - max_files} additional files)")
        return "\n".join(lines)

    def close(self) -> None:
        self._conn.close()


def _parse_pep508_spec(spec: str) -> Optional[tuple[str, str, bool]]:
    """Parse a single PEP 508 / requirements.txt dependency into (name, version, is_pinned)."""
    cleaned = spec.split(";", 1)[0].strip()
    if not cleaned:
        return None
    if "@" in cleaned:
        pkg = re.split(r"[\s\[@]", cleaned)[0].strip()
        return (pkg, cleaned.split("@", 1)[1].strip(), True) if pkg else None
    m_exact = re.match(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?\s*==\s*([^\s,;#]+)", cleaned)
    if m_exact:
        ver = m_exact.group(2).strip()
        return (m_exact.group(1), ver, "*" not in ver)
    pkg = re.split(r"[=<>!~;\[\s]", cleaned)[0].strip()
    if not pkg:
        return None
    ver_spec = cleaned[len(pkg) :].strip()
    return (pkg, ver_spec, False)


def _is_npm_exact_pin(ver: str) -> bool:
    v = ver.strip()
    if not v or v.lower() in {"latest", "next", "*"}:
        return False
    return bool(re.match(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?$", v))


def extract_dependency_specs_from_manifest(
    filename: str, raw_bytes: bytes
) -> list[tuple[str, str, bool]]:
    """Extract (package_name, version_or_spec, is_pinned) tuples from common dependency manifests."""
    lower = Path(filename).name.lower()
    text = raw_bytes.decode("utf-8", errors="replace")
    specs: dict[str, tuple[str, str, bool]] = {}

    def _add(name: str, version: str, pinned: bool) -> None:
        key = name.lower()
        if key not in specs or (pinned and not specs[key][2]):
            specs[key] = (name, version, pinned)

    if lower == "requirements.txt":
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            parsed = _parse_pep508_spec(line)
            if parsed:
                _add(*parsed)
    elif lower == "pyproject.toml":
        try:
            data = tomllib.loads(text)
            for spec in data.get("project", {}).get("dependencies", []):
                if isinstance(spec, str):
                    parsed = _parse_pep508_spec(spec)
                    if parsed:
                        _add(*parsed)
            poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
            if isinstance(poetry_deps, dict):
                for name, raw_ver in poetry_deps.items():
                    if str(name).lower() == "python":
                        continue
                    ver_str = (
                        raw_ver.get("version", "") if isinstance(raw_ver, dict) else str(raw_ver)
                    ).strip()
                    exact = bool(re.match(r"^=?\d+\.\d+(?:\.\d+)?(?:[-+A-Za-z0-9.]+)?$", ver_str))
                    _add(str(name), ver_str.lstrip("="), exact)
        except tomllib.TOMLDecodeError:
            pass
    elif lower == "package.json":
        try:
            data = json.loads(text)
            for key in ("dependencies", "peerDependencies"):
                deps = data.get(key, {})
                if isinstance(deps, dict):
                    for name, raw_ver in deps.items():
                        ver_str = str(raw_ver).strip()
                        _add(str(name), ver_str, _is_npm_exact_pin(ver_str))
        except json.JSONDecodeError:
            pass
    elif lower == "package.resolved":
        try:
            data = json.loads(text)
            pins = data.get("pins") or data.get("object", {}).get("pins", [])
            for pin in pins:
                name = pin.get("identity") or pin.get("package")
                state = pin.get("state", {}) if isinstance(pin.get("state"), dict) else {}
                ver = str(state.get("version") or state.get("revision") or "").strip()
                if name:
                    _add(str(name), ver, bool(ver))
        except json.JSONDecodeError:
            pass

    return sorted(specs.values(), key=lambda item: item[0].lower())


def extract_dependencies_from_manifest(filename: str, raw_bytes: bytes) -> list[str]:
    """Extract third-party software package names (SOUP candidates) from common manifests."""
    return [name for name, _, _ in extract_dependency_specs_from_manifest(filename, raw_bytes)]
