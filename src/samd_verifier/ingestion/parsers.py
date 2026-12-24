from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Callable, Literal

import docx
import openpyxl
import pymupdf

from samd_verifier.models import DocumentPage, ParsedDocument

FileType = Literal["pdf", "docx", "xlsx", "csv", "markdown", "text", "dependency"]
DocumentParserFn = Callable[[str, bytes], ParsedDocument]

MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {"requirements.txt", "package.json", "package.resolved", "pyproject.toml"}
)

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".md", ".txt", ".json", ".toml", ".resolved"}
)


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
    """Pure-Python Markdown table formatter over PyMuPDF table rows."""
    cleaned: list[list[str]] = []
    for row in rows:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip().replace("|", "/") for c in row]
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

    items: list[tuple[float, str]] = [(rect.y0, md) for rect, md in tables_info]

    for block in page.get_text("blocks"):
        if len(block) < 5 or block[6] != 0:
            continue
        b_rect = pymupdf.Rect(block[:4])
        b_area = max(b_rect.get_area(), 1.0)
        overlaps_table = any(
            not (b_rect & t_rect).is_empty and ((b_rect & t_rect).get_area() / b_area) > 0.40
            for t_rect, _ in tables_info
        )
        if overlaps_table:
            continue
        cleaned = _reflow_pdf_block(str(block[4]))
        if cleaned:
            items.append((b_rect.y0, cleaned))

    if not items:
        return _reflow_pdf_block(page.get_text("text"))

    items.sort(key=lambda pair: pair[0])
    return "\n\n".join(text for _, text in items).strip()


def _build_document(
    filename: str,
    file_type: FileType,
    pages: list[DocumentPage],
    scanned_pages: list[int] | None = None,
) -> ParsedDocument:
    return ParsedDocument(
        filename=filename,
        file_type=file_type,
        page_count=len(pages),
        total_chars=sum(p.char_count for p in pages),
        scanned_pages=scanned_pages or [],
        pages=pages,
    )


def parse_pdf(filename: str, raw_bytes: bytes) -> ParsedDocument:
    pages: list[DocumentPage] = []
    scanned_pages: list[int] = []
    doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
    try:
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
    finally:
        doc.close()
    return _build_document(filename, "pdf", pages, scanned_pages)


def parse_docx(filename: str, raw_bytes: bytes) -> ParsedDocument:
    d = docx.Document(io.BytesIO(raw_bytes))
    blocks: list[str] = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                blocks.append(" | ".join(cells))

    full_text = "\n".join(blocks)
    chunk_size = 3500
    if not full_text:
        pages = [DocumentPage(source_file=filename, page_number=1, text="", char_count=0)]
    else:
        pages = [
            DocumentPage(
                source_file=filename,
                page_number=(i // chunk_size) + 1,
                text=full_text[i : i + chunk_size],
                char_count=len(full_text[i : i + chunk_size]),
            )
            for i in range(0, len(full_text), chunk_size)
        ]
    return _build_document(filename, "docx", pages)


def parse_xlsx(filename: str, raw_bytes: bytes) -> ParsedDocument:
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    pages: list[DocumentPage] = []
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
    return _build_document(filename, "xlsx", pages)


def _make_text_parser(file_type: FileType) -> DocumentParserFn:
    def _parse(filename: str, raw_bytes: bytes) -> ParsedDocument:
        text = raw_bytes.decode("utf-8", errors="replace")
        page = DocumentPage(source_file=filename, page_number=1, text=text, char_count=len(text))
        return _build_document(filename, file_type, [page])

    return _parse


_DEPENDENCY_PARSER = _make_text_parser("dependency")
_TEXT_PARSER = _make_text_parser("text")

# Open/Closed parser registry: map file extensions to parser functions
EXTENSION_PARSERS: dict[str, DocumentParserFn] = {
    ".pdf": parse_pdf,
    ".docx": parse_docx,
    ".xlsx": parse_xlsx,
    ".csv": _make_text_parser("csv"),
    ".tsv": _make_text_parser("csv"),
    ".md": _make_text_parser("markdown"),
    ".markdown": _make_text_parser("markdown"),
}


def parse_document_bytes(filename: str, raw_bytes: bytes) -> ParsedDocument:
    """Dispatch a raw technical file to its registered format parser."""
    lower_name = Path(filename).name.lower()
    if lower_name in MANIFEST_FILENAMES:
        return _DEPENDENCY_PARSER(filename, raw_bytes)
    ext = Path(filename).suffix.lower()
    parser = EXTENSION_PARSERS.get(ext, _TEXT_PARSER)
    return parser(filename, raw_bytes)
