from __future__ import annotations

from openai import AsyncOpenAI

from samd_verifier.auditor.engine import SaMDAuditor, StatutoryRepository
from samd_verifier.auditor.guardrails import (
    CitationVerifier,
    apply_deterministic_status_cap,
    verify_evidence_quotes,
    verify_statutory_citations,
)
from samd_verifier.auditor.llm import OpenAILLMClient, StructuredLLMClient
from samd_verifier.auditor.schemas import (
    MODEL_PRICING_PER_1M,
    _LLMCrossCheckResult,
    _LLMCrossFinding,
    _LLMQuote,
    _LLMRequirementVerdict,
    estimate_cost_usd,
)
from samd_verifier.auditor.tools import LOOKUP_TOOLS, execute_lookup_tool
from samd_verifier.verification import verify_quote_in_text

__all__ = [
    "AsyncOpenAI",
    "CitationVerifier",
    "LOOKUP_TOOLS",
    "MODEL_PRICING_PER_1M",
    "OpenAILLMClient",
    "SaMDAuditor",
    "StatutoryRepository",
    "StructuredLLMClient",
    "_LLMCrossCheckResult",
    "_LLMCrossFinding",
    "_LLMQuote",
    "_LLMRequirementVerdict",
    "apply_deterministic_status_cap",
    "estimate_cost_usd",
    "execute_lookup_tool",
    "verify_evidence_quotes",
    "verify_quote_in_text",
    "verify_statutory_citations",
]
