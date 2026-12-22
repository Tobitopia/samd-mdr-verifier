from __future__ import annotations

import asyncio
import difflib
import json
import re
from typing import Any, Callable, Literal, Optional

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, Field

from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.ingestion import DossierIndex, extract_dependencies_from_manifest
from samd_verifier.models import (
    AuditReport,
    CitationCheck,
    CrossDocumentFinding,
    DeterministicFinding,
    DocumentPage,
    EvidenceQuote,
    FMEARow,
    ParsedDocument,
    RequirementEvaluation,
    TokenUsage,
)
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import (
    SaMDRequirementSpec,
    select_requirements_for_dossier,
)


# OpenAI pricing per 1M tokens (USD) for transparent cost accounting
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
}

# Maps requirement IDs to deterministic check IDs that inform or gate their compliance status
REQUIREMENT_DETERMINISTIC_LINKS: dict[str, tuple[str, ...]] = {
    "SAMD-01": ("DET-ANX2-01",),
    "SAMD-02": ("DET-EU-01",),
    "SAMD-03": ("DET-FMEA-01", "DET-EU-04"),
    "SAMD-04": ("DET-FMEA-01", "DET-FMEA-02", "DET-FMEA-03", "DET-FMEA-04", "DET-ANX2-05"),
    "SAMD-07": ("DET-SOUP-01", "DET-SOUP-02", "DET-ANX2-03", "DET-TRACE-01"),
    "SAMD-09": ("DET-SOUP-CVE",),
    "SAMD-10": ("DET-ANX2-02", "DET-EU-02"),
    "SAMD-12": ("DET-ANX3-01",),
}

LOOKUP_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_dossier_pages",
            "description": (
                "Search the full dossier via BM25 for additional pages if the initial excerpts miss "
                "relevant evidence (e.g., alternate terminology, tables, or deeper sections)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Targeted keywords to search across all dossier pages."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 4, "default": 3},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_dossier_page",
            "description": "Read a specific 1-based page from a dossier file listed in the Dossier Map.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_file": {"type": "string", "description": "Exact filename from the Dossier Map."},
                    "page_number": {"type": "integer", "minimum": 1},
                },
                "required": ["source_file", "page_number"],
            },
        },
    },
]


class _LLMQuote(BaseModel):
    source_file: str = Field(..., description="Exact filename from the provided dossier excerpts.")
    page_number: int = Field(..., ge=1, description="Exact 1-based page number from the excerpt header.")
    verbatim_quote: str = Field(
        ...,
        description="Exact, unmodified contiguous quote copied verbatim from that page (25-220 chars).",
    )


class _LLMRequirementVerdict(BaseModel):
    status: Literal["covered", "partial_gap", "missing"] = Field(
        ...,
        description=(
            "'covered' ONLY if objective evidence substantially satisfies the EU MDR requirement; "
            "'partial_gap' if related evidence exists (e.g., FDA/technical design) but EU MDR specifics or proof are incomplete; "
            "'missing' if no relevant objective evidence appears in the retrieved dossier excerpts."
        ),
    )
    confidence: Literal["high", "medium", "low"]
    summary: str = Field(..., description="2-3 sentence objective regulatory assessment.")
    evidence: list[_LLMQuote] = Field(
        default_factory=list,
        description="1 to 3 exact verbatim quotes from the provided dossier excerpts supporting the assessment.",
    )
    eu_mdr_gaps: list[str] = Field(
        default_factory=list,
        description="Specific, concrete EU MDR compliance gaps or missing deliverables (empty if fully covered).",
    )
    recommended_actions: list[str] = Field(
        default_factory=list,
        description="Actionable remediation steps for an EU MDR Notified Body submission.",
    )
    cited_regulations: list[str] = Field(
        default_factory=list,
        description="Exact statutory references used (e.g. 'Article 2(12)', 'Annex VIII Rule 11', 'GSPR 17.4', 'MDCG 2019-16').",
    )


class _LLMCrossFinding(BaseModel):
    severity: Literal["high", "medium", "info"]
    title: str = Field(..., description="Concise title of the inter-document contradiction or systemic mismatch.")
    detail: str = Field(..., description="Specific explanation referencing both conflicting facts/documents.")
    conflicting_sources: list[str] = Field(
        default_factory=list,
        description="Requirement IDs or filenames involved in the contradiction.",
    )
    recommended_action: str = Field(default="", description="Concrete step to resolve the inconsistency.")


class _LLMCrossCheckResult(BaseModel):
    findings: list[_LLMCrossFinding] = Field(
        default_factory=list,
        description="Only genuine, substantiated inter-document contradictions or systemic mismatches (0-6 max).",
    )


def _normalize_for_match(text: str) -> str:
    """Normalize PDF whitespace, soft hyphens, and typographic quotes for faithful substring check."""
    text = text.replace("\u00ad", "").replace("-\n", "")
    text = text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def verify_quote_in_text(quote: str, page_text: str) -> tuple[bool, float]:
    """Programmatically verify whether an LLM-cited verbatim quote exists in the actual source page."""
    norm_quote = _normalize_for_match(quote)
    norm_page = _normalize_for_match(page_text)
    if len(norm_quote) < 12 or not norm_page:
        return False, 0.0

    # 1. Exact normalized substring match
    if norm_quote in norm_page:
        return True, 1.0

    # 2. Alphanumeric-only substring match (handles minor PDF punctuation/line-wrap artifacts)
    alpha_quote = re.sub(r"[^a-z0-9 ]+", "", norm_quote)
    alpha_page = re.sub(r"[^a-z0-9 ]+", "", norm_page)
    alpha_quote = re.sub(r"\s+", " ", alpha_quote).strip()
    alpha_page = re.sub(r"\s+", " ", alpha_page).strip()
    if len(alpha_quote) >= 12 and alpha_quote in alpha_page:
        return True, 0.96

    # 3. Best local window fuzzy ratio (strict threshold >= 0.88 prevents fabricated paraphrases)
    matcher = difflib.SequenceMatcher(None, alpha_quote, alpha_page, autojunk=False)
    match = matcher.find_longest_match(0, len(alpha_quote), 0, len(alpha_page))
    if match.size == 0:
        return False, 0.0
    start = max(0, match.b - match.a)
    window = alpha_page[start : start + len(alpha_quote) + 20]
    ratio = difflib.SequenceMatcher(None, alpha_quote, window, autojunk=False).ratio()
    return ratio >= 0.88, round(ratio, 3)


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> Optional[float]:
    """Return estimated USD cost for known models, or None when model pricing is not listed."""
    pricing = MODEL_PRICING_PER_1M.get(model)
    if pricing is None:
        return None
    in_price, out_price = pricing
    return round((prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000, 5)


def apply_deterministic_status_cap(
    evaluation: RequirementEvaluation,
    linked_findings: list[DeterministicFinding],
) -> RequirementEvaluation:
    """Enforce Layer 1 -> Layer 2 integrity: a requirement cannot be 'covered' if a linked high blocker failed."""
    high_blockers = [f for f in linked_findings if f.severity == "high"]
    if not high_blockers or evaluation.status != "covered":
        return evaluation

    existing_gaps = list(evaluation.eu_mdr_gaps)
    for blocker in reversed(high_blockers):
        note = f"[Deterministic Blocker {blocker.check_id}] {blocker.title}"
        if note not in existing_gaps:
            existing_gaps.insert(0, note)

    return evaluation.model_copy(
        update={
            "status": "partial_gap",
            "eu_mdr_gaps": existing_gaps,
        }
    )


def execute_lookup_tool(
    tool_name: str,
    raw_arguments: str,
    index: DossierIndex,
    collected_pages: list[DocumentPage],
) -> str:
    """Execute a bounded local DossierIndex lookup requested by the auditor LLM."""
    try:
        args = json.loads(raw_arguments) if raw_arguments else {}
    except json.JSONDecodeError:
        return "ERROR: Invalid JSON arguments."

    seen = {(p.source_file, p.page_number) for p in collected_pages}
    fetched: list[DocumentPage] = []

    if tool_name == "search_dossier_pages":
        query = str(args.get("query", "")).strip()
        limit = max(1, min(int(args.get("limit", 3)), 4))
        if not query:
            return "NO QUERY PROVIDED."
        fetched = index.search_pages(query, limit=limit, max_per_file=2)
    elif tool_name == "read_dossier_page":
        source_file = str(args.get("source_file", "")).strip()
        try:
            page_num = int(args.get("page_number", 1))
        except (TypeError, ValueError):
            return "ERROR: Invalid page_number."
        page = index.get_page(source_file, page_num)
        if page is not None:
            fetched = [page]
        else:
            return f"PAGE NOT FOUND: {source_file} p.{page_num}."
    else:
        return f"UNKNOWN TOOL: {tool_name}"

    if not fetched:
        return "NO MATCHING PAGES FOUND."

    parts: list[str] = []
    for p in fetched:
        if (p.source_file, p.page_number) not in seen:
            collected_pages.append(p)
            seen.add((p.source_file, p.page_number))
        parts.append(f"=== FILE: {p.source_file} | PAGE: {p.page_number} ===\n{p.text[:2600]}")
    return "\n\n".join(parts)


class SaMDAuditor:
    """Evidence-anchored EU MDR Pre-Audit Engine for SaMD Technical Documentation."""

    def __init__(
        self,
        regulatory_db: Optional[RegulatoryDB] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> None:
        self.db = regulatory_db or RegulatoryDB()
        self.db.ensure_built()
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.openai_model
        self.base_url = base_url if base_url is not None else settings.openai_base_url

    def _build_statutory_context(self, spec: SaMDRequirementSpec) -> str:
        blocks: list[str] = []
        for nid in spec.statutory_node_ids:
            node = self.db.get_node(nid)
            if node:
                blocks.append(f"[{node['number']} — {node['title']}]\n{node['text'][:1400]}")
        return "\n\n".join(blocks)

    def _build_dossier_excerpts(self, pages: list[DocumentPage]) -> str:
        if not pages:
            return "NO MATCHING EXCERPTS FOUND IN DOSSIER."
        parts: list[str] = []
        for p in pages:
            snippet = p.text[:2600]
            parts.append(f"=== FILE: {p.source_file} | PAGE: {p.page_number} ===\n{snippet}")
        return "\n\n".join(parts)

    def _build_deterministic_context(self, linked_findings: list[DeterministicFinding]) -> str:
        if not linked_findings:
            return "None."
        return "\n".join(
            f"- [{f.check_id} | {f.severity.upper()}] {f.title}: {f.detail}"
            for f in linked_findings
        )

    async def _call_parse_with_retry(
        self,
        client: AsyncOpenAI,
        parse_kwargs: dict[str, Any],
        semaphore: asyncio.Semaphore,
    ) -> Any:
        async with semaphore:
            for attempt in range(3):
                try:
                    return await client.beta.chat.completions.parse(**parse_kwargs)
                except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1.5 * (2**attempt))
        raise RuntimeError("Unreachable retry state.")

    async def _evaluate_single_requirement(
        self,
        client: AsyncOpenAI,
        spec: SaMDRequirementSpec,
        index: DossierIndex,
        dossier_map: str,
        linked_findings: list[DeterministicFinding],
        semaphore: asyncio.Semaphore,
        *,
        enable_targeted_lookup: bool = True,
        max_lookup_rounds: int = 2,
    ) -> tuple[RequirementEvaluation, int, int]:
        pages = index.search_pages(spec.dossier_search_query, limit=4, max_per_file=2)
        statutory_ctx = self._build_statutory_context(spec)
        dossier_ctx = self._build_dossier_excerpts(pages)
        det_ctx = self._build_deterministic_context(linked_findings)

        system_prompt = (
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

        user_prompt = (
            f"REQUIREMENT TO ASSESS: {spec.requirement_id} — {spec.title}\n"
            f"AUDIT FOCUS: {spec.audit_focus}\n\n"
            f"--- AUTHORITATIVE EU MDR & MDCG TEXT (FROM DATABASE) ---\n{statutory_ctx}\n\n"
            f"--- LAYER-1 DETERMINISTIC FINDINGS (VERIFIED IN CODE) ---\n{det_ctx}\n\n"
            f"--- DOSSIER MAP (ALL UPLOADED FILES) ---\n{dossier_map}\n\n"
            f"--- INITIAL RETRIEVED DOSSIER EXCERPTS ---\n{dossier_ctx}\n"
        )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        total_p_toks = 0
        total_c_toks = 0
        verdict: Optional[_LLMRequirementVerdict] = None
        rounds = max_lookup_rounds if enable_targeted_lookup else 0

        for round_idx in range(rounds + 1):
            allow_tools = enable_targeted_lookup and round_idx < rounds
            parse_kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "response_format": _LLMRequirementVerdict,
            }
            if self.model.startswith(("gpt-4", "gpt-3.5")):
                parse_kwargs["temperature"] = 0.0
            if allow_tools:
                parse_kwargs["tools"] = LOOKUP_TOOLS
                parse_kwargs["tool_choice"] = "auto"

            try:
                completion = await self._call_parse_with_retry(client, parse_kwargs, semaphore)
            except BadRequestError:
                if not allow_tools:
                    raise
                # Graceful fallback for OpenAI-compatible endpoints that disallow tools + response_format together
                parse_kwargs.pop("tools", None)
                parse_kwargs.pop("tool_choice", None)
                completion = await self._call_parse_with_retry(client, parse_kwargs, semaphore)
                allow_tools = False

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
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments,
                                },
                            }
                            for tc in tool_calls
                        ],
                    }
                )
                for tc in tool_calls:
                    result_text = execute_lookup_tool(
                        tc.function.name,
                        tc.function.arguments,
                        index,
                        pages,
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": result_text,
                        }
                    )
                continue

            verdict = msg.parsed
            break

        if verdict is None:
            raise RuntimeError(f"Model returned empty structured output for {spec.requirement_id}.")

        # Programmatic Quote Verification against actual parsed source pages
        verified_evidence: list[EvidenceQuote] = []
        for q in verdict.evidence:
            page = index.get_page(q.source_file, q.page_number)
            if page is not None:
                ok, ratio = verify_quote_in_text(q.verbatim_quote, page.text)
            else:
                ok, ratio = False, 0.0
            verified_evidence.append(
                EvidenceQuote(
                    source_file=q.source_file,
                    page_number=q.page_number,
                    verbatim_quote=q.verbatim_quote,
                    verified_in_source=ok,
                    match_ratio=ratio,
                )
            )

        # Programmatic Statutory Citation Verification against SQLite DB
        citation_checks: list[CitationCheck] = []
        seen_refs: set[str] = set()
        for ref in verdict.cited_regulations or list(spec.mdr_display_refs):
            clean = ref.strip()
            if not clean or clean.lower() in seen_refs:
                continue
            seen_refs.add(clean.lower())
            exists, title = self.db.verify_reference_id(clean)
            citation_checks.append(
                CitationCheck(reference_id=clean, title=title, verified_in_db=exists)
            )

        evaluation = RequirementEvaluation(
            requirement_id=spec.requirement_id,
            title=spec.title,
            category=spec.category,
            mdr_references=list(spec.mdr_display_refs),
            status=verdict.status,
            confidence=verdict.confidence,
            summary=verdict.summary,
            evidence=verified_evidence,
            eu_mdr_gaps=verdict.eu_mdr_gaps,
            recommended_actions=verdict.recommended_actions,
            citations=citation_checks,
            retrieved_pages=[f"{p.source_file} (p.{p.page_number})" for p in pages],
        )
        evaluation = apply_deterministic_status_cap(evaluation, linked_findings)
        return evaluation, total_p_toks, total_c_toks

    async def _run_cross_document_check(
        self,
        client: AsyncOpenAI,
        evaluations: list[RequirementEvaluation],
        det_findings: list[DeterministicFinding],
        fmea_rows: list[FMEARow],
        soup_packages: list[str],
        semaphore: asyncio.Semaphore,
    ) -> tuple[list[CrossDocumentFinding], int, int]:
        """Run a single synthesis pass across all requirement verdicts to spot inter-document contradictions."""
        req_lines: list[str] = []
        for ev in evaluations:
            top_quote = f' | Quote: "{ev.evidence[0].verbatim_quote[:140]}" ({ev.evidence[0].source_file} p.{ev.evidence[0].page_number})' if ev.evidence else ""
            req_lines.append(f"- {ev.requirement_id} [{ev.status.upper()}] {ev.title}: {ev.summary}{top_quote}")

        det_lines = [f"- [{f.check_id} | {f.severity.upper()}] {f.title}" for f in det_findings]
        fmea_summary = (
            f"{len(fmea_rows)} FMEA rows ({sum(1 for r in fmea_rows if r.residual_acceptability == 'Unacceptable')} Unacceptable)"
            if fmea_rows
            else "No FMEA spreadsheet parsed."
        )
        soup_summary = ", ".join(soup_packages[:25]) if soup_packages else "No dependency manifest parsed."

        system_prompt = (
            "You are a lead EU MDR Notified Body technical documentation reviewer performing a final "
            "cross-document consistency check. Inspect the requirement assessments, deterministic findings, "
            "FMEA summary, and SOUP manifest below for genuine INTER-DOCUMENT CONTRADICTIONS or systemic mismatches "
            "(for example: intended population/age in IFU contradicting clinical study cohort; claimed standards or "
            "testing contradicting actual test plans; ML libraries in dependency manifests contradicting non-AI claims; "
            "stated OS/hardware requirements contradicting tested platforms; predicate/predecessor clinical data not "
            "matching the marketed device). Do NOT repeat single-requirement gaps; report ONLY cross-cutting inconsistencies "
            "(0 to 5 findings max). Return an empty list if none are clearly supported."
        )
        user_prompt = (
            "--- REQUIREMENT ASSESSMENTS ---\n" + "\n".join(req_lines) + "\n\n"
            "--- DETERMINISTIC FINDINGS ---\n" + ("\n".join(det_lines) or "None.") + "\n\n"
            f"--- FMEA SUMMARY ---\n{fmea_summary}\n\n"
            f"--- DECLARED MANIFEST PACKAGES ---\n{soup_summary}\n"
        )

        parse_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": _LLMCrossCheckResult,
        }
        if self.model.startswith(("gpt-4", "gpt-3.5")):
            parse_kwargs["temperature"] = 0.0

        completion = await self._call_parse_with_retry(client, parse_kwargs, semaphore)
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
    ) -> AuditReport:
        """Execute Layer 1 deterministic checks + Layer 2 evidence-anchored AI gap evaluation + Cross-Doc check."""
        if not self.api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured. Set it in .env or the environment before running AI verification."
            )

        det_findings, fmea_rows = run_deterministic_checks(documents, raw_files)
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

        index = DossierIndex(documents)
        dossier_map = index.build_dossier_map()
        client_kwargs: dict[str, Any] = {"api_key": self.api_key}
        if self.base_url:
            client_kwargs["base_url"] = self.base_url
        client = AsyncOpenAI(**client_kwargs)
        semaphore = asyncio.Semaphore(max_concurrency)

        total_reqs = len(specs)
        completed = 0
        results_by_id: dict[str, RequirementEvaluation] = {}
        total_prompt_tokens = 0
        total_completion_tokens = 0

        async def _run_one(spec: SaMDRequirementSpec) -> None:
            nonlocal completed, total_prompt_tokens, total_completion_tokens
            linked: list[DeterministicFinding] = []
            for cid in REQUIREMENT_DETERMINISTIC_LINKS.get(spec.requirement_id, ()):
                linked.extend(det_by_id.get(cid, []))
            ev, p_toks, c_toks = await self._evaluate_single_requirement(
                client,
                spec,
                index,
                dossier_map,
                linked,
                semaphore,
                enable_targeted_lookup=enable_targeted_lookup,
            )
            results_by_id[spec.requirement_id] = ev
            total_prompt_tokens += p_toks
            total_completion_tokens += c_toks
            completed += 1
            if progress_cb:
                progress_cb(completed, total_reqs, f"{spec.requirement_id}: {spec.title}")

        cross_findings: list[CrossDocumentFinding] = []
        try:
            await asyncio.gather(*(_run_one(spec) for spec in specs))
            ordered = [results_by_id[s.requirement_id] for s in specs]

            if enable_cross_check and ordered:
                soup_pkgs: list[str] = []
                for doc in documents:
                    if doc.file_type == "dependency" and doc.filename in raw_files:
                        soup_pkgs.extend(extract_dependencies_from_manifest(doc.filename, raw_files[doc.filename]))
                cross_findings, x_p, x_c = await self._run_cross_document_check(
                    client, ordered, det_findings, fmea_rows, sorted(set(soup_pkgs)), semaphore
                )
                total_prompt_tokens += x_p
                total_completion_tokens += x_c
        finally:
            index.close()
            await client.close()

        total_quotes = sum(len(r.evidence) for r in ordered)
        verified_quotes = sum(1 for r in ordered for q in r.evidence if q.verified_in_source)
        total_cits = sum(len(r.citations) for r in ordered)
        verified_cits = sum(1 for r in ordered for c in r.citations if c.verified_in_db)

        usage = TokenUsage(
            model=self.model,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            total_tokens=total_prompt_tokens + total_completion_tokens,
            estimated_cost_usd=estimate_cost_usd(
                self.model, total_prompt_tokens, total_completion_tokens
            ),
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
            total_quotes=total_quotes,
            verified_quotes=verified_quotes,
            total_citations=total_cits,
            verified_citations=verified_cits,
        )

    def run_audit(
        self,
        dossier_name: str,
        documents: list[ParsedDocument],
        raw_files: dict[str, bytes],
        dossier_source: str = "",
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> AuditReport:
        return asyncio.run(
            self.run_audit_async(
                dossier_name=dossier_name,
                documents=documents,
                raw_files=raw_files,
                dossier_source=dossier_source,
                progress_cb=progress_cb,
            )
        )
