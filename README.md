# SaMD EU MDR Verifier

**A simple, reliable pre-audit tool that checks Software as a Medical Device (SaMD) technical files against European medical device law (EU MDR 2017/745 & EU AI Act 2024/1689) — and verifies every AI quote and legal citation in code so nothing slips through hallucinated.**

Tested on a **real, publicly released FDA-cleared medical device submission**: [Tidepool Loop (510(k) K203689)](https://www.tidepool.org/documents) — 10 authentic PDFs, 118 pages.

---

## What It Actually Caught on a Real Medical Device

When run on Tidepool Loop's 118-page US FDA submission (with zero synthetic "hints" added to the files), the verifier immediately surfaced real US-to-EU CE Marking gaps:
- **Missing EU Classification Rationale (`SAMD-02`):** Flagged that only US FDA Class II (`21 CFR 862.1356`) is documented — zero EU MDR Annex VIII Rule 11 / MDCG 2019-11 analysis (critical for an automated insulin dosing app).
- **Clinical Equivalence Trap (`SAMD-11`):** Spotted that the 483 person-year observational study (`NCT03838900`) evaluated **DIY Loop**, not the commercial Tidepool Loop 1.0, requiring formal EU MDR equivalence justification.
- **Wireless Testing Gap (`SAMD-06`):** Cross-referenced the 510(k) summary against `10_Wireless_Test_Strategy.pdf` (p. 3), where system-level bench/RF coexistence testing is explicitly listed as `"None planned"`.
- **Caught an LLM Hallucination Automatically:** On `SAMD-04`, the LLM conflated EN ISO 14971 Annex ZA into `"EU MDR Annex ZA"` (the MDR has Annexes I–XVII, no Annex ZA) — and our programmatic SQLite citation checker caught and flagged it immediately.

---

## 1. The Problem & Why Regular ChatGPT Isn't Enough

Before medical software can be sold in Europe (**CE Marking**), Regulatory Affairs (RA) engineers must check hundreds of pages of PDFs, Word specs, Excel risk tables (FMEAs), and open-source dependency lists against EU MDR 2017/745.

Generic AI chatbots fail at this job because they:
- Invent legal article numbers or mix up US FDA and EU MDR rules.
- Paraphrase quotes without showing the exact page so a human auditor can verify them.
- Miss deterministic structural defects (like an `"Unacceptable"` Excel FMEA row or undocumented third-party software libraries).

**This project keeps it simple:** Pure Python handles every deterministic check first (`$0.00`), an evidence-anchored LLM evaluates the 12 core EU MDR SaMD requirements grounded in a local SQLite law database, and Python programmatically verifies every returned quote and statutory citation.

---

## 2. Screenshots

### EU MDR Readiness Matrix (Real Tidepool Loop — 10 PDFs, 118 Pages)
Switch between the real Tidepool Loop dossier, the bundled FMEA/SOUP test fixture, or your own uploaded files — and export genuine **Word (`.docx`)** and **Excel (`.xlsx`)** reports in one click.

![EU MDR Readiness Matrix](docs/screenshots/01_overview_gap_matrix.png)

### Split-Screen Finding & Highlighted Source Proof
Clicking any requirement scrolls directly to the assessment, EU MDR gaps, and verified statutory citations on the left — paired with the **exact PDF page and yellow-highlighted verbatim quote** on the right.

![Split-Screen Evidence Viewer](docs/screenshots/02_split_screen_evidence.png)

### Zero-LLM Deterministic Checks & Parsed FMEA Integrity ($0.00)
Pure Python checks immediately catch missing EU MDR pillars, ISO 14971 `"Unacceptable"` residual risks, blank mitigations/verification refs, undocumented open-source libraries (SOUP), and orphaned `HAZ-*` / `SRS-*` / `TEST-*` IDs.

![Zero-LLM Deterministic Checks](docs/screenshots/03_deterministic_checks.png)

<details>
<summary>Also included: Offline Statutory &amp; Guidance Explorer (EU MDR, EU AI Act, 6 MDCGs &amp; ISO/IEC Checklists)</summary>

![Statutory & Standards Explorer](docs/screenshots/04_statutory_explorer.png)

</details>

---

## 3. How It Works (3 Simple Steps)

```
Your SaMD Folder (PDFs, Word .docx, Excel FMEA .xlsx, requirements.txt)
                                 │
          ┌──────────────────────┴──────────────────────┐
          ▼                                             ▼
1. Deterministic Checks ($0)              2. Evidence-Anchored AI
Pure Python — 100% reproducible           Grounded in 1 SQLite DB (626 nodes)
• Table-aware PDF & Word parser           • Public EU MDR + EU AI Act + 6 MDCGs
• Excel ISO 14971 FMEA risk validator     • Original ISO/IEC SaMD checklists
• SOUP manifest diff (requirements.txt)   • Evaluates 12 core SaMD requirements
• Cross-document ID traceability          • Programmatically verifies every quote
          └──────────────────────┬──────────────────────┘
                                 ▼
3. Review & Export (3 Ways to Run It)
• Web Workbench (`samd-verifier ui`)   → Clean 1-page FastAPI UI
• CLI (`samd-verifier`)                → Native .docx & .xlsx reports
• MCP Server (`samd-verifier-mcp`)     → Local tools for Claude Desktop / Cursor
```

**Deliberately simple design choices:**
- **1 tiny SQLite database (~4 MB)** instead of Neo4j + Qdrant + heavy vector infrastructure.
- **100% legally clean data:** Only public EUR-Lex legislation (EU MDR, EU AI Act) and official EC MDCG PDFs. Copyrighted ISO/IEC standards (ISO 14971, IEC 62304, IEC 62366-1, ISO 13485) are represented as original, non-verbatim clause checklists.
- **Zero silent mocks:** Missing or invalid API keys raise a real error rather than returning fake passing compliance reports.

---

## 4. How We Validate & Test It

Validation works at **three layers** — no fake benchmarks, no hardcoded test traps:

1. **Automated Unit & Safety Tests (`uv run pytest -v` — 10 tests, `$0.00` offline):**
   - Verifies SQLite statutory ingestion (123 MDR Articles, 86 GSPRs, 22 Rules, 113 EU AI Act Articles, 191 MDCG pages, 6 ISO/IEC checklists) and rejects fake citations (`Article 999`).
   - Safety regression tests proving `"Unacceptable"` Excel FMEA risks are **never** flipped to `"Acceptable"` and blank controls are never auto-filled.
   - Verifies multi-column PDF table extraction, Word tables, SOUP diffing, programmatic quote rejection, native `.docx`/`.xlsx` exports, offline MCP tools, and FastAPI endpoints.
2. **Runtime Grounding Guardrails (on every AI run):**
   - Python checks every LLM quote against the actual `(source_file, page_number)` text and checks every cited regulation against SQLite.
3. **Real-World Model Comparison (Tidepool Loop — 10 PDFs, 118 pages):**
   - **Deterministic Blockers ($0):** `5` high-severity EU MDR migration gaps caught instantly (plus `1` traceability notice).

   | Metric | `gpt-6-luna` *(Bundled Cache)* | `gpt-4o-mini` *(Cheaper Baseline)* |
   |---|---|---|
   | **Verdicts (12 Reqs)** | `0 Covered` · `11 Partial Gap` · `1 Missing` | `3 Covered` · `8 Partial Gap` · `1 Missing` |
   | **Quotes Verified in PDF** | **`34 / 34` (100%)** | `33 / 35` (94% — 2 wrong-page quotes caught) |
   | **Citations Verified** | `47 / 50` (94% — caught `"EU MDR Annex ZA"`) | `28 / 28` (100%, shallower citations) |
   | **Tokens / Est. Cost** | `52,574` tokens | `42,551` tokens (`$0.0080`) |
   | **RA Audit Quality** | **Zero false passes** — caught `"None planned"` wireless testing (`SAMD-06`), DIY Loop equivalence (`SAMD-11`), & Rule 11 (`SAMD-02`) | **Too lenient (3 false passes)** — marked `SAMD-05`, `SAMD-06`, and `SAMD-08` `COVERED`, missing the `"None planned"` wireless gap |

   *Takeaway:* Smaller models like `gpt-4o-mini` are great for quick `$0.008` sanity checks, but they over-approve partial US FDA evidence as EU MDR `COVERED`. Using a stronger reasoning model (`gpt-6-luna`) eliminated all 3 false passes while our programmatic guardrails verified quotes and citations on both models.

<details>
<summary>View all 10 automated pytest test cases</summary>

- `test_regulatory_db_has_eu_mdr_and_mdcg_without_dangling_edges` — SQLite schema, EU MDR/AI Act/MDCG/ISO checklists, fake citation rejection
- `test_fmea_unacceptable_regression_and_merged_cells` — ISO 14971 `"Unacceptable"` safety regression + merged cells + blank control detection
- `test_docx_table_and_paragraph_parsing` — Word `.docx` prose + table extraction
- `test_soup_dependency_diff_detects_undocumented_packages` — `requirements.txt` vs. documented SOUP diff
- `test_programmatic_quote_verification` — Exact quote acceptance & hallucinated quote rejection
- `test_real_tidepool_dossier_ingestion_and_deterministic_checks` — Full 10-PDF / 118-page Tidepool ingestion & deterministic audit
- `test_table_aware_pdf_extraction_and_mini_fmea_fixture` — Tidepool URRA multi-column Markdown table extraction + CardioTriage FMEA/SOUP fixture
- `test_real_docx_and_xlsx_exports` — Native Office Open XML (`PK`) `.docx` & `.xlsx` verification
- `test_mcp_tools_work_offline_without_api_key` — All 6 local MCP tools tested offline
- `test_fastapi_web_endpoints_and_exports` — Full FastAPI UI, preset switching, statutory search & binary export tests

</details>

**Honest limitations:** Decision support only (a qualified PRRC under EU MDR Art. 15 must always make final conformity decisions); low-text/scanned PDF pages are flagged as warnings rather than OCR'd; FTS5 retrieves the top 4 pages per requirement rather than reading 500-page binders exhaustively.

---

## 5. Quickstart (2 Minutes)

```bash
git clone https://github.com/Tobitopia/samd-mdr-verifier.git
cd samd-mdr-verifier
uv sync

# 1. Launch the 1-page Web UI (works immediately at $0.00 using the bundled Tidepool cache!)
uv run samd-verifier ui
# Open http://127.0.0.1:8000

# 2. Run all 10 automated tests ($0.00)
uv run pytest -v

# 3. Run deterministic checks via CLI ($0.00)
uv run samd-verifier check
```

To run a fresh live AI audit on your own SaMD folder (uses `gpt-6-luna` from `.env.example`, or pass `--model gpt-4o-mini` for a `$0.008` quick run):
```bash
cp .env.example .env
# Add OPENAI_API_KEY in .env (and optionally adjust OPENAI_MODEL)
uv run samd-verifier audit ./path/to/your_samd_folder --out-dir reports/
```

### Use as a Local MCP Server in Claude Desktop or Cursor (`$0.00` OpenAI Cost)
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
**Tools:** `search_eu_mdr` · `get_statutory_clause` · `verify_regulatory_citation` · `run_dossier_deterministic_checks` · `search_dossier_pages` · `verify_dossier_quote`

---

## Attribution & License
- **Code License:** [MIT License](LICENSE).
- **Public EU Law & Guidance:** EU MDR 2017/745 & EU AI Act 2024/1689 (EUR-Lex) and official MDCG guidance PDFs (European Commission).
- **Real Sample SaMD Dossier:** Tidepool Loop FDA 510(k) K203689 & Q-Submission documents by [Tidepool Project](https://www.tidepool.org/documents), licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **Disclaimer:** Educational and portfolio decision-support tool only; not a certified eQMS or legal advice.
