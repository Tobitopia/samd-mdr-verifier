from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional, Protocol

from samd_verifier.auditor.guardrails import (
    apply_deterministic_status_cap,
    verify_evidence_quotes,
    verify_statutory_citations,
)
from samd_verifier.auditor.llm import OpenAILLMClient, StructuredLLMClient
from samd_verifier.auditor.schemas import (
    _LLMCrossCheckResult,
    _LLMRequirementVerdict,
    estimate_cost_usd,
)
from samd_verifier.auditor.tools import LOOKUP_TOOLS, execute_lookup_tool
from samd_verifier.config import settings
from samd_verifier.deterministic import OSVQueryFn, run_deterministic_checks
from samd_verifier.ingestion import DossierIndex, extract_dependencies_from_manifest
from samd_verifier.models import (
    AuditReport,
    CrossDocumentFinding,
    DeterministicFinding,
    DocumentPage,
    FMEARow,
    ParsedDocument,
    RequirementEvaluation,
    TokenUsage,
)
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import SaMDRequirementSpec, select_requirements_for_dossier


class StatutoryRepository(Protocol):
    """Minimal statutory store interface required by SaMDAuditor (Interface Segregation)."""

    def ensure_built(self) -> None: ...
    def get_node(self, node_id: str) -> Optional[dict[str, Any]]: ...
    def verify_reference_id(self, ref: str) -> tuple[bool, str]: ...


_REQUIREMENT_SYSTEM_PROMPT = (
    "You are a senior European Union MDR (2017/745) Notified Body Technical Documentation Assessor "
    "specializing in Software as a Medical Device (SaMD / MDSW). "
    "Evaluate the provided technical documentation excerpts objectively against the provided EU MDR statutory text and checklists.\n\n"
    "STRICT CALIBRATION RULES:\n"
    "1. Ground EVERY factual claim strictly in the provided dossier excerpts. Never invent evidence.\n"
    "2. Every item in `evidence` MUST copy an exact, contiguous verbatim quote directly from an excerpt "
    "(25-220 chars) with its exact `source_file` and `page_number`. Do NOT paraphrase quotes or use ellipses '...'.\n"
    "3. If a relevant document in the Dossier Map looks likely to hold missing evidence or alternate terminology, "
    "use `search_dossier_pages` or `read_dossier_page` (up to 2 rounds) before marking a requirement 'missing'.\n"
    "4. Respect verified Layer-1 Deterministic Findings: if a high-severity deterministic blocker applies "
    "(e.g., Unacceptable FMEA residual risk or undocumented SOUP), do NOT mark the requirement 'covered'.\n"
    "5. Calibrate status sharply across all three levels:\n"
    "   - 'covered': Substantial objective evidence directly satisfies the EU MDR requirement with no major gaps.\n"
    "   - 'partial_gap': Genuine technical/clinical/risk substance exists (e.g., FDA 510(k) V&V, ISO 14971 hazard analysis, clinical study) "
    "that transfers partially, but specific EU MDR obligations (AFAP, CER, EU IFU, system-level test evidence) remain open.\n"
    "   - 'missing': The EU MDR statutory deliverable is completely absent (for example, ONLY US FDA Class II classification appears "
    "with zero EU MDR Annex VIII Rule 11 rationale, or zero EU Annex III PMS/PSUR/PMCF plan exists). Do NOT call a completely absent "
    "EU statutory deliverable 'partial_gap' merely because a US FDA equivalent was mentioned.\n"
    "6. Distinguish clearly between strong technical/FDA evidence and missing EU MDR-specific obligations."
)

_CROSS_CHECK_SYSTEM_PROMPT = (
    "You are a lead EU MDR Notified Body technical documentation reviewer performing a final "
    "cross-document consistency check. Inspect the requirement assessments, deterministic findings, "
    "FMEA summary, and SOUP manifest below for genuine INTER-DOCUMENT CONTRADICTIONS or systemic mismatches "
    "(for example: intended population/age in IFU contradicting clinical study cohort; claimed standards or "
    "testing contradicting actual test plans; ML libraries in dependency manifests contradicting non-AI claims; "
    "stated OS/hardware requirements contradicting tested platforms; predicate/predecessor clinical data not "
    "matching the marketed device). Do NOT repeat single-requirement gaps; report ONLY cross-cutting inconsistencies "
    "(0 to 5 findings max). Return an empty list if none are clearly supported."
)


def _format_dossier_excerpts(pages: list[DocumentPage]) -> str:
    if not pages:
        return "NO MATCHING EXCERPTS FOUND IN DOSSIER."
    return "\n\n".join(
        f"=== FILE: {p.source_file} | PAGE: {p.page_number} ===\n{p.text[:2600]}"
        for p in pages
    )


def _format_deterministic_context(linked_findings: list[DeterministicFinding]) -> str:
    if not linked_findings:
        return "None."
    return "\n".join(
        f"- [{f.check_id} | {f.severity.upper()}] {f.title}: {f.detail}"
        for f in linked_findings
    )


class SaMDAuditor:
    """Evidence-anchored EU MDR Pre-Audit Engine coordinating Layer 1, Layer 2, and Layer 3 checks."""

    def __init__(
        self,
        regulatory_db: Optional[StatutoryRepository] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        llm_client: Optional[StructuredLLMClient] = None,
    ) -> None:
        self.db: StatutoryRepository = regulatory_db or RegulatoryDB()
        self.db.ensure_built()
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.openai_model
        self.base_url = base_url if base_url is not None else settings.openai_base_url
        self._injected_llm = llm_client

    def _build_statutory_context(self, spec: SaMDRequirementSpec) -> str:
        blocks: list[str] = []
        for nid in spec.statutory_node_ids:
            node = self.db.get_node(nid)
            if node:
                blocks.append(f"[{node['number']} — {node['title']}]\n{node['text'][:1400]}")
        return "\n\n".join(blocks)

    def _create_llm_client(self, max_concurrency: int) -> tuple[StructuredLLMClient, bool]:
        """Return (client, should_close). Uses injected client or creates default OpenAI adapter."""
        if self._injected_llm is not None:
            return self._injected_llm, False
        if not self.api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured. Set it in .env or the environment before running AI verification."
            )
        # Resolve AsyncOpenAI via package namespace so test patches on samd_verifier.auditor.AsyncOpenAI work.
        import samd_verifier.auditor as auditor_pkg

        client = OpenAILLMClient(
            api_key=self.api_key,
            model=self.model,
            base_url=self.base_url,
            max_concurrency=max_concurrency,
            client_cls=auditor_pkg.AsyncOpenAI,
        )
        return client, True

    async def _evaluate_single_requirement(
        self,
        llm: StructuredLLMClient,
        spec: SaMDRequirementSpec,
        index: DossierIndex,
        dossier_map: str,
        linked_findings: list[DeterministicFinding],
        *,
        enable_targeted_lookup: bool = True,
        max_lookup_rounds: int = 2,
    ) -> tuple[RequirementEvaluation, int, int]:
        pages = index.search_pages(spec.dossier_search_query, limit=4, max_per_file=2)
        user_prompt = (
            f"REQUIREMENT TO ASSESS: {spec.requirement_id} — {spec.title}\n"
            f"AUDIT FOCUS: {spec.audit_focus}\n\n"
            f"--- AUTHORITATIVE EU MDR & MDCG TEXT (FROM DATABASE) ---\n{self._build_statutory_context(spec)}\n\n"
            f"--- LAYER-1 DETERMINISTIC FINDINGS (VERIFIED IN CODE) ---\n{_format_deterministic_context(linked_findings)}\n\n"
            f"--- DOSSIER MAP (ALL UPLOADED FILES) ---\n{dossier_map}\n\n"
            f"--- INITIAL RETRIEVED DOSSIER EXCERPTS ---\n{_format_dossier_excerpts(pages)}\n"
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _REQUIREMENT_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        total_p_toks = 0
        total_c_toks = 0
        verdict: Optional[_LLMRequirementVerdict] = None
        rounds = max_lookup_rounds if enable_targeted_lookup else 0

        for round_idx in range(rounds + 1):
            allow_tools = enable_targeted_lookup and round_idx < rounds
            completion = await llm.parse(
                messages=messages,
                response_format=_LLMRequirementVerdict,
                tools=LOOKUP_TOOLS if allow_tools else None,
                tool_choice="auto" if allow_tools else None,
            )
            if completion.usage:
                total_p_toks += completion.usage.prompt_tokens
                total_c_toks += completion.usage.completion_tokens

            msg = completion.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None) or []
            if allow_tools and tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                            }
                            for tc in tool_calls
                        ],
                    }
                )
                for tc in tool_calls:
                    result_text = execute_lookup_tool(tc.function.name, tc.function.arguments, index, pages)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": result_text})
                continue

            verdict = msg.parsed
            break

        if verdict is None:
            raise RuntimeError(f"Model returned empty structured output for {spec.requirement_id}.")

        evaluation = RequirementEvaluation(
            requirement_id=spec.requirement_id,
            title=spec.title,
            category=spec.category,
            mdr_references=list(spec.mdr_display_refs),
            status=verdict.status,
            confidence=verdict.confidence,
            summary=verdict.summary,
            evidence=verify_evidence_quotes(verdict.evidence, index),
            eu_mdr_gaps=verdict.eu_mdr_gaps,
            recommended_actions=verdict.recommended_actions,
            citations=verify_statutory_citations(verdict.cited_regulations, spec.mdr_display_refs, self.db),
            retrieved_pages=[f"{p.source_file} (p.{p.page_number})" for p in pages],
        )
        evaluation = apply_deterministic_status_cap(evaluation, linked_findings)
        return evaluation, total_p_toks, total_c_toks

    async def _run_cross_document_check(
        self,
        llm: StructuredLLMClient,
        evaluations: list[RequirementEvaluation],
        det_findings: list[DeterministicFinding],
        fmea_rows: list[FMEARow],
        soup_packages: list[str],
    ) -> tuple[list[CrossDocumentFinding], int, int]:
        """Run one synthesis pass across all requirement verdicts to spot inter-document contradictions."""
        req_lines = [
            f"- {ev.requirement_id} [{ev.status.upper()}] {ev.title}: {ev.summary}"
            + (
                f' | Quote: "{ev.evidence[0].verbatim_quote[:140]}" ({ev.evidence[0].source_file} p.{ev.evidence[0].page_number})'
                if ev.evidence
                else ""
            )
            for ev in evaluations
        ]
        det_lines = [f"- [{f.check_id} | {f.severity.upper()}] {f.title}" for f in det_findings]
        fmea_summary = (
            f"{len(fmea_rows)} FMEA rows ({sum(1 for r in fmea_rows if r.residual_acceptability == 'Unacceptable')} Unacceptable)"
            if fmea_rows
            else "No FMEA spreadsheet parsed."
        )
        soup_summary = ", ".join(soup_packages[:25]) if soup_packages else "No dependency manifest parsed."

        user_prompt = (
            "--- REQUIREMENT ASSESSMENTS ---\n" + "\n".join(req_lines) + "\n\n"
            "--- DETERMINISTIC FINDINGS ---\n" + ("\n".join(det_lines) or "None.") + "\n\n"
            f"--- FMEA SUMMARY ---\n{fmea_summary}\n\n"
            f"--- DECLARED MANIFEST PACKAGES ---\n{soup_summary}\n"
        )
        completion = await llm.parse(
            messages=[
                {"role": "system", "content": _CROSS_CHECK_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format=_LLMCrossCheckResult,
        )
        p_toks = completion.usage.prompt_tokens if completion.usage else 0
        c_toks = completion.usage.completion_tokens if completion.usage else 0
        parsed = completion.choices[0].message.parsed
        if not parsed:
            return [], p_toks, c_toks

        findings = [
            CrossDocumentFinding(
                finding_id=f"XDOC-{idx:02d}",
                severity=item.severity,
                title=item.title,
                detail=item.detail,
                conflicting_sources=item.conflicting_sources,
                recommended_action=item.recommended_action,
            )
            for idx, item in enumerate(parsed.findings[:6], start=1)
        ]
        return findings, p_toks, c_toks

    async def run_audit_async(
        self,
        dossier_name: str,
        documents: list[ParsedDocument],
        raw_files: dict[str, bytes],
        dossier_source: str = "",
        max_concurrency: int = 4,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        enable_targeted_lookup: bool = True,
        enable_cross_check: bool = True,
        check_cves: bool = False,
        osv_query_fn: Optional[OSVQueryFn] = None,
    ) -> AuditReport:
        """Execute Layer 1 deterministic checks + Layer 2 evidence-anchored AI + Layer 3 guardrails."""
        llm, should_close_llm = self._create_llm_client(max_concurrency)

        det_findings, fmea_rows = run_deterministic_checks(
            documents, raw_files, check_cves=check_cves, osv_query_fn=osv_query_fn
        )
        specs, ai_indicators = select_requirements_for_dossier(documents, raw_files)
        if ai_indicators:
            det_findings.append(
                DeterministicFinding(
                    check_id="DET-AI-SCOPE",
                    category="annex_ii_structure",
                    severity="info",
                    title=f"AI/ML Indicators Detected — Activated {len(specs) - 12} EU AI Act Checks",
                    detail=(
                        f"Detected AI/ML signals ({', '.join(ai_indicators[:5])}). "
                        f"Evaluating conditional EU AI Act (2024/1689) & MDCG 2025-6 High-Risk MDAI requirements."
                    ),
                    source_files=[],
                )
            )

        det_by_id: dict[str, list[DeterministicFinding]] = {}
        for f in det_findings:
            det_by_id.setdefault(f.check_id, []).append(f)

        results_by_id: dict[str, RequirementEvaluation] = {}
        total_prompt_tokens = 0
        total_completion_tokens = 0
        completed = 0
        total_reqs = len(specs)
        cross_findings: list[CrossDocumentFinding] = []

        try:
            with DossierIndex(documents) as index:
                dossier_map = index.build_dossier_map()

                async def _run_one(spec: SaMDRequirementSpec) -> None:
                    nonlocal completed, total_prompt_tokens, total_completion_tokens
                    linked = [f for cid in spec.deterministic_gate_ids for f in det_by_id.get(cid, [])]
                    ev, p_toks, c_toks = await self._evaluate_single_requirement(
                        llm,
                        spec,
                        index,
                        dossier_map,
                        linked,
                        enable_targeted_lookup=enable_targeted_lookup,
                    )
                    results_by_id[spec.requirement_id] = ev
                    total_prompt_tokens += p_toks
                    total_completion_tokens += c_toks
                    completed += 1
                    if progress_cb:
                        progress_cb(completed, total_reqs, f"{spec.requirement_id}: {spec.title}")

                await asyncio.gather(*(_run_one(spec) for spec in specs))
                ordered = [results_by_id[s.requirement_id] for s in specs]

                if enable_cross_check and ordered:
                    soup_pkgs = sorted(
                        {
                            pkg
                            for doc in documents
                            if doc.file_type == "dependency" and doc.filename in raw_files
                            for pkg in extract_dependencies_from_manifest(doc.filename, raw_files[doc.filename])
                        }
                    )
                    cross_findings, x_p, x_c = await self._run_cross_document_check(
                        llm, ordered, det_findings, fmea_rows, soup_pkgs
                    )
                    total_prompt_tokens += x_p
                    total_completion_tokens += x_c
        finally:
            if should_close_llm:
                await llm.close()

        return _assemble_audit_report(
            dossier_name=dossier_name,
            dossier_source=dossier_source,
            documents=documents,
            det_findings=det_findings,
            ordered=ordered,
            cross_findings=cross_findings,
            model=self.model,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
        )

    def run_audit(
        self,
        dossier_name: str,
        documents: list[ParsedDocument],
        raw_files: dict[str, bytes],
        dossier_source: str = "",
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
        check_cves: bool = False,
    ) -> AuditReport:
        return asyncio.run(
            self.run_audit_async(
                dossier_name=dossier_name,
                documents=documents,
                raw_files=raw_files,
                dossier_source=dossier_source,
                progress_cb=progress_cb,
                check_cves=check_cves,
            )
        )


def _assemble_audit_report(
    *,
    dossier_name: str,
    dossier_source: str,
    documents: list[ParsedDocument],
    det_findings: list[DeterministicFinding],
    ordered: list[RequirementEvaluation],
    cross_findings: list[CrossDocumentFinding],
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> AuditReport:
    usage = TokenUsage(
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        estimated_cost_usd=estimate_cost_usd(model, prompt_tokens, completion_tokens),
    )
    return AuditReport(
        dossier_name=dossier_name,
        dossier_source=dossier_source,
        documents=documents,
        deterministic_findings=det_findings,
        requirements=ordered,
        cross_document_findings=cross_findings,
        usage=usage,
        covered_count=sum(1 for r in ordered if r.status == "covered"),
        partial_gap_count=sum(1 for r in ordered if r.status == "partial_gap"),
        missing_count=sum(1 for r in ordered if r.status == "missing"),
        total_quotes=sum(len(r.evidence) for r in ordered),
        verified_quotes=sum(1 for r in ordered for q in r.evidence if q.verified_in_source),
        total_citations=sum(len(r.citations) for r in ordered),
        verified_citations=sum(1 for r in ordered for c in r.citations if c.verified_in_db),
    )
