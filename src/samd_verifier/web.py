from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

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


@dataclass(frozen=True)
class PresetSpec:
    """Declarative bundled sample dossier configuration (Open/Closed preset registry)."""

    key: str
    name: str
    source: str
    dossier_dir: Path
    cached_report_path: Optional[Path] = None


PRESETS: dict[str, PresetSpec] = {
    "tidepool_loop": PresetSpec(
        key="tidepool_loop",
        name="Tidepool Loop (FDA K203689)",
        source="Real public FDA 510(k) K203689 submission · 10 PDFs · CC BY-SA 4.0",
        dossier_dir=settings.sample_dossier_dir,
        cached_report_path=settings.cached_sample_report_path,
    ),
    "mini_fmea_soup": PresetSpec(
        key="mini_fmea_soup",
        name="CardioTriage SaMD (FMEA & SOUP Validation)",
        source="Bundled deterministic validation fixture · Excel FMEA + requirements.txt",
        dossier_dir=settings.mini_fmea_dossier_dir,
    ),
}

app = FastAPI(
    title="SaMD EU MDR Verifier",
    version=__version__,
    description="Deterministic + Evidence-Anchored EU MDR Pre-Audit Workbench for SaMD.",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_db = RegulatoryDB()


class WorkbenchState:
    """Single-user local workbench state managing the active dossier, FMEA rows, and audit report."""

    def __init__(self, db: RegulatoryDB) -> None:
        self._db = db
        self.dossier_key: str = "tidepool_loop"
        self.dossier_name: str = PRESETS["tidepool_loop"].name
        self.dossier_source: str = PRESETS["tidepool_loop"].source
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
        preset = PRESETS.get(key)
        if preset is None:
            raise HTTPException(status_code=404, detail=f"Unknown preset '{key}'.")
        self._db.ensure_built()
        self.dossier_key = preset.key
        self.dossier_name = preset.name
        self.dossier_source = preset.source

        if preset.cached_report_path and preset.cached_report_path.exists():
            cached = AuditReport.model_validate_json(preset.cached_report_path.read_text(encoding="utf-8"))
            self.report = cached
            self.documents = cached.documents
            self.raw_files = {}
            self.fmea_rows = []
        else:
            docs, raw = load_dossier_from_directory(preset.dossier_dir)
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
        return self.to_payload()

    def ensure_raw_files_for_preset(self) -> None:
        if self.raw_files:
            return
        preset = PRESETS.get(self.dossier_key)
        if preset is not None:
            self.documents, self.raw_files = load_dossier_from_directory(preset.dossier_dir)

    def to_payload(self) -> dict[str, Any]:
        self._db.ensure_built()
        ai_indicators = detect_ai_ml_indicators(self.documents, self.raw_files)
        req_total = len(SAMD_EU_MDR_REQUIREMENTS) + (
            len(SAMD_EU_AI_ACT_REQUIREMENTS) if ai_indicators else 0
        )
        return {
            "dossier_key": self.dossier_key,
            "model": settings.openai_model,
            "db_stats": self._db.stats(),
            "ai_indicators": ai_indicators,
            "applicable_requirement_count": req_total,
            "fmea_rows": [r.model_dump() for r in self.fmea_rows],
            "report": self.report.model_dump() if self.report else None,
        }


state = WorkbenchState(_db)


def _sanitize_upload_filename(raw_filename: Optional[str]) -> str:
    raw_name = (raw_filename or "uploaded_file.txt").replace("\\", "/")
    fname = Path(raw_name).name
    return fname if fname and fname not in {".", ".."} else "uploaded_file.txt"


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
        fname = _sanitize_upload_filename(uf.filename)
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
    state.ensure_raw_files_for_preset()
    if not state.documents:
        raise HTTPException(status_code=400, detail="No documents loaded to audit.")

    try:
        auditor = SaMDAuditor(regulatory_db=_db)
        state.report = await auditor.run_audit_async(
            dossier_name=state.dossier_name,
            documents=state.documents,
            raw_files=state.raw_files,
            dossier_source=state.dossier_source,
        )
        return state.to_payload()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Live AI audit failed: {exc}")


@app.get("/api/export/{fmt}")
def export_report(fmt: str) -> Response:
    state.ensure_loaded()
    if not state.report:
        raise HTTPException(status_code=404, detail="No report loaded.")
    if fmt == "docx":
        return Response(
            content=export_docx_bytes(state.report),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": 'attachment; filename="eu_mdr_samd_pre_audit.docx"'},
        )
    if fmt == "xlsx":
        return Response(
            content=export_xlsx_bytes(state.report),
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
    return {"node": node, "cross_references": _db.get_cross_references(node_id, limit=14)}
