from __future__ import annotations

from typing import Any

from samd_verifier.models import AuditReport


_STATUS_RANK = {"missing": 0, "partial_gap": 1, "covered": 2}
_BLOCKER_SEVERITIES = {"high", "medium"}


def diff_audit_reports(old: AuditReport, new: AuditReport) -> dict[str, Any]:
    """Compare two AuditReport snapshots and summarize compliance progress and regressions."""
    old_reqs = {r.requirement_id: r for r in old.requirements}
    new_reqs = {r.requirement_id: r for r in new.requirements}

    improved: list[dict[str, Any]] = []
    regressed: list[dict[str, Any]] = []
    unchanged: list[str] = []
    added_reqs: list[dict[str, Any]] = []
    removed_reqs: list[dict[str, Any]] = []

    for req_id, new_r in new_reqs.items():
        if req_id not in old_reqs:
            added_reqs.append({"requirement_id": req_id, "title": new_r.title, "status": new_r.status})
            continue
        old_r = old_reqs[req_id]
        old_rank = _STATUS_RANK[old_r.status]
        new_rank = _STATUS_RANK[new_r.status]
        if new_rank > old_rank:
            improved.append(
                {
                    "requirement_id": req_id,
                    "title": new_r.title,
                    "from": old_r.status,
                    "to": new_r.status,
                }
            )
        elif new_rank < old_rank:
            regressed.append(
                {
                    "requirement_id": req_id,
                    "title": new_r.title,
                    "from": old_r.status,
                    "to": new_r.status,
                }
            )
        else:
            unchanged.append(req_id)

    for req_id, old_r in old_reqs.items():
        if req_id not in new_reqs:
            removed_reqs.append({"requirement_id": req_id, "title": old_r.title, "status": old_r.status})

    old_blockers = {
        (f.check_id, tuple(sorted(f.source_files))): f
        for f in old.deterministic_findings
        if f.severity in _BLOCKER_SEVERITIES
    }
    new_blockers = {
        (f.check_id, tuple(sorted(f.source_files))): f
        for f in new.deterministic_findings
        if f.severity in _BLOCKER_SEVERITIES
    }

    resolved_blockers = [
        {"check_id": f.check_id, "severity": f.severity, "title": f.title}
        for key, f in old_blockers.items()
        if key not in new_blockers
    ]
    new_blocker_list = [
        {"check_id": f.check_id, "severity": f.severity, "title": f.title}
        for key, f in new_blockers.items()
        if key not in old_blockers
    ]
    persisting_blockers = [
        {"check_id": f.check_id, "severity": f.severity, "title": f.title}
        for key, f in new_blockers.items()
        if key in old_blockers
    ]

    old_files = {d.filename for d in old.documents}
    new_files = {d.filename for d in new.documents}

    return {
        "old_dossier": old.dossier_name,
        "new_dossier": new.dossier_name,
        "old_generated_at": old.generated_at,
        "new_generated_at": new.generated_at,
        "summary_deltas": {
            "covered": new.covered_count - old.covered_count,
            "partial_gap": new.partial_gap_count - old.partial_gap_count,
            "missing": new.missing_count - old.missing_count,
            "verified_quotes": new.verified_quotes - old.verified_quotes,
            "verified_citations": new.verified_citations - old.verified_citations,
        },
        "requirements": {
            "improved": improved,
            "regressed": regressed,
            "unchanged_count": len(unchanged),
            "added": added_reqs,
            "removed": removed_reqs,
        },
        "deterministic_blockers": {
            "resolved": resolved_blockers,
            "new": new_blocker_list,
            "persisting_count": len(persisting_blockers),
        },
        "documents": {
            "added": sorted(new_files - old_files),
            "removed": sorted(old_files - new_files),
        },
        "has_regressions": bool(regressed or new_blocker_list),
    }
