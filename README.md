# SaMD EU MDR Verifier

**An automated pre-audit tool that checks Software as a Medical Device (SaMD) technical files against European medical device law (EU MDR 2017/745) — with zero hallucinated quotes or citations.**

Built as a focused Regulatory Affairs + AI engineering portfolio project, tested on a **real, publicly released FDA-cleared medical device submission** ([Tidepool Loop, 510(k) K203689](https://www.tidepool.org/documents) — 10 PDFs, 118 pages).

---

## 1. What Problem Does This Solve?

Before medical software (like an insulin dosing app or an AI ECG analyzer) can be sold in Europe (**CE Marking**), the manufacturer must submit a **Technical File** proving the software is safe, tested, secure, and compliant with **EU MDR 2017/745**.

In practice, Regulatory Affairs (RA) engineers run into three painful bottlenecks:
1. **Weeks of manual cross-checking:** Reading hundreds of pages of PDFs, Word specs, and Excel risk tables (FMEAs) to check whether every EU requirement is covered.
2. **US-to-EU regulatory gaps:** A device already cleared by the **US FDA** still misses major EU-only rules (such as EU MDR **Rule 11** software classification, **AFAP** risk reduction instead of FDA's ALARP, **Basic UDI-DI / EUDAMED**, **PRRC** obligations, and EU **Post-Market Surveillance / PSUR**).
3. **Why plain ChatGPT isn't safe for RA:** Standard chatbots invent article numbers, paraphrase quotes inaccurately, skip mundane structural checks (like undocumented third-party software libraries), and give reviewers no way to verify where a claim came from.

**What this tool does instead:** It runs **100% deterministic Python checks first** (for things that should never rely on AI), then runs **AI gap analysis anchored to official EU law**, and **programmatically verifies every single quote and legal citation** before showing it to a human reviewer.

---

## 2. See It in Action (Tested on Real Tidepool Loop PDFs)

### Overview & EU MDR Gap Matrix
Upload your own PDFs/Word/Excel files or load the bundled real **Tidepool Loop** dossier (10 PDFs, 118 pages). Get an instant readiness summary, 100% verified quote score, actual API cost, and one-click **Word (`.docx`)** and **Excel (`.xlsx`)** exports.

![EU MDR Gap Matrix Overview](docs/screenshots/01_overview_gap_matrix.png)

### Split-Screen Finding & Highlighted Source Proof
Auditors never trust an AI summary without seeing the original document. Clicking any requirement shows the gap analysis and remediation actions on the left, and opens the **exact PDF page with the verified quote highlighted in yellow** on the right.

![Split-Screen Finding and Source Evidence Viewer](docs/screenshots/02_split_screen_evidence.png)

### Zero-LLM Deterministic Checks ($0.00, Instant)
Before spending a single cent on AI, pure Python checks catch missing EU MDR pillars, ISO 14971 FMEA risk errors (like unacceptable residual risks or blank mitigations), undocumented open-source libraries (SOUP), and broken ID traceability.

![Zero-LLM Deterministic Checks](docs/screenshots/03_deterministic_checks.png)

---

## 3. How It Works (In 3 Simple Steps)

```
Your SaMD Folder (PDFs, Word .docx, Excel FMEA .xlsx, requirements.txt)
                                 │
          ┌──────────────────────┴──────────────────────┐
          ▼                                             ▼
Step 1: Deterministic Checks ($0)         Step 2: Evidence-Anchored AI
Pure Python — 100% reproducible           Grounded in local SQLite EU law DB
• Extracts every PDF page & Word table    • Searches 507 official EU MDR & MDCG
• Checks Annex II / EU MDR readiness        clauses + 998 cross-references
• Validates Excel FMEA risk tables        • Evaluates 12 core SaMD requirements
• Diffs requirements.txt vs SOUP docs     • Must return exact (file, page, quote)
• Checks HAZ- / SRS- / TEST- ID links     • Rejects/flags unverified quotes & laws
          └──────────────────────┬──────────────────────┘
                                 ▼
Step 3: Review & Export (3 Ways to Use It)
• 1-Page Web UI (Streamlit)  → Visual review + highlighted source proof
• CLI (`samd-verifier`)      → Real Word (.docx) & Excel (.xlsx) reports
• MCP Server                 → Plug directly into Claude Desktop or Cursor ($0 API)
```

### Why the Tech Stack Is Deliberately Simple
- **One embedded SQLite database (~3.3 MB)** instead of heavy graph/vector servers (Neo4j/Qdrant): stores all **123 EU MDR Articles**, **86 Annex I GSPR clauses**, **22 Annex VIII Classification Rules**, **62 Article 2 Definitions**, **191 official MDCG guidance pages** (`2018-1`, `2019-11`, `2019-16`, `2020-1`, `2020-3`, `2021-24`), and **998 cross-reference links** with fast FTS5 full-text search.
- **100% public legal sources:** Uses only public EUR-Lex EU law and European Commission MDCG PDFs — **no copyrighted paid ISO/IEC PDFs** are committed to this repository.
- **Zero silent fallbacks:** If an API key is missing or expired, the app shows a real error instead of returning fake demo output.
- **Real Office files:** Exports native `.docx` (`python-docx`) and `.xlsx` (`openpyxl`) deliverables that open cleanly in Microsoft Word and Excel.

---

## 4. How We Validate & Test It

Because trust is everything in medical device compliance, validation happens at **three layers**:

### Layer A — Automated Unit & Safety Regression Tests (`pytest`)
Run `uv run pytest -v` (8 automated tests, runs offline in ~3 seconds with `$0.00` API cost):

| Test | What It Proves |
|---|---|
| `test_regulatory_db_has_eu_mdr_and_mdcg_without_dangling_edges` | SQLite DB parses all 123 MDR Articles, GSPRs, Rules, and MDCGs cleanly, and rejects fake citations like `Article 999`. |
| `test_fmea_unacceptable_regression_and_merged_cells` | Safety regression test ensuring `"Unacceptable"` residual risks are **never** misread as `"Acceptable"`, blank mitigations are never auto-filled, and merged Excel cells are handled. |
| `test_docx_table_and_paragraph_parsing` | Word `.docx` parser extracts both paragraphs and structured requirement tables. |
| `test_soup_dependency_diff_detects_undocumented_packages` | Catches third-party libraries in `requirements.txt` missing from technical docs (IEC 62304 SOUP requirement). |
| `test_programmatic_quote_verification` | Verifies genuine quotes pass (`1.0` match) while hallucinated/fabricated quotes are automatically flagged `verified=False`. |
| `test_real_tidepool_dossier_ingestion_and_deterministic_checks` | End-to-end check on all 10 real Tidepool Loop PDFs (118 pages), confirming real US-to-EU gaps are detected deterministically. |
| `test_real_docx_and_xlsx_exports` | Confirms exported `.docx` and `.xlsx` files are genuine Office Open XML (`PK`) archives readable by Word and Excel. |
| `test_mcp_tools_work_offline_without_api_key` | Verifies all 6 local MCP tools execute cleanly without an OpenAI key. |

### Layer B — Programmatic Runtime Guardrails (Every Live Audit)
Every time the AI evaluates a requirement, Python automatically verifies two things before the result is shown:
1. **Quote Verification:** Checks that every `verbatim_quote` actually appears inside the extracted text of `(source_file, page_number)`.
2. **Citation Verification:** Checks that every cited EU MDR Article, GSPR, Rule, or MDCG document actually exists in `regulatory.db`.

### Layer C — Real-World Live Test (Tidepool Loop FDA K203689)
Tested live on **10 real FDA-submitted PDFs (118 pages, 251,199 characters)** — with zero synthetic "audit trap" hints inside the files:

| Measured Metric | Live Result |
|---|---|
| **Deterministic EU MDR Gaps Caught ($0)** | **5 high-severity blockers** (Rule 11, Annex II §4 GSPR checklist, Basic UDI-DI/EUDAMED, PRRC Art. 15, AFAP policy) |
| **AI Requirement Classification** | **12 / 12 `PARTIAL_GAP`** (accurately recognizes strong US FDA engineering/clinical data while flagging EU MDR-specific gaps) |
| **Quotes Verified in Actual PDF Pages** | **35 / 35 (100%)** |
| **Statutory Citations Verified in SQLite DB** | **31 / 31 (100%)** |
| **Total Runtime** | **28 seconds** |
| **Total Tokens** | **51,562 tokens** (~`$0.014` at `gpt-4o-mini` pricing) |

### Honest Limitations
- **Not a replacement for a human PRRC:** Automated pre-audits speed up gap discovery, but legal compliance sign-off always belongs to a qualified Person Responsible for Regulatory Compliance (EU MDR Art. 15).
- **Scanned image PDFs:** The parser flags low-text/scanned pages as warnings rather than silently ignoring them, but does not run OCR automatically yet.
- **Harmonized ISO/IEC full text:** Copyrighted paid standards (ISO 13485, ISO 14971, IEC 62304) are intentionally excluded; the tool checks public EU MDR/MDCG law plus deterministic FMEA/SOUP structure.

---

## 5. Quickstart (Run Locally in 2 Minutes)

### 1. Install
```bash
git clone <your-repo-url>
cd samd-mdr-verifier
uv sync
```

### 2. Launch the 1-Page Web UI (Works Immediately at `$0.00` — No API Key Needed!)
A cached snapshot of the real Tidepool Loop audit is bundled so you can inspect the full gap matrix, highlighted PDF evidence, deterministic checks, statutory search, and `.docx`/`.xlsx` exports right away:
```bash
uv run streamlit run app.py
```

### 3. Run the Automated Test Suite (`$0.00`)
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
# Add your OPENAI_API_KEY in .env (default model: gpt-4o-mini, ~$0.01-$0.02 per dossier)
uv run samd-verifier audit ./path/to/your_samd_folder --out reports/
```

### 6. Plug Into Claude Desktop or Cursor as an MCP Server (`$0.00` OpenAI Cost)
All 6 MCP tools run locally over SQLite + PyMuPDF so your AI assistant can audit local folders privately without uploading confidential files to a web app:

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

**Available MCP Tools:** `search_eu_mdr` · `get_statutory_clause` · `verify_regulatory_citation` · `run_dossier_deterministic_checks` · `search_dossier_pages` · `verify_dossier_quote`

---

## Attribution & License
- **Public EU Legislation & Guidance:** EU MDR 2017/745 (EUR-Lex) and official MDCG guidance PDFs (European Commission).
- **Real Sample SaMD Dossier:** Tidepool Loop FDA 510(k) K203689 & Q-Submission documents by [Tidepool Project](https://www.tidepool.org/documents), licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **Disclaimer:** Educational and portfolio decision-support tool only; not a certified eQMS or legal advice.
