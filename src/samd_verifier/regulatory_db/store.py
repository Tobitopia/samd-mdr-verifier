from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

from samd_verifier.config import settings
from samd_verifier.regulatory_db.citations import verify_citation
from samd_verifier.regulatory_db.etl import build_corpus_from_directory


class RegulatoryDB:
    """Embedded SQLite + FTS5 + Cross-Reference Store for public EU MDR, EU AI Act, MDCG & SaMD checklists."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path or settings.regulatory_db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                DROP TABLE IF EXISTS nodes_fts;
                DROP TABLE IF EXISTS edges;
                DROP TABLE IF EXISTS nodes;

                CREATE TABLE nodes (
                    id TEXT PRIMARY KEY,
                    doc_type TEXT NOT NULL,
                    source_doc TEXT NOT NULL,
                    number TEXT NOT NULL,
                    title TEXT NOT NULL,
                    breadcrumb TEXT NOT NULL,
                    text TEXT NOT NULL
                );

                CREATE TABLE edges (
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    relationship TEXT NOT NULL,
                    PRIMARY KEY (source_id, target_id, relationship)
                );

                CREATE INDEX idx_edges_source ON edges(source_id);
                CREATE INDEX idx_edges_target ON edges(target_id);
                CREATE INDEX idx_nodes_type ON nodes(doc_type);

                CREATE VIRTUAL TABLE nodes_fts USING fts5(
                    id UNINDEXED,
                    title,
                    breadcrumb,
                    text,
                    tokenize = 'porter unicode61'
                );
                """
            )

    def build_from_directory(self, regulations_dir: Optional[Path] = None) -> dict[str, int]:
        """Parse public EU MDR + EU AI Act EUR-Lex HTML, official MDCG PDFs, and SaMD checklists."""
        reg_dir = Path(regulations_dir or (settings.data_dir / "regulations"))
        self.init_schema()
        nodes, clean_edges = build_corpus_from_directory(reg_dir)

        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO nodes (id, doc_type, source_doc, number, title, breadcrumb, text) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                nodes,
            )
            conn.executemany(
                "INSERT OR IGNORE INTO edges (source_id, target_id, relationship) VALUES (?, ?, ?)",
                clean_edges,
            )
            conn.execute(
                "INSERT INTO nodes_fts (id, title, breadcrumb, text) "
                "SELECT id, title, breadcrumb, text FROM nodes"
            )
        return self.stats()

    def ensure_built(self) -> None:
        if not self.db_path.exists():
            self.build_from_directory()

    def stats(self) -> dict[str, int]:
        self.ensure_built()
        with self._connect() as conn:
            total_nodes = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            total_edges = conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            by_type = {
                row["doc_type"]: row["cnt"]
                for row in conn.execute("SELECT doc_type, COUNT(*) AS cnt FROM nodes GROUP BY doc_type")
            }
        return {"total_nodes": total_nodes, "total_edges": total_edges, **by_type}

    def get_node(self, node_id: str) -> Optional[dict[str, Any]]:
        self.ensure_built()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
            return dict(row) if row else None

    def find_first_by_id_prefix(self, prefix: str) -> Optional[dict[str, Any]]:
        self.ensure_built()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, title FROM nodes WHERE id LIKE ? ORDER BY length(id) ASC LIMIT 1",
                (f"{prefix}%",),
            ).fetchone()
            return dict(row) if row else None

    def get_cross_references(self, node_id: str, limit: int = 12) -> list[dict[str, Any]]:
        self.ensure_built()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.relationship, 'out' AS direction, n.id, n.doc_type, n.source_doc, n.number, n.title, n.breadcrumb
                FROM edges e
                JOIN nodes n ON n.id = e.target_id
                WHERE e.source_id = ?
                UNION ALL
                SELECT e.relationship, 'in' AS direction, n.id, n.doc_type, n.source_doc, n.number, n.title, n.breadcrumb
                FROM edges e
                JOIN nodes n ON n.id = e.source_id
                WHERE e.target_id = ?
                LIMIT ?
                """,
                (node_id, node_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 8, doc_type: Optional[str] = None) -> list[dict[str, Any]]:
        self.ensure_built()
        tokens = re.findall(r"[A-Za-z0-9]{2,}", query)
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:12])
        with self._connect() as conn:
            if doc_type:
                rows = conn.execute(
                    """
                    SELECT n.id, n.doc_type, n.source_doc, n.number, n.title, n.breadcrumb, n.text,
                           bm25(nodes_fts) AS rank
                    FROM nodes_fts
                    JOIN nodes n ON n.id = nodes_fts.id
                    WHERE nodes_fts MATCH ? AND n.doc_type = ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (fts_query, doc_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT n.id, n.doc_type, n.source_doc, n.number, n.title, n.breadcrumb, n.text,
                           bm25(nodes_fts) AS rank
                    FROM nodes_fts
                    JOIN nodes n ON n.id = nodes_fts.id
                    WHERE nodes_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (fts_query, limit),
                ).fetchall()
            return [dict(r) for r in rows]

    def verify_reference_id(self, ref: str) -> tuple[bool, str]:
        self.ensure_built()
        return verify_citation(self, ref)
