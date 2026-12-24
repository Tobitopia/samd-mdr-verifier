from __future__ import annotations

import re
from dataclasses import dataclass

from samd_verifier.ingestion import extract_dependencies_from_manifest
from samd_verifier.models import ParsedDocument


@dataclass(frozen=True)
class SaMDRequirementSpec:
    """Canonical EU MDR SaMD pre-audit requirement anchored in SQLite statutory & deterministic gate IDs."""

    requirement_id: str
    title: str
    category: str
    statutory_node_ids: tuple[str, ...]
    mdr_display_refs: tuple[str, ...]
    dossier_search_query: str
    audit_focus: str
    deterministic_gate_ids: tuple[str, ...] = ()


SAMD_EU_MDR_REQUIREMENTS: list[SaMDRequirementSpec] = [
    SaMDRequirementSpec(
        requirement_id="SAMD-01",
        title="Intended Purpose, Indications & Contraindications",
        category="Annex II §1 — Device Baseline",
        statutory_node_ids=("mdr_art_2_12", "mdr_annex_ii_sec_1"),
        mdr_display_refs=("Article 2(12)", "Annex II §1"),
        dossier_search_query="indications for use intended purpose patient population intended user contraindications clinical indication",
        audit_focus=(
            "Check if the dossier clearly defines intended purpose, target patient population, intended users, "
            "clinical indications, and contraindications per MDR Art. 2(12) & Annex II §1. Note if framed only "
            "as US FDA Indications for Use without EU MDR intended purpose / Basic UDI-DI / device variants."
        ),
        deterministic_gate_ids=("DET-ANX2-01",),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-02",
        title="SaMD Qualification & Classification Rationale (Rule 11)",
        category="Annex VIII — Classification",
        statutory_node_ids=("mdr_annex_viii_rule_11", "mdr_art_51", "guidance_mdcg_2019_11"),
        mdr_display_refs=("Annex VIII Rule 11", "Article 51", "MDCG 2019-11"),
        dossier_search_query="classification class II class IIa class IIb class III rule 11 software medical device CFR qualification",
        audit_focus=(
            "Verify whether an explicit EU MDR Annex VIII Rule 11 classification rationale (and MDCG 2019-11 "
            "qualification as MDSW) is documented. If ONLY US FDA classification (e.g. Class II / 21 CFR) appears "
            "with zero EU MDR Rule 11 / Annex VIII / Class IIa/IIb/III analysis, classify status as 'missing' "
            "(note that software driving or informing therapeutic decisions with potentially serious or "
            "life-threatening clinical impact is typically Class IIb or Class III under MDR Rule 11)."
        ),
        deterministic_gate_ids=("DET-EU-01",),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-03",
        title="General Safety, Performance & AFAP Risk Reduction",
        category="Annex I — Risk & Benefit-Risk",
        statutory_node_ids=("mdr_gspr_1", "mdr_gspr_2", "std_iso_14971_cl_8_10"),
        mdr_display_refs=("Annex I GSPR 1", "Annex I GSPR 2", "ISO 14971 Cl. 8–10"),
        dossier_search_query="risk reduction benefit risk acceptable residual risk safety performance ALARP AFAP ISO 14971",
        audit_focus=(
            "Evaluate whether overall safety, performance, and benefit-risk acceptability are demonstrated. "
            "Specifically check EU MDR GSPR 2 & ISO 14971 Annex ZA: risks must be reduced 'As Far As Possible' (AFAP) "
            "without economic trade-offs, rather than FDA/ISO 'As Low As Reasonably Practicable' (ALARP)."
        ),
        deterministic_gate_ids=("DET-FMEA-01", "DET-EU-04"),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-04",
        title="Risk Management System & Control Hierarchy",
        category="Annex I — Risk & Benefit-Risk",
        statutory_node_ids=("mdr_gspr_3", "mdr_gspr_4", "std_iso_14971_cl_4_7"),
        mdr_display_refs=("Annex I GSPR 3", "Annex I GSPR 4", "ISO 14971 Cl. 4–7"),
        dossier_search_query="risk analysis hazard mitigation risk control ISO 14971 severity harm design instructions",
        audit_focus=(
            "Check if a systematic lifecycle risk management file (hazard identification, estimation, control "
            "hierarchy: inherently safe design -> protective measures/alarms -> safety info) is evidenced per GSPR 3-4 & ISO 14971."
        ),
        deterministic_gate_ids=("DET-FMEA-01", "DET-FMEA-02", "DET-FMEA-03", "DET-FMEA-04", "DET-ANX2-05"),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-05",
        title="Usability Engineering & Use-Error Mitigation",
        category="Annex I — Human Factors",
        statutory_node_ids=("mdr_gspr_5", "mdr_gspr_8", "std_iec_62366_1"),
        mdr_display_refs=("Annex I GSPR 5", "Annex I GSPR 8", "IEC 62366-1 Cl. 5"),
        dossier_search_query="human factors usability IEC 62366 summative formative validation use error participants simulated use",
        audit_focus=(
            "Evaluate whether risks related to use error, ergonomic design, intended user profiles, and "
            "formative/summative usability validation are documented per GSPR 5, GSPR 8, and IEC 62366-1."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-06",
        title="Interoperability & Connected Device Compatibility",
        category="Annex I — Interoperability",
        statutory_node_ids=("mdr_gspr_14_2", "mdr_gspr_14_5"),
        mdr_display_refs=("Annex I GSPR 14.2", "Annex I GSPR 14.5"),
        dossier_search_query="interoperable interoperability bluetooth wireless connected device compatibility communication interface IEEE 11073 coexistence",
        audit_focus=(
            "Assess objective evidence that the SaMD safely interoperates with connected devices (e.g., external "
            "sensors, therapeutic/actuating hardware, wireless coexistence, communication interface validation, "
            "and loss-of-signal handling) per GSPR 14.2 & 14.5."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-07",
        title="Software Lifecycle, Architecture & V&V Evidence",
        category="Annex I — Software Lifecycle",
        statutory_node_ids=("mdr_gspr_17_1", "mdr_annex_ii_sec_3", "std_iec_62304_cl_4_5"),
        mdr_display_refs=("Annex I GSPR 17.1", "Annex II §3", "IEC 62304 Cl. 4.3 & 5"),
        dossier_search_query="IEC 62304 software verification validation unit test automated testing algorithm architecture SOUP quality assurance",
        audit_focus=(
            "Check for state-of-the-art software lifecycle documentation per GSPR 17.1 & IEC 62304: software safety "
            "classification (Class A/B/C), architecture, algorithm specification, unit/integration/system V&V, and SOUP management."
        ),
        deterministic_gate_ids=("DET-SOUP-01", "DET-SOUP-02", "DET-ANX2-03", "DET-TRACE-01"),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-08",
        title="Mobile Platform, Operating Environment & IT Requirements",
        category="Annex I — Software Lifecycle",
        statutory_node_ids=("mdr_gspr_17_2", "mdr_gspr_17_3", "std_iec_62304_cl_6_9"),
        mdr_display_refs=("Annex I GSPR 17.2", "Annex I GSPR 17.3", "IEC 62304 Cl. 6–9"),
        dossier_search_query="mobile platform operating system version host device hardware IT environment smartphone tablet wearable update",
        audit_focus=(
            "Verify whether operating environment and mobile platform constraints (supported OS versions, screen size, "
            "OS updates, battery/background execution, ambient mobile conditions) and minimum hardware/IT specs are "
            "defined per GSPR 17.2-17.3."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-09",
        title="Cybersecurity, Authentication & Vulnerability Management",
        category="Annex I — Cybersecurity",
        statutory_node_ids=("mdr_gspr_17_4", "guidance_mdcg_2019_16_cybersecurity", "ai_act_art_15"),
        mdr_display_refs=("Annex I GSPR 17.4", "MDCG 2019-16", "AI Act Art. 15 (if AI)"),
        dossier_search_query="cybersecurity threat modeling SBOM penetration testing unauthorized access encryption vulnerability",
        audit_focus=(
            "Evaluate cybersecurity controls against GSPR 17.4 & MDCG 2019-16: threat modeling, protection against "
            "unauthorized access, SBOM, penetration testing, minimum IT security requirements, and post-market vulnerability/patch plan. "
            "Where the SaMD incorporates AI/ML components qualifying as an AI system under EU AI Act (2024/1689), also assess "
            "AI Act Art. 15 accuracy, robustness, and cybersecurity obligations; otherwise note AI Act Art. 15 as conditional/N/A."
        ),
        deterministic_gate_ids=("DET-SOUP-CVE",),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-10",
        title="Labeling, Warnings & EU MDR Instructions for Use",
        category="Annex I — Information Supplied",
        statutory_node_ids=("mdr_gspr_23_1", "mdr_gspr_23_4", "mdr_art_7"),
        mdr_display_refs=("Annex I GSPR 23.1", "Annex I GSPR 23.4", "Article 7"),
        dossier_search_query="User Guide instructions for use labeling warnings contraindications training UDI symbols",
        audit_focus=(
            "Check whether labeling/IFU covers warnings, contraindications, residual risks, Article 7 claim "
            "truthfulness, and EU-specific elements (CE mark, EU Authorised Representative, Basic UDI-DI, multilingual eIFU per Reg. 2021/2226)."
        ),
        deterministic_gate_ids=("DET-ANX2-02", "DET-EU-02"),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-11",
        title="Clinical Evaluation & Software Clinical Performance",
        category="Chapter VI — Clinical Evaluation",
        statutory_node_ids=("mdr_art_61", "mdr_annex_xiv", "guidance_mdcg_2020_1"),
        mdr_display_refs=("Article 61", "Annex XIV", "MDCG 2020-1"),
        dossier_search_query="clinical evaluation clinical study observational trial clinical performance safety effectiveness adverse events outcome equivalence",
        audit_focus=(
            "Assess clinical evidence against MDR Article 61 & MDCG 2020-1's three pillars: Valid Clinical "
            "Association, Technical/Analytical Performance, and Clinical Performance. Note equivalence caveats "
            "(e.g., relying on observational or literature data from a predecessor, open-source, or predicate device "
            "rather than the marketed software under MDR Annex XIV/MDCG 2020-5) and missing formal EU CER."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-12",
        title="Post-Market Surveillance (PMS), PMCF & PSUR",
        category="Annex III — Post-Market",
        statutory_node_ids=("mdr_art_83", "mdr_art_86", "mdr_annex_iii", "std_iso_13485_cl_7_3"),
        mdr_display_refs=("Article 83", "Article 86", "Annex III", "ISO 13485 Cl. 8.2"),
        dossier_search_query="post-market surveillance PMS PMCF PSUR complaint handling vigilance adverse events post-market monitoring",
        audit_focus=(
            "Check for EU MDR Annex III PMS Plan, Periodic Safety Update Report (PSUR per Art. 86 for Class IIa/IIb/III), "
            "and Post-Market Clinical Follow-up (PMCF) plan/justification. If ONLY general US complaint/beta monitoring "
            "is mentioned with zero EU PMS/PSUR/PMCF deliverables, classify as 'missing' or 'partial_gap' accordingly."
        ),
        deterministic_gate_ids=("DET-ANX3-01",),
    ),
]


# Conditional EU AI Act (2024/1689) High-Risk MDAI requirements activated only when AI/ML is detected
SAMD_EU_AI_ACT_REQUIREMENTS: list[SaMDRequirementSpec] = [
    SaMDRequirementSpec(
        requirement_id="SAMD-AI-01",
        title="AI Data Governance, Datasets & Bias Mitigation",
        category="EU AI Act — High-Risk MDAI",
        statutory_node_ids=("ai_act_art_10", "guidance_mdcg_2025_6"),
        mdr_display_refs=("EU AI Act Art. 10", "MDCG 2025-6"),
        dossier_search_query="training dataset validation dataset test dataset data governance bias demographic representativeness labeling",
        audit_focus=(
            "Assess AI Act Article 10 & MDCG 2025-6 data governance for AI-enabled SaMD: separation of training, "
            "validation, and independent test datasets, clinical representativeness across target subgroups, "
            "annotation/ground-truth quality controls, and documented bias examination and mitigation."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-AI-02",
        title="High-Risk AI Technical Documentation, Logging & Change Control",
        category="EU AI Act — High-Risk MDAI",
        statutory_node_ids=("ai_act_art_11", "ai_act_art_12", "ai_act_annex_iv", "guidance_mdcg_2025_6"),
        mdr_display_refs=("EU AI Act Art. 11", "EU AI Act Art. 12", "AI Act Annex IV", "MDCG 2025-6"),
        dossier_search_query="model architecture hyperparameter locked adaptive continuous learning change protocol audit log traceability version",
        audit_focus=(
            "Verify integrated MDR Annex II + AI Act Annex IV technical documentation (Art. 11) and automatic "
            "event logging (Art. 12): model architecture and version lineage, locked vs. adaptive learning scope "
            "and predetermined change control protocol, performance metrics, and runtime traceability logs."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-AI-03",
        title="AI Transparency, Explainability & Human Oversight",
        category="EU AI Act — High-Risk MDAI",
        statutory_node_ids=("ai_act_art_13", "ai_act_art_14", "guidance_mdcg_2025_6"),
        mdr_display_refs=("EU AI Act Art. 13", "EU AI Act Art. 14", "MDCG 2025-6"),
        dossier_search_query="human oversight automation bias clinician override explainability confidence score uncertainty limitations IFU",
        audit_focus=(
            "Check AI Act Articles 13–14 & MDCG 2025-6 transparency and human oversight obligations: clear disclosure "
            "of model limitations, accuracy across subgroups, confidence/uncertainty outputs, safeguards against "
            "automation bias, and clinician ability to interpret, override, or stop AI-assisted outputs."
        ),
    ),
]


AI_ML_DEPENDENCY_PACKAGES: frozenset[str] = frozenset(
    {
        "torch",
        "pytorch",
        "tensorflow",
        "keras",
        "scikit-learn",
        "sklearn",
        "onnx",
        "onnxruntime",
        "xgboost",
        "lightgbm",
        "catboost",
        "transformers",
        "diffusers",
        "ultralytics",
        "timm",
        "jax",
        "openai",
        "anthropic",
        "langchain",
        "mlflow",
    }
)

AI_ML_PROSE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("machine learning", re.compile(r"\bmachine\s+learning\b", re.IGNORECASE)),
    ("deep learning", re.compile(r"\bdeep\s+learning\b", re.IGNORECASE)),
    ("neural network", re.compile(r"\bneural\s+network(?:s)?\b", re.IGNORECASE)),
    ("training dataset", re.compile(r"\btraining\s+(?:data|dataset|cohort)\b", re.IGNORECASE)),
    ("large language model", re.compile(r"\blarge\s+language\s+model(?:s)?\b", re.IGNORECASE)),
    ("ai/ml model", re.compile(r"\b(?:ai|ml)\s+model(?:s)?\b", re.IGNORECASE)),
    ("mdai", re.compile(r"\bmdai\b", re.IGNORECASE)),
    ("gradient boosting / random forest", re.compile(r"\b(?:random\s+forest|gradient\s+boost(?:ing|ed)|convolutional\s+neural)\b", re.IGNORECASE)),
)


def detect_ai_ml_indicators(
    documents: list[ParsedDocument],
    raw_files: dict[str, bytes],
) -> list[str]:
    """Detect objective AI/ML indicators in dependency manifests or dossier prose.

    Triggers on any recognized ML/AI library in a dependency manifest OR >= 2 distinct
    AI/ML prose indicators across the dossier so incidental boilerplate mentions do not false-trigger.
    """
    indicators: list[str] = []

    for doc in documents:
        if doc.file_type == "dependency" and doc.filename in raw_files:
            for pkg in extract_dependencies_from_manifest(doc.filename, raw_files[doc.filename]):
                norm = pkg.lower().replace("_", "-")
                if norm in AI_ML_DEPENDENCY_PACKAGES or pkg.lower() in AI_ML_DEPENDENCY_PACKAGES:
                    indicators.append(f"ML dependency: {pkg} ({doc.filename})")

    full_prose = "\n".join(
        p.text for doc in documents if doc.file_type != "dependency" for p in doc.pages
    )
    prose_hits: list[str] = []
    for label, pattern in AI_ML_PROSE_PATTERNS:
        if pattern.search(full_prose):
            prose_hits.append(f"Prose indicator: {label}")

    if indicators or len(prose_hits) >= 2:
        indicators.extend(prose_hits)

    return indicators


def select_requirements_for_dossier(
    documents: list[ParsedDocument],
    raw_files: dict[str, bytes],
) -> tuple[list[SaMDRequirementSpec], list[str]]:
    """Return applicable EU MDR requirements plus conditional EU AI Act requirements when AI/ML is detected."""
    ai_indicators = detect_ai_ml_indicators(documents, raw_files)
    specs = list(SAMD_EU_MDR_REQUIREMENTS)
    if ai_indicators:
        specs.extend(SAMD_EU_AI_ACT_REQUIREMENTS)
    return specs, ai_indicators
