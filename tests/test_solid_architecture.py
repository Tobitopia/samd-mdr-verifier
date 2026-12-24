from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from samd_verifier.auditor import (
    SaMDAuditor,
    _LLMCrossCheckResult,
    _LLMRequirementVerdict,
)
from samd_verifier.deterministic import DeterministicContext, run_deterministic_checks
from samd_verifier.diff import diff_audit_reports
from samd_verifier.ingestion import parse_document_bytes
from samd_verifier.models import AuditReport, DeterministicFinding


def test_mcp_server_does_not_depend_on_auditor_or_openai() -> None:
    """ISP regression test: MCP server imports pure verification directly, not the LLM auditor."""
    mcp_path = Path("src/samd_verifier/mcp_server.py")
    tree = ast.parse(mcp_path.read_text(encoding="utf-8"))
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
        elif isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)

    assert not any(mod.startswith("samd_verifier.auditor") for mod in imported_modules)
    assert not any(mod.startswith("openai") for mod in imported_modules)


def test_auditor_dependency_injection_and_cve_gate_caps_samd09() -> None:
    """DIP + Bug fix regression: injected StructuredLLMClient works without patching, and check_cves caps SAMD-09."""

    class _StubLLM:
        async def parse(
            self,
            *,
            messages: list[dict[str, Any]],
            response_format: type[Any],
            tools: Optional[list[dict[str, Any]]] = None,
            tool_choice: Optional[str] = None,
        ) -> Any:
            usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
            if response_format is _LLMCrossCheckResult:
                parsed: Any = _LLMCrossCheckResult(findings=[])
            else:
                parsed = _LLMRequirementVerdict(
                    status="covered",
                    confidence="high",
                    summary="Stubbed verdict.",
                    evidence=[],
                    eu_mdr_gaps=[],
                    recommended_actions=[],
                    cited_regulations=["GSPR 17.4"],
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed, tool_calls=None, content=""))],
                usage=usage,
            )

        async def close(self) -> None:
            return None

    reqs = b"cryptography==41.0.0\n"
    arch = b"Security architecture uses cryptography for TLS."
    docs = [
        parse_document_bytes("requirements.txt", reqs),
        parse_document_bytes("security.md", arch),
    ]
    raw_map = {"requirements.txt": reqs, "security.md": arch}

    auditor = SaMDAuditor(llm_client=_StubLLM(), model="gpt-4o-mini")
    report = asyncio.run(
        auditor.run_audit_async(
            "CVE Gate Test",
            docs,
            raw_map,
            check_cves=True,
            osv_query_fn=lambda _: [("cryptography", "41.0.0", ["GHSA-test-9999"])],
        )
    )

    samd09 = next(r for r in report.requirements if r.requirement_id == "SAMD-09")
    assert samd09.status == "partial_gap"
    assert any("DET-SOUP-CVE" in gap for gap in samd09.eu_mdr_gaps)


def test_diff_preserves_duplicate_check_ids_across_distinct_files() -> None:
    """Bug fix regression: duplicate check_ids from different manifests/FMEAs must not overwrite each other."""
    old = AuditReport(
        dossier_name="v1",
        deterministic_findings=[
            DeterministicFinding(
                check_id="DET-SOUP-01",
                category="soup_tracking",
                severity="high",
                title="Undocumented SOUP in service A",
                detail="",
                source_files=["service_a/requirements.txt"],
            ),
            DeterministicFinding(
                check_id="DET-SOUP-01",
                category="soup_tracking",
                severity="high",
                title="Undocumented SOUP in service B",
                detail="",
                source_files=["service_b/requirements.txt"],
            ),
        ],
    )
    new = AuditReport(
        dossier_name="v2",
        deterministic_findings=[
            DeterministicFinding(
                check_id="DET-SOUP-01",
                category="soup_tracking",
                severity="high",
                title="Undocumented SOUP in service B",
                detail="",
                source_files=["service_b/requirements.txt"],
            ),
        ],
    )

    delta = diff_audit_reports(old, new)
    assert len(delta["deterministic_blockers"]["resolved"]) == 1
    assert "service A" in delta["deterministic_blockers"]["resolved"][0]["title"]
    assert delta["deterministic_blockers"]["persisting_count"] == 1
    assert delta["has_regressions"] is False


def test_deterministic_checks_registry_is_open_for_extension() -> None:
    """OCP test: callers can supply custom check functions without editing run_deterministic_checks."""

    def custom_check(ctx: DeterministicContext) -> list[DeterministicFinding]:
        return [
            DeterministicFinding(
                check_id="DET-CUSTOM-01",
                category="document_quality",
                severity="info",
                title=f"Checked {len(ctx.documents)} file(s)",
                detail="Custom extension check executed.",
                source_files=[d.filename for d in ctx.documents],
            )
        ]

    doc = parse_document_bytes("note.md", b"Sample")
    findings, _ = run_deterministic_checks([doc], {"note.md": b"Sample"}, checks=[custom_check])
    assert [f.check_id for f in findings] == ["DET-CUSTOM-01"]
