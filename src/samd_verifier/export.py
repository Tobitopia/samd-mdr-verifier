from __future__ import annotations

import io
from pathlib import Path

import docx
from docx.shared import Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from samd_verifier.models import AuditReport


STATUS_LABELS = {
    "covered": "COVERED",
    "partial_gap": "PARTIAL GAP",
    "missing": "MISSING",
}

STATUS_FILLS = {
    "covered": PatternFill("solid", fgColor="DCFCE7"),
    "partial_gap": PatternFill("solid", fgColor="FEF3C7"),
    "missing": PatternFill("solid", fgColor="FEE2E2"),
}


def export_docx_bytes(report: AuditReport) -> bytes:
    """Generate a genuine, well-formatted Microsoft Word (.docx) EU MDR Pre-Audit Report."""
    doc = docx.Document()

    # Title block
    title = doc.add_heading("EU MDR 2017/745 SaMD Pre-Audit & Gap Report", level=0)
    title.runs[0].font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    meta = doc.add_paragraph()
    meta.add_run("Dossier: ").bold = True
    meta.add_run(f"{report.dossier_name}\n")
    if report.dossier_source:
        meta.add_run("Source: ").bold = True
        meta.add_run(f"{report.dossier_source}\n")
    meta.add_run("Generated: ").bold = True
    meta.add_run(f"{report.generated_at}\n")
    meta.add_run("Files Audited: ").bold = True
    meta.add_run(
        f"{len(report.documents)} files ({sum(d.page_count for d in report.documents)} pages)\n"
    )
    if report.usage:
        cost_str = (
            f"${report.usage.estimated_cost_usd:.4f}"
            if report.usage.estimated_cost_usd is not None
            else "cost N/A"
        )
        meta.add_run("Verification Integrity: ").bold = True
        meta.add_run(
            f"Quotes verified in source: {report.verified_quotes}/{report.total_quotes} | "
            f"Citations verified in MDR DB: {report.verified_citations}/{report.total_citations} | "
            f"Model: {report.usage.model} ({cost_str})"
        )

    # 1. Executive Summary Table
    doc.add_heading("1. Executive Readiness Summary", level=1)
    summary_table = doc.add_table(rows=2, cols=4)
    summary_table.style = "Table Grid"
    headers = ["Covered", "Partial Gap", "Missing", "Deterministic Alerts"]
    values = [
        str(report.covered_count),
        str(report.partial_gap_count),
        str(report.missing_count),
        str(len([f for f in report.deterministic_findings if f.severity in ("high", "medium")])),
    ]
    for i, (h, v) in enumerate(zip(headers, values)):
        summary_table.rows[0].cells[i].text = h
        summary_table.rows[1].cells[i].text = v

    # 2. Deterministic Checks
    doc.add_heading("2. Deterministic Structural & Integrity Checks (Zero-LLM)", level=1)
    if report.deterministic_findings:
        det_table = doc.add_table(rows=1, cols=4)
        det_table.style = "Table Grid"
        for i, h in enumerate(["Check ID", "Severity", "Finding", "Detail"]):
            det_table.rows[0].cells[i].text = h
        for f in report.deterministic_findings:
            row = det_table.add_row().cells
            row[0].text = f.check_id
            row[1].text = f.severity.upper()
            row[2].text = f.title
            row[3].text = f.detail

    # 3. Detailed EU MDR SaMD Gap Matrix
    doc.add_heading("3. EU MDR Annex I / II / III Requirement Assessments", level=1)
    for req in report.requirements:
        h = doc.add_heading(
            f"[{STATUS_LABELS[req.status]}] {req.requirement_id}: {req.title}", level=2
        )
        if req.status == "missing":
            h.runs[0].font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)
        elif req.status == "partial_gap":
            h.runs[0].font.color.rgb = RGBColor(0xB4, 0x53, 0x09)
        else:
            h.runs[0].font.color.rgb = RGBColor(0x15, 0x80, 0x3D)

        p = doc.add_paragraph()
        p.add_run("Statutory References: ").bold = True
        p.add_run(", ".join(req.mdr_references) + "\n")
        p.add_run("Assessment: ").bold = True
        p.add_run(req.summary)

        if req.evidence:
            doc.add_paragraph("Verified Source Evidence:", style="List Bullet").runs[0].bold = True
            for ev in req.evidence:
                tag = "VERIFIED" if ev.verified_in_source else "UNVERIFIED"
                ep = doc.add_paragraph(style="List Bullet 2")
                r = ep.add_run(f'[{tag}] {ev.source_file} (p.{ev.page_number}): "{ev.verbatim_quote}"')
                r.font.size = Pt(9.5)

        if req.eu_mdr_gaps:
            gp = doc.add_paragraph()
            gp.add_run("EU MDR Gaps Identified:").bold = True
            for g in req.eu_mdr_gaps:
                doc.add_paragraph(g, style="List Bullet")

        if req.recommended_actions:
            ap = doc.add_paragraph()
            ap.add_run("Recommended Remediation Actions:").bold = True
            for a in req.recommended_actions:
                doc.add_paragraph(a, style="List Bullet")

    # 4. Cross-Document Consistency Findings (when present)
    if report.cross_document_findings:
        doc.add_heading("4. Cross-Document Consistency & Contradiction Check", level=1)
        x_table = doc.add_table(rows=1, cols=4)
        x_table.style = "Table Grid"
        for i, h in enumerate(["ID", "Severity", "Inconsistency", "Detail & Action"]):
            x_table.rows[0].cells[i].text = h
        for xf in report.cross_document_findings:
            row = x_table.add_row().cells
            row[0].text = xf.finding_id
            row[1].text = xf.severity.upper()
            row[2].text = xf.title
            detail_parts = [xf.detail]
            if xf.conflicting_sources:
                detail_parts.append(f"Sources: {', '.join(xf.conflicting_sources)}")
            if xf.recommended_action:
                detail_parts.append(f"Action: {xf.recommended_action}")
            row[3].text = "\n".join(detail_parts)

    # Disclaimer
    doc.add_paragraph()
    disc = doc.add_paragraph(
        "Note: Generated by an automated pre-audit decision-support tool. All conformity determinations "
        "require review and approval by a qualified Person Responsible for Regulatory Compliance (PRRC) "
        "per EU MDR Article 15."
    )
    disc.runs[0].italic = True
    disc.runs[0].font.size = Pt(8.5)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_xlsx_bytes(report: AuditReport) -> bytes:
    """Generate a genuine Excel (.xlsx) EU MDR GSPR & Gap Traceability Matrix."""
    wb = openpyxl.Workbook()

    # Sheet 1: EU MDR Gap Matrix
    ws = wb.active
    ws.title = "EU MDR SaMD Gap Matrix"
    headers = [
        "Req ID",
        "Category",
        "Requirement",
        "EU MDR References",
        "Status",
        "Confidence",
        "Summary",
        "Verified Source Quotes",
        "EU MDR Gaps",
        "Recommended Actions",
    ]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="1E293B")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    for req in report.requirements:
        quotes_str = "\n".join(
            f"[{'OK' if q.verified_in_source else 'CHECK'}] {q.source_file} p.{q.page_number}: \"{q.verbatim_quote}\""
            for q in req.evidence
        )
        ws.append([
            req.requirement_id,
            req.category,
            req.title,
            ", ".join(req.mdr_references),
            STATUS_LABELS[req.status],
            req.confidence.upper(),
            req.summary,
            quotes_str,
            "\n".join(f"- {g}" for g in req.eu_mdr_gaps),
            "\n".join(f"- {a}" for a in req.recommended_actions),
        ])
        row_idx = ws.max_row
        ws.cell(row=row_idx, column=5).fill = STATUS_FILLS[req.status]
        ws.cell(row=row_idx, column=5).font = Font(bold=True)
        for col in range(1, len(headers) + 1):
            ws.cell(row=row_idx, column=col).alignment = Alignment(vertical="top", wrap_text=True)

    col_widths = [11, 24, 30, 22, 14, 12, 42, 46, 42, 42]
    for idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width
    ws.freeze_panes = "A2"

    # Sheet 2: Deterministic Checks
    ws2 = wb.create_sheet("Deterministic Checks")
    ws2.append(["Check ID", "Category", "Severity", "Title", "Detail", "Source Files"])
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
    for f in report.deterministic_findings:
        ws2.append([f.check_id, f.category, f.severity.upper(), f.title, f.detail, ", ".join(f.source_files)])
    for idx, width in enumerate([16, 20, 12, 38, 60, 28], start=1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width
    ws2.freeze_panes = "A2"

    # Sheet 3: Cross-Document Consistency (when present)
    if report.cross_document_findings:
        ws_x = wb.create_sheet("Cross-Doc Consistency")
        ws_x.append(["ID", "Severity", "Title", "Detail", "Conflicting Sources", "Recommended Action"])
        for cell in ws_x[1]:
            cell.fill = header_fill
            cell.font = header_font
        for xf in report.cross_document_findings:
            ws_x.append([
                xf.finding_id,
                xf.severity.upper(),
                xf.title,
                xf.detail,
                ", ".join(xf.conflicting_sources),
                xf.recommended_action,
            ])
        for idx, width in enumerate([12, 12, 36, 52, 28, 40], start=1):
            ws_x.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width
        ws_x.freeze_panes = "A2"

    # Sheet 4: Dossier Files
    ws3 = wb.create_sheet("Dossier Inventory")
    ws3.append(["Filename", "Type", "Pages", "Extracted Chars", "Scanned Page Warnings"])
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font
    for d in report.documents:
        ws3.append([d.filename, d.file_type, d.page_count, d.total_chars, ", ".join(map(str, d.scanned_pages))])
    for idx, width in enumerate([40, 14, 10, 18, 26], start=1):
        ws3.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def save_report_artifacts(report: AuditReport, out_dir: Path, stem: str = "audit_report") -> dict[str, Path]:
    """Write JSON, real .docx, and real .xlsx audit deliverables to disk."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"{stem}.json"
    docx_path = out_dir / f"{stem}.docx"
    xlsx_path = out_dir / f"{stem}.xlsx"

    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    docx_path.write_bytes(export_docx_bytes(report))
    xlsx_path.write_bytes(export_xlsx_bytes(report))
    return {"json": json_path, "docx": docx_path, "xlsx": xlsx_path}
