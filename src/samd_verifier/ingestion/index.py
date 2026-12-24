from __future__ import annotations

import re
import sqlite3
from typing import Optional

from samd_verifier.models import DocumentPage, ParsedDocument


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

    def __enter__(self) -> DossierIndex:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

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
