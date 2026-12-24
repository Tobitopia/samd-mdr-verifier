from __future__ import annotations

import json
import re
import urllib.error
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

from samd_verifier.deterministic.osv import (
    OSVQueryFn,
    manifest_osv_ecosystem,
    query_osv_vulnerabilities,
)
from samd_verifier.deterministic.rules import (
    ANNEX_II_DOMAINS,
    DRAFT_MARKER_RE,
    EU_MDR_SPECIFIC_MARKERS,
    LEGACY_STANDARD_PATTERNS,
    TRACE_ID_RE,
)
from samd_verifier.ingestion import extract_dependency_specs_from_manifest, parse_fmea_spreadsheet
from samd_verifier.models import DeterministicFinding, FMEARow, ParsedDocument


@dataclass
class DeterministicContext:
    """Shared read-only view of an ingested dossier passed to every deterministic check."""

    documents: list[ParsedDocument]
    raw_files: dict[str, bytes]
    file_raw_texts: dict[str, str]
    file_texts: dict[str, str]
    check_cves: bool = False
    osv_query_fn: Optional[OSVQueryFn] = None
    fmea_rows: list[FMEARow] = field(default_factory=list)

    @classmethod
    def build(
        cls,
        documents: list[ParsedDocument],
        raw_files: dict[str, bytes],
        *,
        check_cves: bool = False,
        osv_query_fn: Optional[OSVQueryFn] = None,
    ) -> DeterministicContext:
        file_raw_texts = {doc.filename: "\n".join(p.text for p in doc.pages) for doc in documents}
        file_texts = {fname: txt.lower() for fname, txt in file_raw_texts.items()}
        return cls(
            documents=documents,
            raw_files=raw_files,
            file_raw_texts=file_raw_texts,
            file_texts=file_texts,
            check_cves=check_cves,
            osv_query_fn=osv_query_fn,
        )


CheckFn = Callable[[DeterministicContext], list[DeterministicFinding]]


def check_scanned_pages(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Flag PDFs containing low-text / potentially scanned pages."""
    findings: list[DeterministicFinding] = []
    qual_idx = 0
    for doc in ctx.documents:
        if doc.scanned_pages:
            qual_idx += 1
            findings.append(
                DeterministicFinding(
                    check_id=f"DET-QUAL-{qual_idx:02d}",
                    category="document_quality",
                    severity="medium",
                    title=f"Low-text / potentially scanned pages detected in {doc.filename}",
                    detail=(
                        f"{len(doc.scanned_pages)} of {doc.page_count} pages have <40 extractable chars "
                        f"(pages: {doc.scanned_pages[:10]}). Run OCR before relying on completeness."
                    ),
                    source_files=[doc.filename],
                )
            )
    return findings


def check_draft_markers(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Flag unresolved TBD/TODO/DRAFT/PLACEHOLDER text in non-manifest dossier files."""
    draft_hits: list[str] = []
    draft_files: list[str] = []
    for doc in ctx.documents:
        if doc.file_type == "dependency":
            continue
        matches = sorted(set(DRAFT_MARKER_RE.findall(ctx.file_raw_texts[doc.filename])))
        if matches:
            draft_files.append(doc.filename)
            draft_hits.append(f"{doc.filename} ({', '.join(matches[:4])})")
    if not draft_hits:
        return []
    return [
        DeterministicFinding(
            check_id="DET-QUAL-DRAFT",
            category="document_quality",
            severity="medium",
            title=f"Draft / Placeholder Markers Found in {len(draft_files)} File(s)",
            detail=(
                f"Unresolved draft/placeholder text detected: {'; '.join(draft_hits[:6])}. "
                f"Resolve all TBD/TODO/DRAFT placeholders prior to Notified Body submission."
            ),
            source_files=draft_files[:8],
        )
    ]


def check_legacy_standards(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Flag references to superseded EU directives (93/42/EEC, MEDDEV) or outdated ISO/IEC editions."""
    legacy_hits: list[str] = []
    legacy_files: set[str] = set()
    for doc in ctx.documents:
        if doc.file_type == "dependency":
            continue
        raw_txt = ctx.file_raw_texts[doc.filename]
        for label, pattern in LEGACY_STANDARD_PATTERNS:
            if pattern.search(raw_txt):
                legacy_files.add(doc.filename)
                legacy_hits.append(f"{doc.filename}: {label}")
    if not legacy_hits:
        return []
    return [
        DeterministicFinding(
            check_id="DET-STD-LEGACY",
            category="annex_ii_structure",
            severity="medium",
            title=f"Superseded Directive / Standard References Detected ({len(legacy_hits)})",
            detail=(
                f"Outdated regulatory/standard citations found: {'; '.join(legacy_hits[:6])}. "
                f"Update to current state-of-the-art EU MDR harmonized standards."
            ),
            source_files=sorted(legacy_files)[:8],
        )
    ]


def check_annex_ii_coverage(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Verify baseline presence of EU MDR Annex II & III technical documentation pillars."""
    findings: list[DeterministicFinding] = []
    for check_id, name, keywords in ANNEX_II_DOMAINS:
        if not any(any(kw in txt for kw in keywords) for txt in ctx.file_texts.values()):
            findings.append(
                DeterministicFinding(
                    check_id=check_id,
                    category="annex_ii_structure",
                    severity="high",
                    title=f"Missing Pillar: {name}",
                    detail=(
                        f"None of the {len(ctx.documents)} uploaded files contain a dedicated section or "
                        f"substantive coverage for {name}."
                    ),
                    source_files=[],
                )
            )
    return findings


def check_eu_mdr_markers(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Check EU MDR jurisdiction-specific deliverables (Rule 11, EUDAMED, PRRC, AFAP)."""
    findings: list[DeterministicFinding] = []
    for check_id, label, markers in EU_MDR_SPECIFIC_MARKERS:
        if not any(any(m in txt for m in markers) for txt in ctx.file_texts.values()):
            findings.append(
                DeterministicFinding(
                    check_id=check_id,
                    category="annex_ii_structure",
                    severity="high",
                    title=f"EU MDR Specific Element Absent: {label}",
                    detail=(
                        f"Not referenced across any of the {len(ctx.documents)} uploaded dossier files. "
                        f"Required prior to EU MDR 2017/745 Notified Body submission."
                    ),
                    source_files=[],
                )
            )
    return findings


def _extract_verification_tokens(raw_ref: str) -> list[str]:
    trace_ids = TRACE_ID_RE.findall(raw_ref)
    if trace_ids:
        return sorted(set(trace_ids))
    return [p.strip() for p in re.split(r"[,;/\n]+", raw_ref) if len(p.strip()) >= 3][:5]


def check_fmea_integrity(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Validate tabular ISO 14971 FMEA spreadsheets for unacceptable risks, blanks, and broken test refs."""
    findings: list[DeterministicFinding] = []
    for doc in ctx.documents:
        if doc.file_type not in {"xlsx", "csv"} or doc.filename not in ctx.raw_files:
            continue
        rows = parse_fmea_spreadsheet(doc.filename, ctx.raw_files[doc.filename])
        if not rows:
            continue
        ctx.fmea_rows.extend(rows)

        unacceptable = [r for r in rows if r.residual_acceptability == "Unacceptable"]
        missing_mit = [r for r in rows if not r.mitigation.strip()]
        missing_ver = [r for r in rows if not r.verification_ref.strip()]

        if unacceptable:
            ids = ", ".join(r.hazard_id for r in unacceptable[:8])
            findings.append(
                DeterministicFinding(
                    check_id="DET-FMEA-01",
                    category="fmea_integrity",
                    severity="high",
                    title=f"{len(unacceptable)} Unacceptable Residual Risk(s) in {doc.filename}",
                    detail=(
                        f"ISO 14971 / MDR GSPR 1-2 blocker: hazard(s) [{ids}] remain marked Unacceptable "
                        f"post-mitigation and require additional risk control or formal benefit-risk justification."
                    ),
                    source_files=[doc.filename],
                )
            )
        if missing_mit:
            ids = ", ".join(r.hazard_id for r in missing_mit[:8])
            findings.append(
                DeterministicFinding(
                    check_id="DET-FMEA-02",
                    category="fmea_integrity",
                    severity="high",
                    title=f"{len(missing_mit)} Hazard(s) Without Documented Risk Control in {doc.filename}",
                    detail=f"Blank mitigation cell found for hazard row(s): [{ids}].",
                    source_files=[doc.filename],
                )
            )
        if missing_ver:
            ids = ", ".join(r.hazard_id for r in missing_ver[:8])
            findings.append(
                DeterministicFinding(
                    check_id="DET-FMEA-03",
                    category="fmea_integrity",
                    severity="medium",
                    title=f"{len(missing_ver)} Risk Control(s) Missing Verification Reference in {doc.filename}",
                    detail=f"ISO 14971 Cl. 7.2 requires objective verification of effectiveness; blank for [{ids}].",
                    source_files=[doc.filename],
                )
            )

        if len(ctx.documents) >= 2:
            other_text = "\n".join(txt for fname, txt in ctx.file_texts.items() if fname != doc.filename)
            broken_refs: list[str] = []
            for r in rows:
                if not r.verification_ref.strip():
                    continue
                tokens = _extract_verification_tokens(r.verification_ref)
                missing_tokens = [
                    tok
                    for tok in tokens
                    if not re.search(rf"(?<![a-z0-9_-]){re.escape(tok.lower())}(?![a-z0-9_-])", other_text)
                ]
                if missing_tokens:
                    broken_refs.append(f"{r.hazard_id}->{','.join(missing_tokens)}")
            if broken_refs:
                findings.append(
                    DeterministicFinding(
                        check_id="DET-FMEA-04",
                        category="fmea_integrity",
                        severity="medium",
                        title=f"{len(broken_refs)} FMEA Verification Reference(s) Not Found in Other Dossier Files",
                        detail=(
                            f"Verification reference(s) cited in {doc.filename} could not be located in any "
                            f"other uploaded document: {', '.join(broken_refs[:8])}. Provide the linked V&V "
                            f"protocol/report per ISO 14971 Cl. 7.2."
                        ),
                        source_files=[doc.filename],
                    )
                )
    return findings


def check_soup_and_cves(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Cross-check dependency manifests against technical prose for SOUP documentation, pinning, and OSV CVEs."""
    findings: list[DeterministicFinding] = []
    non_dep_text = "\n".join(
        ctx.file_texts[d.filename] for d in ctx.documents if d.file_type != "dependency"
    )
    osv_targets: list[tuple[str, str, str]] = []
    manifest_files: list[str] = []

    for doc in ctx.documents:
        if doc.file_type != "dependency" or doc.filename not in ctx.raw_files:
            continue
        specs = extract_dependency_specs_from_manifest(doc.filename, ctx.raw_files[doc.filename])
        if not specs:
            continue
        manifest_files.append(doc.filename)
        undocumented: list[str] = []
        unpinned: list[str] = []
        eco = manifest_osv_ecosystem(doc.filename)

        for name, ver, pinned in specs:
            pattern = r"[-_]".join(re.escape(part) for part in re.split(r"[-_]+", name.lower()))
            if not re.search(rf"(?<![a-z0-9_-]){pattern}(?![a-z0-9_-])", non_dep_text):
                undocumented.append(name)
            if not pinned:
                unpinned.append(f"{name}{ver}" if ver else name)
            elif eco and ver:
                osv_targets.append((eco, name, ver))

        if undocumented:
            sample = ", ".join(undocumented[:12])
            more = f" (+{len(undocumented) - 12} more)" if len(undocumented) > 12 else ""
            findings.append(
                DeterministicFinding(
                    check_id="DET-SOUP-01",
                    category="soup_tracking",
                    severity="high",
                    title=f"{len(undocumented)}/{len(specs)} Third-Party Packages Undocumented as SOUP",
                    detail=(
                        f"Packages declared in {doc.filename} do not appear in any technical "
                        f"documentation file: {sample}{more}. IEC 62304 Cl. 5.3.3 / GSPR 17.2 requires "
                        f"a complete SOUP inventory with version & anomaly review."
                    ),
                    source_files=[doc.filename],
                )
            )
        if unpinned:
            sample = ", ".join(unpinned[:12])
            more = f" (+{len(unpinned) - 12} more)" if len(unpinned) > 12 else ""
            findings.append(
                DeterministicFinding(
                    check_id="DET-SOUP-02",
                    category="soup_tracking",
                    severity="medium",
                    title=f"{len(unpinned)}/{len(specs)} SOUP Dependencies Lack Exact Version Pinning",
                    detail=(
                        f"Unpinned dependencies in {doc.filename}: {sample}{more}. "
                        f"IEC 62304 Cl. 5.3.3 / Cl. 8.1.2 requires exact SOUP version identification "
                        f"for reproducible builds and anomaly tracking."
                    ),
                    source_files=[doc.filename],
                )
            )

    if ctx.check_cves and osv_targets:
        findings.append(_run_osv_scan(osv_targets, manifest_files, ctx.osv_query_fn))
    return findings


def _run_osv_scan(
    osv_targets: list[tuple[str, str, str]],
    manifest_files: list[str],
    osv_query_fn: Optional[OSVQueryFn],
) -> DeterministicFinding:
    query_fn = osv_query_fn or query_osv_vulnerabilities
    try:
        vulns = query_fn(osv_targets)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return DeterministicFinding(
            check_id="DET-SOUP-CVE-ERR",
            category="soup_tracking",
            severity="info",
            title="OSV.dev Vulnerability Scan Skipped (Network Unavailable)",
            detail=f"Could not query OSV.dev for {len(osv_targets)} pinned package(s): {exc}",
            source_files=manifest_files,
        )
    if vulns:
        formatted = [f"{name}=={ver} ({', '.join(ids[:3])})" for name, ver, ids in vulns[:10]]
        return DeterministicFinding(
            check_id="DET-SOUP-CVE",
            category="soup_tracking",
            severity="high",
            title=f"{len(vulns)} Pinned SOUP Package(s) Have Known OSV Vulnerabilities",
            detail=(
                f"Known security advisories detected via OSV.dev: {'; '.join(formatted)}. "
                f"Document vulnerability disposition/patching per GSPR 17.4 & MDCG 2019-16."
            ),
            source_files=manifest_files,
        )
    return DeterministicFinding(
        check_id="DET-SOUP-CVE-OK",
        category="soup_tracking",
        severity="info",
        title=f"OSV Vulnerability Scan Clean ({len(osv_targets)} Pinned SOUP Packages)",
        detail="Zero known OSV.dev advisories found for pinned manifest dependencies.",
        source_files=manifest_files,
    )


def check_id_traceability(ctx: DeterministicContext) -> list[DeterministicFinding]:
    """Check whether engineering IDs (HAZ-/SRS-/TEST-) link across multiple dossier documents."""
    if len(ctx.documents) < 2:
        return []
    id_to_files: dict[str, set[str]] = defaultdict(set)
    for doc in ctx.documents:
        for match in TRACE_ID_RE.findall(ctx.file_raw_texts[doc.filename]):
            id_to_files[match.upper()].add(doc.filename)

    if not id_to_files:
        return [
            DeterministicFinding(
                check_id="DET-TRACE-00",
                category="id_traceability",
                severity="info",
                title="No Standardized Traceability IDs (HAZ-/SRS-/TEST-) Detected",
                detail=(
                    "Uploaded files do not use explicit machine-traceable IDs across documents "
                    "(common in pre-submission narratives or summary PDFs). Full EU MDR Annex II files "
                    "benefit from explicit V-model IDs linking hazards, requirements, and verification tests."
                ),
                source_files=[],
            )
        ]

    orphans = sorted(k for k, fset in id_to_files.items() if len(fset) == 1)
    traced = sorted(k for k, fset in id_to_files.items() if len(fset) >= 2)
    if not orphans:
        return []
    return [
        DeterministicFinding(
            check_id="DET-TRACE-01",
            category="id_traceability",
            severity="info" if traced else "medium",
            title=f"Cross-Document ID Traceability: {len(traced)} linked, {len(orphans)} single-file IDs",
            detail=(
                f"Detected {len(id_to_files)} structured requirement/hazard/test IDs. "
                f"Single-document (untraced) sample: {', '.join(orphans[:10])}."
            ),
            source_files=sorted({next(iter(id_to_files[o])) for o in orphans[:5]}),
        )
    ]


# Open/Closed check registry: add new deterministic gates without editing the runner
DEFAULT_CHECKS: tuple[CheckFn, ...] = (
    check_scanned_pages,
    check_draft_markers,
    check_legacy_standards,
    check_annex_ii_coverage,
    check_eu_mdr_markers,
    check_fmea_integrity,
    check_soup_and_cves,
    check_id_traceability,
)
