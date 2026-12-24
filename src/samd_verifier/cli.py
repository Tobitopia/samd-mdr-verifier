from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from samd_verifier.auditor import SaMDAuditor
from samd_verifier.config import settings
from samd_verifier.deterministic import run_deterministic_checks
from samd_verifier.diff import diff_audit_reports
from samd_verifier.export import save_report_artifacts
from samd_verifier.ingestion import load_dossier_from_directory
from samd_verifier.models import AuditReport
from samd_verifier.regulatory_db import RegulatoryDB

app = typer.Typer(
    name="samd-verifier",
    help="EU MDR 2017/745 Pre-Audit & Traceability Verifier for SaMD Technical Documentation.",
    no_args_is_help=True,
)
console = Console()


@app.command("build-db")
def build_db(
    regulations_dir: Optional[Path] = typer.Option(
        None, help="Directory containing eu_law/ and mdcg/ public regulatory sources."
    ),
) -> None:
    """Build or rebuild the embedded SQLite EU MDR & MDCG regulatory database."""
    db = RegulatoryDB()
    stats = db.build_from_directory(regulations_dir)
    console.print(f"[green]Built regulatory DB at {db.db_path}[/green]")
    for k, v in stats.items():
        console.print(f"  {k}: {v}")


@app.command("query-law")
def query_law(
    query: str = typer.Argument(..., help="Search query across EU MDR 2017/745 and MDCG guidance."),
    limit: int = typer.Option(6, help="Maximum results."),
) -> None:
    """Search the embedded SQLite FTS5 EU MDR & MDCG database."""
    db = RegulatoryDB()
    hits = db.search(query, limit=limit)
    if not hits:
        console.print("[yellow]No statutory matches found.[/yellow]")
        return
    table = Table(title=f"EU MDR / MDCG Matches for: {query}")
    table.add_column("ID", style="cyan")
    table.add_column("Type", style="magenta")
    table.add_column("Title")
    for h in hits:
        table.add_row(h["id"], h["doc_type"], h["title"][:90])
    console.print(table)


@app.command("check")
def check_deterministic(
    dossier_dir: Path = typer.Argument(
        settings.sample_dossier_dir,
        help="Folder containing SaMD technical documentation files (PDF, DOCX, XLSX, MD, manifests).",
    ),
    fail_on: Optional[str] = typer.Option(
        None,
        "--fail-on",
        help="Exit non-zero (code 1) for CI gates if findings at or above this severity exist: 'high' or 'medium'.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output machine-readable JSON instead of Rich tables.",
    ),
    check_cves: bool = typer.Option(
        False,
        "--check-cves",
        help="Opt-in: query OSV.dev batch API for known vulnerabilities in pinned SOUP packages.",
    ),
) -> None:
    """Run zero-LLM deterministic structural, FMEA, SOUP, and traceability checks ($0.00)."""
    fail_level = fail_on.lower().strip() if fail_on else None
    if fail_level not in {None, "high", "medium"}:
        console.print("[red]Invalid --fail-on value. Use 'high' or 'medium'.[/red]")
        raise typer.Exit(code=2)

    docs, raw_map = load_dossier_from_directory(dossier_dir)
    findings, fmea_rows = run_deterministic_checks(docs, raw_map, check_cves=check_cves)

    failing_severities = {"high"} if fail_level == "high" else {"high", "medium"} if fail_level == "medium" else set()
    failed = any(f.severity in failing_severities for f in findings)

    if json_output:
        payload = {
            "dossier_dir": str(dossier_dir),
            "file_count": len(docs),
            "total_pages": sum(d.page_count for d in docs),
            "fmea_rows_parsed": len(fmea_rows),
            "passed": not failed,
            "findings": [f.model_dump() for f in findings],
        }
        typer.echo(json.dumps(payload, indent=2))
    else:
        console.print(
            f"[bold]Parsed {len(docs)} files ({sum(d.page_count for d in docs)} pages, "
            f"{len(fmea_rows)} FMEA rows)[/bold]"
        )
        table = Table(title="Deterministic Pre-Audit Findings")
        table.add_column("ID", style="cyan")
        table.add_column("Severity")
        table.add_column("Finding")
        for f in findings:
            color = {"high": "red", "medium": "yellow", "info": "green"}[f.severity]
            table.add_row(f.check_id, f"[{color}]{f.severity.upper()}[/{color}]", f.title)
        console.print(table)

    if failed:
        raise typer.Exit(code=1)


@app.command("diff")
def diff_reports(
    old_report: Path = typer.Argument(..., help="Baseline AuditReport JSON file."),
    new_report: Path = typer.Argument(..., help="Updated AuditReport JSON file."),
    json_output: bool = typer.Option(False, "--json", help="Emit machine-readable JSON diff."),
    fail_on_regression: bool = typer.Option(
        False,
        "--fail-on-regression",
        help="Exit with code 1 if any requirement regressed or new deterministic blockers appeared.",
    ),
) -> None:
    """Compare two AuditReport JSON files to track closed gaps and compliance regressions ($0.00)."""
    old = AuditReport.model_validate_json(old_report.read_text(encoding="utf-8"))
    new = AuditReport.model_validate_json(new_report.read_text(encoding="utf-8"))
    result = diff_audit_reports(old, new)

    if json_output:
        typer.echo(json.dumps(result, indent=2))
    else:
        deltas = result["summary_deltas"]
        console.print(
            f"[bold]Audit Diff:[/bold] {old.dossier_name} ({old.generated_at}) → "
            f"{new.dossier_name} ({new.generated_at})"
        )
        console.print(
            f"  Covered: {deltas['covered']:+d} | Partial Gap: {deltas['partial_gap']:+d} | "
            f"Missing: {deltas['missing']:+d} | Verified Quotes: {deltas['verified_quotes']:+d}"
        )
        reqs = result["requirements"]
        if reqs["improved"] or reqs["regressed"] or reqs["added"] or reqs["removed"]:
            table = Table(title="Requirement Status Changes")
            table.add_column("Req ID", style="cyan")
            table.add_column("Change")
            table.add_column("Requirement")
            for item in reqs["improved"]:
                table.add_row(item["requirement_id"], f"[green]{item['from']} → {item['to']}[/green]", item["title"])
            for item in reqs["regressed"]:
                table.add_row(item["requirement_id"], f"[red]{item['from']} → {item['to']}[/red]", item["title"])
            for item in reqs["added"]:
                table.add_row(item["requirement_id"], f"[cyan]+ added ({item['status']})[/cyan]", item["title"])
            for item in reqs["removed"]:
                table.add_row(item["requirement_id"], f"[yellow]- removed ({item['status']})[/yellow]", item["title"])
            console.print(table)
        else:
            console.print("  [dim]No requirement status changes.[/dim]")

        det = result["deterministic_blockers"]
        console.print(
            f"  Deterministic Blockers: [green]{len(det['resolved'])} resolved[/green], "
            f"[red]{len(det['new'])} new[/red], {det['persisting_count']} persisting"
        )

    if fail_on_regression and result["has_regressions"]:
        raise typer.Exit(code=1)


@app.command("audit")
def run_audit(
    dossier_dir: Path = typer.Argument(
        settings.sample_dossier_dir,
        help="Folder containing SaMD technical documentation files.",
    ),
    name: Optional[str] = typer.Option(None, help="Display name for the audited device/dossier."),
    out_dir: Path = typer.Option(
        Path("reports"),
        "--out-dir",
        "--out",
        help="Output directory for JSON, DOCX, and XLSX reports.",
    ),
    model: Optional[str] = typer.Option(None, help="OpenAI model override (default from .env / config)."),
    save_as_sample_cache: bool = typer.Option(
        False, help="Also save the resulting JSON report as the cached sample dossier report for instant UI demos."
    ),
    check_cves: bool = typer.Option(
        False,
        "--check-cves",
        help="Opt-in: query OSV.dev batch API for known vulnerabilities in pinned SOUP packages.",
    ),
) -> None:
    """Run full Deterministic + Evidence-Anchored EU MDR SaMD Pre-Audit and export DOCX/XLSX."""
    dossier_name = name or dossier_dir.name.replace("_", " ").title()
    console.print(f"[bold]Loading dossier from {dossier_dir}...[/bold]")
    docs, raw_map = load_dossier_from_directory(dossier_dir)
    if not docs:
        console.print("[red]No supported files found in directory.[/red]")
        raise typer.Exit(code=1)

    console.print(
        f"Loaded {len(docs)} files ({sum(d.page_count for d in docs)} pages, "
        f"{sum(d.total_chars for d in docs):,} chars)."
    )

    auditor = SaMDAuditor(model=model)

    def _progress(done: int, total: int, label: str) -> None:
        console.print(f"  [{done:2d}/{total}] Evaluated {label}")

    report = auditor.run_audit(
        dossier_name=dossier_name,
        documents=docs,
        raw_files=raw_map,
        dossier_source=str(dossier_dir),
        progress_cb=_progress,
        check_cves=check_cves,
    )

    paths = save_report_artifacts(report, out_dir, stem=dossier_dir.name + "_eu_mdr_audit")
    if save_as_sample_cache:
        settings.cached_sample_report_path.write_text(
            report.model_dump_json(indent=2), encoding="utf-8"
        )
        console.print(f"[cyan]Saved sample UI cache to {settings.cached_sample_report_path}[/cyan]")

    table = Table(title=f"EU MDR Pre-Audit Summary — {dossier_name}")
    table.add_column("Req ID", style="cyan")
    table.add_column("Status")
    table.add_column("Quotes Verified")
    table.add_column("Requirement")
    for r in report.requirements:
        color = {"covered": "green", "partial_gap": "yellow", "missing": "red"}[r.status]
        v_q = sum(1 for q in r.evidence if q.verified_in_source)
        table.add_row(r.requirement_id, f"[{color}]{r.status.upper()}[/{color}]", f"{v_q}/{len(r.evidence)}", r.title)
    console.print(table)

    if report.usage:
        cost_str = (
            f"${report.usage.estimated_cost_usd:.4f}"
            if report.usage.estimated_cost_usd is not None
            else "N/A (unlisted model)"
        )
        console.print(
            f"[bold]Grounding:[/bold] Quotes verified {report.verified_quotes}/{report.total_quotes} | "
            f"Citations verified {report.verified_citations}/{report.total_citations} | "
            f"Tokens: {report.usage.total_tokens:,} | Cost: [green]{cost_str}[/green]"
        )
    console.print(f"[green]Exported:[/green] {paths['docx']} , {paths['xlsx']} , {paths['json']}")


@app.command("ui")
def launch_ui(
    host: str = typer.Option("127.0.0.1", help="Host address to bind."),
    port: int = typer.Option(8000, help="Port to run the web workbench on."),
) -> None:
    """Launch the clean 1-page FastAPI EU MDR Pre-Audit Workbench in your browser."""
    import uvicorn

    console.print(f"[bold]Starting SaMD EU MDR Verifier UI at http://{host}:{port}[/bold]")
    uvicorn.run("samd_verifier.web:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
