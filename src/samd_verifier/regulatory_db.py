from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

import pymupdf
from bs4 import BeautifulSoup

from samd_verifier.config import settings


MDCG_METADATA: dict[str, dict[str, Any]] = {
    "mdcg_2019_11": {
        "title": "MDCG 2019-11 Rev. 1 — Qualification and Classification of Software (MDSW) under MDR & IVDR",
        "short_title": "MDCG 2019-11",
        "interprets": ["mdr_art_2", "mdr_art_51", "mdr_annex_viii", "mdr_annex_viii_rule_11"],
    },
    "mdcg_2019_16_cybersecurity": {
        "title": "MDCG 2019-16 Rev. 1 — Guidance on Cybersecurity for Medical Devices",
        "short_title": "MDCG 2019-16",
        "interprets": ["mdr_annex_i", "mdr_gspr_17_2", "mdr_gspr_17_4", "mdr_gspr_14_2"],
    },
    "mdcg_2020_1": {
        "title": "MDCG 2020-1 — Clinical Evaluation (MDR) / Performance Evaluation (IVDR) of Medical Device Software",
        "short_title": "MDCG 2020-1",
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    "mdcg_2020_3": {
        "title": "MDCG 2020-3 Rev. 1 — Guidance on Significant Changes Regarding Transitional Provisions (Art. 120)",
        "short_title": "MDCG 2020-3",
        "interprets": ["mdr_art_120"],
    },
    "mdcg_2021_24": {
        "title": "MDCG 2021-24 — Guidance on Classification of Medical Devices (Annex VIII)",
        "short_title": "MDCG 2021-24",
        "interprets": ["mdr_art_51", "mdr_annex_viii", "mdr_annex_viii_rule_11"],
    },
    "mdcg_2018_1_udi_di": {
        "title": "MDCG 2018-1 Rev. 4 — Guidance on Basic UDI-DI and Changes to UDI-DI",
        "short_title": "MDCG 2018-1",
        "interprets": ["mdr_art_27", "mdr_annex_vi"],
    },
}

ROMAN_RE = r"(?:XVIII|XVII|XVI|XV|XIV|XIII|XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)"
ARTICLE_REF_RE = re.compile(r"\bArticle\s+(\d+)(?:\((\d+)\))?", re.IGNORECASE)
ANNEX_REF_RE = re.compile(rf"\bAnnex\s+({ROMAN_RE})\b", re.IGNORECASE)


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class RegulatoryDB:
    """Embedded SQLite + FTS5 + Graph Cross-Reference Store for public EU MDR & MDCG law."""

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
                    doc_type TEXT NOT NULL,       -- statute | definition | gspr | rule | annex | guidance
                    source_doc TEXT NOT NULL,     -- EU MDR 2017/745 | MDCG 2019-11 | ...
                    number TEXT NOT NULL,
                    title TEXT NOT NULL,
                    breadcrumb TEXT NOT NULL,
                    text TEXT NOT NULL
                );

                CREATE TABLE edges (
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    relationship TEXT NOT NULL,   -- REFERENCES | INTERPRETS | CONTAINS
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
        """Parse public EU MDR EUR-Lex HTML and official MDCG PDFs into SQLite."""
        reg_dir = Path(regulations_dir or (settings.data_dir / "regulations"))
        self.init_schema()

        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        mdr_html = reg_dir / "eu_law" / "eu_mdr_2017_745.html"
        if mdr_html.exists():
            mdr_nodes, mdr_edges = self._parse_mdr_html(mdr_html)
            nodes.extend(mdr_nodes)
            edges.update(mdr_edges)

        mdcg_dir = reg_dir / "mdcg"
        if mdcg_dir.exists():
            for pdf_path in sorted(mdcg_dir.glob("*.pdf")):
                g_nodes, g_edges = self._parse_mdcg_pdf(pdf_path)
                nodes.extend(g_nodes)
                edges.update(g_edges)

        valid_ids = {n[0] for n in nodes}
        # Keep only edges whose source & target actually exist in the DB (zero dangling stubs!)
        clean_edges = [e for e in edges if e[0] in valid_ids and e[1] in valid_ids and e[0] != e[1]]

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

    def _parse_mdr_html(
        self, html_path: Path
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        """Parse EUR-Lex EU MDR 2017/745 HTML into Articles, Definitions, Annexes, GSPRs & Rules."""
        import warnings
        from bs4 import XMLParsedAsHTMLWarning

        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
            soup = BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        # 1. Articles (EUR-Lex id="art_1" .. "art_123")
        for div in soup.find_all("div", id=re.compile(r"^art_\d+$")):
            raw_id = div.get("id", "")
            art_num = raw_id.split("_")[1]
            node_id = f"mdr_art_{art_num}"

            title_el = div.find(["p", "div"], class_=re.compile(r"sti-art|oj-sti-art"))
            title = _clean_ws(title_el.get_text(" ")) if title_el else f"Article {art_num}"
            full_text = _clean_ws(div.get_text(" "))

            nodes.append((
                node_id,
                "statute",
                "EU MDR 2017/745",
                f"Article {art_num}",
                f"Article {art_num}: {title}",
                f"EU MDR 2017/745 > Article {art_num}: {title}",
                full_text,
            ))

            # Cross-references inside article
            for m in ARTICLE_REF_RE.finditer(full_text):
                edges.add((node_id, f"mdr_art_{m.group(1)}", "REFERENCES"))
            for m in ANNEX_REF_RE.finditer(full_text):
                edges.add((node_id, f"mdr_annex_{m.group(1).lower()}", "REFERENCES"))

            # Extract Article 2 Definitions individually
            if art_num == "2":
                def_matches = re.finditer(
                    r"\((\d{1,2})\)\s+[‘'\"]([^’'\"]{2,80})[’'\"]\s+means\s+([^;]{15,800})",
                    full_text,
                )
                for dm in def_matches:
                    d_num, term, d_body = dm.group(1), dm.group(2).strip(), dm.group(3).strip()
                    def_id = f"mdr_art_2_{d_num}"
                    nodes.append((
                        def_id,
                        "definition",
                        "EU MDR 2017/745",
                        f"Article 2({d_num})",
                        f"Definition: '{term}' (Article 2({d_num}))",
                        f"EU MDR 2017/745 > Article 2 > ({d_num}) {term}",
                        f"({d_num}) '{term}' means {d_body}",
                    ))
                    edges.add((node_id, def_id, "CONTAINS"))

        # 2. Annexes (EUR-Lex id="anx_I" .. "anx_XVII")
        for div in soup.find_all("div", id=re.compile(rf"^anx_{ROMAN_RE}$")):
            roman = div.get("id", "").split("_")[1]
            annex_id = f"mdr_annex_{roman.lower()}"
            heading_el = div.find(["p", "div"], class_=re.compile(r"doc-ti|oj-doc-ti|ti-section"))
            annex_title = _clean_ws(heading_el.get_text(" ")) if heading_el else f"Annex {roman}"
            raw_text = "\n".join(
                _clean_ws(p.get_text(" ")) for p in div.find_all(["p", "td", "li"]) if _clean_ws(p.get_text(" "))
            )
            if not raw_text:
                raw_text = _clean_ws(div.get_text(" "))

            # Store concise summary on root annex node (full text split into sub-sections below)
            nodes.append((
                annex_id,
                "annex",
                "EU MDR 2017/745",
                f"Annex {roman}",
                f"Annex {roman}: {annex_title[:120]}",
                f"EU MDR 2017/745 > Annex {roman}",
                raw_text[:8000],
            ))

            # Split Annex I into canonical GSPR nodes (1..23 and key sub-clauses like 14.2, 17.1-17.4, 23.1, 23.4)
            if roman == "I":
                gspr_nodes, gspr_edges = self._split_annex_i_gsprs(raw_text, annex_id)
                nodes.extend(gspr_nodes)
                edges.update(gspr_edges)

            # Split Annex II into Technical Documentation sections (1..6)
            elif roman == "II":
                sec_nodes, sec_edges = self._split_numbered_sections(
                    raw_text, annex_id, "mdr_annex_ii_sec", "EU MDR Annex II", "annex"
                )
                nodes.extend(sec_nodes)
                edges.update(sec_edges)

            # Split Annex VIII into Classification Rules (Rule 1..Rule 22, esp. Rule 11!)
            elif roman == "VIII":
                rule_nodes, rule_edges = self._split_annex_viii_rules(raw_text, annex_id)
                nodes.extend(rule_nodes)
                edges.update(rule_edges)

        return nodes, edges

    def _split_annex_i_gsprs(
        self, annex_text: str, annex_id: str
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        """Extract individual MDR Annex I GSPR clauses (e.g., 1, 2, 14.2, 17.1, 17.2, 17.4, 23.1, 23.4)."""
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()
        lines = annex_text.splitlines()

        # Match lines starting with a GSPR number like "1.", "17.1.", "17.4.", "23.4."
        gspr_header_re = re.compile(r"^(\d{1,2}(?:\.\d{1,2})?)\.\s+(.+)$")
        current_num: Optional[str] = None
        current_lines: list[str] = []

        def flush() -> None:
            if not current_num or not current_lines:
                return
            num_clean = current_num
            major = int(num_clean.split(".")[0])
            if major < 1 or major > 23:
                return
            gid = f"mdr_gspr_{num_clean.replace('.', '_')}"
            body = _clean_ws(" ".join(current_lines))
            if len(body) < 25:
                return
            snippet_title = body[:95].rstrip(" ,;:")
            nodes.append((
                gid,
                "gspr",
                "EU MDR 2017/745",
                f"GSPR {num_clean}",
                f"Annex I GSPR {num_clean}: {snippet_title}",
                f"EU MDR 2017/745 > Annex I > GSPR {num_clean}",
                body[:4000],
            ))
            edges.add((annex_id, gid, "CONTAINS"))

        for line in lines:
            m = gspr_header_re.match(line.strip())
            if m and int(m.group(1).split(".")[0]) <= 23:
                flush()
                current_num = m.group(1)
                current_lines = [line.strip()]
            elif current_num is not None:
                # Stop collecting if a new CHAPTER heading starts
                if re.match(r"^CHAPTER\s+[IVX]+", line.strip()):
                    flush()
                    current_num = None
                    current_lines = []
                else:
                    current_lines.append(line.strip())
        flush()

        # Deduplicate keeping longest text for same GSPR id
        best: dict[str, tuple[str, str, str, str, str, str, str]] = {}
        for n in nodes:
            if n[0] not in best or len(n[6]) > len(best[n[0]][6]):
                best[n[0]] = n
        return list(best.values()), edges

    def _split_annex_viii_rules(
        self, annex_text: str, annex_id: str
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        pattern = re.compile(r"(?:^|\n)(?:[\d.]+\s+)?Rule\s+(\d{1,2})\b", re.IGNORECASE)
        matches = list(pattern.finditer(annex_text))
        for i, m in enumerate(matches):
            rule_num = m.group(1)
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(annex_text)
            body = _clean_ws(annex_text[start:end])
            if len(body) < 40:
                continue
            rid = f"mdr_annex_viii_rule_{rule_num}"
            nodes.append((
                rid,
                "rule",
                "EU MDR 2017/745",
                f"Annex VIII Rule {rule_num}",
                f"Annex VIII Classification Rule {rule_num}",
                f"EU MDR 2017/745 > Annex VIII > Rule {rule_num}",
                body[:3500],
            ))
            edges.add((annex_id, rid, "CONTAINS"))

        best: dict[str, tuple[str, str, str, str, str, str, str]] = {}
        for n in nodes:
            if n[0] not in best or len(n[6]) > len(best[n[0]][6]):
                best[n[0]] = n
        return list(best.values()), edges

    def _split_numbered_sections(
        self, text: str, parent_id: str, prefix: str, source_label: str, doc_type: str
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()
        pattern = re.compile(r"(?:^|\n)([1-6])\.\s+([A-Z][A-Z\s,&/\-]{6,90})\n")
        matches = list(pattern.finditer(text))
        for i, m in enumerate(matches):
            sec_num = m.group(1)
            sec_title = _clean_ws(m.group(2)).title()
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = _clean_ws(text[start:end])
            sid = f"{prefix}_{sec_num}"
            nodes.append((
                sid,
                doc_type,
                source_label,
                f"Section {sec_num}",
                f"{source_label} §{sec_num}: {sec_title}",
                f"{source_label} > §{sec_num}: {sec_title}",
                body[:4500],
            ))
            edges.add((parent_id, sid, "CONTAINS"))
        return nodes, edges

    def _parse_mdcg_pdf(
        self, pdf_path: Path
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        """Parse an official MDCG PDF cleanly into page-level guidance nodes with proper INTERPRETS edges."""
        stem = pdf_path.stem.lower().replace("-", "_")
        meta = MDCG_METADATA.get(
            stem,
            {
                "title": pdf_path.stem.replace("_", " ").upper(),
                "short_title": pdf_path.stem.replace("_", " ").upper(),
                "interprets": [],
            },
        )
        root_id = f"guidance_{stem}"
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        doc = pymupdf.open(pdf_path)
        page_texts: list[tuple[int, str]] = []
        for idx, page in enumerate(doc, start=1):
            raw = page.get_text("text")
            cleaned = _clean_ws(raw)
            if len(cleaned) >= 120:
                page_texts.append((idx, cleaned))
        doc.close()

        summary_text = " ".join(t for _, t in page_texts[:2])[:2500]
        nodes.append((
            root_id,
            "guidance",
            meta["short_title"],
            meta["short_title"],
            meta["title"],
            f"MDCG Guidance > {meta['short_title']}",
            summary_text,
        ))
        for target_id in meta.get("interprets", []):
            edges.add((root_id, target_id, "INTERPRETS"))

        for page_num, ptext in page_texts:
            pid = f"{root_id}_p{page_num}"
            nodes.append((
                pid,
                "guidance",
                meta["short_title"],
                f"{meta['short_title']} p.{page_num}",
                f"{meta['short_title']} (Page {page_num})",
                f"MDCG Guidance > {meta['short_title']} > Page {page_num}",
                ptext[:4000],
            ))
            edges.add((root_id, pid, "CONTAINS"))
            for m in ARTICLE_REF_RE.finditer(ptext):
                edges.add((pid, f"mdr_art_{m.group(1)}", "REFERENCES"))
            for m in ANNEX_REF_RE.finditer(ptext):
                edges.add((pid, f"mdr_annex_{m.group(1).lower()}", "REFERENCES"))

        return nodes, edges

    # --- Query API (used by Auditor, CLI, MCP Server & UI) ---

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
        """BM25 full-text search via SQLite FTS5."""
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
        """Programmatically verify whether a cited statutory/MDCG reference exists in SQLite."""
        self.ensure_built()
        clean = ref.strip()
        if not clean:
            return False, ""

        # Direct ID match
        direct = self.get_node(clean)
        if direct:
            return True, direct["title"]

        # Normalize common human-readable citations to canonical node IDs
        candidates: list[str] = []
        low = clean.lower()

        m_def = re.search(r"article\s+2\s*\(\s*(\d{1,2})\s*\)", low)
        if m_def:
            candidates.append(f"mdr_art_2_{m_def.group(1)}")

        m_art = re.search(r"article\s+(\d{1,3})\b", low)
        if m_art:
            candidates.append(f"mdr_art_{m_art.group(1)}")

        m_gspr = re.search(r"gspr\s*(\d{1,2}(?:\.\d{1,2})?)", low)
        if m_gspr:
            candidates.append(f"mdr_gspr_{m_gspr.group(1).replace('.', '_')}")

        m_rule = re.search(r"rule\s+(\d{1,2})\b", low)
        if m_rule:
            candidates.append(f"mdr_annex_viii_rule_{m_rule.group(1)}")

        m_anx = re.search(rf"annex\s+({ROMAN_RE})\b", clean, re.IGNORECASE)
        if m_anx:
            candidates.append(f"mdr_annex_{m_anx.group(1).lower()}")

        m_mdcg = re.search(r"mdcg\s+(\d{4})[-_\s]+(\d{1,2})", low)
        if m_mdcg:
            prefix = f"guidance_mdcg_{m_mdcg.group(1)}_{m_mdcg.group(2)}"
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT id, title FROM nodes WHERE id LIKE ? ORDER BY length(id) ASC LIMIT 1",
                    (f"{prefix}%",),
                ).fetchone()
                if row:
                    return True, row["title"]

        for cid in candidates:
            node = self.get_node(cid)
            if node:
                return True, node["title"]

        return False, ""
