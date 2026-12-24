from __future__ import annotations

import json
from typing import Any

from samd_verifier.ingestion import DossierIndex
from samd_verifier.models import DocumentPage

LOOKUP_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_dossier_pages",
            "description": (
                "Search the full dossier via BM25 for additional pages if the initial excerpts miss "
                "relevant evidence (e.g., alternate terminology, tables, or deeper sections)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Targeted keywords to search across all dossier pages."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 4, "default": 3},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_dossier_page",
            "description": "Read a specific 1-based page from a dossier file listed in the Dossier Map.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_file": {"type": "string", "description": "Exact filename from the Dossier Map."},
                    "page_number": {"type": "integer", "minimum": 1},
                },
                "required": ["source_file", "page_number"],
            },
        },
    },
]


def execute_lookup_tool(
    tool_name: str,
    raw_arguments: str,
    index: DossierIndex,
    collected_pages: list[DocumentPage],
) -> str:
    """Execute a bounded local DossierIndex lookup requested by the auditor LLM."""
    try:
        args = json.loads(raw_arguments) if raw_arguments else {}
    except json.JSONDecodeError:
        return "ERROR: Invalid JSON arguments."

    seen = {(p.source_file, p.page_number) for p in collected_pages}
    fetched: list[DocumentPage] = []

    if tool_name == "search_dossier_pages":
        query = str(args.get("query", "")).strip()
        limit = max(1, min(int(args.get("limit", 3)), 4))
        if not query:
            return "NO QUERY PROVIDED."
        fetched = index.search_pages(query, limit=limit, max_per_file=2)
    elif tool_name == "read_dossier_page":
        source_file = str(args.get("source_file", "")).strip()
        try:
            page_num = int(args.get("page_number", 1))
        except (TypeError, ValueError):
            return "ERROR: Invalid page_number."
        page = index.get_page(source_file, page_num)
        if page is None:
            return f"PAGE NOT FOUND: {source_file} p.{page_num}."
        fetched = [page]
    else:
        return f"UNKNOWN TOOL: {tool_name}"

    if not fetched:
        return "NO MATCHING PAGES FOUND."

    parts: list[str] = []
    for p in fetched:
        if (p.source_file, p.page_number) not in seen:
            collected_pages.append(p)
            seen.add((p.source_file, p.page_number))
        parts.append(f"=== FILE: {p.source_file} | PAGE: {p.page_number} ===\n{p.text[:2600]}")
    return "\n\n".join(parts)
