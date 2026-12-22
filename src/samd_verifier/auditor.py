from __future__ import annotations

import asyncio
import difflib
import re
from typing import Callable, Literal, Optional

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, Field

from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.ingestion import DossierIndex
from samd_verifier.models import (
    AuditReport,
    CitationCheck,
    DocumentPage,
    EvidenceQuote,
    ParsedDocument,
    RequirementEvaluation,
    TokenUsage,
)
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import SAMD_EU_MDR_REQUIREMENTS, SaMDRequirementSpec


# OpenAI pricing per 1M tokens (USD) for transparent cost accounting
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
}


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


class SaMDAuditor:
    """Evidence-anchored EU MDR Pre-Audit Engine for SaMD Technical Documentation."""

    def __init__(
        self,
        regulatory_db: Optional[RegulatoryDB] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ) -> None:
        self.db = regulatory_db or RegulatoryDB()
        self.db.ensure_built()
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.openai_model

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

    async def _evaluate_single_requirement(
        self,
        client: AsyncOpenAI,
        spec: SaMDRequirementSpec,
        index: DossierIndex,
        semaphore: asyncio.Semaphore,
    ) -> tuple[RequirementEvaluation, int, int]:
        pages = index.search_pages(spec.dossier_search_query, limit=4, max_per_file=2)
        statutory_ctx = self._build_statutory_context(spec)
        dossier_ctx = self._build_dossier_excerpts(pages)

        system_prompt = (
            "You are a senior European Union MDR (2017/745) Notified Body Technical Documentation Assessor "
            "specializing in Software as a Medical Device (SaMD / MDSW). "
            "Evaluate the provided technical documentation excerpts objectively against the provided EU MDR statutory text and checklists.\n\n"
            "STRICT CALIBRATION RULES:\n"
            "1. Ground EVERY factual claim strictly in the provided dossier excerpts. Never invent evidence.\n"
            "2. Every item in `evidence` MUST copy an exact, contiguous verbatim quote directly from the excerpt "
            "(25-220 chars) with its exact `source_file` and `page_number`. Do NOT paraphrase quotes or use ellipses '...'.\n"
            "3. Calibrate status sharply across all three levels:\n"
            "   - 'covered': Substantial objective evidence directly satisfies the EU MDR requirement with no major gaps.\n"
            "   - 'partial_gap': Genuine technical/clinical/risk substance exists (e.g., FDA 510(k) V&V, ISO 14971 hazard analysis, clinical study) "
            "that transfers partially, but specific EU MDR obligations (AFAP, CER, EU IFU, system-level test evidence) remain open.\n"
            "   - 'missing': The EU MDR statutory deliverable is completely absent (for example, ONLY US FDA Class II classification appears "
            "with zero EU MDR Annex VIII Rule 11 rationale, or zero EU Annex III PMS/PSUR/PMCF plan exists). Do NOT call a completely absent "
            "EU statutory deliverable 'partial_gap' merely because a US FDA equivalent was mentioned.\n"
            "4. Distinguish clearly between strong technical/FDA evidence and missing EU MDR-specific obligations."
        )

        user_prompt = (
            f"REQUIREMENT TO ASSESS: {spec.requirement_id} — {spec.title}\n"
            f"AUDIT FOCUS: {spec.audit_focus}\n\n"
            f"--- AUTHORITATIVE EU MDR & MDCG TEXT (FROM DATABASE) ---\n{statutory_ctx}\n\n"
            f"--- RETRIEVED DOSSIER EXCERPTS ---\n{dossier_ctx}\n"
        )

        parse_kwargs: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": _LLMRequirementVerdict,
        }
        # Only legacy GPT-3.5/GPT-4 models accept temperature=0.0; newer reasoning/GPT-5+/6+ models require default
        if self.model.startswith(("gpt-4", "gpt-3.5")):
            parse_kwargs["temperature"] = 0.0

        async with semaphore:
            completion = None
            for attempt in range(3):
                try:
                    completion = await client.beta.chat.completions.parse(**parse_kwargs)
                    break
                except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1.5 * (2**attempt))
            assert completion is not None

        verdict = completion.choices[0].message.parsed
        if verdict is None:
            raise RuntimeError(f"Model returned empty structured output for {spec.requirement_id}.")

        p_toks = completion.usage.prompt_tokens if completion.usage else 0
        c_toks = completion.usage.completion_tokens if completion.usage else 0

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
        return evaluation, p_toks, c_toks

    async def run_audit_async(
        self,
        dossier_name: str,
        documents: list[ParsedDocument],
        raw_files: dict[str, bytes],
        dossier_source: str = "",
        max_concurrency: int = 4,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> AuditReport:
        """Execute Layer 1 deterministic checks + Layer 2 evidence-anchored AI gap evaluation."""
        if not self.api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured. Set it in .env or the environment before running AI verification."
            )

        det_findings, _ = run_deterministic_checks(documents, raw_files)
        index = DossierIndex(documents)
        client = AsyncOpenAI(api_key=self.api_key)
        semaphore = asyncio.Semaphore(max_concurrency)

        total_reqs = len(SAMD_EU_MDR_REQUIREMENTS)
        completed = 0
        results_by_id: dict[str, RequirementEvaluation] = {}
        total_prompt_tokens = 0
        total_completion_tokens = 0

        async def _run_one(spec: SaMDRequirementSpec) -> None:
            nonlocal completed, total_prompt_tokens, total_completion_tokens
            ev, p_toks, c_toks = await self._evaluate_single_requirement(client, spec, index, semaphore)
            results_by_id[spec.requirement_id] = ev
            total_prompt_tokens += p_toks
            total_completion_tokens += c_toks
            completed += 1
            if progress_cb:
                progress_cb(completed, total_reqs, f"{spec.requirement_id}: {spec.title}")

        try:
            await asyncio.gather(*(_run_one(spec) for spec in SAMD_EU_MDR_REQUIREMENTS))
        finally:
            index.close()
            await client.close()

        ordered = [results_by_id[s.requirement_id] for s in SAMD_EU_MDR_REQUIREMENTS]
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
