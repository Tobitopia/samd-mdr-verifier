from __future__ import annotations

import io

import docx
import openpyxl

from samd_verifier.auditor import estimate_cost_usd, verify_quote_in_text
from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.export import export_docx_bytes, export_xlsx_bytes
from samd_verifier.ingestion import (
    DossierIndex,
    extract_dependencies_from_manifest,
    load_dossier_from_directory,
    normalize_residual_acceptability,
    parse_document_bytes,
    parse_fmea_spreadsheet,
)
from samd_verifier.mcp_server import (
    get_statutory_clause,
    run_dossier_deterministic_checks,
    search_dossier_pages,
    search_eu_mdr,
    verify_dossier_quote,
    verify_regulatory_citation,
)
from samd_verifier.models import AuditReport, CitationCheck, EvidenceQuote, RequirementEvaluation
from samd_verifier.regulatory_db import RegulatoryDB


def test_regulatory_db_has_eu_mdr_and_mdcg_without_dangling_edges() -> None:
    db = RegulatoryDB()
    stats = db.stats()
    assert stats["statute"] == 123
    assert stats["gspr"] >= 70
    assert stats["rule"] >= 20
    assert stats["guidance"] >= 100
    assert stats["ai_act"] >= 100
    assert stats["standard_checklist"] == 6
    assert stats["total_edges"] >= 900

    # Key SaMD, EU AI Act & Standards Checklist nodes exist
    assert db.get_node("mdr_art_2_12") is not None
    assert db.get_node("mdr_annex_viii_rule_11") is not None
    assert db.get_node("mdr_gspr_17_4") is not None
    assert db.get_node("guidance_mdcg_2019_11") is not None
    assert db.get_node("ai_act_art_6") is not None
    assert db.get_node("std_iec_62304_cl_4_5") is not None

    # Citation verification works across MDR, MDCG, AI Act & ISO/IEC checklists and rejects fabricated refs
    ok_art, title_art = db.verify_reference_id("Article 61")
    assert ok_art and "Clinical evaluation" in title_art

    ok_rule, _ = db.verify_reference_id("Annex VIII Rule 11")
    assert ok_rule

    ok_mdcg, _ = db.verify_reference_id("MDCG 2019-16")
    assert ok_mdcg

    ok_ai, _ = db.verify_reference_id("EU AI Act Article 15")
    assert ok_ai

    ok_iso, _ = db.verify_reference_id("ISO 14971:2019 Cl. 4")
    assert ok_iso

    ok_iec, _ = db.verify_reference_id("IEC 62304 Cl. 5")
    assert ok_iec

    ok_fake, _ = db.verify_reference_id("Article 999")
    assert not ok_fake


def test_fmea_unacceptable_regression_and_merged_cells() -> None:
    """Regression test: 'Unacceptable' MUST NEVER be normalized to 'Acceptable'."""
    assert normalize_residual_acceptability("Unacceptable") == "Unacceptable"
    assert normalize_residual_acceptability("Not acceptable") == "Unacceptable"
    assert normalize_residual_acceptability("Acceptable (AFAP)") == "Acceptable"
    assert normalize_residual_acceptability("") == "Unspecified"

    # Build a real .xlsx workbook with multi-row merged cells, blank mitigation, and an Unacceptable row
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Software FMEA"
    ws.append(["Hazard ID", "Failure Mode / Hazard", "Harm", "Risk Mitigation", "Verification", "Residual Risk"])
    ws.append(["HAZ-001", "Insulin overdose calculation", "Severe hypoglycemia", "Dose cap limit", "TC-01", "Acceptable"])
    ws.append(["HAZ-002", None, "Delayed bolus", "", "", "Unacceptable"])
    ws.merge_cells("B2:B3")  # multi-row merged hazard propagated downward to row 3
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    rows = parse_fmea_spreadsheet("risk_fmea.xlsx", xlsx_bytes)
    assert len(rows) == 2
    assert rows[0].hazard_id == "HAZ-001"
    assert rows[0].hazard == "Insulin overdose calculation"
    assert rows[0].residual_acceptability == "Acceptable"
    assert rows[1].hazard_id == "HAZ-002"
    assert rows[1].hazard == "Insulin overdose calculation"
    assert rows[1].residual_acceptability == "Unacceptable"
    # Must NOT fabricate default mitigation or verification
    assert rows[1].mitigation == ""
    assert rows[1].verification_ref == ""

    doc = parse_document_bytes("risk_fmea.xlsx", xlsx_bytes)
    findings, _ = run_deterministic_checks([doc], {"risk_fmea.xlsx": xlsx_bytes})
    ids = {f.check_id for f in findings}
    assert "DET-FMEA-01" in ids  # Unacceptable residual risk caught
    assert "DET-FMEA-02" in ids  # Missing mitigation caught
    assert "DET-FMEA-03" in ids  # Missing verification caught


def test_docx_table_and_paragraph_parsing() -> None:
    d = docx.Document()
    d.add_paragraph("Intended Purpose: Automated insulin dosing software for Type 1 diabetes.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.rows[0].cells[0].text = "Requirement ID"
    tbl.rows[0].cells[1].text = "Description"
    tbl.rows[1].cells[0].text = "SRS-001"
    tbl.rows[1].cells[1].text = "Enforce maximum basal rate safety limit."
    buf = io.BytesIO()
    d.save(buf)

    parsed = parse_document_bytes("srs.docx", buf.getvalue())
    assert parsed.file_type == "docx"
    assert "SRS-001" in parsed.pages[0].text
    assert "maximum basal rate" in parsed.pages[0].text


def test_soup_dependency_diff_detects_undocumented_packages() -> None:
    reqs = b"fastapi==0.115.0\nonnxruntime==1.19.0\n# comment\npydantic>=2.7\n"
    arch = b"Software architecture uses fastapi for REST APIs and pydantic for validation."
    docs = [
        parse_document_bytes("requirements.txt", reqs),
        parse_document_bytes("architecture.md", arch),
    ]
    pkgs = extract_dependencies_from_manifest("requirements.txt", reqs)
    assert pkgs == ["fastapi", "onnxruntime", "pydantic"]

    findings, _ = run_deterministic_checks(docs, {"requirements.txt": reqs, "architecture.md": arch})
    soup_findings = [f for f in findings if f.check_id == "DET-SOUP-01"]
    assert len(soup_findings) == 1
    assert "onnxruntime" in soup_findings[0].detail
    assert "fastapi" not in soup_findings[0].detail


def test_programmatic_quote_verification() -> None:
    page_text = (
        "Tidepool Loop is an automated insulin dosing (AID) software application intended for "
        "the management of type 1 diabetes mellitus in persons 6 years of age and older."
    )
    ok, ratio = verify_quote_in_text(
        "automated insulin dosing (AID) software application intended for the management of type 1 diabetes",
        page_text,
    )
    assert ok and ratio == 1.0

    # Hallucinated quote must be rejected
    ok_fake, ratio_fake = verify_quote_in_text(
        "Tidepool Loop is CE marked under EU MDR Class III Rule 11 by TUV SUD.",
        page_text,
    )
    assert not ok_fake
    assert ratio_fake < 0.88


def test_real_tidepool_dossier_ingestion_and_deterministic_checks() -> None:
    assert settings.sample_dossier_dir.exists()
    docs, raw_map = load_dossier_from_directory(settings.sample_dossier_dir)
    assert len(docs) == 10
    assert sum(d.page_count for d in docs) >= 100

    index = DossierIndex(docs)
    try:
        hits = index.search_pages("cybersecurity encryption Bluetooth", limit=4)
        assert len(hits) >= 2
    finally:
        index.close()

    findings, _ = run_deterministic_checks(docs, raw_map)
    ids = {f.check_id for f in findings}
    # Real US FDA submission legitimately lacks EU MDR Rule 11 & Basic UDI-DI / EUDAMED
    assert "DET-EU-01" in ids
    assert "DET-EU-02" in ids


def test_real_docx_and_xlsx_exports() -> None:
    report = AuditReport(
        dossier_name="Test SaMD",
        requirements=[
            RequirementEvaluation(
                requirement_id="SAMD-01",
                title="Intended Purpose",
                category="Annex II §1",
                mdr_references=["Article 2(12)"],
                status="partial_gap",
                confidence="high",
                summary="FDA Indications present; EU MDR Basic UDI-DI missing.",
                evidence=[
                    EvidenceQuote(
                        source_file="02_Indications_for_Use.pdf",
                        page_number=1,
                        verbatim_quote="Tidepool Loop is intended for single patient use",
                        verified_in_source=True,
                        match_ratio=1.0,
                    )
                ],
                eu_mdr_gaps=["Missing EU MDR Basic UDI-DI and EU Intended Purpose declaration."],
                recommended_actions=["Draft MDR Annex II §1 Intended Purpose statement."],
                citations=[CitationCheck(reference_id="Article 2(12)", title="Definition", verified_in_db=True)],
            )
        ],
        partial_gap_count=1,
        total_quotes=1,
        verified_quotes=1,
        total_citations=1,
        verified_citations=1,
    )

    docx_bytes = export_docx_bytes(report)
    assert docx_bytes[:2] == b"PK"  # Genuine Office Open XML zip container (not fake HTML!)
    parsed_docx = docx.Document(io.BytesIO(docx_bytes))
    full_docx_text = "\n".join(p.text for p in parsed_docx.paragraphs)
    assert "EU MDR 2017/745 SaMD Pre-Audit & Gap Report" in full_docx_text

    xlsx_bytes = export_xlsx_bytes(report)
    assert xlsx_bytes[:2] == b"PK"
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert "EU MDR SaMD Gap Matrix" in wb.sheetnames
    assert wb["EU MDR SaMD Gap Matrix"]["A2"].value == "SAMD-01"


def test_mcp_tools_work_offline_without_api_key() -> None:
    hits = search_eu_mdr("Rule 11 software", limit=3)
    assert len(hits) >= 1

    clause = get_statutory_clause("mdr_annex_viii_rule_11")
    assert "node" in clause
    assert "cross_references" in clause

    ver = verify_regulatory_citation("GSPR 17.4")
    assert ver["verified_in_db"] is True

    det = run_dossier_deterministic_checks()
    assert det["file_count"] == 10
    assert len(det["findings"]) >= 4

    pages = search_dossier_pages("indications for use insulin", limit=2)
    assert len(pages) >= 1

    qcheck = verify_dossier_quote(
        source_file=pages[0]["source_file"],
        page_number=pages[0]["page_number"],
        verbatim_quote=pages[0]["text"][:80],
    )
    assert qcheck["verified"] is True
    assert estimate_cost_usd("gpt-4o-mini", 20000, 3000) < 0.01


def test_table_aware_pdf_extraction_and_mini_fmea_fixture() -> None:
    # Verify real Tidepool URRA PDF preserves multi-column table structure as Markdown
    urra_path = settings.sample_dossier_dir / "05_Use_Related_Risk_Analysis.pdf"
    parsed = parse_document_bytes(urra_path.name, urra_path.read_bytes())
    assert "|" in parsed.pages[2].text and "TL.064" in parsed.pages[2].text

    # Verify bundled mini FMEA + SOUP fixture catches deterministic blockers
    docs, raw_map = load_dossier_from_directory(settings.mini_fmea_dossier_dir)
    findings, fmea_rows = run_deterministic_checks(docs, raw_map)
    assert len(fmea_rows) == 4
    ids = {f.check_id for f in findings}
    assert {"DET-FMEA-01", "DET-FMEA-02", "DET-FMEA-03", "DET-SOUP-01"}.issubset(ids)


def test_fastapi_web_endpoints_and_exports() -> None:
    from fastapi.testclient import TestClient
    from samd_verifier.web import app

    client = TestClient(app)
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "SaMD MDR Verifier" in r_index.text

    r_state = client.get("/api/state")
    assert r_state.status_code == 200
    payload = r_state.json()
    assert payload["db_stats"]["ai_act"] >= 100

    r_mini = client.post("/api/preset/mini_fmea_soup")
    assert r_mini.status_code == 200
    assert len(r_mini.json()["fmea_rows"]) == 4

    r_law = client.get("/api/law/search", params={"q": "Rule 11", "doc_type": "rule"})
    assert r_law.status_code == 200
    assert len(r_law.json()["results"]) >= 1

    # Switch back to tidepool and test real binary exports
    client.post("/api/preset/tidepool_loop")
    r_docx = client.get("/api/export/docx")
    assert r_docx.status_code == 200 and r_docx.content[:2] == b"PK"
    r_xlsx = client.get("/api/export/xlsx")
    assert r_xlsx.status_code == 200 and r_xlsx.content[:2] == b"PK"
