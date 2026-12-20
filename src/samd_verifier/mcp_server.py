from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from mcp.server.mcpserver import MCPServer

from samd_verifier.auditor import verify_quote_in_text
from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.ingestion import DossierIndex, load_dossier_from_directory
from samd_verifier.regulatory_db import RegulatoryDB


mcp = MCPServer("samd-mdr-verifier")
_db = RegulatoryDB()


@mcp.tool()
def search_eu_mdr(query: str, limit: int = 6, doc_type: Optional[str] = None) -> list[dict[str, Any]]:
    """Search public EU MDR 2017/745 Articles, Definitions, Annex I GSPRs, Annex VIII Rules, and MDCG Guidance via SQLite FTS5.

    Args:
        query: Search keywords (e.g. 'Rule 11 software classification', 'GSPR 17.4 cybersecurity', 'clinical evaluation').
        limit: Maximum number of statutory hits to return (default 6).
        doc_type: Optional filter: 'statute', 'definition', 'gspr', 'rule', 'annex', or 'guidance'.
    """
    hits = _db.search(query=query, limit=min(limit, 15), doc_type=doc_type)
    return [
        {
            "id": h["id"],
            "doc_type": h["doc_type"],
            "source_doc": h["source_doc"],
            "number": h["number"],
            "title": h["title"],
            "excerpt": h["text"][:1000],
        }
        for h in hits
    ]


@mcp.tool()
def get_statutory_clause(node_id: str) -> dict[str, Any]:
    """Retrieve the full statutory text and direct cross-references for an EU MDR or MDCG node ID.

    Args:
        node_id: Canonical node ID (e.g. 'mdr_art_61', 'mdr_art_2_12', 'mdr_annex_viii_rule_11', 'mdr_gspr_17_4', 'guidance_mdcg_2019_11').
    """
    node = _db.get_node(node_id)
    if not node:
        return {"error": f"Node '{node_id}' not found in regulatory.db. Use search_eu_mdr first."}
    refs = _db.get_cross_references(node_id, limit=12)
    return {
        "node": node,
        "cross_references": refs,
    }


@mcp.tool()
def verify_regulatory_citation(citation: str) -> dict[str, Any]:
    """Programmatically verify whether an EU MDR or MDCG citation exists in the embedded statutory database."""
    exists, title = _db.verify_reference_id(citation)
    return {"citation": citation, "verified_in_db": exists, "resolved_title": title}


@mcp.tool()
def run_dossier_deterministic_checks(dossier_path: Optional[str] = None) -> dict[str, Any]:
    """Run zero-LLM, 100% reproducible Annex II, EU MDR readiness, FMEA, SOUP, and ID traceability checks on a local folder.

    Args:
        dossier_path: Path to a folder containing SaMD technical documentation PDFs/DOCX/XLSX/manifests.
                      Defaults to the bundled real Tidepool Loop (FDA K203689) dossier if omitted.
    """
    target = Path(dossier_path) if dossier_path else settings.sample_dossier_dir
    if not target.exists() or not target.is_dir():
        return {"error": f"Dossier directory not found: {target}"}
    docs, raw_map = load_dossier_from_directory(target)
    findings, fmea_rows = run_deterministic_checks(docs, raw_map)
    return {
        "dossier_path": str(target),
        "file_count": len(docs),
        "total_pages": sum(d.page_count for d in docs),
        "fmea_rows_parsed": len(fmea_rows),
        "files": [
            {"filename": d.filename, "type": d.file_type, "pages": d.page_count, "chars": d.total_chars}
            for d in docs
        ],
        "findings": [f.model_dump() for f in findings],
    }


@mcp.tool()
def search_dossier_pages(
    query: str,
    dossier_path: Optional[str] = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Search across all pages of a local SaMD technical documentation folder using BM25 FTS5.

    Args:
        query: Regulatory or engineering search terms (e.g. 'cybersecurity authentication Bluetooth').
        dossier_path: Optional folder path (defaults to bundled Tidepool Loop dossier).
        limit: Number of top matching pages to return.
    """
    target = Path(dossier_path) if dossier_path else settings.sample_dossier_dir
    if not target.exists():
        return [{"error": f"Dossier directory not found: {target}"}]
    docs, _ = load_dossier_from_directory(target)
    index = DossierIndex(docs)
    try:
        pages = index.search_pages(query=query, limit=min(limit, 10), max_per_file=2)
        return [
            {
                "source_file": p.source_file,
                "page_number": p.page_number,
                "text": p.text[:2400],
            }
            for p in pages
        ]
    finally:
        index.close()


@mcp.tool()
def verify_dossier_quote(
    source_file: str,
    page_number: int,
    verbatim_quote: str,
    dossier_path: Optional[str] = None,
) -> dict[str, Any]:
    """Programmatically verify that a verbatim quote actually appears on the cited file and page."""
    target = Path(dossier_path) if dossier_path else settings.sample_dossier_dir
    docs, _ = load_dossier_from_directory(target)
    index = DossierIndex(docs)
    try:
        page = index.get_page(source_file, page_number)
        if page is None:
            return {"verified": False, "match_ratio": 0.0, "error": f"{source_file} p.{page_number} not found"}
        ok, ratio = verify_quote_in_text(verbatim_quote, page.text)
        return {"verified": ok, "match_ratio": ratio, "source_file": source_file, "page_number": page_number}
    finally:
        index.close()


def main() -> None:
    """Run the SaMD EU MDR Verifier MCP Server over stdio."""
    _db.ensure_built()
    mcp.run()


if __name__ == "__main__":
    main()
