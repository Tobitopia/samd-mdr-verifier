from __future__ import annotations

import re
import sqlite3
import warnings
from pathlib import Path
from typing import Any, Optional

import pymupdf
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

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
    "mdcg_2020_5": {
        "title": "MDCG 2020-5 — Clinical Evaluation — Equivalence: A Guide for Manufacturers and Notified Bodies",
        "short_title": "MDCG 2020-5",
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    "mdcg_2025_6": {
        "title": "MDCG 2025-6 (AIB 2025-1) — FAQ on Interplay between EU MDR/IVDR and EU AI Act",
        "short_title": "MDCG 2025-6",
        "interprets": ["mdr_art_51", "mdr_annex_ii", "mdr_annex_viii_rule_11", "ai_act_art_6", "ai_act_art_11"],
    },
}

# Structured public regulatory references for key EU guidance / implementing regulations
# not bundled as local PDFs (automatically superseded if a matching PDF is added to data/regulations/mdcg/).
SUPPLEMENTAL_EU_REFERENCES: list[dict[str, Any]] = [
    {
        "id": "guidance_mdcg_2020_5",
        "doc_type": "guidance",
        "source_doc": "MDCG 2020-5",
        "number": "MDCG 2020-5",
        "title": "MDCG 2020-5 — Clinical Evaluation — Equivalence: A Guide for Manufacturers and Notified Bodies",
        "breadcrumb": "MDCG Guidance > MDCG 2020-5",
        "text": (
            "Official MDCG guidance on demonstrating clinical, technical, and biological equivalence under EU MDR "
            "Article 61 and Annex XIV Section 3. Requires side-by-side justification that any differences between "
            "the subject device and equivalent device have no clinically significant impact on safety or performance, "
            "along with sufficient contractual/technical access to data for the claimed equivalent device "
            "(critical when relying on predecessor, predicate, or open-source software clinical data)."
        ),
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    {
        "id": "guidance_mdcg_2025_6",
        "doc_type": "guidance",
        "source_doc": "MDCG 2025-6",
        "number": "MDCG 2025-6",
        "title": "MDCG 2025-6 (AIB 2025-1) — FAQ on Interplay between EU MDR/IVDR and EU AI Act",
        "breadcrumb": "MDCG Guidance > MDCG 2025-6",
        "text": (
            "Joint MDCG / EU AI Board FAQ clarifying dual compliance for Medical Device Artificial Intelligence (MDAI). "
            "AI-enabled medical devices requiring third-party Notified Body conformity assessment under MDR (typically "
            "Class IIa, IIb, III under Rule 11) qualify as High-Risk AI Systems under AI Act Article 6(1). "
            "Manufacturers integrate AI Act requirements—data governance (Art. 10), Annex IV technical documentation "
            "(Art. 11), automatic logging (Art. 12), transparency (Art. 13), human oversight (Art. 14), and accuracy, "
            "robustness & cybersecurity (Art. 15)—directly into their single MDR Annex II/III technical file and ISO 13485 QMS."
        ),
        "interprets": [
            "mdr_art_51",
            "mdr_annex_ii",
            "mdr_annex_viii_rule_11",
            "ai_act_art_6",
            "ai_act_art_10",
            "ai_act_art_11",
            "ai_act_art_14",
            "ai_act_art_15",
        ],
    },
    {
        "id": "eu_reg_2021_2226",
        "doc_type": "implementing_reg",
        "source_doc": "Reg. (EU) 2021/2226",
        "number": "Reg. (EU) 2021/2226",
        "title": "Commission Implementing Regulation (EU) 2021/2226 — Electronic Instructions for Use (eIFU)",
        "breadcrumb": "EU Implementing Regulations > Reg. (EU) 2021/2226 (eIFU)",
        "text": (
            "EU implementing regulation establishing conditions under which Instructions for Use (IFU) may be "
            "provided in electronic form (eIFU) rather than paper under EU MDR 2017/745 Annex I GSPR 23.1(f). "
            "Covers eligibility (including software covered by MDR where eIFU is provided through the software itself), "
            "documented risk assessment of electronic delivery, website availability & version retention, "
            "paper-copy request procedure within 7 calendar days, and applicable EU Member State language requirements."
        ),
        "interprets": ["mdr_gspr_23_1", "mdr_gspr_23_4"],
    },
]

# Original, non-verbatim objective-evidence checklists for key SaMD harmonized standards.
# Intentionally avoids copyrighted ISO/IEC full text while preserving accurate clause-to-MDR crosswalks.
STANDARD_CHECKLISTS: list[dict[str, Any]] = [
    {
        "id": "std_iso_14971_cl_4_7",
        "source_doc": "ISO 14971:2019 (Checklist)",
        "number": "ISO 14971:2019 Cl. 4–7",
        "title": "ISO 14971:2019 Clauses 4–7 — Risk Management Process, Hazard Analysis & Risk Control Hierarchy",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify documented Risk Management Plan (Cl. 4.4), "
            "intended use & foreseeable misuse identification (Cl. 5.2–5.4), hazard & hazardous situation estimation (Cl. 5.5), "
            "risk control option analysis following priority order (inherently safe design -> protective measures/alarms -> "
            "information for safety & training, Cl. 7.1), objective verification of control implementation & effectiveness (Cl. 7.2), "
            "and EU MDR Annex ZA alignment requiring 'As Far As Possible' (AFAP) risk reduction rather than ALARP."
        ),
        "supports": ["mdr_gspr_1", "mdr_gspr_2", "mdr_gspr_3", "mdr_gspr_4"],
    },
    {
        "id": "std_iso_14971_cl_8_10",
        "source_doc": "ISO 14971:2019 (Checklist)",
        "number": "ISO 14971:2019 Cl. 8–10",
        "title": "ISO 14971:2019 Clauses 8–10 — Overall Residual Risk, Benefit-Risk & Production/Post-Production",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify overall residual risk acceptability evaluation "
            "with documented benefit-risk rationale (Cl. 8), formal Risk Management Report approved prior to release (Cl. 9), "
            "and active feedback loop from production/post-market surveillance complaints and vigilance back into the risk file (Cl. 10)."
        ),
        "supports": ["mdr_gspr_1", "mdr_gspr_3", "mdr_gspr_8", "mdr_art_83"],
    },
    {
        "id": "std_iec_62304_cl_4_5",
        "source_doc": "IEC 62304:2006+A1:2015 (Checklist)",
        "number": "IEC 62304 Cl. 4.3 & 5",
        "title": "IEC 62304 Clauses 4.3 & 5 — Software Safety Classification (A/B/C), Architecture, SOUP & V&V",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify Software Safety Classification (Class A, B, or C) "
            "based on worst-case harm before external mitigations (Cl. 4.3), Software Development Plan (Cl. 5.1), Software "
            "Requirements Specification (Cl. 5.2), Software Architecture with segregated software items & complete SOUP inventory "
            "including versions and anomaly review (Cl. 5.3), detailed design for Class B/C (Cl. 5.4), and documented unit, "
            "integration, and system verification test protocols/reports with traceability to requirements (Cl. 5.5–5.7)."
        ),
        "supports": ["mdr_gspr_17_1", "mdr_gspr_17_2", "mdr_annex_ii_sec_3"],
    },
    {
        "id": "std_iec_62304_cl_6_9",
        "source_doc": "IEC 62304:2006+A1:2015 (Checklist)",
        "number": "IEC 62304 Cl. 6–9",
        "title": "IEC 62304 Clauses 6–9 — Software Maintenance, Risk Management, Configuration & Problem Resolution",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify Software Maintenance Plan for patches/OS updates (Cl. 6), "
            "SOUP failure-mode risk analysis (Cl. 7.1), configuration & release management linking builds to source control (Cl. 8), "
            "and formal Problem Resolution / anomaly disposition process prior to software release (Cl. 9)."
        ),
        "supports": ["mdr_gspr_17_1", "mdr_gspr_17_4", "mdr_art_83"],
    },
    {
        "id": "std_iec_62366_1",
        "source_doc": "IEC 62366-1:2015+A1:2020 (Checklist)",
        "number": "IEC 62366-1 Cl. 5",
        "title": "IEC 62366-1 Clause 5 — Usability Engineering File, Use Specification, Formative & Summative Validation",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify documented Use Specification (intended users, "
            "patient profiles, use environment, Cl. 5.1), identification of hazard-related use scenarios & use errors linked to "
            "ISO 14971 (Cl. 5.2–5.5), User Interface Specification & Formative Evaluation records (Cl. 5.6–5.8), and Summative "
            "Usability Validation protocol & report on final UI with representative users and residual use-error analysis (Cl. 5.9)."
        ),
        "supports": ["mdr_gspr_5", "mdr_gspr_8", "mdr_gspr_23_4"],
    },
    {
        "id": "std_iso_13485_cl_7_3",
        "source_doc": "ISO 13485:2016 (Checklist)",
        "number": "ISO 13485:2016 Cl. 7.3 & 8.2",
        "title": "ISO 13485:2016 Clauses 7.3 & 8.2 — Design & Development Controls, Traceability & Post-Market Feedback",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify QMS Design & Development File (DHF) linking "
            "Design Inputs, Design Outputs, Design Reviews, Verification, Validation, Design Transfer, and Design Changes (Cl. 7.3), "
            "plus documented Complaint Handling, Regulatory Reporting, and CAPA effectiveness verification (Cl. 8.2 & 8.5)."
        ),
        "supports": ["mdr_art_10", "mdr_art_83", "mdr_annex_ii_sec_3"],
    },
]

ROMAN_RE = r"(?:XVIII|XVII|XVI|XV|XIV|XIII|XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)"
ARTICLE_REF_RE = re.compile(r"\bArticle\s+(\d+)(?:\((\d+)\))?", re.IGNORECASE)
ANNEX_REF_RE = re.compile(rf"\bAnnex\s+({ROMAN_RE})\b", re.IGNORECASE)


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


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
                    doc_type TEXT NOT NULL,       -- statute | definition | gspr | rule | annex | guidance | ai_act | standard_checklist
                    source_doc TEXT NOT NULL,
                    number TEXT NOT NULL,
                    title TEXT NOT NULL,
                    breadcrumb TEXT NOT NULL,
                    text TEXT NOT NULL
                );

                CREATE TABLE edges (
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    relationship TEXT NOT NULL,   -- REFERENCES | INTERPRETS | CONTAINS | SUPPORTS_PRESUMPTION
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
        """Parse public EU MDR + EU AI Act EUR-Lex HTML, official MDCG PDFs, and original SaMD checklists."""
        reg_dir = Path(regulations_dir or (settings.data_dir / "regulations"))
        self.init_schema()

        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        mdr_html = reg_dir / "eu_law" / "eu_mdr_2017_745.html"
        if mdr_html.exists():
            mdr_nodes, mdr_edges = self._parse_mdr_html(mdr_html)
            nodes.extend(mdr_nodes)
            edges.update(mdr_edges)

        ai_act_html = reg_dir / "eu_law" / "eu_ai_act_2024_1689.html"
        if ai_act_html.exists():
            ai_nodes, ai_edges = self._parse_ai_act_html(ai_act_html)
            nodes.extend(ai_nodes)
            edges.update(ai_edges)

        mdcg_dir = reg_dir / "mdcg"
        if mdcg_dir.exists():
            for pdf_path in sorted(mdcg_dir.glob("*.pdf")):
                g_nodes, g_edges = self._parse_mdcg_pdf(pdf_path)
                nodes.extend(g_nodes)
                edges.update(g_edges)

        for item in STANDARD_CHECKLISTS:
            nodes.append((
                item["id"],
                "standard_checklist",
                item["source_doc"],
                item["number"],
                item["title"],
                f"SaMD Standards Crosswalk > {item['number']}",
                item["text"],
            ))
            for target_id in item["supports"]:
                edges.add((item["id"], target_id, "SUPPORTS_PRESUMPTION"))

        existing_ids = {n[0] for n in nodes}
        for ref in SUPPLEMENTAL_EU_REFERENCES:
            if ref["id"] not in existing_ids:
                nodes.append((
                    ref["id"],
                    ref["doc_type"],
                    ref["source_doc"],
                    ref["number"],
                    ref["title"],
                    ref["breadcrumb"],
                    ref["text"],
                ))
            for target_id in ref.get("interprets", []):
                edges.add((ref["id"], target_id, "INTERPRETS"))

        valid_ids = {n[0] for n in nodes}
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
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
            soup = BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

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

            for m in ARTICLE_REF_RE.finditer(full_text):
                edges.add((node_id, f"mdr_art_{m.group(1)}", "REFERENCES"))
            for m in ANNEX_REF_RE.finditer(full_text):
                edges.add((node_id, f"mdr_annex_{m.group(1).lower()}", "REFERENCES"))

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

            nodes.append((
                annex_id,
                "annex",
                "EU MDR 2017/745",
                f"Annex {roman}",
                f"Annex {roman}: {annex_title[:120]}",
                f"EU MDR 2017/745 > Annex {roman}",
                raw_text[:8000],
            ))

            if roman == "I":
                gspr_nodes, gspr_edges = self._split_annex_i_gsprs(raw_text, annex_id)
                nodes.extend(gspr_nodes)
                edges.update(gspr_edges)
            elif roman == "II":
                sec_nodes, sec_edges = self._split_numbered_sections(
                    raw_text, annex_id, "mdr_annex_ii_sec", "EU MDR Annex II", "annex"
                )
                nodes.extend(sec_nodes)
                edges.update(sec_edges)
            elif roman == "VIII":
                rule_nodes, rule_edges = self._split_annex_viii_rules(raw_text, annex_id)
                nodes.extend(rule_nodes)
                edges.update(rule_edges)

        return nodes, edges

    def _parse_ai_act_html(
        self, html_path: Path
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        """Parse public EUR-Lex EU AI Act (2024/1689) Articles with collision-free ai_act_ prefix."""
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
            soup = BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")

        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()

        for div in soup.find_all("div", id=re.compile(r"^art_\d+$")):
            art_num = div.get("id", "").split("_")[1]
            node_id = f"ai_act_art_{art_num}"
            title_el = div.find(["p", "div"], class_=re.compile(r"sti-art|oj-sti-art"))
            title = _clean_ws(title_el.get_text(" ")) if title_el else f"Article {art_num}"
            full_text = _clean_ws(div.get_text(" "))
            if len(full_text) < 30:
                continue

            nodes.append((
                node_id,
                "ai_act",
                "EU AI Act 2024/1689",
                f"AI Act Art. {art_num}",
                f"EU AI Act Article {art_num}: {title}",
                f"EU AI Act 2024/1689 > Article {art_num}: {title}",
                full_text[:6000],
            ))
            for m in ARTICLE_REF_RE.finditer(full_text):
                edges.add((node_id, f"ai_act_art_{m.group(1)}", "REFERENCES"))

        for div in soup.find_all("div", id=re.compile(rf"^anx_{ROMAN_RE}$")):
            roman = div.get("id", "").split("_")[1]
            annex_id = f"ai_act_annex_{roman.lower()}"
            heading_el = div.find(["p", "div"], class_=re.compile(r"doc-ti|oj-doc-ti|ti-section"))
            annex_title = _clean_ws(heading_el.get_text(" ")) if heading_el else f"Annex {roman}"
            raw_text = "\n".join(
                _clean_ws(p.get_text(" ")) for p in div.find_all(["p", "td", "li"]) if _clean_ws(p.get_text(" "))
            ) or _clean_ws(div.get_text(" "))
            if len(raw_text) < 30:
                continue
            nodes.append((
                annex_id,
                "ai_act",
                "EU AI Act 2024/1689",
                f"AI Act Annex {roman}",
                f"EU AI Act Annex {roman}: {annex_title[:120]}",
                f"EU AI Act 2024/1689 > Annex {roman}",
                raw_text[:8000],
            ))

        for ai_art, mdr_target in [
            ("ai_act_art_6", "mdr_annex_viii_rule_11"),
            ("ai_act_art_9", "mdr_gspr_3"),
            ("ai_act_art_11", "mdr_annex_ii"),
            ("ai_act_annex_iv", "mdr_annex_ii"),
            ("ai_act_art_15", "mdr_gspr_17_4"),
        ]:
            edges.add((ai_art, mdr_target, "INTERPRETS"))

        return nodes, edges

    def _split_annex_i_gsprs(
        self, annex_text: str, annex_id: str
    ) -> tuple[list[tuple[str, str, str, str, str, str, str]], set[tuple[str, str, str]]]:
        nodes: list[tuple[str, str, str, str, str, str, str]] = []
        edges: set[tuple[str, str, str]] = set()
        lines = annex_text.splitlines()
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
                if re.match(r"^CHAPTER\s+[IVX]+", line.strip()):
                    flush()
                    current_num = None
                    current_lines = []
                else:
                    current_lines.append(line.strip())
        flush()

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
            blocks = page.get_text("blocks", sort=True)
            paragraphs: list[str] = []
            for blk in blocks:
                if len(blk) >= 7 and blk[6] != 0:
                    continue
                raw_blk = str(blk[4] or "").strip()
                if not raw_blk:
                    continue
                lines = [ln.strip() for ln in raw_blk.splitlines() if ln.strip()]
                if not lines:
                    continue
                merged: list[str] = []
                for ln in lines:
                    if merged and merged[-1].endswith("-") and ln and ln[0].islower():
                        merged[-1] = merged[-1][:-1] + ln
                    else:
                        merged.append(ln)
                para = _clean_ws(" ".join(merged))
                if para:
                    paragraphs.append(para)
            cleaned = "\n\n".join(paragraphs)
            if len(cleaned) >= 120:
                page_texts.append((idx, cleaned))
        doc.close()

        summary_text = "\n\n".join(t for _, t in page_texts[:2])[:2500]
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

    # --- Query API ---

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

    def _extract_clause_majors(self, text: str) -> list[int]:
        """Extract major clause numbers following 'cl.'/'clause(s)' (e.g. 'Cl. 8–10' -> [8, 10], 'Cl. 5.3.3' -> [5])."""
        m = re.search(r"\bcl(?:ause|auses|\.)\s*([0-9][0-9.,\s&/\-–—]*(?:\band\b[0-9.,\s&/\-–—]*)*)", text, re.IGNORECASE)
        if not m:
            return []
        nums = re.findall(r"\b(\d{1,3})(?:\.\d+)*\b", m.group(1))
        return [int(n) for n in nums]

    def verify_reference_id(self, ref: str) -> tuple[bool, str]:
        """Programmatically verify whether a cited EU MDR, EU AI Act, MDCG, or standard checklist ref exists."""
        self.ensure_built()
        clean = ref.strip()
        if not clean:
            return False, ""

        direct = self.get_node(clean)
        if direct:
            return True, direct["title"]

        low = clean.lower()

        # 1. EU AI Act references (do not fall through to EU MDR)
        if "ai act" in low or "2024/1689" in low:
            m_ai_anx = re.search(rf"\bannex\s+({ROMAN_RE})\b", clean, re.IGNORECASE)
            if m_ai_anx:
                node = self.get_node(f"ai_act_annex_{m_ai_anx.group(1).lower()}")
                if node:
                    return True, node["title"]
                return False, ""
            m_ai = re.search(r"\bart(?:icle|\.)?\s*(\d{1,3})\b", low)
            if m_ai:
                node = self.get_node(f"ai_act_art_{m_ai.group(1)}")
                if node:
                    return True, node["title"]
            return False, ""

        # 1b. Commission Implementing Regulation (EU) 2021/2226 (eIFU)
        if "2021/2226" in low:
            node = self.get_node("eu_reg_2021_2226")
            return (True, node["title"]) if node else (False, "")

        # 2. Harmonized SaMD standard checklists with clause-range validation
        if "14971" in low:
            clauses = self._extract_clause_majors(low)
            if clauses:
                if all(4 <= c <= 7 for c in clauses):
                    node = self.get_node("std_iso_14971_cl_4_7")
                    return (True, node["title"]) if node else (False, "")
                if all(8 <= c <= 10 for c in clauses):
                    node = self.get_node("std_iso_14971_cl_8_10")
                    return (True, node["title"]) if node else (False, "")
                if all(4 <= c <= 10 for c in clauses):
                    node = self.get_node("std_iso_14971_cl_4_7")
                    return (True, node["title"]) if node else (False, "")
                return False, ""
            node = self.get_node("std_iso_14971_cl_4_7")
            return (True, node["title"]) if node else (False, "")

        if "62304" in low:
            clauses = self._extract_clause_majors(low)
            if clauses:
                if all(4 <= c <= 5 for c in clauses):
                    node = self.get_node("std_iec_62304_cl_4_5")
                    return (True, node["title"]) if node else (False, "")
                if all(6 <= c <= 9 for c in clauses):
                    node = self.get_node("std_iec_62304_cl_6_9")
                    return (True, node["title"]) if node else (False, "")
                if all(4 <= c <= 9 for c in clauses):
                    node = self.get_node("std_iec_62304_cl_4_5")
                    return (True, node["title"]) if node else (False, "")
                return False, ""
            node = self.get_node("std_iec_62304_cl_4_5")
            return (True, node["title"]) if node else (False, "")

        if "62366" in low:
            clauses = self._extract_clause_majors(low)
            if clauses and not all(c == 5 for c in clauses):
                return False, ""
            node = self.get_node("std_iec_62366_1")
            return (True, node["title"]) if node else (False, "")

        if "13485" in low:
            clauses = self._extract_clause_majors(low)
            if clauses and not all(c in (7, 8) for c in clauses):
                return False, ""
            node = self.get_node("std_iso_13485_cl_7_3")
            return (True, node["title"]) if node else (False, "")

        # 3. MDCG guidance documents (do not fall through to MDR)
        m_mdcg = re.search(r"\bmdcg\s+(\d{4})[-_\s]+(\d{1,2})\b", low)
        if m_mdcg:
            prefix = f"guidance_mdcg_{m_mdcg.group(1)}_{m_mdcg.group(2)}"
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT id, title FROM nodes WHERE id LIKE ? ORDER BY length(id) ASC LIMIT 1",
                    (f"{prefix}%",),
                ).fetchone()
                if row:
                    return True, row["title"]
            return False, ""

        # 4. EU MDR Annex I GSPRs (strict match when 'gspr' is specified)
        m_gspr = re.search(r"\bgspr\s*(\d{1,3}(?:\.\d{1,2})?)\b", low)
        if m_gspr:
            node = self.get_node(f"mdr_gspr_{m_gspr.group(1).replace('.', '_')}")
            return (True, node["title"]) if node else (False, "")

        # 5. EU MDR Annex VIII Classification Rules (strict match when 'rule' is specified)
        m_rule = re.search(r"\brule\s+(\d{1,3})\b", low)
        if m_rule:
            node = self.get_node(f"mdr_annex_viii_rule_{m_rule.group(1)}")
            return (True, node["title"]) if node else (False, "")

        # 6. EU MDR Article 2 definitions (strict match: reject nonexistent definition numbers)
        m_def = re.search(r"\barticle\s+2\s*\(\s*(\d{1,3})\s*\)", low)
        if m_def:
            node = self.get_node(f"mdr_art_2_{m_def.group(1)}")
            return (True, node["title"]) if node else (False, "")

        # 7. EU MDR Articles (verify paragraph number appears in article text when specified)
        m_art = re.search(r"\barticle\s+(\d{1,3})\b(?:\s*\(\s*(\d{1,3})\s*\))?", low)
        if m_art:
            node = self.get_node(f"mdr_art_{m_art.group(1)}")
            if not node:
                return False, ""
            para = m_art.group(2)
            if para and not re.search(rf"(?:\b{para}\.|\({para}\))", node["text"]):
                return False, ""
            return True, node["title"]

        # 8. EU MDR Annex II sections (strict match when § or Section number is given)
        m_anx2_sec = re.search(r"\bannex\s+ii\b.*?(?:§|section\s*)(\d{1,3})\b", low)
        if m_anx2_sec:
            node = self.get_node(f"mdr_annex_ii_sec_{m_anx2_sec.group(1)}")
            return (True, node["title"]) if node else (False, "")

        # 9. EU MDR Annexes I–XVII
        m_anx = re.search(rf"\bannex\s+({ROMAN_RE})\b", clean, re.IGNORECASE)
        if m_anx:
            node = self.get_node(f"mdr_annex_{m_anx.group(1).lower()}")
            return (True, node["title"]) if node else (False, "")

        return False, ""
