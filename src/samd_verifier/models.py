from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from pydantic import BaseModel, Field


# --- Parsed Dossier Models ---

class DocumentPage(BaseModel):
    """A single page or logical section extracted from an uploaded technical file."""

    source_file: str
    page_number: int = Field(..., ge=1)
    text: str
    char_count: int = 0
    is_scanned_warning: bool = False


class ParsedDocument(BaseModel):
    """Structured representation of an ingested PDF, DOCX, XLSX, or text/Markdown file."""

    filename: str
    file_type: Literal["pdf", "docx", "xlsx", "csv", "markdown", "text", "dependency"]
    page_count: int
    total_chars: int
    scanned_pages: list[int] = Field(default_factory=list)
    pages: list[DocumentPage] = Field(default_factory=list)


class FMEARow(BaseModel):
    """Normalized ISO 14971 FMEA risk table row."""

    row_number: int
    hazard_id: str
    hazard: str
    harm: str = ""
    initial_severity: str = ""
    initial_probability: str = ""
    mitigation: str = ""
    verification_ref: str = ""
    residual_risk: str = ""
    residual_acceptability: Literal["Acceptable", "Unacceptable", "Unspecified"] = "Unspecified"


# --- Deterministic Check Models ---

class DeterministicFinding(BaseModel):
    """Zero-LLM, 100% reproducible technical file check finding."""

    check_id: str
    category: Literal["annex_ii_structure", "fmea_integrity", "soup_tracking", "id_traceability", "document_quality"]
    severity: Literal["high", "medium", "info"]
    title: str
    detail: str
    source_files: list[str] = Field(default_factory=list)


# --- Evidence-Anchored AI Assessment Models ---

class EvidenceQuote(BaseModel):
    """Exact quote from a dossier file, programmatically verified against extracted text."""

    source_file: str = Field(..., description="Exact filename from the dossier.")
    page_number: int = Field(..., ge=1, description="Exact 1-based page number from the dossier.")
    verbatim_quote: str = Field(
        ...,
        description="Exact, unmodified short substring copied verbatim from that file and page (15-240 chars).",
    )
    verified_in_source: bool = Field(
        default=False,
        description="Set programmatically after LLM output: True only if quote matches source text.",
    )
    match_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class CitationCheck(BaseModel):
    """Statutory reference cited in an assessment, programmatically checked against SQLite."""

    reference_id: str
    title: str = ""
    verified_in_db: bool = False


class RequirementEvaluation(BaseModel):
    """Assessment of a single EU MDR SaMD requirement against the dossier."""

    requirement_id: str
    title: str
    category: str
    mdr_references: list[str] = Field(default_factory=list)
    status: Literal["covered", "partial_gap", "missing"]
    confidence: Literal["high", "medium", "low"] = "medium"
    summary: str
    evidence: list[EvidenceQuote] = Field(default_factory=list)
    eu_mdr_gaps: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    citations: list[CitationCheck] = Field(default_factory=list)
    retrieved_pages: list[str] = Field(default_factory=list)


class CrossDocumentFinding(BaseModel):
    """Inter-document contradiction or systemic mismatch detected across the full dossier."""

    finding_id: str
    severity: Literal["high", "medium", "info"]
    title: str
    detail: str
    conflicting_sources: list[str] = Field(default_factory=list)
    recommended_action: str = ""


class TokenUsage(BaseModel):
    """Transparent LLM token and cost tracking."""

    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: Optional[float] = None


class AuditReport(BaseModel):
    """Complete SaMD EU MDR Pre-Audit Report combining deterministic + AI findings."""

    dossier_name: str
    dossier_source: str = ""
    generated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    )
    documents: list[ParsedDocument] = Field(default_factory=list)
    deterministic_findings: list[DeterministicFinding] = Field(default_factory=list)
    requirements: list[RequirementEvaluation] = Field(default_factory=list)
    cross_document_findings: list[CrossDocumentFinding] = Field(default_factory=list)
    usage: Optional[TokenUsage] = None

    # Grounding & summary metrics
    covered_count: int = 0
    partial_gap_count: int = 0
    missing_count: int = 0
    total_quotes: int = 0
    verified_quotes: int = 0
    total_citations: int = 0
    verified_citations: int = 0
