from __future__ import annotations

import re
from typing import Any, Callable, Optional, Protocol

from samd_verifier.regulatory_db.catalog import ROMAN_RE


class CitationLookup(Protocol):
    """Minimal read-only interface needed to verify statutory citations against the regulatory store."""

    def get_node(self, node_id: str) -> Optional[dict[str, Any]]: ...
    def find_first_by_id_prefix(self, prefix: str) -> Optional[dict[str, Any]]: ...


# A resolver returns (verified, title) if the citation belongs to its domain, or None to pass to the next rule.
CitationResolverFn = Callable[[CitationLookup, str, str], Optional[tuple[bool, str]]]


def _extract_clause_majors(text: str) -> list[int]:
    """Extract major clause numbers following 'cl.'/'clause(s)' (e.g. 'Cl. 8–10' -> [8, 10])."""
    m = re.search(
        r"\bcl(?:ause|auses|\.)\s*([0-9][0-9.,\s&/\-–—]*(?:\band\b[0-9.,\s&/\-–—]*)*)",
        text,
        re.IGNORECASE,
    )
    if not m:
        return []
    return [int(n) for n in re.findall(r"\b(\d{1,3})(?:\.\d+)*\b", m.group(1))]


def _lookup_node_result(store: CitationLookup, node_id: str) -> tuple[bool, str]:
    node = store.get_node(node_id)
    return (True, node["title"]) if node else (False, "")


def _resolve_ai_act(store: CitationLookup, clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "ai act" not in low and "2024/1689" not in low:
        return None
    m_anx = re.search(rf"\bannex\s+({ROMAN_RE})\b", clean, re.IGNORECASE)
    if m_anx:
        return _lookup_node_result(store, f"ai_act_annex_{m_anx.group(1).lower()}")
    m_art = re.search(r"\bart(?:icle|\.)?\s*(\d{1,3})\b", low)
    if m_art:
        return _lookup_node_result(store, f"ai_act_art_{m_art.group(1)}")
    return (False, "")


def _resolve_eifu_reg(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "2021/2226" not in low:
        return None
    return _lookup_node_result(store, "eu_reg_2021_2226")


def _resolve_iso_14971(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "14971" not in low:
        return None
    clauses = _extract_clause_majors(low)
    if not clauses:
        return _lookup_node_result(store, "std_iso_14971_cl_4_7")
    if all(4 <= c <= 7 for c in clauses):
        return _lookup_node_result(store, "std_iso_14971_cl_4_7")
    if all(8 <= c <= 10 for c in clauses):
        return _lookup_node_result(store, "std_iso_14971_cl_8_10")
    if all(4 <= c <= 10 for c in clauses):
        return _lookup_node_result(store, "std_iso_14971_cl_4_7")
    return (False, "")


def _resolve_iec_62304(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "62304" not in low:
        return None
    clauses = _extract_clause_majors(low)
    if not clauses:
        return _lookup_node_result(store, "std_iec_62304_cl_4_5")
    if all(4 <= c <= 5 for c in clauses):
        return _lookup_node_result(store, "std_iec_62304_cl_4_5")
    if all(6 <= c <= 9 for c in clauses):
        return _lookup_node_result(store, "std_iec_62304_cl_6_9")
    if all(4 <= c <= 9 for c in clauses):
        return _lookup_node_result(store, "std_iec_62304_cl_4_5")
    return (False, "")


def _resolve_iec_62366(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "62366" not in low:
        return None
    clauses = _extract_clause_majors(low)
    if clauses and not all(c == 5 for c in clauses):
        return (False, "")
    return _lookup_node_result(store, "std_iec_62366_1")


def _resolve_iso_13485(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    if "13485" not in low:
        return None
    clauses = _extract_clause_majors(low)
    if clauses and not all(c in (7, 8) for c in clauses):
        return (False, "")
    return _lookup_node_result(store, "std_iso_13485_cl_7_3")


def _resolve_mdcg(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\bmdcg\s+(\d{4})[-_\s]+(\d{1,2})\b", low)
    if not m:
        return None
    prefix = f"guidance_mdcg_{m.group(1)}_{m.group(2)}"
    row = store.find_first_by_id_prefix(prefix)
    return (True, row["title"]) if row else (False, "")


def _resolve_mdr_gspr(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\bgspr\s*(\d{1,3}(?:\.\d{1,2})?)\b", low)
    if not m:
        return None
    return _lookup_node_result(store, f"mdr_gspr_{m.group(1).replace('.', '_')}")


def _resolve_mdr_rule(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\brule\s+(\d{1,3})\b", low)
    if not m:
        return None
    return _lookup_node_result(store, f"mdr_annex_viii_rule_{m.group(1)}")


def _resolve_mdr_art2_def(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\barticle\s+2\s*\(\s*(\d{1,3})\s*\)", low)
    if not m:
        return None
    return _lookup_node_result(store, f"mdr_art_2_{m.group(1)}")


def _resolve_mdr_article(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\barticle\s+(\d{1,3})\b(?:\s*\(\s*(\d{1,3})\s*\))?", low)
    if not m:
        return None
    node = store.get_node(f"mdr_art_{m.group(1)}")
    if not node:
        return (False, "")
    para = m.group(2)
    if para and not re.search(rf"(?:\b{para}\.|\({para}\))", node["text"]):
        return (False, "")
    return (True, node["title"])


def _resolve_mdr_annex_ii_section(store: CitationLookup, _clean: str, low: str) -> Optional[tuple[bool, str]]:
    m = re.search(r"\bannex\s+ii\b.*?(?:§|section\s*)(\d{1,3})\b", low)
    if not m:
        return None
    return _lookup_node_result(store, f"mdr_annex_ii_sec_{m.group(1)}")


def _resolve_mdr_annex(store: CitationLookup, clean: str, _low: str) -> Optional[tuple[bool, str]]:
    m = re.search(rf"\bannex\s+({ROMAN_RE})\b", clean, re.IGNORECASE)
    if not m:
        return None
    return _lookup_node_result(store, f"mdr_annex_{m.group(1).lower()}")


# Ordered chain of domain-specific citation resolvers (Open/Closed: add new laws by appending a resolver)
CITATION_RESOLVERS: tuple[CitationResolverFn, ...] = (
    _resolve_ai_act,
    _resolve_eifu_reg,
    _resolve_iso_14971,
    _resolve_iec_62304,
    _resolve_iec_62366,
    _resolve_iso_13485,
    _resolve_mdcg,
    _resolve_mdr_gspr,
    _resolve_mdr_rule,
    _resolve_mdr_art2_def,
    _resolve_mdr_article,
    _resolve_mdr_annex_ii_section,
    _resolve_mdr_annex,
)


def verify_citation(store: CitationLookup, ref: str) -> tuple[bool, str]:
    """Programmatically verify whether a cited EU MDR, EU AI Act, MDCG, or standard ref exists."""
    clean = ref.strip()
    if not clean:
        return False, ""

    direct = store.get_node(clean)
    if direct:
        return True, direct["title"]

    low = clean.lower()
    for resolver in CITATION_RESOLVERS:
        result = resolver(store, clean, low)
        if result is not None:
            return result
    return False, ""
