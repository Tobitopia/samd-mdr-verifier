from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional

from samd_verifier.ingestion import (
    extract_dependency_specs_from_manifest,
    parse_fmea_spreadsheet,
)
from samd_verifier.models import DeterministicFinding, FMEARow, ParsedDocument


# Core EU MDR Annex II & III technical documentation pillars for SaMD
ANNEX_II_DOMAINS: list[dict[str, object]] = [
    {
        "id": "DET-ANX2-01",
        "name": "Annex II §1 — Device Description, Intended Purpose & Classification",
        "keywords": ["intended purpose", "indications for use", "device description", "functionality narrative"],
    },
    {
        "id": "DET-ANX2-02",
        "name": "Annex II §2 — Information Supplied by Manufacturer (IFU & Labeling)",
        "keywords": ["instructions for use", "user guide", "labeling", "contraindications", "warnings"],
    },
    {
        "id": "DET-ANX2-03",
        "name": "Annex II §3 — Software Design, Architecture & Algorithm Specification",
        "keywords": ["architecture", "algorithm", "software design", "software specification", "soup"],
    },
    {
        "id": "DET-ANX2-04",
        "name": "Annex II §4 — General Safety & Performance Requirements (GSPR) Checklist",
        "keywords": ["gspr", "general safety and performance", "annex i", "harmonised standard", "harmonized standard"],
    },
    {
        "id": "DET-ANX2-05",
        "name": "Annex II §5 — Benefit-Risk & Risk Management (ISO 14971)",
        "keywords": ["risk analysis", "risk management", "fmea", "iso 14971", "hazard", "residual risk"],
    },
    {
        "id": "DET-ANX2-06",
        "name": "Annex II §6 — Product Verification, Validation, Cybersecurity & Clinical Evidence",
        "keywords": ["verification", "validation", "cybersecurity", "human factors", "clinical evaluation", "observational study"],
    },
    {
        "id": "DET-ANX3-01",
        "name": "Annex III — EU Post-Market Surveillance (PMS), PMCF & PSUR",
        "keywords": ["post-market surveillance", "pms plan", "pmcf", "psur", "periodic safety update"],
    },
]

# EU MDR statutory terms often missing when migrating a US FDA submission to EU CE Marking
EU_MDR_SPECIFIC_MARKERS: list[tuple[str, str, list[str]]] = [
    (
        "DET-EU-01",
        "EU MDR Rule 11 / Annex VIII Software Classification",
        ["rule 11", "mdcg 2019-11", "annex viii", "class iia", "class iib", "class iii"],
    ),
    (
        "DET-EU-02",
        "EU Declaration of Conformity & Basic UDI-DI / EUDAMED",
        ["declaration of conformity", "basic udi-di", "eudamed", "srn", "single registration number"],
    ),
    (
        "DET-EU-03",
        "EU Person Responsible for Regulatory Compliance (PRRC — Art. 15) & Authorized Rep",
        ["prrc", "article 15", "authorised representative", "authorized representative", "ec rep"],
    ),
    (
        "DET-EU-04",
        "EU MDR Annex I GSPR Checklist & AFAP Risk Policy",
        ["gspr", "as far as possible", "afap", "2017/745"],
    ),
]

TRACE_ID_RE = re.compile(r"\b((?:HAZ|RISK|SRS|REQ|SW|SPEC|TEST|TC|VER|MIT)[-_]\d{2,5})\b")

# Unresolved placeholder / draft markers that should never remain in a Notified Body submission
DRAFT_MARKER_RE = re.compile(
    r"(?:\b(?:TBD|TBA|TODO|FIXME|PLACEHOLDER|DRAFT)\b|\[\s*(?:insert|tbd|todo|placeholder)[^\]]{0,60}\])"
)

# Superseded EU directives and outdated SaMD standards frequently left in legacy dossiers
LEGACY_STANDARD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("MDD 93/42/EEC (superseded by EU MDR 2017/745)", re.compile(r"\b93/42/EEC\b", re.IGNORECASE)),
    (
        "MEDDEV 2.7/1 (legacy guidance — align with MDR Annex XIV / MDCG 2020-1)",
        re.compile(r"\bMEDDEV\s*2\.7/1\b", re.IGNORECASE),
    ),
    (
        "ISO 14971:2000/2007/2012 (superseded by EN ISO 14971:2019+A11:2021)",
        re.compile(r"\bISO\s*14971:(?:2000|2007|2012)\b", re.IGNORECASE),
    ),
    (
        "IEC 62304:2006 without Amendment 1:2015",
        re.compile(r"\bIEC\s*62304:2006(?![^\n]{0,24}(?:A1|2015))\b", re.IGNORECASE),
    ),
]

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"


def _manifest_osv_ecosystem(filename: str) -> Optional[str]:
    lower = Path(filename).name.lower()
    if lower in {"requirements.txt", "pyproject.toml"}:
        return "PyPI"
    if lower == "package.json":
        return "npm"
    if lower == "package.resolved":
        return "SwiftURL"
    return None


def query_osv_vulnerabilities(
    packages: list[tuple[str, str, str]],
    timeout_s: float = 10.0,
) -> list[tuple[str, str, list[str]]]:
    """Query OSV.dev batch API for known CVEs on pinned (ecosystem, name, version) tuples."""
    if not packages:
        return []
    payload = {
        "queries": [
            {"package": {"name": name, "ecosystem": eco}, "version": version}
            for eco, name, version in packages
        ]
    }
    req = urllib.request.Request(
        OSV_BATCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "samd-mdr-verifier"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    vulnerable: list[tuple[str, str, list[str]]] = []
    for (_, name, version), res in zip(packages, body.get("results", [])):
        vulns = [str(v.get("id")) for v in res.get("vulns", []) if v.get("id")]
        if vulns:
            vulnerable.append((name, version, vulns))
    return vulnerable


def _extract_verification_tokens(raw_ref: str) -> list[str]:
    """Extract structured verification IDs (or a single non-trivial token) from an FMEA cell."""
    trace_ids = TRACE_ID_RE.findall(raw_ref)
    if trace_ids:
        return sorted(set(trace_ids))
    parts = [p.strip() for p in re.split(r"[,;/\n]+", raw_ref) if len(p.strip()) >= 3]
    return parts[:5]


def run_deterministic_checks(
    documents: list[ParsedDocument],
    raw_files: dict[str, bytes],
    *,
    check_cves: bool = False,
    osv_query_fn: Optional[Callable[[list[tuple[str, str, str]]], list[tuple[str, str, list[str]]]]] = None,
) -> tuple[list[DeterministicFinding], list[FMEARow]]:
    """Run 100% reproducible, zero-LLM compliance & integrity checks across a SaMD dossier."""
    findings: list[DeterministicFinding] = []
    all_fmea_rows: list[FMEARow] = []

    if not documents:
        return findings, all_fmea_rows

    # Build raw and lowercase full text per file
    file_raw_texts: dict[str, str] = {
        doc.filename: "\n".join(p.text for p in doc.pages) for doc in documents
    }
    file_texts: dict[str, str] = {fname: txt.lower() for fname, txt in file_raw_texts.items()}

    # 1. Document Quality: Scanned / unreadable PDF page check
    qual_idx = 0
    for doc in documents:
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

    # 1b. Document Quality: Draft / placeholder marker linter
    draft_hits: list[str] = []
    draft_files: list[str] = []
    for doc in documents:
        if doc.file_type == "dependency":
            continue
        matches = sorted(set(DRAFT_MARKER_RE.findall(file_raw_texts[doc.filename])))
        if matches:
            draft_files.append(doc.filename)
            draft_hits.append(f"{doc.filename} ({', '.join(matches[:4])})")
    if draft_hits:
        findings.append(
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
        )

    # 1c. Legacy / Superseded Standard & Directive Linter
    legacy_hits: list[str] = []
    legacy_files: set[str] = set()
    for doc in documents:
        if doc.file_type == "dependency":
            continue
        raw_txt = file_raw_texts[doc.filename]
        for label, pattern in LEGACY_STANDARD_PATTERNS:
            if pattern.search(raw_txt):
                legacy_files.add(doc.filename)
                legacy_hits.append(f"{doc.filename}: {label}")
    if legacy_hits:
        findings.append(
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
        )

    # 2. Annex II & III Structural Coverage
    for dom in ANNEX_II_DOMAINS:
        keywords: list[str] = dom["keywords"]  # type: ignore[assignment]
        matching_files = [
            fname for fname, txt in file_texts.items() if any(kw in txt for kw in keywords)
        ]
        if not matching_files:
            findings.append(
                DeterministicFinding(
                    check_id=str(dom["id"]),
                    category="annex_ii_structure",
                    severity="high",
                    title=f"Missing Pillar: {dom['name']}",
                    detail=(
                        f"None of the {len(documents)} uploaded files contain a dedicated section or "
                        f"substantive coverage for {dom['name']}."
                    ),
                    source_files=[],
                )
            )

    # 3. EU MDR Jurisdiction Readiness (catches US FDA -> EU MDR migration gaps immediately!)
    for check_id, label, markers in EU_MDR_SPECIFIC_MARKERS:
        hits = [fname for fname, txt in file_texts.items() if any(m in txt for m in markers)]
        if not hits:
            findings.append(
                DeterministicFinding(
                    check_id=check_id,
                    category="annex_ii_structure",
                    severity="high",
                    title=f"EU MDR Specific Element Absent: {label}",
                    detail=(
                        f"Not referenced across any of the {len(documents)} uploaded dossier files. "
                        f"Required prior to EU MDR 2017/745 Notified Body submission."
                    ),
                    source_files=[],
                )
            )

    # 4. Tabular ISO 14971 FMEA Integrity & Cross-File Verification Link Check
    for doc in documents:
        if doc.file_type in {"xlsx", "csv"} and doc.filename in raw_files:
            rows = parse_fmea_spreadsheet(doc.filename, raw_files[doc.filename])
            if not rows:
                continue
            all_fmea_rows.extend(rows)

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

            # DET-FMEA-04: Verify non-blank FMEA verification references exist in another dossier file
            if len(documents) >= 2:
                other_text = "\n".join(
                    txt for fname, txt in file_texts.items() if fname != doc.filename
                )
                broken_refs: list[str] = []
                for r in rows:
                    if not r.verification_ref.strip():
                        continue
                    tokens = _extract_verification_tokens(r.verification_ref)
                    if not tokens:
                        continue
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

    # 5. SOUP Dependency Diff, Version Pinning & Optional OSV CVE Check
    non_dep_text = "\n".join(
        file_texts[d.filename] for d in documents if d.file_type != "dependency"
    )
    osv_targets: list[tuple[str, str, str]] = []
    manifest_files: list[str] = []
    for doc in documents:
        if doc.file_type == "dependency" and doc.filename in raw_files:
            specs = extract_dependency_specs_from_manifest(doc.filename, raw_files[doc.filename])
            if not specs:
                continue
            manifest_files.append(doc.filename)
            pkgs = [name for name, _, _ in specs]
            undocumented: list[str] = []
            unpinned: list[str] = []
            eco = _manifest_osv_ecosystem(doc.filename)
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
                        title=f"{len(undocumented)}/{len(pkgs)} Third-Party Packages Undocumented as SOUP",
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
                        title=f"{len(unpinned)}/{len(pkgs)} SOUP Dependencies Lack Exact Version Pinning",
                        detail=(
                            f"Unpinned dependencies in {doc.filename}: {sample}{more}. "
                            f"IEC 62304 Cl. 5.3.3 / Cl. 8.1.2 requires exact SOUP version identification "
                            f"for reproducible builds and anomaly tracking."
                        ),
                        source_files=[doc.filename],
                    )
                )

    if check_cves and osv_targets:
        query_fn = osv_query_fn or query_osv_vulnerabilities
        try:
            vulns = query_fn(osv_targets)
            if vulns:
                formatted = [f"{name}=={ver} ({', '.join(ids[:3])})" for name, ver, ids in vulns[:10]]
                findings.append(
                    DeterministicFinding(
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
                )
            else:
                findings.append(
                    DeterministicFinding(
                        check_id="DET-SOUP-CVE-OK",
                        category="soup_tracking",
                        severity="info",
                        title=f"OSV Vulnerability Scan Clean ({len(osv_targets)} Pinned SOUP Packages)",
                        detail="Zero known OSV.dev advisories found for pinned manifest dependencies.",
                        source_files=manifest_files,
                    )
                )
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            findings.append(
                DeterministicFinding(
                    check_id="DET-SOUP-CVE-ERR",
                    category="soup_tracking",
                    severity="info",
                    title="OSV.dev Vulnerability Scan Skipped (Network Unavailable)",
                    detail=f"Could not query OSV.dev for {len(osv_targets)} pinned package(s): {exc}",
                    source_files=manifest_files,
                )
            )

    # 6. Cross-Document Engineering ID Traceability Check
    id_to_files: dict[str, set[str]] = defaultdict(set)
    for doc in documents:
        raw_text = file_raw_texts[doc.filename]
        for match in TRACE_ID_RE.findall(raw_text):
            id_to_files[match.upper()].add(doc.filename)

    if len(documents) >= 2 and id_to_files:
        orphans = sorted(k for k, fset in id_to_files.items() if len(fset) == 1)
        traced = sorted(k for k, fset in id_to_files.items() if len(fset) >= 2)
        if orphans:
            findings.append(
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
            )
    elif len(documents) >= 2 and not id_to_files:
        findings.append(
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
        )

    # Summary info check when zero issues found
    if not findings:
        findings.append(
            DeterministicFinding(
                check_id="DET-OK-01",
                category="annex_ii_structure",
                severity="info",
                title="All Deterministic Structural & Integrity Checks Passed",
                detail=f"Verified {len(documents)} documents ({sum(d.page_count for d in documents)} pages) with zero deterministic blockers.",
                source_files=[d.filename for d in documents],
            )
        )

    return findings, all_fmea_rows
