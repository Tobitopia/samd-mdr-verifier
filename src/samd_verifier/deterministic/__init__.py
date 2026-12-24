from __future__ import annotations

from typing import Optional, Sequence

from samd_verifier.deterministic.checks import (
    DEFAULT_CHECKS,
    CheckFn,
    DeterministicContext,
    check_annex_ii_coverage,
    check_draft_markers,
    check_eu_mdr_markers,
    check_fmea_integrity,
    check_id_traceability,
    check_legacy_standards,
    check_scanned_pages,
    check_soup_and_cves,
)
from samd_verifier.deterministic.osv import OSV_BATCH_URL, OSVQueryFn, query_osv_vulnerabilities
from samd_verifier.models import DeterministicFinding, FMEARow, ParsedDocument


def run_deterministic_checks(
    documents: list[ParsedDocument],
    raw_files: dict[str, bytes],
    *,
    check_cves: bool = False,
    osv_query_fn: Optional[OSVQueryFn] = None,
    checks: Sequence[CheckFn] = DEFAULT_CHECKS,
) -> tuple[list[DeterministicFinding], list[FMEARow]]:
    """Run registered zero-LLM compliance & integrity checks across a SaMD dossier."""
    if not documents:
        return [], []

    ctx = DeterministicContext.build(
        documents,
        raw_files,
        check_cves=check_cves,
        osv_query_fn=osv_query_fn,
    )
    findings: list[DeterministicFinding] = []
    for check_fn in checks:
        findings.extend(check_fn(ctx))

    if not findings:
        findings.append(
            DeterministicFinding(
                check_id="DET-OK-01",
                category="annex_ii_structure",
                severity="info",
                title="All Deterministic Structural & Integrity Checks Passed",
                detail=(
                    f"Verified {len(documents)} documents ({sum(d.page_count for d in documents)} pages) "
                    f"with zero deterministic blockers."
                ),
                source_files=[d.filename for d in documents],
            )
        )

    return findings, ctx.fmea_rows


__all__ = [
    "CheckFn",
    "DEFAULT_CHECKS",
    "DeterministicContext",
    "OSVQueryFn",
    "OSV_BATCH_URL",
    "check_annex_ii_coverage",
    "check_draft_markers",
    "check_eu_mdr_markers",
    "check_fmea_integrity",
    "check_id_traceability",
    "check_legacy_standards",
    "check_scanned_pages",
    "check_soup_and_cves",
    "query_osv_vulnerabilities",
    "run_deterministic_checks",
]
