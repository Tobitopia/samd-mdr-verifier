from __future__ import annotations

from typing import Protocol, Sequence

from samd_verifier.auditor.schemas import _LLMQuote
from samd_verifier.ingestion import DossierIndex
from samd_verifier.models import (
    CitationCheck,
    DeterministicFinding,
    EvidenceQuote,
    RequirementEvaluation,
)
from samd_verifier.verification import verify_quote_in_text


class CitationVerifier(Protocol):
    """Minimal interface required by post-LLM citation verification."""

    def verify_reference_id(self, ref: str) -> tuple[bool, str]: ...


def verify_evidence_quotes(
    raw_quotes: Sequence[_LLMQuote],
    index: DossierIndex,
) -> list[EvidenceQuote]:
    """Programmatically verify every LLM-cited quote against its exact (file, page) text."""
    verified: list[EvidenceQuote] = []
    for q in raw_quotes:
        page = index.get_page(q.source_file, q.page_number)
        ok, ratio = verify_quote_in_text(q.verbatim_quote, page.text) if page is not None else (False, 0.0)
        verified.append(
            EvidenceQuote(
                source_file=q.source_file,
                page_number=q.page_number,
                verbatim_quote=q.verbatim_quote,
                verified_in_source=ok,
                match_ratio=ratio,
            )
        )
    return verified


def verify_statutory_citations(
    cited_regulations: Sequence[str],
    fallback_refs: Sequence[str],
    verifier: CitationVerifier,
) -> list[CitationCheck]:
    """Programmatically verify every cited legal reference against the embedded regulatory store."""
    checks: list[CitationCheck] = []
    seen: set[str] = set()
    for ref in cited_regulations or fallback_refs:
        clean = ref.strip()
        if not clean or clean.lower() in seen:
            continue
        seen.add(clean.lower())
        exists, title = verifier.verify_reference_id(clean)
        checks.append(CitationCheck(reference_id=clean, title=title, verified_in_db=exists))
    return checks


def apply_deterministic_status_cap(
    evaluation: RequirementEvaluation,
    linked_findings: list[DeterministicFinding],
) -> RequirementEvaluation:
    """Enforce Layer 1 -> Layer 2 integrity: a requirement cannot be 'covered' if a linked high blocker failed."""
    high_blockers = [f for f in linked_findings if f.severity == "high"]
    if not high_blockers or evaluation.status != "covered":
        return evaluation

    existing_gaps = list(evaluation.eu_mdr_gaps)
    for blocker in reversed(high_blockers):
        note = f"[Deterministic Blocker {blocker.check_id}] {blocker.title}"
        if note not in existing_gaps:
            existing_gaps.insert(0, note)

    return evaluation.model_copy(
        update={
            "status": "partial_gap",
            "eu_mdr_gaps": existing_gaps,
        }
    )
