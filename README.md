# SaMD EU MDR Verifier

**An automated pre-audit workbench and MCP server that checks Software as a Medical Device (SaMD) technical documentation against European medical device law (EU MDR 2017/745 & EU AI Act 2024/1689) — with programmatic quote and citation verification.**

Built as a focused Biomedical Engineering / Regulatory Affairs + AI portfolio project, tested on a **real, publicly released FDA-cleared SaMD submission** ([Tidepool Loop, 510(k) K203689](https://www.tidepool.org/documents) — 10 PDFs, 118 pages).

---

## 1. What Problem Does This Solve?

Before medical software (such as an automated insulin dosing app or an AI ECG triage tool) can earn **CE Marking** in Europe, its manufacturer must maintain an **EU MDR Annex II Technical File** proving safety, performance, cybersecurity, usability, and clinical evidence.

In real RA teams, three bottlenecks consume weeks per release:
1. **Manual cross-checking across messy files:** Auditing multi-column PDFs, Word specs, Excel ISO 14971 risk tables (FMEAs), and dependency lists (`requirements.txt`) for missing controls or broken traceability.
2. **US-to-EU regulatory migration gaps:** A device already cleared by the **US FDA** still lacks critical EU-only requirements — such as **EU MDR Annex VIII Rule 11** classification (MDCG 2019-11), **As Far As Possible (AFAP)** risk reduction (GSPR 2 vs. FDA ALARP), **Basic UDI-DI / EUDAMED**, **PRRC** (Art. 15), and **Annex III PMS / PSUR / PMCF**.
3. **Why plain ChatGPT is unsafe for Regulatory Affairs:** Generic chatbots hallucinate article numbers, paraphrase source quotes inaccurately, skip deterministic structural checks (like undocumented open-source libraries), and offer no proof of where a claim came from.

**How this tool solves it:** Run **100% deterministic Python checks first** (for things that should never rely on an LLM), run **evidence-anchored AI gap analysis second** grounded in an embedded SQLite statutory database, and **programmatically verify every quote and legal citation** before showing it to a human reviewer.

---

## 2. See It in Action

### EU MDR SaMD Readiness Matrix (Real Tidepool Loop — 10 PDFs, 118 Pages)
One-click switching between the bundled real **Tidepool Loop (FDA K203689)** dossier, the **CardioTriage FMEA & SOUP Validation** fixture, or your own uploaded PDF/DOCX/XLSX files — with native **Word (`.docx`)** and **Excel (`.xlsx`)** exports.

![EU MDR Gap Matrix Overview](docs/screenshots/01_overview_gap_matrix.png)

### Split-Screen Finding & Highlighted Source Evidence
Auditors never trust an AI summary without verifying the original page. Clicking any requirement displays EU MDR gaps, recommended actions, and verified citation chips on the left — and scrolls the **exact reflowed PDF page to the yellow-highlighted verbatim quote** on the right.

![Split-Screen Finding and Highlighted Source Evidence](docs/screenshots/02_split_screen_evidence.png)

### Zero-LLM Deterministic Checks & Parsed FMEA Integrity ($0.00)
Pure Python checks immediately catch missing Annex II/III pillars, EU MDR blockers, ISO 14971 `"Unacceptable"` residual risks, blank mitigations/verification refs, undocumented third-party packages (SOUP), and orphaned `HAZ-*`/`SRS-*`/`TEST-*` IDs.

![Zero-LLM Deterministic Checks](docs/screenshots/03_deterministic_checks.png)

### Embedded EU MDR, EU AI Act, MDCG & Standards Explorer
Instant SQLite FTS5 full-text search across **626 statutory and checklist nodes** and **1,294 verified cross-reference edges**.

![Statutory and Standards Explorer](docs/screenshots/04_statutory_explorer.png)

---

## 3. How It Works (3 Simple Steps)

```
SaMD Dossier Folder (PDFs, Word .docx, Excel FMEA .xlsx, requirements.txt)
                                 │
          ┌──────────────────────┴──────────────────────┐
          ▼                                             ▼
Step 1: Deterministic Checks ($0)         Step 2: Evidence-Anchored AI
Pure Python — 100% reproducible           Grounded in local SQLite DB (626 nodes)
• Table-aware PDF parsing (PyMuPDF)       • Public EU MDR (123 Art., 86 GSPR, 22 Rules)
• Word tables & Excel FMEA parser         • Public EU AI Act (113 Articles)
• Flags Unacceptable risks & blanks       • 6 Official SaMD MDCG PDFs (191 pages)
• Diffs requirements.txt vs SOUP docs     • 6 Original ISO/IEC SaMD Checklists
• Checks HAZ- / SRS- / TEST- ID trace     • Verifies every quote & legal citation
          └──────────────────────┬──────────────────────┘
                                 ▼
Step 3: Review & Export (3 Clean Interfaces)
• 1-Page Web Workbench (`samd-verifier ui`)  → Bespoke FastAPI + clean HTML/JS UI
• CLI (`samd-verifier`)                      → Native Word (.docx) & Excel (.xlsx)
• MCP Server (`samd-verifier-mcp`)           → Plug into Claude Desktop / Cursor ($0)
```

### Key Engineering Decisions
- **One ~4 MB SQLite database** instead of Neo4j + Qdrant + 100 MB JSON caches: stores statutory text, FTS5 BM25 search, and directed cross-reference edges (`REFERENCES`, `INTERPRETS`, `SUPPORTS_PRESUMPTION`) in one embedded file.
- **100% legally clean corpus:** Contains only public EUR-Lex EU legislation (MDR 2017/745, EU AI Act 2024/1689) and official EC MDCG PDFs. Copyrighted ISO/IEC standards (ISO 14971, IEC 62304, IEC 62366-1, ISO 13485) are represented as **original, non-verbatim clause-level objective-evidence checklists** rather than redistributed PDFs.
- **Table-aware PDF extraction:** Detects bordered tables via PyMuPDF geometry (`strategy="lines_strict"`) into structured Markdown tables (preserving multi-column risk matrices like Tidepool's Use-Related Risk Analysis) while cleanly reflowing prose paragraphs.
- **Zero silent fallbacks:** If `OPENAI_API_KEY` is missing or invalid, the tool raises a clear error rather than fabricating mock compliance results.

---

## 4. How We Validate & Test It

### Layer A — Automated Unit & Safety Regression Tests (`pytest`)
Run `uv run pytest -v` (**10 automated tests**, runs offline at `$0.00`):

| Test | What It Validates |
|---|---|
| `test_regulatory_db_has_eu_mdr_and_mdcg_without_dangling_edges` | Verifies 123 MDR Articles, 86 GSPRs, 22 Rules, 113 AI Act Articles, MDCGs, and 6 ISO/IEC checklists in SQLite, and rejects fake citations (`Article 999`). |
| `test_fmea_unacceptable_regression_and_merged_cells` | Safety regression test proving `"Unacceptable"` residual risks are **never** inverted to `"Acceptable"`, blank mitigations are never auto-filled, and merged Excel cells parse cleanly. |
| `test_docx_table_and_paragraph_parsing` | Ensures Word `.docx` parser extracts both prose and structured requirement tables. |
| `test_soup_dependency_diff_detects_undocumented_packages` | Catches third-party packages in `requirements.txt` missing from architecture/SOUP docs. |
| `test_programmatic_quote_verification` | Confirms verbatim quotes pass (`1.0` match) while fabricated/paraphrased quotes are rejected. |
| `test_real_tidepool_dossier_ingestion_and_deterministic_checks` | End-to-end check on all 10 real Tidepool Loop PDFs (118 pages). |
| `test_table_aware_pdf_extraction_and_mini_fmea_fixture` | Confirms multi-column PDF table extraction on Tidepool's URRA (`TL.064`) and validates all deterministic FMEA/SOUP blockers on the bundled CardioTriage fixture. |
| `test_real_docx_and_xlsx_exports` | Verifies genuine Office Open XML (`PK`) Word and Excel exports. |
| `test_mcp_tools_work_offline_without_api_key` | Confirms all 6 local MCP tools execute cleanly offline. |
| `test_fastapi_web_endpoints_and_exports` | End-to-end FastAPI test covering HTML UI, state API, preset switching, statutory search, and `.docx`/`.xlsx` downloads. |

### Layer B — Live Real-World Run on Tidepool Loop (10 PDFs, 118 Pages)
Tested on the real FDA K203689 PDFs (262,848 chars after table-aware extraction) with zero synthetic "audit trap" hints:

| Measured Metric | Live Result |
|---|---|
| **Deterministic EU MDR Gaps Caught ($0.00)** | **5 high-severity blockers** (Rule 11, Annex II §4 GSPR checklist, Basic UDI-DI/EUDAMED, PRRC Art. 15, AFAP policy) |
| **AI Requirement Classification** | **1 `MISSING`** (`SAMD-02` EU MDR Rule 11 rationale), **11 `PARTIAL_GAP`** (strong FDA substance + concrete EU MDR gaps) |
| **Programmatic Quote Verification** | **34 / 34 (100%)** verbatim quotes verified in exact `(file, page)` PDF text |
| **Programmatic Statutory Citation Verification** | **47 / 50 (94%)** verified in SQLite DB *(the 3 unverified citations were real EU laws outside our local DB — e.g. eIFU Reg. 2021/2226 and MDCG 2020-5 — which the guardrail honestly surfaced)* |
| **Total Tokens** | **52,574 tokens** (~`$0.014` at `gpt-4o-mini` rates) |

### Honest Limitations
- **Decision support only:** Cannot replace a qualified Person Responsible for Regulatory Compliance (PRRC, EU MDR Art. 15) or a Notified Body assessment.
- **Scanned PDFs:** Low-text/scanned pages are flagged as warnings rather than silently skipped, but OCR is not yet integrated.
- **Retrieval ceiling:** FTS5 page retrieval inspects the top 4 pages per requirement (capped at 2 pages/file for diversity); exhaustive clause-by-clause audits of 500-page dossiers should pair this with full-document review.

---

## 5. Quickstart (2 Minutes)

### 1. Install
```bash
git clone <your-repo-url>
cd samd-mdr-verifier
uv sync
```

### 2. Launch the 1-Page Web Workbench (Works Immediately at `$0.00` — No API Key Needed!)
A cached snapshot of the real Tidepool Loop audit + the CardioTriage FMEA/SOUP validation fixture are bundled for instant offline exploration:
```bash
uv run samd-verifier ui
# Open http://127.0.0.1:8000
```

### 3. Run the Automated Tests (`$0.00`)
```bash
uv run pytest -v
```

### 4. Run Deterministic Checks via CLI (`$0.00`)
```bash
uv run samd-verifier check
```

### 5. Run a Fresh Live AI Audit on Your Own Files
```bash
cp .env.example .env
# Add your OPENAI_API_KEY in .env (default: gpt-4o-mini, ~$0.01-$0.02 per dossier)
uv run samd-verifier audit ./path/to/your_samd_folder --out reports/
```

### 6. Plug Into Claude Desktop or Cursor as a Local MCP Server (`$0.00` OpenAI Cost)
```json
{
  "mcpServers": {
    "samd-mdr-verifier": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/samd-mdr-verifier", "run", "samd-verifier-mcp"]
    }
  }
}
```
**Exposed MCP Tools:** `search_eu_mdr` · `get_statutory_clause` · `verify_regulatory_citation` · `run_dossier_deterministic_checks` · `search_dossier_pages` · `verify_dossier_quote`

---

## Attribution & License
- **Public EU Law & Guidance:** EU MDR 2017/745 & EU AI Act 2024/1689 (EUR-Lex) and official MDCG guidance PDFs (European Commission).
- **Real Sample SaMD Dossier:** Tidepool Loop FDA 510(k) K203689 & Q-Submission documents by [Tidepool Project](https://www.tidepool.org/documents), licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **Disclaimer:** Educational and portfolio decision-support tool only; not a certified eQMS or legal advice.
