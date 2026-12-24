from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import Optional

import pymupdf
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from samd_verifier.regulatory_db.catalog import (
    ANNEX_REF_RE,
    ARTICLE_REF_RE,
    MDCG_METADATA,
    ROMAN_RE,
    STANDARD_CHECKLISTS,
    SUPPLEMENTAL_EU_REFERENCES,
)

NodeRow = tuple[str, str, str, str, str, str, str]
EdgeRow = tuple[str, str, str]


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_html_soup(html_path: Path) -> BeautifulSoup:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        return BeautifulSoup(html_path.read_text(encoding="utf-8"), "lxml")


def _split_annex_i_gsprs(annex_text: str, annex_id: str) -> tuple[list[NodeRow], set[EdgeRow]]:
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()
    gspr_header_re = re.compile(r"^(\d{1,2}(?:\.\d{1,2})?)\.\s+(.+)$")
    current_num: Optional[str] = None
    current_lines: list[str] = []

    def flush() -> None:
        if not current_num or not current_lines:
            return
        major = int(current_num.split(".")[0])
        if not (1 <= major <= 23):
            return
        body = _clean_ws(" ".join(current_lines))
        if len(body) < 25:
            return
        gid = f"mdr_gspr_{current_num.replace('.', '_')}"
        nodes.append((
            gid,
            "gspr",
            "EU MDR 2017/745",
            f"GSPR {current_num}",
            f"Annex I GSPR {current_num}: {body[:95].rstrip(' ,;:')}",
            f"EU MDR 2017/745 > Annex I > GSPR {current_num}",
            body[:4000],
        ))
        edges.add((annex_id, gid, "CONTAINS"))

    for line in annex_text.splitlines():
        stripped = line.strip()
        m = gspr_header_re.match(stripped)
        if m and int(m.group(1).split(".")[0]) <= 23:
            flush()
            current_num = m.group(1)
            current_lines = [stripped]
        elif current_num is not None:
            if re.match(r"^CHAPTER\s+[IVX]+", stripped):
                flush()
                current_num = None
                current_lines = []
            else:
                current_lines.append(stripped)
    flush()

    best: dict[str, NodeRow] = {}
    for n in nodes:
        if n[0] not in best or len(n[6]) > len(best[n[0]][6]):
            best[n[0]] = n
    return list(best.values()), edges


def _split_annex_viii_rules(annex_text: str, annex_id: str) -> tuple[list[NodeRow], set[EdgeRow]]:
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()
    pattern = re.compile(r"(?:^|\n)(?:[\d.]+\s+)?Rule\s+(\d{1,2})\b", re.IGNORECASE)
    matches = list(pattern.finditer(annex_text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(annex_text)
        body = _clean_ws(annex_text[m.start() : end])
        if len(body) < 40:
            continue
        rule_num = m.group(1)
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

    best: dict[str, NodeRow] = {}
    for n in nodes:
        if n[0] not in best or len(n[6]) > len(best[n[0]][6]):
            best[n[0]] = n
    return list(best.values()), edges


def _split_numbered_sections(
    text: str, parent_id: str, prefix: str, source_label: str, doc_type: str
) -> tuple[list[NodeRow], set[EdgeRow]]:
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()
    pattern = re.compile(r"(?:^|\n)([1-6])\.\s+([A-Z][A-Z\s,&/\-]{6,90})\n")
    matches = list(pattern.finditer(text))
    for i, m in enumerate(matches):
        sec_num = m.group(1)
        sec_title = _clean_ws(m.group(2)).title()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = _clean_ws(text[m.start() : end])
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


def parse_mdr_html(html_path: Path) -> tuple[list[NodeRow], set[EdgeRow]]:
    """Parse EUR-Lex EU MDR 2017/745 HTML into articles, definitions, annexes, GSPRs, and rules."""
    soup = _parse_html_soup(html_path)
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()

    for div in soup.find_all("div", id=re.compile(r"^art_\d+$")):
        art_num = div.get("id", "").split("_")[1]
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
            for dm in re.finditer(
                r"\((\d{1,2})\)\s+[‘'\"]([^’'\"]{2,80})[’'\"]\s+means\s+([^;]{15,800})",
                full_text,
            ):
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
        ) or _clean_ws(div.get_text(" "))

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
            sub_nodes, sub_edges = _split_annex_i_gsprs(raw_text, annex_id)
        elif roman == "II":
            sub_nodes, sub_edges = _split_numbered_sections(
                raw_text, annex_id, "mdr_annex_ii_sec", "EU MDR Annex II", "annex"
            )
        elif roman == "VIII":
            sub_nodes, sub_edges = _split_annex_viii_rules(raw_text, annex_id)
        else:
            continue
        nodes.extend(sub_nodes)
        edges.update(sub_edges)

    return nodes, edges


def parse_ai_act_html(html_path: Path) -> tuple[list[NodeRow], set[EdgeRow]]:
    """Parse EUR-Lex EU AI Act (2024/1689) Articles & Annexes with collision-free ai_act_ prefix."""
    soup = _parse_html_soup(html_path)
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()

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


def parse_mdcg_pdf(pdf_path: Path) -> tuple[list[NodeRow], set[EdgeRow]]:
    """Parse an official MDCG guidance PDF into a root node + page-level nodes and cross-references."""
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
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()

    doc = pymupdf.open(pdf_path)
    page_texts: list[tuple[int, str]] = []
    try:
        for idx, page in enumerate(doc, start=1):
            paragraphs: list[str] = []
            for blk in page.get_text("blocks", sort=True):
                if len(blk) >= 7 and blk[6] != 0:
                    continue
                raw_blk = str(blk[4] or "").strip()
                if not raw_blk:
                    continue
                lines = [ln.strip() for ln in raw_blk.splitlines() if ln.strip()]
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
    finally:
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


def build_corpus_from_directory(reg_dir: Path) -> tuple[list[NodeRow], list[EdgeRow]]:
    """Collect all regulatory nodes & validated edges from local EU law HTML, MDCG PDFs, and catalogs."""
    nodes: list[NodeRow] = []
    edges: set[EdgeRow] = set()

    mdr_html = reg_dir / "eu_law" / "eu_mdr_2017_745.html"
    if mdr_html.exists():
        mdr_nodes, mdr_edges = parse_mdr_html(mdr_html)
        nodes.extend(mdr_nodes)
        edges.update(mdr_edges)

    ai_act_html = reg_dir / "eu_law" / "eu_ai_act_2024_1689.html"
    if ai_act_html.exists():
        ai_nodes, ai_edges = parse_ai_act_html(ai_act_html)
        nodes.extend(ai_nodes)
        edges.update(ai_edges)

    mdcg_dir = reg_dir / "mdcg"
    if mdcg_dir.exists():
        for pdf_path in sorted(mdcg_dir.glob("*.pdf")):
            g_nodes, g_edges = parse_mdcg_pdf(pdf_path)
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
    return nodes, clean_edges
