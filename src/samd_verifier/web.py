from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

from samd_verifier import __version__
from samd_verifier.auditor import SaMDAuditor
from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.export import export_docx_bytes, export_xlsx_bytes
from samd_verifier.ingestion import load_dossier_from_directory, parse_document_bytes
from samd_verifier.models import AuditReport, FMEARow, ParsedDocument
from samd_verifier.regulatory_db import RegulatoryDB
from samd_verifier.requirements import (
    SAMD_EU_AI_ACT_REQUIREMENTS,
    SAMD_EU_MDR_REQUIREMENTS,
    detect_ai_ml_indicators,
)


STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_FILES = 50
MAX_SINGLE_FILE_BYTES = 25 * 1024 * 1024
MAX_TOTAL_UPLOAD_BYTES = 100 * 1024 * 1024

app = FastAPI(
    title="SaMD EU MDR Verifier",
    version=__version__,
    description="Deterministic + Evidence-Anchored EU MDR Pre-Audit Workbench for SaMD.",
)

_db = RegulatoryDB()


class _AppState:
    """Simple single-user local workbench state for the active dossier & report."""

    def __init__(self) -> None:
        self.dossier_key: str = "tidepool_loop"
        self.dossier_name: str = "Tidepool Loop (FDA K203689)"
        self.dossier_source: str = "Real public FDA 510(k) K203689 submission (CC BY-SA 4.0)"
        self.documents: list[ParsedDocument] = []
        self.raw_files: dict[str, bytes] = {}
        self.fmea_rows: list[FMEARow] = []
        self.report: Optional[AuditReport] = None
        self._initialized: bool = False

    def ensure_loaded(self) -> None:
        if not self._initialized:
            self.load_preset("tidepool_loop")
            self._initialized = True

    def load_preset(self, key: str) -> dict[str, Any]:
        _db.ensure_built()
        if key == "tidepool_loop":
            self.dossier_key = "tidepool_loop"
            self.dossier_name = "Tidepool Loop (FDA K203689)"
            self.dossier_source = "Real public FDA 510(k) K203689 submission · 10 PDFs · CC BY-SA 4.0"
            if settings.cached_sample_report_path.exists():
                cached = AuditReport.model_validate_json(
                    settings.cached_sample_report_path.read_text(encoding="utf-8")
                )
                self.report = cached
                self.documents = cached.documents
                self.raw_files = {}
                self.fmea_rows = []
            else:
                docs, raw = load_dossier_from_directory(settings.sample_dossier_dir)
                det, fmea = run_deterministic_checks(docs, raw)
                self.documents = docs
                self.raw_files = raw
                self.fmea_rows = fmea
                self.report = AuditReport(
                    dossier_name=self.dossier_name,
                    dossier_source=self.dossier_source,
                    documents=docs,
                    deterministic_findings=det,
                )
        elif key == "mini_fmea_soup":
            self.dossier_key = "mini_fmea_soup"
            self.dossier_name = "CardioTriage SaMD (FMEA & SOUP Validation)"
            self.dossier_source = "Bundled deterministic validation fixture · Excel FMEA + requirements.txt"
            docs, raw = load_dossier_from_directory(settings.mini_fmea_dossier_dir)
            det, fmea = run_deterministic_checks(docs, raw)
            self.documents = docs
            self.raw_files = raw
            self.fmea_rows = fmea
            self.report = AuditReport(
                dossier_name=self.dossier_name,
                dossier_source=self.dossier_source,
                documents=docs,
                deterministic_findings=det,
            )
        else:
            raise HTTPException(status_code=404, detail=f"Unknown preset '{key}'.")
        return self.to_payload()

    def to_payload(self) -> dict[str, Any]:
        _db.ensure_built()
        ai_indicators = detect_ai_ml_indicators(self.documents, self.raw_files)
        req_total = len(SAMD_EU_MDR_REQUIREMENTS) + (
            len(SAMD_EU_AI_ACT_REQUIREMENTS) if ai_indicators else 0
        )
        return {
            "dossier_key": self.dossier_key,
            "model": settings.openai_model,
            "db_stats": _db.stats(),
            "ai_indicators": ai_indicators,
            "applicable_requirement_count": req_total,
            "fmea_rows": [r.model_dump() for r in self.fmea_rows],
            "report": self.report.model_dump() if self.report else None,
        }


state = _AppState()


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
def get_state() -> dict[str, Any]:
    state.ensure_loaded()
    return state.to_payload()


@app.post("/api/preset/{preset_key}")
def switch_preset(preset_key: str) -> dict[str, Any]:
    return state.load_preset(preset_key)


@app.post("/api/upload")
async def upload_custom_dossier(
    dossier_name: str = Form("Custom SaMD Dossier"),
    run_ai: bool = Form(False),
    files: list[UploadFile] = File(...),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one file.")
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Too many files uploaded ({len(files)}); maximum allowed is {MAX_UPLOAD_FILES}.",
        )

    docs: list[ParsedDocument] = []
    raw_map: dict[str, bytes] = {}
    total_bytes = 0
    for uf in files:
        raw_name = (uf.filename or "uploaded_file.txt").replace("\\", "/")
        fname = Path(raw_name).name
        if not fname or fname in {".", ".."}:
            fname = "uploaded_file.txt"
        content = await uf.read(MAX_SINGLE_FILE_BYTES + 1)
        if len(content) > MAX_SINGLE_FILE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File '{fname}' exceeds the {MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB per-file limit.",
            )
        total_bytes += len(content)
        if total_bytes > MAX_TOTAL_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Total upload exceeds the {MAX_TOTAL_UPLOAD_BYTES // (1024 * 1024)} MB limit.",
            )
        raw_map[fname] = content
        docs.append(parse_document_bytes(fname, content))

    det, fmea = run_deterministic_checks(docs, raw_map)
    state.dossier_key = "custom"
    state.dossier_name = dossier_name.strip() or "Custom SaMD Dossier"
    state.dossier_source = f"User upload · {len(docs)} file(s)"
    state.documents = docs
    state.raw_files = raw_map
    state.fmea_rows = fmea

    if run_ai:
        try:
            auditor = SaMDAuditor(regulatory_db=_db)
            state.report = await auditor.run_audit_async(
                dossier_name=state.dossier_name,
                documents=docs,
                raw_files=raw_map,
                dossier_source=state.dossier_source,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"AI audit failed: {exc}")
    else:
        state.report = AuditReport(
            dossier_name=state.dossier_name,
            dossier_source=state.dossier_source,
            documents=docs,
            deterministic_findings=det,
        )
    return state.to_payload()


@app.post("/api/audit/run")
async def run_live_audit() -> dict[str, Any]:
    state.ensure_loaded()
    # Ensure raw bytes are loaded for preset directories if we loaded from cached JSON
    if not state.raw_files and state.dossier_key == "tidepool_loop":
        state.documents, state.raw_files = load_dossier_from_directory(settings.sample_dossier_dir)
    elif not state.raw_files and state.dossier_key == "mini_fmea_soup":
        state.documents, state.raw_files = load_dossier_from_directory(settings.mini_fmea_dossier_dir)

    if not state.documents:
        raise HTTPException(status_code=400, detail="No documents loaded to audit.")

    try:
        auditor = SaMDAuditor(regulatory_db=_db)
        report = await auditor.run_audit_async(
            dossier_name=state.dossier_name,
            documents=state.documents,
            raw_files=state.raw_files,
            dossier_source=state.dossier_source,
        )
        state.report = report
        return state.to_payload()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Live AI audit failed: {exc}")


@app.get("/api/export/{fmt}")
def export_report(fmt: str) -> Response:
    state.ensure_loaded()
    if not state.report:
        raise HTTPException(status_code=404, detail="No report loaded.")
    if fmt == "docx":
        data = export_docx_bytes(state.report)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": 'attachment; filename="eu_mdr_samd_pre_audit.docx"'},
        )
    if fmt == "xlsx":
        data = export_xlsx_bytes(state.report)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="eu_mdr_samd_gap_matrix.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="Supported formats: docx, xlsx")


@app.get("/api/law/search")
def search_law(
    q: str = Query("Rule 11 software", min_length=1),
    doc_type: Optional[str] = Query(None),
    limit: int = Query(15, ge=1, le=30),
) -> dict[str, Any]:
    _db.ensure_built()
    hits = _db.search(q, limit=limit, doc_type=None if (not doc_type or doc_type == "all") else doc_type)
    return {"query": q, "results": hits}


@app.get("/api/law/node/{node_id}")
def get_law_node(node_id: str) -> dict[str, Any]:
    _db.ensure_built()
    node = _db.get_node(node_id)
    if not node:
        raise HTTPException(status_code=404, detail=f"Statutory node '{node_id}' not found.")
    refs = _db.get_cross_references(node_id, limit=14)
    return {"node": node, "cross_references": refs}
