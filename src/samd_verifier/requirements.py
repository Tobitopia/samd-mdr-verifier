from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SaMDRequirementSpec:
    """Canonical EU MDR SaMD pre-audit requirement anchored directly in SQLite statutory IDs."""

    requirement_id: str
    title: str
    category: str
    statutory_node_ids: tuple[str, ...]
    mdr_display_refs: tuple[str, ...]
    dossier_search_query: str
    audit_focus: str


SAMD_EU_MDR_REQUIREMENTS: list[SaMDRequirementSpec] = [
    SaMDRequirementSpec(
        requirement_id="SAMD-01",
        title="Intended Purpose, Indications & Contraindications",
        category="Annex II §1 — Device Baseline",
        statutory_node_ids=("mdr_art_2_12", "mdr_annex_ii_sec_1"),
        mdr_display_refs=("Article 2(12)", "Annex II §1"),
        dossier_search_query="indications for use intended purpose patient population contraindications diabetes insulin",
        audit_focus=(
            "Check if the dossier clearly defines intended purpose, target patient population, intended users, "
            "clinical indications, and contraindications per MDR Art. 2(12) & Annex II §1. Note if framed only "
            "as US FDA Indications for Use without EU MDR intended purpose / Basic UDI-DI / device variants."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-02",
        title="SaMD Qualification & Classification Rationale (Rule 11)",
        category="Annex VIII — Classification",
        statutory_node_ids=("mdr_annex_viii_rule_11", "mdr_art_51", "guidance_mdcg_2019_11"),
        mdr_display_refs=("Annex VIII Rule 11", "Article 51", "MDCG 2019-11"),
        dossier_search_query="classification class II rule 11 software medical device qualification death irreversible deterioration",
        audit_focus=(
            "Verify whether an explicit EU MDR Annex VIII Rule 11 classification rationale (and MDCG 2019-11 "
            "qualification as MDSW) is documented. Note if only US FDA Class II / 510(k) classification is present "
            "(under MDR Rule 11, automated insulin dosing software impacting life-threatening hypoglycemia/hyperglycemia "
            "is typically Class IIb or Class III!)."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-03",
        title="General Safety, Performance & AFAP Risk Reduction",
        category="Annex I — Risk & Benefit-Risk",
        statutory_node_ids=("mdr_gspr_1", "mdr_gspr_2"),
        mdr_display_refs=("Annex I GSPR 1", "Annex I GSPR 2"),
        dossier_search_query="risk reduction benefit risk acceptable residual risk safety performance ALARP AFAP",
        audit_focus=(
            "Evaluate whether overall safety, performance, and benefit-risk acceptability are demonstrated. "
            "Specifically check EU MDR GSPR 2: risks must be reduced 'As Far As Possible' (AFAP) without economic "
            "trade-offs, rather than FDA/ISO 'As Low As Reasonably Practicable' (ALARP)."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-04",
        title="Risk Management System & Control Hierarchy",
        category="Annex I — Risk & Benefit-Risk",
        statutory_node_ids=("mdr_gspr_3", "mdr_gspr_4"),
        mdr_display_refs=("Annex I GSPR 3", "Annex I GSPR 4"),
        dossier_search_query="risk analysis hazard mitigation risk control inherently safe protective alarm severity probability",
        audit_focus=(
            "Check if a systematic lifecycle risk management file (hazard identification, estimation, control "
            "hierarchy: inherently safe design -> protective measures/alarms -> safety info) is evidenced. "
            "Flag if only a use-related risk analysis is present without full software/system hazard analysis."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-05",
        title="Usability Engineering & Use-Error Mitigation",
        category="Annex I — Human Factors",
        statutory_node_ids=("mdr_gspr_5", "mdr_gspr_8"),
        mdr_display_refs=("Annex I GSPR 5", "Annex I GSPR 8"),
        dossier_search_query="human factors usability use error training user interface ergonomic formative summative",
        audit_focus=(
            "Evaluate whether risks related to use error, ergonomic design, user knowledge/environment, and "
            "formative/summative usability validation are documented per GSPR 5 & GSPR 8."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-06",
        title="Interoperability & Connected Device Compatibility",
        category="Annex I — Interoperability",
        statutory_node_ids=("mdr_gspr_14_2", "mdr_gspr_14_5"),
        mdr_display_refs=("Annex I GSPR 14.2", "Annex I GSPR 14.5"),
        dossier_search_query="interoperable bluetooth wireless pump CGM iCGM ACE compatibility interface communication protocol",
        audit_focus=(
            "Assess objective evidence that the SaMD safely interoperates with connected devices (e.g., CGM, "
            "insulin pump, Bluetooth wireless coexistence, loss-of-signal handling) per GSPR 14.2 & 14.5."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-07",
        title="Software Lifecycle, Architecture & V&V Evidence",
        category="Annex I — Software Lifecycle",
        statutory_node_ids=("mdr_gspr_17_1", "mdr_annex_ii_sec_3"),
        mdr_display_refs=("Annex I GSPR 17.1", "Annex II §3"),
        dossier_search_query="software verification validation unit test algorithm architecture repeatability reliability QA quality assurance",
        audit_focus=(
            "Check for state-of-the-art software lifecycle documentation: architecture, algorithm specification, "
            "repeatability/reliability verification, unit/integration/system testing, and SOUP management."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-08",
        title="Mobile Platform, Operating Environment & IT Requirements",
        category="Annex I — Software Lifecycle",
        statutory_node_ids=("mdr_gspr_17_2", "mdr_gspr_17_3"),
        mdr_display_refs=("Annex I GSPR 17.2", "Annex I GSPR 17.3"),
        dossier_search_query="iOS mobile phone operating system smartphone hardware requirements screen battery network environment",
        audit_focus=(
            "Verify whether mobile platform constraints (screen size, OS updates, battery/background execution, "
            "ambient/mobile operating conditions) and minimum hardware/IT specs are explicitly defined per GSPR 17.2-17.3."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-09",
        title="Cybersecurity, Authentication & Vulnerability Management",
        category="Annex I — Cybersecurity",
        statutory_node_ids=("mdr_gspr_17_4", "guidance_mdcg_2019_16_cybersecurity"),
        mdr_display_refs=("Annex I GSPR 17.4", "MDCG 2019-16"),
        dossier_search_query="cybersecurity security threat model encryption authentication unauthorized access vulnerability patch SBOM",
        audit_focus=(
            "Evaluate cybersecurity controls against GSPR 17.4 & MDCG 2019-16: threat modeling, protection against "
            "unauthorized access, secure communication, minimum IT security requirements, and post-market patch/SBOM plan."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-10",
        title="Labeling, Warnings & EU MDR Instructions for Use",
        category="Annex I — Information Supplied",
        statutory_node_ids=("mdr_gspr_23_1", "mdr_gspr_23_4", "mdr_art_7"),
        mdr_display_refs=("Annex I GSPR 23.1", "Annex I GSPR 23.4", "Article 7"),
        dossier_search_query="instructions for use labeling warnings precautions residual risk contraindications UDI symbols manual",
        audit_focus=(
            "Check whether labeling/IFU covers warnings, contraindications, residual risks, Article 7 claim "
            "truthfulness, and EU-specific elements (CE mark, EU Authorised Representative, UDI, multilingual eIFU)."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-11",
        title="Clinical Evaluation & Software Clinical Performance",
        category="Chapter VI — Clinical Evaluation",
        statutory_node_ids=("mdr_art_61", "mdr_annex_xiv", "guidance_mdcg_2020_1"),
        mdr_display_refs=("Article 61", "Annex XIV", "MDCG 2020-1"),
        dossier_search_query="clinical study observational safety efficacy time in range hypoglycemia performance evaluation",
        audit_focus=(
            "Assess clinical evidence against MDR Article 61 & MDCG 2020-1's three pillars: Valid Clinical "
            "Association, Technical/Analytical Performance, and Clinical Performance. Note if an EU MDR CER "
            "(Clinical Evaluation Report per Annex XIV) and literature appraisal are still needed."
        ),
    ),
    SaMDRequirementSpec(
        requirement_id="SAMD-12",
        title="Post-Market Surveillance (PMS), PMCF & PSUR",
        category="Annex III — Post-Market",
        statutory_node_ids=("mdr_art_83", "mdr_art_86", "mdr_annex_iii"),
        mdr_display_refs=("Article 83", "Article 86", "Annex III"),
        dossier_search_query="post-market surveillance PMS PMCF PSUR complaint vigilance monitoring real world beta",
        audit_focus=(
            "Check for EU MDR Annex III PMS Plan, Periodic Safety Update Report (PSUR per Art. 86 for Class IIa/IIb/III), "
            "and Post-Market Clinical Follow-up (PMCF) plan/justification."
        ),
    ),
]
