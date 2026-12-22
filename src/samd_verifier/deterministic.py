from __future__ import annotations

import re
from collections import defaultdict

from samd_verifier.ingestion import extract_dependencies_from_manifest, parse_fmea_spreadsheet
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


def run_deterministic_checks(
    documents: list[ParsedDocument],
    raw_files: dict[str, bytes],
) -> tuple[list[DeterministicFinding], list[FMEARow]]:
    """Run 100% reproducible, zero-LLM compliance & integrity checks across a SaMD dossier."""
    findings: list[DeterministicFinding] = []
    all_fmea_rows: list[FMEARow] = []

    if not documents:
        return findings, all_fmea_rows

    # Build lowercase full text per file
    file_texts: dict[str, str] = {
        doc.filename: "\n".join(p.text for p in doc.pages).lower() for doc in documents
    }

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

    # 4. Tabular ISO 14971 FMEA Integrity Check (for any uploaded .xlsx/.csv FMEA)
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

    # 5. SOUP Dependency Diff (if requirements.txt / pyproject.toml / package.json / Package.resolved is included)
    non_dep_text = "\n".join(
        file_texts[d.filename] for d in documents if d.file_type != "dependency"
    )
    for doc in documents:
        if doc.file_type == "dependency" and doc.filename in raw_files:
            pkgs = extract_dependencies_from_manifest(doc.filename, raw_files[doc.filename])
            if pkgs:
                undocumented: list[str] = []
                for p in pkgs:
                    # Match package names as whole tokens (allowing - / _ equivalence)
                    pattern = r"[-_]".join(re.escape(part) for part in re.split(r"[-_]+", p.lower()))
                    if not re.search(rf"(?<![a-z0-9_-]){pattern}(?![a-z0-9_-])", non_dep_text):
                        undocumented.append(p)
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

    # 6. Cross-Document Engineering ID Traceability Check
    id_to_files: dict[str, set[str]] = defaultdict(set)
    for doc in documents:
        raw_text = "\n".join(p.text for p in doc.pages)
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
