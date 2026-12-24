from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

# OpenAI pricing per 1M tokens (USD) for transparent cost accounting
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
}


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> Optional[float]:
    """Return estimated USD cost for known models, or None when model pricing is not listed."""
    pricing = MODEL_PRICING_PER_1M.get(model)
    if pricing is None:
        return None
    in_price, out_price = pricing
    return round((prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000, 5)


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
