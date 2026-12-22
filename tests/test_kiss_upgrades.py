from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import docx
import openpyxl
from typer.testing import CliRunner

from samd_verifier.auditor import (
    SaMDAuditor,
    _LLMCrossCheckResult,
    _LLMCrossFinding,
    _LLMQuote,
    _LLMRequirementVerdict,
    apply_deterministic_status_cap,
    execute_lookup_tool,
)
from samd_verifier.cli import app as cli_app
from samd_verifier.config import Settings, settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.diff import diff_audit_reports
from samd_verifier.export import export_docx_bytes, export_xlsx_bytes
from samd_verifier.ingestion import (
    DossierIndex,
    extract_dependency_specs_from_manifest,
    load_dossier_from_directory,
    parse_document_bytes,
)
from samd_verifier.models import (
    AuditReport,
    DeterministicFinding,
    RequirementEvaluation,
)
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import (
    SAMD_EU_AI_ACT_REQUIREMENTS,
    SAMD_EU_MDR_REQUIREMENTS,
    detect_ai_ml_indicators,
    select_requirements_for_dossier,
)


# --- Issue #9: Hardening, FMEA link checks, SOUP pinning, Draft/Legacy linter, CI gate, base_url ---


def test_deterministic_status_cap_blocks_false_covered() -> None:
    req = RequirementEvaluation(
        requirement_id="SAMD-04",
        title="Risk Management",
        category="Annex I",
        status="covered",
        summary="Looks good in prose.",
        eu_mdr_gaps=[],
    )
    high_blocker = DeterministicFinding(
        check_id="DET-FMEA-01",
        category="fmea_integrity",
        severity="high",
        title="1 Unacceptable Residual Risk(s) in FMEA.xlsx",
        detail="HAZ-003 remains Unacceptable.",
    )
    med_finding = DeterministicFinding(
        check_id="DET-FMEA-03",
        category="fmea_integrity",
        severity="medium",
        title="1 Missing Verification Ref",
        detail="Blank ref.",
    )

    # Medium-only finding should not force downgrade
    unchanged = apply_deterministic_status_cap(req, [med_finding])
    assert unchanged.status == "covered"

    # High blocker must downgrade 'covered' -> 'partial_gap' and inject gap note
    capped = apply_deterministic_status_cap(req, [high_blocker, med_finding])
    assert capped.status == "partial_gap"
    assert any("DET-FMEA-01" in g for g in capped.eu_mdr_gaps)


def test_fmea_broken_verification_reference_and_soup_pinning() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FMEA"
    ws.append(["Hazard ID", "Failure Mode", "Harm", "Mitigation", "Verification", "Residual Risk"])
    ws.append(["HAZ-001", "Crash", "Delay", "Watchdog", "TEST-001", "Acceptable"])
    ws.append(["HAZ-002", "Bad calc", "Injury", "Bounds check", "TEST-999", "Acceptable"])
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    vv_bytes = b"Verification report covers TEST-001 with passing results. Uses fastapi and pydantic."
    reqs_bytes = b"fastapi==0.115.0\npydantic>=2.7.0\n"

    docs = [
        parse_document_bytes("fmea.xlsx", xlsx_bytes),
        parse_document_bytes("vv_report.md", vv_bytes),
        parse_document_bytes("requirements.txt", reqs_bytes),
    ]
    raw_map = {
        "fmea.xlsx": xlsx_bytes,
        "vv_report.md": vv_bytes,
        "requirements.txt": reqs_bytes,
    }

    specs = extract_dependency_specs_from_manifest("requirements.txt", reqs_bytes)
    assert specs == [("fastapi", "0.115.0", True), ("pydantic", ">=2.7.0", False)]

    findings, _ = run_deterministic_checks(docs, raw_map)
    by_id = {f.check_id: f for f in findings}

    # TEST-999 is not in vv_report.md, while TEST-001 IS present
    assert "DET-FMEA-04" in by_id
    assert "TEST-999" in by_id["DET-FMEA-04"].detail
    assert "TEST-001" not in by_id["DET-FMEA-04"].detail

    # pydantic>=2.7.0 lacks exact pin while fastapi==0.115.0 is pinned
    assert "DET-SOUP-02" in by_id
    assert "pydantic" in by_id["DET-SOUP-02"].detail
    assert "fastapi" not in by_id["DET-SOUP-02"].detail


def test_draft_placeholder_and_legacy_standard_linter() -> None:
    dirty = b"DRAFT clinical evaluation referencing 93/42/EEC, MEDDEV 2.7/1, ISO 14971:2012, IEC 62304:2006. [Insert summary] TBD."
    clean = b"Final technical file drafted per EU MDR 2017/745, EN ISO 14971:2019, and IEC 62304:2006+A1:2015."

    dirty_findings, _ = run_deterministic_checks([parse_document_bytes("legacy.md", dirty)], {"legacy.md": dirty})
    dirty_ids = {f.check_id for f in dirty_findings}
    assert "DET-QUAL-DRAFT" in dirty_ids
    assert "DET-STD-LEGACY" in dirty_ids

    clean_findings, _ = run_deterministic_checks([parse_document_bytes("modern.md", clean)], {"modern.md": clean})
    clean_ids = {f.check_id for f in clean_findings}
    assert "DET-QUAL-DRAFT" not in clean_ids
    assert "DET-STD-LEGACY" not in clean_ids


def test_cli_check_ci_gate_and_json_output(tmp_path: Path) -> None:
    runner = CliRunner()

    # Bundled mini fixture has high-severity blockers -> --fail-on high must exit 1
    res_fail = runner.invoke(
        cli_app,
        ["check", str(settings.mini_fmea_dossier_dir), "--fail-on", "high", "--json"],
    )
    assert res_fail.exit_code == 1
    payload = json.loads(res_fail.stdout)
    assert payload["passed"] is False
    assert any(f["severity"] == "high" for f in payload["findings"])

    # Clean complete minimal dossier -> --fail-on high must exit 0
    (tmp_path / "full_dossier.md").write_text(
        "Intended purpose, instructions for use, architecture, GSPR Annex I harmonised standard, "
        "risk analysis ISO 14971, verification validation clinical evaluation, post-market surveillance PSUR PMCF, "
        "Rule 11 Annex VIII Class IIa, declaration of conformity Basic UDI-DI EUDAMED, PRRC Article 15, AFAP 2017/745.",
        encoding="utf-8",
    )
    res_ok = runner.invoke(cli_app, ["check", str(tmp_path), "--fail-on", "high", "--json"])
    assert res_ok.exit_code == 0
    assert json.loads(res_ok.stdout)["passed"] is True


def test_custom_openai_base_url_configuration(monkeypatch: Any) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    cfg = Settings()
    assert cfg.openai_base_url == "http://localhost:11434/v1"

    auditor = SaMDAuditor(api_key="test-key", base_url="https://eu.example.openai.azure.com/openai/v1")
    assert auditor.base_url == "https://eu.example.openai.azure.com/openai/v1"


# --- Issue #10: Bounded targeted page lookup & Cross-document consistency pass ---


def test_dossier_map_and_bounded_lookup_tool() -> None:
    doc1 = parse_document_bytes("01_Overview.md", b"# System Overview\nIntended purpose statement.")
    doc2 = parse_document_bytes("02_Deep_Spec.md", b"# Deep Spec\nUnique hidden clause: ALPHA-ZETA-99.")
    index = DossierIndex([doc1, doc2])
    try:
        dmap = index.build_dossier_map()
        assert "01_Overview.md" in dmap
        assert "02_Deep_Spec.md" in dmap

        collected = [doc1.pages[0]]
        res_read = execute_lookup_tool(
            "read_dossier_page",
            json.dumps({"source_file": "02_Deep_Spec.md", "page_number": 1}),
            index,
            collected,
        )
        assert "ALPHA-ZETA-99" in res_read
        assert len(collected) == 2

        # Duplicate read should not append duplicate page
        execute_lookup_tool(
            "read_dossier_page",
            json.dumps({"source_file": "02_Deep_Spec.md", "page_number": 1}),
            index,
            collected,
        )
        assert len(collected) == 2

        res_search = execute_lookup_tool(
            "search_dossier_pages",
            json.dumps({"query": "ALPHA-ZETA-99", "limit": 2}),
            index,
            collected,
        )
        assert "02_Deep_Spec.md" in res_search

        assert "ERROR" in execute_lookup_tool("read_dossier_page", "{bad json", index, collected)
        assert "PAGE NOT FOUND" in execute_lookup_tool(
            "read_dossier_page",
            json.dumps({"source_file": "missing.pdf", "page_number": 9}),
            index,
            collected,
        )
    finally:
        index.close()


def test_mocked_audit_targeted_lookup_status_cap_and_cross_check() -> None:
    """Offline end-to-end test verifying tool lookup, Layer 1->2 capping, AI Act activation, and cross-check export."""
    docs, raw_map = load_dossier_from_directory(settings.mini_fmea_dossier_dir)
    call_counter = {"samd07_calls": 0}

    class _FakeCompletions:
        async def parse(self, **kwargs: Any) -> Any:
            resp_fmt = kwargs["response_format"]
            usage = SimpleNamespace(prompt_tokens=100, completion_tokens=40)

            if resp_fmt is _LLMCrossCheckResult:
                parsed = _LLMCrossCheckResult(
                    findings=[
                        _LLMCrossFinding(
                            severity="high",
                            title="Undocumented ML runtime in manifest",
                            detail="requirements.txt declares onnxruntime==1.19.2, which is omitted from the SOUP inventory.",
                            conflicting_sources=["requirements.txt", "intended_purpose_and_architecture.md"],
                            recommended_action="Add onnxruntime with version and anomaly assessment to the SOUP list.",
                        )
                    ]
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed, tool_calls=None, content=""))],
                    usage=usage,
                )

            user_msg = kwargs["messages"][1]["content"]
            # Simulate bounded tool lookup on SAMD-07 on first turn
            if "SAMD-07" in user_msg and kwargs.get("tools") and call_counter["samd07_calls"] == 0:
                call_counter["samd07_calls"] += 1
                tc = SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="read_dossier_page",
                        arguments=json.dumps({"source_file": "requirements.txt", "page_number": 1}),
                    ),
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(parsed=None, tool_calls=[tc], content=""))],
                    usage=usage,
                )

            # Return 'covered' for SAMD-07 so Layer 1->2 cap MUST downgrade it due to DET-SOUP-01!
            status = "covered" if "SAMD-07" in user_msg else "partial_gap"
            verdict = _LLMRequirementVerdict(
                status=status,
                confidence="high",
                summary="Mocked regulatory assessment.",
                evidence=[
                    _LLMQuote(
                        source_file="intended_purpose_and_architecture.md",
                        page_number=1,
                        verbatim_quote="CardioTriage AI is Class IIa medical device software",
                    )
                ],
                eu_mdr_gaps=[] if status == "covered" else ["Mock gap"],
                recommended_actions=["Mock action"],
                cited_regulations=["MDCG 2025-6"],
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=verdict, tool_calls=None, content=""))],
                usage=usage,
            )

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.beta = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

        async def close(self) -> None:
            return None

    with patch("samd_verifier.auditor.AsyncOpenAI", _FakeClient):
        auditor = SaMDAuditor(api_key="fake-key", model="gpt-4o-mini")
        report = asyncio.run(auditor.run_audit_async("CardioTriage AI", docs, raw_map))

    # Conditional AI Act checks activated (12 MDR + 3 AI Act = 15) because onnxruntime is in requirements.txt
    assert len(report.requirements) == 15
    assert any(f.check_id == "DET-AI-SCOPE" for f in report.deterministic_findings)

    # Tool lookup executed on SAMD-07 AND DET-SOUP-01 capped 'covered' -> 'partial_gap'
    assert call_counter["samd07_calls"] == 1
    samd07 = next(r for r in report.requirements if r.requirement_id == "SAMD-07")
    assert samd07.status == "partial_gap"
    assert any("DET-SOUP-01" in g for g in samd07.eu_mdr_gaps)
    assert any("requirements.txt" in p for p in samd07.retrieved_pages)

    # MDCG 2025-6 citation verified in SQLite DB
    assert any(c.reference_id == "MDCG 2025-6" and c.verified_in_db for c in samd07.citations)

    # Cross-document finding populated and exported to DOCX and XLSX
    assert len(report.cross_document_findings) == 1
    assert report.cross_document_findings[0].finding_id == "XDOC-01"

    docx_doc = docx.Document(io.BytesIO(export_docx_bytes(report)))
    docx_text = "\n".join(p.text for p in docx_doc.paragraphs)
    assert "Cross-Document Consistency" in docx_text

    wb = openpyxl.load_workbook(io.BytesIO(export_xlsx_bytes(report)))
    assert "Cross-Doc Consistency" in wb.sheetnames
    assert wb["Cross-Doc Consistency"]["A2"].value == "XDOC-01"


# --- Issue #11: 2025/2026 Corpus, Conditional AI Act, Audit Diff, Optional OSV CVE Scan ---


def test_2025_2026_regulatory_corpus_and_citations() -> None:
    db = RegulatoryDB()
    db.ensure_built()

    ok_2025_6, title_2025_6 = db.verify_reference_id("MDCG 2025-6")
    assert ok_2025_6 and "AI Act" in title_2025_6

    ok_2020_5, title_2020_5 = db.verify_reference_id("MDCG 2020-5")
    assert ok_2020_5 and "Equivalence" in title_2020_5

    ok_eifu, title_eifu = db.verify_reference_id("Commission Implementing Regulation (EU) No 2021/2226")
    assert ok_eifu and "2021/2226" in title_eifu

    ok_anx4, title_anx4 = db.verify_reference_id("EU AI Act Annex IV")
    assert ok_anx4 and "Annex IV" in title_anx4

    assert db.verify_reference_id("EU AI Act Annex XVIII")[0] is False

    # All conditional AI Act requirements must be anchored in regulatory.db
    for spec in SAMD_EU_AI_ACT_REQUIREMENTS:
        for nid in spec.statutory_node_ids:
            assert db.get_node(nid) is not None, f"Missing DB node {nid} for {spec.requirement_id}"


def test_conditional_ai_act_activation() -> None:
    # Tidepool Loop is deterministic control software (not ML/AI) -> 12 requirements
    tp_docs, tp_raw = load_dossier_from_directory(settings.sample_dossier_dir)
    tp_specs, tp_signals = select_requirements_for_dossier(tp_docs, tp_raw)
    assert len(tp_specs) == len(SAMD_EU_MDR_REQUIREMENTS) == 12
    assert tp_signals == []

    # Bundled CardioTriage fixture declares onnxruntime -> 15 requirements
    mini_docs, mini_raw = load_dossier_from_directory(settings.mini_fmea_dossier_dir)
    mini_specs, mini_signals = select_requirements_for_dossier(mini_docs, mini_raw)
    assert len(mini_specs) == 15
    assert any("onnxruntime" in s for s in mini_signals)

    # Single incidental mention does not trigger; >=2 distinct prose indicators do
    single_doc = [parse_document_bytes("note.md", b"No machine learning is used in this module.")]
    assert detect_ai_ml_indicators(single_doc, {}) == []

    ml_doc = [parse_document_bytes("ml.md", b"Deep learning neural network trained on a clinical training dataset.")]
    assert len(detect_ai_ml_indicators(ml_doc, {})) >= 2


def test_audit_diff_and_cli(tmp_path: Path) -> None:
    old = AuditReport(
        dossier_name="SaMD v1",
        generated_at="2026-12-01 10:00 UTC",
        covered_count=1,
        partial_gap_count=1,
        missing_count=1,
        requirements=[
            RequirementEvaluation(requirement_id="SAMD-01", title="Intended Purpose", category="A", status="covered", summary="ok"),
            RequirementEvaluation(requirement_id="SAMD-02", title="Rule 11", category="A", status="missing", summary="none"),
            RequirementEvaluation(requirement_id="SAMD-03", title="Risk", category="A", status="partial_gap", summary="partial"),
        ],
        deterministic_findings=[
            DeterministicFinding(check_id="DET-EU-01", category="annex_ii_structure", severity="high", title="Missing Rule 11", detail=""),
        ],
    )
    new = AuditReport(
        dossier_name="SaMD v2",
        generated_at="2026-12-20 10:00 UTC",
        covered_count=1,
        partial_gap_count=2,
        missing_count=0,
        requirements=[
            RequirementEvaluation(requirement_id="SAMD-01", title="Intended Purpose", category="A", status="partial_gap", summary="regressed"),
            RequirementEvaluation(requirement_id="SAMD-02", title="Rule 11", category="A", status="covered", summary="closed!"),
            RequirementEvaluation(requirement_id="SAMD-03", title="Risk", category="A", status="partial_gap", summary="same"),
        ],
        deterministic_findings=[
            DeterministicFinding(check_id="DET-SOUP-01", category="soup_tracking", severity="high", title="New SOUP gap", detail=""),
        ],
    )

    delta = diff_audit_reports(old, new)
    assert len(delta["requirements"]["improved"]) == 1
    assert delta["requirements"]["improved"][0]["requirement_id"] == "SAMD-02"
    assert len(delta["requirements"]["regressed"]) == 1
    assert delta["requirements"]["regressed"][0]["requirement_id"] == "SAMD-01"
    assert delta["deterministic_blockers"]["resolved"][0]["check_id"] == "DET-EU-01"
    assert delta["deterministic_blockers"]["new"][0]["check_id"] == "DET-SOUP-01"
    assert delta["has_regressions"] is True

    old_p = tmp_path / "old.json"
    new_p = tmp_path / "new.json"
    old_p.write_text(old.model_dump_json(), encoding="utf-8")
    new_p.write_text(new.model_dump_json(), encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(cli_app, ["diff", str(old_p), str(new_p), "--json", "--fail-on-regression"])
    assert res.exit_code == 1
    assert json.loads(res.stdout)["has_regressions"] is True


def test_optional_osv_cve_scan_offline_mocked() -> None:
    reqs = b"fastapi==0.100.0\ncryptography==41.0.0\n"
    arch = b"Uses fastapi and cryptography."
    docs = [
        parse_document_bytes("requirements.txt", reqs),
        parse_document_bytes("arch.md", arch),
    ]
    raw_map = {"requirements.txt": reqs, "arch.md": arch}

    def fake_osv_vuln(targets: list[tuple[str, str, str]]) -> list[tuple[str, str, list[str]]]:
        assert ("PyPI", "cryptography", "41.0.0") in targets
        return [("cryptography", "41.0.0", ["GHSA-test-1234"])]

    findings, _ = run_deterministic_checks(docs, raw_map, check_cves=True, osv_query_fn=fake_osv_vuln)
    cve_findings = [f for f in findings if f.check_id == "DET-SOUP-CVE"]
    assert len(cve_findings) == 1
    assert cve_findings[0].severity == "high"
    assert "GHSA-test-1234" in cve_findings[0].detail

    clean_findings, _ = run_deterministic_checks(docs, raw_map, check_cves=True, osv_query_fn=lambda _: [])
    assert any(f.check_id == "DET-SOUP-CVE-OK" for f in clean_findings)


def test_web_ui_exposes_pipeline_method_and_ai_scope_indicators() -> None:
    from fastapi.testclient import TestClient
    from samd_verifier.web import app

    client = TestClient(app)

    # Index HTML exposes the 3-layer method strip, cross-document consistency card, and eIFU filter
    html = client.get("/").text
    assert "Pure-Python Gate" in html
    assert "Cross-Document Consistency Check" in html
    assert "implementing_reg" in html

    # CardioTriage fixture auto-reports AI/ML scope (15 requirements via onnxruntime)
    mini = client.post("/api/preset/mini_fmea_soup").json()
    assert mini["applicable_requirement_count"] == 15
    assert any("onnxruntime" in s for s in mini["ai_indicators"])

    # Tidepool Loop remains at 12 core EU MDR requirements
    tp = client.post("/api/preset/tidepool_loop").json()
    assert tp["applicable_requirement_count"] == 12
    assert tp["ai_indicators"] == []
