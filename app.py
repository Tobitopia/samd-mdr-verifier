from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Optional

import streamlit as st

from samd_verifier.auditor import SaMDAuditor
from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.export import export_docx_bytes, export_xlsx_bytes
from samd_verifier.ingestion import load_dossier_from_directory, parse_document_bytes
from samd_verifier.models import AuditReport, ParsedDocument
from samd_verifier.regulatory_db import RegulatoryDB


st.set_page_config(
    page_title="SaMD EU MDR Verifier",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Clean, calm typography & subtle styling (no jarring dark/light clashes, no microscopic fonts)
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; max-width: 1320px; }
    .badge-covered { background:#dcfce7; color:#166534; padding:2px 8px; border-radius:6px; font-weight:600; font-size:0.8rem; }
    .badge-partial { background:#fef3c7; color:#92400e; padding:2px 8px; border-radius:6px; font-weight:600; font-size:0.8rem; }
    .badge-missing { background:#fee2e2; color:#991b1b; padding:2px 8px; border-radius:6px; font-weight:600; font-size:0.8rem; }
    .badge-verified { background:#e0f2fe; color:#075985; padding:2px 7px; border-radius:5px; font-weight:600; font-size:0.78rem; }
    .badge-unverified { background:#ffe4e6; color:#9f1239; padding:2px 7px; border-radius:5px; font-weight:600; font-size:0.78rem; }
    .source-box {
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 8px;
        padding: 1rem 1.15rem;
        font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;
        font-size: 0.92rem;
        line-height: 1.6;
        max-height: 540px;
        overflow-y: auto;
        white-space: pre-wrap;
        color: #1e293b;
    }
    mark.quote-hit {
        background-color: #fef08a;
        color: #0f172a;
        padding: 1px 3px;
        border-radius: 3px;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def get_db() -> RegulatoryDB:
    db = RegulatoryDB()
    db.ensure_built()
    return db


def highlight_quote_in_html(page_text: str, quote: str) -> str:
    """Safely escape source page text and highlight the matched verbatim quote in yellow."""
    escaped_text = html.escape(page_text)
    if not quote or len(quote.strip()) < 10:
        return escaped_text

    # Build a whitespace-flexible regex from the escaped quote so PDF line breaks still highlight
    words = [re.escape(html.escape(w)) for w in quote.strip().split() if w]
    if not words:
        return escaped_text
    pattern = re.compile(r"\s+".join(words), re.IGNORECASE)
    highlighted, count = pattern.subn(lambda m: f'<mark class="quote-hit">{m.group(0)}</mark>', escaped_text, count=1)
    if count > 0:
        return highlighted

    # Fallback: highlight longest matching 6-word anchor
    if len(words) >= 6:
        anchor = re.compile(r"\s+".join(words[:6]), re.IGNORECASE)
        highlighted, _ = anchor.subn(lambda m: f'<mark class="quote-hit">{m.group(0)}</mark>', escaped_text, count=1)
    return highlighted


def load_cached_tidepool_report() -> Optional[AuditReport]:
    cache_path = settings.cached_sample_report_path
    if cache_path.exists():
        return AuditReport.model_validate_json(cache_path.read_text(encoding="utf-8"))
    return None


def main() -> None:
    db = get_db()
    db_stats = db.stats()

    # Initialize session state with real Tidepool Loop dossier + cached AI report (or instant $0 deterministic checks)
    if "documents" not in st.session_state:
        if settings.sample_dossier_dir.exists():
            docs, raw_map = load_dossier_from_directory(settings.sample_dossier_dir)
            st.session_state["documents"] = docs
            st.session_state["raw_files"] = raw_map
            st.session_state["dossier_name"] = "Tidepool Loop (FDA K203689 — Real SaMD Dossier)"
            st.session_state["dossier_source"] = "Public CC BY-SA 4.0 FDA Submission (tidepool.org/documents)"
        else:
            st.session_state["documents"] = []
            st.session_state["raw_files"] = {}
            st.session_state["dossier_name"] = "Custom SaMD Dossier"
            st.session_state["dossier_source"] = "User Upload"

    if "report" not in st.session_state:
        cached = load_cached_tidepool_report()
        if cached is not None:
            st.session_state["report"] = cached
        elif st.session_state["documents"]:
            det, _ = run_deterministic_checks(st.session_state["documents"], st.session_state["raw_files"])
            st.session_state["report"] = AuditReport(
                dossier_name=st.session_state["dossier_name"],
                dossier_source=st.session_state["dossier_source"],
                documents=st.session_state["documents"],
                deterministic_findings=det,
            )
        else:
            st.session_state["report"] = None

    # --- Clean Single Sidebar ---
    with st.sidebar:
        st.title("🛡️ SaMD MDR Verifier")
        st.caption(
            f"SQLite Statutory DB: **{db_stats.get('statute', 0)}** MDR Articles, "
            f"**{db_stats.get('gspr', 0)}** Annex I GSPRs, **{db_stats.get('guidance', 0)}** MDCG pages."
        )
        st.divider()

        source_mode = st.radio(
            "Dossier Source",
            options=["Real Dossier: Tidepool Loop (10 PDFs)", "Upload Your Own SaMD Files"],
            index=0,
        )

        if source_mode == "Real Dossier: Tidepool Loop (10 PDFs)":
            st.info(
                "**Scenario:** Real FDA-cleared automated insulin dosing SaMD (**Tidepool Loop, K203689**, "
                "10 public PDFs, 118 pages, CC BY-SA 4.0) assessed for **EU MDR 2017/745 CE Marking readiness**."
            )
            if st.button("Load Cached Audit ($0.00)", width="stretch"):
                cached = load_cached_tidepool_report()
                docs, raw_map = load_dossier_from_directory(settings.sample_dossier_dir)
                st.session_state["documents"] = docs
                st.session_state["raw_files"] = raw_map
                st.session_state["dossier_name"] = "Tidepool Loop (FDA K203689 — Real SaMD Dossier)"
                st.session_state["dossier_source"] = "Public CC BY-SA 4.0 FDA Submission (tidepool.org/documents)"
                st.session_state["report"] = cached
                st.rerun()

            run_live = st.button(
                "Run Live AI Pre-Audit (~$0.015)",
                type="primary",
                width="stretch",
                help=f"Runs 12 EU MDR SaMD checks via {settings.openai_model} with programmatic quote verification.",
            )
            if run_live:
                docs, raw_map = load_dossier_from_directory(settings.sample_dossier_dir)
                st.session_state["documents"] = docs
                st.session_state["raw_files"] = raw_map
                st.session_state["dossier_name"] = "Tidepool Loop (FDA K203689 — Real SaMD Dossier)"
                st.session_state["dossier_source"] = "Public CC BY-SA 4.0 FDA Submission (tidepool.org/documents)"
                _execute_live_audit(db, docs, raw_map, st.session_state["dossier_name"], st.session_state["dossier_source"])
        else:
            custom_name = st.text_input("Device / Dossier Name", value="My SaMD Device v1.0")
            uploaded = st.file_uploader(
                "Drop PDF, DOCX, XLSX (FMEA), CSV, MD, or requirements.txt",
                type=["pdf", "docx", "xlsx", "csv", "md", "txt", "json"],
                accept_multiple_files=True,
            )
            if uploaded:
                docs = []
                raw_map = {}
                for uf in uploaded:
                    raw = uf.getvalue()
                    raw_map[uf.name] = raw
                    docs.append(parse_document_bytes(uf.name, raw))
                st.caption(f"Ready: **{len(docs)}** files ({sum(d.page_count for d in docs)} pages)")
                col_a, col_b = st.columns(2)
                with col_a:
                    if st.button("Deterministic ($0)", width="stretch"):
                        det, _ = run_deterministic_checks(docs, raw_map)
                        st.session_state["documents"] = docs
                        st.session_state["raw_files"] = raw_map
                        st.session_state["dossier_name"] = custom_name
                        st.session_state["dossier_source"] = "User Uploaded Technical Files"
                        st.session_state["report"] = AuditReport(
                            dossier_name=custom_name,
                            dossier_source="User Uploaded Technical Files",
                            documents=docs,
                            deterministic_findings=det,
                        )
                        st.rerun()
                with col_b:
                    if st.button("Full AI Audit", type="primary", width="stretch"):
                        st.session_state["documents"] = docs
                        st.session_state["raw_files"] = raw_map
                        st.session_state["dossier_name"] = custom_name
                        st.session_state["dossier_source"] = "User Uploaded Technical Files"
                        _execute_live_audit(db, docs, raw_map, custom_name, "User Uploaded Technical Files")

        st.divider()
        st.caption(f"Model: `{settings.openai_model}` • Zero silent mock fallback • Verified quotes only.")

    # --- Main Header ---
    report: Optional[AuditReport] = st.session_state.get("report")
    docs: list[ParsedDocument] = st.session_state.get("documents", [])

    st.header("EU MDR 2017/745 SaMD Pre-Audit Workbench")
    if report:
        st.caption(
            f"**Dossier:** {report.dossier_name}  |  **Files:** {len(report.documents)} "
            f"({sum(d.page_count for d in report.documents)} pages)  |  **Generated:** {report.generated_at}"
        )

        # Export buttons right in the header row
        exp_col1, exp_col2, exp_col3 = st.columns([1.9, 1.9, 3.2])
        with exp_col1:
            st.download_button(
                "📄 Download Word (.docx)",
                data=export_docx_bytes(report),
                file_name="eu_mdr_samd_pre_audit.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                width="stretch",
            )
        with exp_col2:
            st.download_button(
                "📊 Download Excel (.xlsx)",
                data=export_xlsx_bytes(report),
                file_name="eu_mdr_samd_gap_matrix.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
            )

        # KPI Strip
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Covered", f"{report.covered_count} / {len(report.requirements)}")
        k2.metric("Partial Gaps", report.partial_gap_count)
        k3.metric("Missing", report.missing_count)
        q_rate = (
            f"{int(round(100 * report.verified_quotes / report.total_quotes))}%"
            if report.total_quotes
            else "N/A"
        )
        k4.metric("Quotes Verified in PDF", q_rate, help=f"{report.verified_quotes}/{report.total_quotes} exact source matches")
        cost_str = f"${report.usage.estimated_cost_usd:.4f}" if report.usage else "$0.00"
        k5.metric("Actual API Cost", cost_str)
    else:
        st.info("Select a dossier in the sidebar and click **Run Live AI Pre-Audit** or **Deterministic ($0)** to start.")

    # --- 3 Clean Tabs ---
    tab_matrix, tab_det, tab_law = st.tabs([
        "1. EU MDR Gap Matrix & Source Evidence",
        "2. Deterministic Checks (Zero-LLM)",
        "3. EU MDR & MDCG Statutory Explorer",
    ])

    # TAB 1: Gap Matrix + Split-Screen Evidence Viewer
    with tab_matrix:
        if not report or not report.requirements:
            st.warning("No AI requirement evaluations yet. Run a live audit or load the cached Tidepool Loop audit from the sidebar.")
        else:
            status_filter = st.segmented_control(
                "Filter Requirements",
                options=["All", "Missing", "Partial Gap", "Covered"],
                default="All",
            )
            filtered = [
                r
                for r in report.requirements
                if status_filter == "All"
                or (status_filter == "Missing" and r.status == "missing")
                or (status_filter == "Partial Gap" and r.status == "partial_gap")
                or (status_filter == "Covered" and r.status == "covered")
            ]

            if not filtered:
                st.info("No requirements match the selected filter.")
            else:
                # Overview table
                rows = [
                    {
                        "ID": r.requirement_id,
                        "Status": {"covered": "🟢 Covered", "partial_gap": "🟡 Partial Gap", "missing": "🔴 Missing"}[r.status],
                        "Category": r.category,
                        "Requirement": r.title,
                        "EU MDR Refs": ", ".join(r.mdr_references),
                        "Verified Quotes": f"{sum(1 for q in r.evidence if q.verified_in_source)}/{len(r.evidence)}",
                    }
                    for r in filtered
                ]
                st.dataframe(rows, width="stretch", hide_index=True)

                st.divider()
                st.subheader("Split-Screen Finding & Source Page Inspector")

                labels = [
                    f"{r.requirement_id} — {r.title} [{r.status.upper()}]" for r in filtered
                ]
                chosen_idx = st.selectbox(
                    "Inspect Requirement:",
                    options=range(len(filtered)),
                    format_func=lambda i: labels[i],
                )
                req = filtered[chosen_idx]

                left_col, right_col = st.columns([1.05, 1.0], gap="large")

                with left_col:
                    badge_cls = {
                        "covered": "badge-covered",
                        "partial_gap": "badge-partial",
                        "missing": "badge-missing",
                    }[req.status]
                    st.markdown(
                        f'<span class="{badge_cls}">{req.status.replace("_", " ").upper()}</span> '
                        f'&nbsp; <strong>{req.requirement_id}: {req.title}</strong>',
                        unsafe_allow_html=True,
                    )
                    st.write("")
                    st.markdown(f"**Assessment:** {req.summary}")

                    if req.eu_mdr_gaps:
                        st.markdown("**EU MDR Gaps Identified:**")
                        for g in req.eu_mdr_gaps:
                            st.markdown(f"- {g}")

                    if req.recommended_actions:
                        st.markdown("**Recommended Actions for CE Marking:**")
                        for a in req.recommended_actions:
                            st.markdown(f"- {a}")

                    if req.citations:
                        st.markdown("**Programmatically Verified Statutory Citations:**")
                        cit_html = []
                        for c in req.citations:
                            cls = "badge-verified" if c.verified_in_db else "badge-unverified"
                            icon = "✓" if c.verified_in_db else "✗"
                            cit_html.append(f'<span class="{cls}">{icon} {html.escape(c.reference_id)}</span>')
                        st.markdown(" ".join(cit_html), unsafe_allow_html=True)

                    if req.retrieved_pages:
                        st.caption("Pages inspected by verifier: " + ", ".join(req.retrieved_pages))

                with right_col:
                    st.markdown("**Source Document Evidence (Highlighted Verbatim Match)**")
                    if not req.evidence:
                        st.info("No supporting evidence quotes found in the dossier for this requirement.")
                    else:
                        page_lookup = {
                            (d.filename, p.page_number): p.text
                            for d in (report.documents or docs)
                            for p in d.pages
                        }
                        q_labels = [
                            f"{'✓' if q.verified_in_source else '⚠'} {q.source_file} (p.{q.page_number})"
                            for q in req.evidence
                        ]
                        q_idx = st.radio(
                            "Select cited quote to verify in source page:",
                            options=range(len(req.evidence)),
                            format_func=lambda i: q_labels[i],
                            horizontal=True,
                        )
                        ev = req.evidence[q_idx]
                        v_cls = "badge-verified" if ev.verified_in_source else "badge-unverified"
                        v_txt = (
                            f"✓ Verified in source (match {int(ev.match_ratio * 100)}%)"
                            if ev.verified_in_source
                            else "⚠ Quote not verified verbatim in source page"
                        )
                        st.markdown(
                            f'<span class="{v_cls}">{v_txt}</span> &nbsp; <code>{html.escape(ev.source_file)} — Page {ev.page_number}</code>',
                            unsafe_allow_html=True,
                        )
                        st.markdown(f'> "{ev.verbatim_quote}"')

                        raw_page = page_lookup.get((ev.source_file, ev.page_number))
                        if raw_page:
                            rendered = highlight_quote_in_html(raw_page, ev.verbatim_quote)
                            st.markdown(f'<div class="source-box">{rendered}</div>', unsafe_allow_html=True)
                        else:
                            st.warning("Source page text is not loaded in session.")

    # TAB 2: Deterministic Checks
    with tab_det:
        st.subheader("Zero-LLM Deterministic Checks ($0.00, 100% Reproducible)")
        st.caption(
            "Runs pure Python structural checks: Annex II/III domain coverage, EU MDR jurisdiction markers "
            "(Rule 11, Basic UDI-DI, PRRC, AFAP), ISO 14971 FMEA acceptability & blank controls, SOUP manifest diff, and ID traceability."
        )
        if report and report.deterministic_findings:
            for f in report.deterministic_findings:
                icon = {"high": "🔴", "medium": "🟡", "info": "🟢"}[f.severity]
                with st.expander(f"{icon} [{f.check_id}] {f.title}", expanded=(f.severity == "high")):
                    st.write(f.detail)
                    if f.source_files:
                        st.caption("Files: " + ", ".join(f.source_files))
        else:
            st.info("No deterministic findings available yet.")

        if docs:
            st.divider()
            st.subheader("Ingested Technical Dossier Files")
            st.dataframe(
                [
                    {
                        "Filename": d.filename,
                        "Type": d.file_type.upper(),
                        "Pages": d.page_count,
                        "Characters": f"{d.total_chars:,}",
                        "Scanned Warnings": len(d.scanned_pages),
                    }
                    for d in docs
                ],
                width="stretch",
                hide_index=True,
            )

    # TAB 3: Statutory Explorer
    with tab_law:
        st.subheader("Public EU MDR 2017/745 & MDCG Guidance Explorer (SQLite FTS5)")
        q_law = st.text_input(
            "Search statutory articles, definitions, Annex I GSPRs, Annex VIII Rules, or MDCG guidance:",
            value="Rule 11 software cybersecurity",
        )
        doc_type_opt = st.selectbox(
            "Filter by node type:",
            options=["all", "statute", "gspr", "rule", "definition", "annex", "guidance"],
            index=0,
        )
        hits = db.search(q_law, limit=10, doc_type=None if doc_type_opt == "all" else doc_type_opt)
        if not hits:
            st.info("No matches found.")
        else:
            for h in hits:
                with st.expander(f"[{h['doc_type'].upper()}] {h['title']} (`{h['id']}`)"):
                    st.write(h["text"])
                    refs = db.get_cross_references(h["id"], limit=8)
                    if refs:
                        st.markdown("**Graph Cross-References:**")
                        for ref in refs:
                            arrow = "→" if ref["direction"] == "out" else "←"
                            st.markdown(f"- `{ref['relationship']}` {arrow} **{ref['number']}** — {ref['title']} (`{ref['id']}`)")


def _execute_live_audit(
    db: RegulatoryDB,
    docs: list[ParsedDocument],
    raw_map: dict[str, bytes],
    dossier_name: str,
    dossier_source: str,
) -> None:
    progress_bar = st.sidebar.progress(0.0, text="Starting EU MDR verification...")
    try:
        auditor = SaMDAuditor(regulatory_db=db)

        def _cb(done: int, total: int, label: str) -> None:
            progress_bar.progress(done / total, text=f"[{done}/{total}] {label[:42]}")

        report = auditor.run_audit(
            dossier_name=dossier_name,
            documents=docs,
            raw_files=raw_map,
            dossier_source=dossier_source,
            progress_cb=_cb,
        )
        st.session_state["report"] = report
        progress_bar.empty()
        st.rerun()
    except Exception as exc:
        progress_bar.empty()
        st.sidebar.error(f"Audit failed: {exc}")


if __name__ == "__main__":
    main()
