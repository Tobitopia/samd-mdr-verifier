from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from samd_verifier import __version__
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.ingestion import (
    extract_dependencies_from_manifest,
    load_dossier_from_directory,
    normalize_residual_acceptability,
    parse_document_bytes,
)
from samd_verifier.models import DocumentPage, ParsedDocument
from samd_verifier.web import MAX_SINGLE_FILE_BYTES, app


def test_normalize_residual_acceptability_uses_word_boundaries() -> None:
    assert normalize_residual_acceptability("Follow-up required") == "Unspecified"
    assert normalize_residual_acceptability("Highlighted for PRRC review") == "Unspecified"
    assert normalize_residual_acceptability("High residual risk") == "Unacceptable"
    assert normalize_residual_acceptability("Low risk") == "Acceptable"
    assert normalize_residual_acceptability("Not acceptable") == "Unacceptable"
    assert normalize_residual_acceptability("Broadly acceptable") == "Acceptable"


def test_soup_word_boundary_matching_and_pyproject_toml_parsing() -> None:
    pyproject = (
        b'[project]\n'
        b'name = "demo-samd"\n'
        b'dependencies = [\n'
        b'  "fastapi>=0.115.0",\n'
        b'  "six>=1.16.0",\n'
        b'  "scikit-learn>=1.5.0",\n'
        b']\n'
    )
    pkgs = extract_dependencies_from_manifest("pyproject.toml", pyproject)
    assert pkgs == ["fastapi", "scikit-learn", "six"]

    # Prose contains "sixteen" and "scikit_learn" (underscore form) and "fastapi",
    # so "six" MUST still be flagged as undocumented while "scikit-learn" is recognized.
    arch = b"The device supports patients sixteen years and older using fastapi and scikit_learn."
    docs = [
        parse_document_bytes("pyproject.toml", pyproject),
        parse_document_bytes("architecture.md", arch),
    ]
    findings, _ = run_deterministic_checks(docs, {"pyproject.toml": pyproject, "architecture.md": arch})
    soup_findings = [f for f in findings if f.check_id == "DET-SOUP-01"]
    assert len(soup_findings) == 1
    assert "six" in soup_findings[0].detail
    assert "fastapi" not in soup_findings[0].detail
    assert "scikit-learn" not in soup_findings[0].detail


def test_load_dossier_from_directory_scans_nested_subfolders(tmp_path: Path) -> None:
    sub = tmp_path / "01_Risk"
    sub.mkdir()
    (sub / "risk_notes.md").write_text("ISO 14971 risk analysis", encoding="utf-8")
    (tmp_path / "intended_purpose.md").write_text("Intended purpose", encoding="utf-8")

    docs, raw_map = load_dossier_from_directory(tmp_path)
    names = sorted(d.filename for d in docs)
    assert names == ["01_Risk/risk_notes.md", "intended_purpose.md"]
    assert set(raw_map.keys()) == set(names)


def test_scanned_page_check_ids_do_not_collide_for_shared_prefixes() -> None:
    doc1 = ParsedDocument(
        filename="01_Technical_File_Part_A.pdf",
        file_type="pdf",
        page_count=1,
        total_chars=10,
        scanned_pages=[1],
        pages=[DocumentPage(source_file="01_Technical_File_Part_A.pdf", page_number=1, text="scan", char_count=4, is_scanned_warning=True)],
    )
    doc2 = ParsedDocument(
        filename="01_Technical_File_Part_B.pdf",
        file_type="pdf",
        page_count=1,
        total_chars=10,
        scanned_pages=[1],
        pages=[DocumentPage(source_file="01_Technical_File_Part_B.pdf", page_number=1, text="scan", char_count=4, is_scanned_warning=True)],
    )
    findings, _ = run_deterministic_checks([doc1, doc2], {})
    qual_ids = [f.check_id for f in findings if f.category == "document_quality"]
    assert len(qual_ids) == 2
    assert len(set(qual_ids)) == 2


def test_web_upload_sanitizes_filenames_enforces_limits_and_matches_version() -> None:
    assert app.version == __version__
    client = TestClient(app)

    # Filename path traversal (POSIX and Windows separators) is stripped to basename
    res = client.post(
        "/api/upload",
        data={"dossier_name": "Sanitized Test", "run_ai": "false"},
        files=[
            ("files", ("../../evil/notes.md", b"Intended purpose test", "text/markdown")),
            ("files", (r"..\..\evil\spec.md", b"Software architecture", "text/markdown")),
        ],
    )
    assert res.status_code == 200
    uploaded_names = [d["filename"] for d in res.json()["report"]["documents"]]
    assert uploaded_names == ["notes.md", "spec.md"]

    # Oversized single file rejected with 413
    oversized = b"x" * (MAX_SINGLE_FILE_BYTES + 1)
    res_big = client.post(
        "/api/upload",
        data={"dossier_name": "Too Big", "run_ai": "false"},
        files=[("files", ("huge.txt", oversized, "text/plain"))],
    )
    assert res_big.status_code == 413

    # Index HTML links separate stylesheet/script, and app.js escapes single quotes via data-* attributes
    html = client.get("/").text
    assert "/static/styles.css" in html
    assert "/static/app.js" in html
    assert client.get("/static/styles.css").status_code == 200

    app_js = client.get("/static/app.js").text
    assert "&#39;" in app_js
    assert "jumpToCitation(this.dataset.ref)" in app_js
    assert "jumpToCitation('${esc(" not in app_js

    # Restore tidepool preset for any subsequent tests
    client.post("/api/preset/tidepool_loop")
