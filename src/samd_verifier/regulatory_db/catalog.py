from __future__ import annotations

import re
from typing import Any

ROMAN_RE = r"(?:XVIII|XVII|XVI|XV|XIV|XIII|XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)"
ARTICLE_REF_RE = re.compile(r"\bArticle\s+(\d+)(?:\((\d+)\))?", re.IGNORECASE)
ANNEX_REF_RE = re.compile(rf"\bAnnex\s+({ROMAN_RE})\b", re.IGNORECASE)

MDCG_METADATA: dict[str, dict[str, Any]] = {
    "mdcg_2019_11": {
        "title": "MDCG 2019-11 Rev. 1 — Qualification and Classification of Software (MDSW) under MDR & IVDR",
        "short_title": "MDCG 2019-11",
        "interprets": ["mdr_art_2", "mdr_art_51", "mdr_annex_viii", "mdr_annex_viii_rule_11"],
    },
    "mdcg_2019_16_cybersecurity": {
        "title": "MDCG 2019-16 Rev. 1 — Guidance on Cybersecurity for Medical Devices",
        "short_title": "MDCG 2019-16",
        "interprets": ["mdr_annex_i", "mdr_gspr_17_2", "mdr_gspr_17_4", "mdr_gspr_14_2"],
    },
    "mdcg_2020_1": {
        "title": "MDCG 2020-1 — Clinical Evaluation (MDR) / Performance Evaluation (IVDR) of Medical Device Software",
        "short_title": "MDCG 2020-1",
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    "mdcg_2020_3": {
        "title": "MDCG 2020-3 Rev. 1 — Guidance on Significant Changes Regarding Transitional Provisions (Art. 120)",
        "short_title": "MDCG 2020-3",
        "interprets": ["mdr_art_120"],
    },
    "mdcg_2021_24": {
        "title": "MDCG 2021-24 — Guidance on Classification of Medical Devices (Annex VIII)",
        "short_title": "MDCG 2021-24",
        "interprets": ["mdr_art_51", "mdr_annex_viii", "mdr_annex_viii_rule_11"],
    },
    "mdcg_2018_1_udi_di": {
        "title": "MDCG 2018-1 Rev. 4 — Guidance on Basic UDI-DI and Changes to UDI-DI",
        "short_title": "MDCG 2018-1",
        "interprets": ["mdr_art_27", "mdr_annex_vi"],
    },
    "mdcg_2020_5": {
        "title": "MDCG 2020-5 — Clinical Evaluation — Equivalence: A Guide for Manufacturers and Notified Bodies",
        "short_title": "MDCG 2020-5",
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    "mdcg_2025_6": {
        "title": "MDCG 2025-6 (AIB 2025-1) — FAQ on Interplay between EU MDR/IVDR and EU AI Act",
        "short_title": "MDCG 2025-6",
        "interprets": ["mdr_art_51", "mdr_annex_ii", "mdr_annex_viii_rule_11", "ai_act_art_6", "ai_act_art_11"],
    },
}

# Structured public regulatory references for key EU guidance / implementing regulations
# not bundled as local PDFs (automatically superseded if a matching PDF is added to data/regulations/mdcg/).
SUPPLEMENTAL_EU_REFERENCES: list[dict[str, Any]] = [
    {
        "id": "guidance_mdcg_2020_5",
        "doc_type": "guidance",
        "source_doc": "MDCG 2020-5",
        "number": "MDCG 2020-5",
        "title": "MDCG 2020-5 — Clinical Evaluation — Equivalence: A Guide for Manufacturers and Notified Bodies",
        "breadcrumb": "MDCG Guidance > MDCG 2020-5",
        "text": (
            "Official MDCG guidance on demonstrating clinical, technical, and biological equivalence under EU MDR "
            "Article 61 and Annex XIV Section 3. Requires side-by-side justification that any differences between "
            "the subject device and equivalent device have no clinically significant impact on safety or performance, "
            "along with sufficient contractual/technical access to data for the claimed equivalent device "
            "(critical when relying on predecessor, predicate, or open-source software clinical data)."
        ),
        "interprets": ["mdr_art_61", "mdr_annex_xiv"],
    },
    {
        "id": "guidance_mdcg_2025_6",
        "doc_type": "guidance",
        "source_doc": "MDCG 2025-6",
        "number": "MDCG 2025-6",
        "title": "MDCG 2025-6 (AIB 2025-1) — FAQ on Interplay between EU MDR/IVDR and EU AI Act",
        "breadcrumb": "MDCG Guidance > MDCG 2025-6",
        "text": (
            "Joint MDCG / EU AI Board FAQ clarifying dual compliance for Medical Device Artificial Intelligence (MDAI). "
            "AI-enabled medical devices requiring third-party Notified Body conformity assessment under MDR (typically "
            "Class IIa, IIb, III under Rule 11) qualify as High-Risk AI Systems under AI Act Article 6(1). "
            "Manufacturers integrate AI Act requirements—data governance (Art. 10), Annex IV technical documentation "
            "(Art. 11), automatic logging (Art. 12), transparency (Art. 13), human oversight (Art. 14), and accuracy, "
            "robustness & cybersecurity (Art. 15)—directly into their single MDR Annex II/III technical file and ISO 13485 QMS."
        ),
        "interprets": [
            "mdr_art_51",
            "mdr_annex_ii",
            "mdr_annex_viii_rule_11",
            "ai_act_art_6",
            "ai_act_art_10",
            "ai_act_art_11",
            "ai_act_art_14",
            "ai_act_art_15",
        ],
    },
    {
        "id": "eu_reg_2021_2226",
        "doc_type": "implementing_reg",
        "source_doc": "Reg. (EU) 2021/2226",
        "number": "Reg. (EU) 2021/2226",
        "title": "Commission Implementing Regulation (EU) 2021/2226 — Electronic Instructions for Use (eIFU)",
        "breadcrumb": "EU Implementing Regulations > Reg. (EU) 2021/2226 (eIFU)",
        "text": (
            "EU implementing regulation establishing conditions under which Instructions for Use (IFU) may be "
            "provided in electronic form (eIFU) rather than paper under EU MDR 2017/745 Annex I GSPR 23.1(f). "
            "Covers eligibility (including software covered by MDR where eIFU is provided through the software itself), "
            "documented risk assessment of electronic delivery, website availability & version retention, "
            "paper-copy request procedure within 7 calendar days, and applicable EU Member State language requirements."
        ),
        "interprets": ["mdr_gspr_23_1", "mdr_gspr_23_4"],
    },
]

# Original, non-verbatim objective-evidence checklists for key SaMD harmonized standards.
STANDARD_CHECKLISTS: list[dict[str, Any]] = [
    {
        "id": "std_iso_14971_cl_4_7",
        "source_doc": "ISO 14971:2019 (Checklist)",
        "number": "ISO 14971:2019 Cl. 4–7",
        "title": "ISO 14971:2019 Clauses 4–7 — Risk Management Process, Hazard Analysis & Risk Control Hierarchy",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify documented Risk Management Plan (Cl. 4.4), "
            "intended use & foreseeable misuse identification (Cl. 5.2–5.4), hazard & hazardous situation estimation (Cl. 5.5), "
            "risk control option analysis following priority order (inherently safe design -> protective measures/alarms -> "
            "information for safety & training, Cl. 7.1), objective verification of control implementation & effectiveness (Cl. 7.2), "
            "and EU MDR Annex ZA alignment requiring 'As Far As Possible' (AFAP) risk reduction rather than ALARP."
        ),
        "supports": ["mdr_gspr_1", "mdr_gspr_2", "mdr_gspr_3", "mdr_gspr_4"],
    },
    {
        "id": "std_iso_14971_cl_8_10",
        "source_doc": "ISO 14971:2019 (Checklist)",
        "number": "ISO 14971:2019 Cl. 8–10",
        "title": "ISO 14971:2019 Clauses 8–10 — Overall Residual Risk, Benefit-Risk & Production/Post-Production",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify overall residual risk acceptability evaluation "
            "with documented benefit-risk rationale (Cl. 8), formal Risk Management Report approved prior to release (Cl. 9), "
            "and active feedback loop from production/post-market surveillance complaints and vigilance back into the risk file (Cl. 10)."
        ),
        "supports": ["mdr_gspr_1", "mdr_gspr_3", "mdr_gspr_8", "mdr_art_83"],
    },
    {
        "id": "std_iec_62304_cl_4_5",
        "source_doc": "IEC 62304:2006+A1:2015 (Checklist)",
        "number": "IEC 62304 Cl. 4.3 & 5",
        "title": "IEC 62304 Clauses 4.3 & 5 — Software Safety Classification (A/B/C), Architecture, SOUP & V&V",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify Software Safety Classification (Class A, B, or C) "
            "based on worst-case harm before external mitigations (Cl. 4.3), Software Development Plan (Cl. 5.1), Software "
            "Requirements Specification (Cl. 5.2), Software Architecture with segregated software items & complete SOUP inventory "
            "including versions and anomaly review (Cl. 5.3), detailed design for Class B/C (Cl. 5.4), and documented unit, "
            "integration, and system verification test protocols/reports with traceability to requirements (Cl. 5.5–5.7)."
        ),
        "supports": ["mdr_gspr_17_1", "mdr_gspr_17_2", "mdr_annex_ii_sec_3"],
    },
    {
        "id": "std_iec_62304_cl_6_9",
        "source_doc": "IEC 62304:2006+A1:2015 (Checklist)",
        "number": "IEC 62304 Cl. 6–9",
        "title": "IEC 62304 Clauses 6–9 — Software Maintenance, Risk Management, Configuration & Problem Resolution",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify Software Maintenance Plan for patches/OS updates (Cl. 6), "
            "SOUP failure-mode risk analysis (Cl. 7.1), configuration & release management linking builds to source control (Cl. 8), "
            "and formal Problem Resolution / anomaly disposition process prior to software release (Cl. 9)."
        ),
        "supports": ["mdr_gspr_17_1", "mdr_gspr_17_4", "mdr_art_83"],
    },
    {
        "id": "std_iec_62366_1",
        "source_doc": "IEC 62366-1:2015+A1:2020 (Checklist)",
        "number": "IEC 62366-1 Cl. 5",
        "title": "IEC 62366-1 Clause 5 — Usability Engineering File, Use Specification, Formative & Summative Validation",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify documented Use Specification (intended users, "
            "patient profiles, use environment, Cl. 5.1), identification of hazard-related use scenarios & use errors linked to "
            "ISO 14971 (Cl. 5.2–5.5), User Interface Specification & Formative Evaluation records (Cl. 5.6–5.8), and Summative "
            "Usability Validation protocol & report on final UI with representative users and residual use-error analysis (Cl. 5.9)."
        ),
        "supports": ["mdr_gspr_5", "mdr_gspr_8", "mdr_gspr_23_4"],
    },
    {
        "id": "std_iso_13485_cl_7_3",
        "source_doc": "ISO 13485:2016 (Checklist)",
        "number": "ISO 13485:2016 Cl. 7.3 & 8.2",
        "title": "ISO 13485:2016 Clauses 7.3 & 8.2 — Design & Development Controls, Traceability & Post-Market Feedback",
        "text": (
            "Original RA objective-evidence checklist (non-verbatim): Verify QMS Design & Development File (DHF) linking "
            "Design Inputs, Design Outputs, Design Reviews, Verification, Validation, Design Transfer, and Design Changes (Cl. 7.3), "
            "plus documented Complaint Handling, Regulatory Reporting, and CAPA effectiveness verification (Cl. 8.2 & 8.5)."
        ),
        "supports": ["mdr_art_10", "mdr_art_83", "mdr_annex_ii_sec_3"],
    },
]
