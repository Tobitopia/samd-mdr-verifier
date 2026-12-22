# SaMD EU MDR Verifier

**An offline-first pre-audit & CI verification engine that checks Software as a Medical Device (SaMD) technical documentation against EU MDR 2017/745 & EU AI Act 2024/1689 — combining pure-Python regulatory gates (`$0.00`), bounded evidence-anchored AI auditing, and programmatic verification of every quote and legal citation.**

Tested on a **real, publicly released FDA-cleared medical device submission**: [Tidepool Loop (510(k) K203689)](https://www.tidepool.org/documents) — 10 authentic PDFs, 118 pages.

---

## 1. The Problem — Why This Isn't Just Another MDR RAG Chatbot

Before medical software can be sold in Europe (**CE Marking**), Regulatory Affairs (RA) engineers must verify hundreds of pages of PDFs, Word specs, Excel risk tables (FMEAs), and open-source dependency manifests against EU MDR 2017/745 and — for AI-enabled devices — the EU AI Act (MDCG 2025-6).

A generic ChatGPT / RAG wrapper fails at this job. Here is the concrete difference:

| Capability | Generic MDR RAG Chatbot | SaMD EU MDR Verifier |
|---|---|---|
| **Deterministic CI Gate (`$0`)** | None — burns LLM tokens even on broken spreadsheets | Pure-Python linter checks ISO 14971 `"Unacceptable"` FMEA risks, broken `HAZ → TEST` links across files, undocumented & unpinned SOUP dependencies, `TBD`/`DRAFT` placeholders, superseded standards (`MDD 93/42/EEC`, `ISO 14971:2012`), optional OSV.dev CVEs, and exits non-zero in CI (`--fail-on high`) |
| **Hallucination & False-Pass Prevention** | Invents legal citations or approves prose while ignoring spreadsheet failures | Python verifies every verbatim quote in the exact `(file, page)` text, verifies every statutory citation in SQLite, **and hard-caps verdicts** so an LLM cannot mark a requirement `COVERED` when a linked Layer-1 blocker failed |
| **Multi-Document Reasoning** | Blind single-shot top-k chunk retrieval per prompt | Compact **Dossier Map + bounded targeted page lookup** (`search_dossier_pages` / `read_dossier_page`) plus a final **Cross-Document Consistency pass** hunting for inter-document contradictions |
| **EU AI Act Interplay (MDCG 2025-6)** | Static one-size-fits-all prompt | Auto-detects AI/ML dependencies (`onnxruntime`, `torch`, `scikit-learn`, …) or ML signals and conditionally activates 3 High-Risk MDAI checks (Art. 10, 11/12/Annex IV, 13–14) |
| **Submission Iteration & Privacy** | Stateless chat, public cloud API only | `samd-verifier diff v1.json v2.json --fail-on-regression` tracks closed gaps/regressions; `OPENAI_BASE_URL` supports Azure EU, Ollama/vLLM, or private corporate proxies |

---

## 2. What It Actually Caught on a Real Medical Device

When run on Tidepool Loop's 118-page US FDA submission (with zero synthetic "hints" added to the files), the verifier immediately surfaced real US-to-EU CE Marking gaps:
- **Missing EU Classification Rationale (`SAMD-02`):** Flagged that only US FDA Class II (`21 CFR 862.1356`) is documented — zero EU MDR Annex VIII Rule 11 / MDCG 2019-11 analysis (critical for an automated insulin dosing app).
- **Clinical Equivalence Trap (`SAMD-11`):** Spotted that the 483 person-year observational study (`NCT03838900`) evaluated **DIY Loop**, not the commercial Tidepool Loop 1.0, requiring formal EU MDR Annex XIV / MDCG 2020-5 equivalence justification.
- **Wireless Testing Gap (`SAMD-06`):** Cross-referenced the 510(k) summary against `10_Wireless_Test_Strategy.pdf` (p. 3), where system-level bench/RF coexistence testing is explicitly listed as `"None planned"`.
- **Caught an LLM Hallucination Automatically:** On `SAMD-04`, the LLM conflated EN ISO 14971 Annex ZA into `"EU MDR Annex ZA"` (the MDR has Annexes I–XVII, no Annex ZA) — and our programmatic SQLite citation checker caught and flagged it immediately.

---

## 3. Screenshots

### EU MDR Readiness Matrix (Real Tidepool Loop — 10 PDFs, 118 Pages)
Switch between the real Tidepool Loop dossier (`EU MDR Core · 12 Reqs`), the bundled CardioTriage AI fixture (`EU AI Act Active · 15 Reqs` auto-detected via `onnxruntime`), or your own uploaded files — and export genuine **Word (`.docx`)** and **Excel (`.xlsx`)** reports in one click.

![EU MDR Readiness Matrix](docs/screenshots/01_overview_gap_matrix.png)

### Split-Screen Finding & Highlighted Source Proof
Clicking any requirement scrolls directly to the assessment, EU MDR gaps, and verified statutory citations on the left — paired with the **exact PDF page and yellow-highlighted verbatim quote** on the right.

![Split-Screen Evidence Viewer](docs/screenshots/02_split_screen_evidence.png)

### Zero-LLM Deterministic Checks & Parsed FMEA Integrity ($0.00)
Pure Python checks immediately catch missing EU MDR pillars, ISO 14971 `"Unacceptable"` residual risks, blank mitigations/verification refs, broken cross-file verification links, undocumented/unpinned SOUP libraries, `DRAFT`/`TBD` markers, legacy standards, and orphaned `HAZ-*` / `SRS-*` / `TEST-*` IDs.

![Zero-LLM Deterministic Checks](docs/screenshots/03_deterministic_checks.png)

<details>
<summary>Also included: Offline Statutory &amp; Guidance Explorer (EU MDR, EU AI Act Articles &amp; Annexes, MDCG Guidance, eIFU Reg. &amp; ISO/IEC Checklists)</summary>

![Statutory & Standards Explorer](docs/screenshots/04_statutory_explorer.png)

</details>

---

## 4. How It Works (3-Layer KISS Architecture)

```
Your SaMD Folder (PDFs, Word .docx, Excel FMEA .xlsx, requirements.txt / pyproject.toml / package.json)
                                               │
                                               ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 1. Pure-Python Deterministic Gate ($0.00 — CI-Ready)                             │
│ • Table-aware PDF/DOCX/XLSX parsers + ISO 14971 FMEA risk & cross-file link check│
│ • SOUP manifest diff, exact version pinning, optional OSV.dev CVE batch scan     │
│ • Draft/TBD placeholder linter, superseded-standard linter, ID traceability      │
└──────────────────────────────────────────────┬───────────────────────────────────┘
                                               │ feeds blockers + hard-caps verdicts
                                               ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 2. Evidence-Anchored AI + Bounded Page Lookup (1 SQLite DB — 642 Nodes)          │
│ • Public EU MDR + EU AI Act (Articles & Annexes) + MDCG (incl. 2025-6 & 2020-5)  │
│ • Dossier Map + up to 2 bounded page-lookup tool rounds (fixes 4-page RAG limit) │
│ • Conditional EU AI Act checks auto-activated when ML/AI signals are detected    │
└──────────────────────────────────────────────┬───────────────────────────────────┘
                                               │
                                               ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 3. Programmatic Proof, Cross-Doc Consistency & Export                            │
│ • Verifies every verbatim quote in source text & every citation in SQLite        │
│ • Runs 1 final Cross-Document Consistency pass for inter-document contradictions │
│ • Web Workbench (`ui`) · CI/Diff CLI (`check`, `audit`, `diff`) · MCP Server     │
└──────────────────────────────────────────────────────────────────────────────────┘
```

**Deliberately simple (KISS) engineering choices:**
- **1 tiny embedded SQLite database (~4 MB, 642 nodes, 1,307 edges)** instead of Neo4j + Qdrant + vector embedding pipelines.
- **Zero-dependency core checks & diffing:** OSV.dev CVE queries, TOML parsing, and JSON report diffing use Python stdlib only.
- **100% legally clean data:** Only public EUR-Lex legislation (EU MDR, EU AI Act) and official EC MDCG guidance. Copyrighted ISO/IEC standards (ISO 14971, IEC 62304, IEC 62366-1, ISO 13485) are represented as original, non-verbatim clause checklists.
- **Zero silent mocks:** Missing or invalid API keys raise a real error rather than returning fake passing compliance reports.

---

## 5. How We Validate & Test It

Validation works at **three layers** (automated on every push & PR via GitHub Actions CI):

1. **Automated Unit, Regression & Offline Pipeline Tests (`uv run --group dev pytest -v` — 32 tests, `$0.00` offline):**
   - Verifies SQLite statutory ingestion (123 MDR Articles, 86 GSPRs, 22 Rules, 126 EU AI Act Articles & Annexes, 193 MDCG nodes including `MDCG 2025-6` & `MDCG 2020-5`, `Reg. (EU) 2021/2226`, 6 ISO/IEC checklists) and rejects fabricated citations (`Article 999`, `EU MDR Annex ZA`, `ISO 14971 Clause 999`).
   - Safety regression tests proving `"Unacceptable"` Excel FMEA risks are **never** flipped to `"Acceptable"`, blank/broken verification refs are caught, and Layer-1 high blockers **hard-cap** Layer-2 `covered` verdicts down to `partial_gap`.
   - End-to-end mocked audit pipeline testing bounded tool lookups, conditional EU AI Act activation, cross-document consistency findings, CI `--fail-on` exit codes, `samd-verifier diff` regression detection, mocked OSV.dev CVE checks, native `.docx`/`.xlsx` exports, offline MCP tools, and FastAPI endpoints.
2. **Runtime Grounding Guardrails (on every AI run):**
   - Python checks every LLM quote against the actual `(source_file, page_number)` text and checks every cited regulation against SQLite.
3. **Real-World Model Comparison (Tidepool Loop — 10 PDFs, 118 pages):**
   - **Deterministic Blockers ($0):** `5` high-severity EU MDR migration gaps caught instantly.

   | Metric | `gpt-6-luna` *(Bundled Cache)* | `gpt-4o-mini` *(Cheaper Baseline)* |
   |---|---|---|
   | **Verdicts (12 Reqs)** | `0 Covered` · `11 Partial Gap` · `1 Missing` | `3 Covered` · `8 Partial Gap` · `1 Missing` |
   | **Quotes Verified in PDF** | **`34 / 34` (100%)** | `33 / 35` (94% — 2 wrong-page quotes caught) |
   | **Citations Verified** | `47 / 50` (94% — caught `"EU MDR Annex ZA"`) | `28 / 28` (100%, shallower citations) |
   | **Tokens / Est. Cost** | `52,574` tokens | `42,551` tokens (`$0.0080`) |
   | **RA Audit Quality** | **Zero false passes** — caught `"None planned"` wireless testing (`SAMD-06`), DIY Loop equivalence (`SAMD-11`), & Rule 11 (`SAMD-02`) | **Too lenient (3 false passes)** — marked `SAMD-05`, `SAMD-06`, and `SAMD-08` `COVERED`, missing the `"None planned"` wireless gap |

   *Takeaway:* Smaller models like `gpt-4o-mini` are great for quick `$0.008` sanity checks, while stronger reasoning models eliminate false passes. Layer-1 deterministic status capping now guarantees even cheaper models cannot override verified structural blockers.

**Honest limitations:** Decision support only (a qualified PRRC under EU MDR Art. 15 must always make final conformity decisions); low-text/scanned PDF pages are flagged as warnings rather than OCR'd; bounded page lookups (initial top-4 BM25 + up to 2 tool rounds) trade exhaustive 500-page reading for fast, predictable token cost.

---

## 6. Quickstart (2 Minutes)

```bash
git clone https://github.com/Tobitopia/samd-mdr-verifier.git
cd samd-mdr-verifier
uv sync --group dev

# 1. Launch the 1-page Web UI (works immediately at $0.00 using the bundled Tidepool cache!)
uv run samd-verifier ui
# Open http://127.0.0.1:8000

# 2. Run all 32 offline automated tests ($0.00)
uv run --group dev pytest -v

# 3. Run deterministic checks as a CI gate ($0.00, exits 1 on high blockers)
uv run samd-verifier check --fail-on high --json

# 4. Optional: include live OSV.dev vulnerability check on pinned SOUP packages
uv run samd-verifier check ./data/sample_dossier/mini_samd_fmea_soup --check-cves

# 5. Diff two audit reports to track closed gaps and fail CI on regressions ($0.00)
uv run samd-verifier diff reports/v1.json reports/v2.json --fail-on-regression
```

To run a fresh live AI audit on your own SaMD folder (defaults to `gpt-4o-mini` in `.env.example`; set `OPENAI_BASE_URL` for Azure OpenAI EU, Ollama/vLLM, or a corporate proxy):
```bash
cp .env.example .env
# Add OPENAI_API_KEY (and optionally OPENAI_MODEL / OPENAI_BASE_URL) in .env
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
