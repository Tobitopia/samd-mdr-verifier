from __future__ import annotations

import re

# Core EU MDR Annex II & III technical documentation pillars for SaMD
ANNEX_II_DOMAINS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "DET-ANX2-01",
        "Annex II §1 — Device Description, Intended Purpose & Classification",
        ("intended purpose", "indications for use", "device description", "functionality narrative"),
    ),
    (
        "DET-ANX2-02",
        "Annex II §2 — Information Supplied by Manufacturer (IFU & Labeling)",
        ("instructions for use", "user guide", "labeling", "contraindications", "warnings"),
    ),
    (
        "DET-ANX2-03",
        "Annex II §3 — Software Design, Architecture & Algorithm Specification",
        ("architecture", "algorithm", "software design", "software specification", "soup"),
    ),
    (
        "DET-ANX2-04",
        "Annex II §4 — General Safety & Performance Requirements (GSPR) Checklist",
        ("gspr", "general safety and performance", "annex i", "harmonised standard", "harmonized standard"),
    ),
    (
        "DET-ANX2-05",
        "Annex II §5 — Benefit-Risk & Risk Management (ISO 14971)",
        ("risk analysis", "risk management", "fmea", "iso 14971", "hazard", "residual risk"),
    ),
    (
        "DET-ANX2-06",
        "Annex II §6 — Product Verification, Validation, Cybersecurity & Clinical Evidence",
        ("verification", "validation", "cybersecurity", "human factors", "clinical evaluation", "observational study"),
    ),
    (
        "DET-ANX3-01",
        "Annex III — EU Post-Market Surveillance (PMS), PMCF & PSUR",
        ("post-market surveillance", "pms plan", "pmcf", "psur", "periodic safety update"),
    ),
)

# EU MDR statutory terms often missing when migrating a US FDA submission to EU CE Marking
EU_MDR_SPECIFIC_MARKERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "DET-EU-01",
        "EU MDR Rule 11 / Annex VIII Software Classification",
        ("rule 11", "mdcg 2019-11", "annex viii", "class iia", "class iib", "class iii"),
    ),
    (
        "DET-EU-02",
        "EU Declaration of Conformity & Basic UDI-DI / EUDAMED",
        ("declaration of conformity", "basic udi-di", "eudamed", "srn", "single registration number"),
    ),
    (
        "DET-EU-03",
        "EU Person Responsible for Regulatory Compliance (PRRC — Art. 15) & Authorized Rep",
        ("prrc", "article 15", "authorised representative", "authorized representative", "ec rep"),
    ),
    (
        "DET-EU-04",
        "EU MDR Annex I GSPR Checklist & AFAP Risk Policy",
        ("gspr", "as far as possible", "afap", "2017/745"),
    ),
)

TRACE_ID_RE = re.compile(r"\b((?:HAZ|RISK|SRS|REQ|SW|SPEC|TEST|TC|VER|MIT)[-_]\d{2,5})\b")

DRAFT_MARKER_RE = re.compile(
    r"(?:\b(?:TBD|TBA|TODO|FIXME|PLACEHOLDER|DRAFT)\b|\[\s*(?:insert|tbd|todo|placeholder)[^\]]{0,60}\])"
)

LEGACY_STANDARD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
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
)
