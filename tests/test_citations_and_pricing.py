from __future__ import annotations

import io

import docx

from samd_verifier.auditor import estimate_cost_usd
from samd_verifier.export import export_docx_bytes
from samd_verifier.models import AuditReport, TokenUsage
from samd_verifier.regulatory_db import RegulatoryDB


def test_verify_reference_id_maps_iso_iec_clauses_and_rejects_invalid_ones() -> None:
    db = RegulatoryDB()

    ok, title = db.verify_reference_id("ISO 14971:2019 Clauses 4–7")
    assert ok and "Clauses 4–7" in title

    ok, title = db.verify_reference_id("ISO 14971:2019 Clauses 8–10")
    assert ok and "Clauses 8–10" in title

    ok, _ = db.verify_reference_id("ISO 14971 Clause 999")
    assert not ok

    ok, title = db.verify_reference_id("IEC 62304 Cl. 5")
    assert ok and "Clauses 4.3 & 5" in title

    ok, title = db.verify_reference_id("IEC 62304 Cl. 5.3.3")
    assert ok and "Clauses 4.3 & 5" in title

    ok, title = db.verify_reference_id("IEC 62304 Clause 6")
    assert ok and "Clauses 6–9" in title

    ok, _ = db.verify_reference_id("IEC 62304 Clause 99")
    assert not ok

    ok, title = db.verify_reference_id("IEC 62366-1 Clause 5.9")
    assert ok and "Clause 5" in title

    ok, _ = db.verify_reference_id("IEC 62366-1 Clause 99")
    assert not ok

    ok, title = db.verify_reference_id("ISO 13485 Cl. 8.2")
    assert ok and "Clauses 7.3 & 8.2" in title

    ok, _ = db.verify_reference_id("ISO 13485 Cl. 99")
    assert not ok


def test_verify_reference_id_validates_mdr_sections_paragraphs_and_rules() -> None:
    db = RegulatoryDB()

    assert db.verify_reference_id("Annex II §1.1(a)")[0] is True
    assert db.verify_reference_id("Annex II §3")[0] is True
    assert db.verify_reference_id("Annex II §99")[0] is False

    assert db.verify_reference_id("Article 2(12)")[0] is True
    assert db.verify_reference_id("Article 2(99)")[0] is False

    assert db.verify_reference_id("Article 61(1)")[0] is True
    assert db.verify_reference_id("Article 61(99)")[0] is False

    assert db.verify_reference_id("Annex I GSPR 17.4")[0] is True
    assert db.verify_reference_id("Annex I GSPR 99")[0] is False

    assert db.verify_reference_id("Annex VIII Rule 11")[0] is True
    assert db.verify_reference_id("Annex VIII Rule 99")[0] is False

    assert db.verify_reference_id("EU MDR Annex ZA")[0] is False
    assert db.verify_reference_id("EU AI Act Article 15")[0] is True
    assert db.verify_reference_id("EU AI Act Article 999")[0] is False


def test_estimate_cost_usd_returns_none_for_unknown_models_and_docx_handles_none() -> None:
    known = estimate_cost_usd("gpt-4o-mini", 10_000, 2_000)
    assert known is not None and known > 0

    unknown = estimate_cost_usd("gpt-6-luna", 10_000, 2_000)
    assert unknown is None

    report = AuditReport(
        dossier_name="Unknown Model Cost Check",
        usage=TokenUsage(
            model="gpt-6-luna",
            prompt_tokens=10_000,
            completion_tokens=2_000,
            total_tokens=12_000,
            estimated_cost_usd=None,
        ),
    )
    docx_bytes = export_docx_bytes(report)
    parsed = docx.Document(io.BytesIO(docx_bytes))
    full_text = "\n".join(p.text for p in parsed.paragraphs)
    assert "cost N/A" in full_text
