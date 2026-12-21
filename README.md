# SaMD EU MDR Technical Documentation Verifier

A lean, evidence-anchored **EU MDR (2017/745) Pre-Audit Engine, MCP Server, CLI, and 1-Page Reviewer UI** built specifically for **Software as a Medical Device (SaMD / MDSW)**.

Instead of relying on ungrounded chat or synthetic toy markdown files, this project demonstrates a **real-world Regulatory Affairs workflow** using an authentic public SaMD regulatory submission (**Tidepool Loop — FDA 510(k) K203689**, 10 PDFs / 118 pages, published under CC BY-SA 4.0) evaluated against **100% public EU law** (EUR-Lex EU MDR 2017/745 + 6 official MDCG guidance documents).

---

## The Real RA Problem Solved

When a digital health manufacturer brings an **FDA-cleared SaMD** to Europe (or prepares a fresh EU MDR Annex II Technical File), RA engineers spend weeks checking:
1. **Structural & deterministic integrity:** Are all Annex II/III pillars present? Are ISO 14971 residual risks truly acceptable? Are third-party libraries (SOUP) documented? Do `HAZ-*` / `SRS-*` / `TEST-*` IDs trace across files?
2. **US-to-EU regulatory gaps:** Does the dossier include an **EU MDR Annex VIII Rule 11** rationale (MDCG 2019-11), **As Far As Possible (AFAP)** risk policy (GSPR 2 vs. FDA ALARP), **MDCG 2019-16 cybersecurity**, **MDCG 2020-1 clinical evaluation**, **GSPR 23.4 EU labeling**, and **Annex III PMS / PSUR / PMCF**?
3. **Verifiable evidence (not AI hallucinations):** Every compliance claim must point to an **exact file, exact page number, and exact verbatim quote** so a PRRC / auditor can verify it in seconds.

---

## Architecture (Simple, Honest, Zero Bloat)

```
Real SaMD Folder (PDF, DOCX, XLSX FMEA, CSV, MD, requirements.txt / package.json)
                                   │
         ┌─────────────────────────┴─────────────────────────┐
         ▼                                                   ▼
[Layer 1: Deterministic Checks]                 [Layer 2: Evidence-Anchored AI]
 (Zero LLM • $0.00 • 100% Reproducible)          (SQLite FTS5 + Structured Outputs)
 • PyMuPDF page-numbered PDF extraction          • Embedded SQLite DB (~3.3 MB):
 • python-docx paragraph + table parser            123 MDR Articles, 86 Annex I GSPRs,
 • Fixed openpyxl ISO 14971 FMEA parser            22 Annex VIII Rules, 62 Definitions,
   (merged-cell fill, safe Unacceptable check)     191 MDCG Guidance pages, 998 edges
 • SOUP manifest diff (requirements/package)     • Evaluates 12 canonical SaMD checks
 • Cross-document ID traceability                • Programmatic Quote Verifier (exact
 • Annex II/III & EU MDR marker checks             match vs actual PDF page text)
                                                 • Programmatic Citation Verifier
         └─────────────────────────┬─────────────────────────┘
                                   ▼
   ┌──────────────────┬───────────────────────┬──────────────────────────┐
   │  CLI             │  MCP Server (stdio)   │  1-Page Streamlit UI     │
   │  samd-verifier   │  samd-verifier-mcp    │  Split-screen highlighted│
   │  → .docx & .xlsx │  (Claude / Cursor)    │  source viewer + exports │
   └──────────────────┴───────────────────────┴──────────────────────────┘
```

### Engineering Guardrails Built In
- **Zero copyrighted standards in the repo:** Uses only public EUR-Lex EU MDR HTML and official European Commission MDCG PDFs (no redistributed paid ISO/IEC PDFs).
- **Zero silent fallbacks:** If `OPENAI_API_KEY` is missing or expired, the engine raises a real error rather than returning mock compliance reports.
- **Programmatic grounding:** Every AI-cited quote is checked against the actual parsed `(file, page)` text and tagged `verified_in_source = True/False`; every cited MDR/MDCG reference is verified against `regulatory.db`.
- **Transparent cost accounting:** Tracks exact OpenAI token usage and USD cost (~`$0.01–$0.02` per full 118-page dossier audit using `gpt-4o-mini`).
- **Genuine Office exports:** Produces real `.docx` (`python-docx`) and `.xlsx` (`openpyxl`) files—not renamed HTML.

---

## Bundled Real SaMD Dossier (`data/sample_dossier/tidepool_loop/`)

10 authentic public FDA submission PDFs (118 pages, 251k chars) for **Tidepool Loop** (FDA K203689, automated insulin dosing SaMD), published openly by Tidepool under [CC BY-SA 4.0](https://www.tidepool.org/documents):
- `01_510k_Summary_K203689.pdf` (21 pages)
- `02_Indications_for_Use.pdf` (1 page)
- `03_Functionality_Narrative.pdf` (28 pages)
- `04_Loop_Algorithm_Documentation.pdf` (33 pages)
- `05_Use_Related_Risk_Analysis.pdf` (13 pages)
- `06_Cybersecurity_Strategy.pdf` (3 pages)
- `07_Quality_Assurance_Strategy.pdf` (4 pages)
- `08_Human_Factors_Usability_Outline.pdf` (1 page)
- `09_Plan_for_Demonstrating_Safety.pdf` (11 pages)
- `10_Wireless_Test_Strategy.pdf` (3 pages)

---

## Verified Live Run Results (Tidepool Loop FDA K203689 — 10 Real PDFs, 118 Pages)

Running `uv run samd-verifier audit data/sample_dossier/tidepool_loop` against the 10 real public FDA submission PDFs (251,199 extracted characters) with zero synthetic traps or hardcoded whitelists:

| Metric | Measured Result |
|---|---|
| **Runtime** | `28s` (12 requirements evaluated concurrently) |
| **Deterministic Blockers Found ($0.00)** | `5` high-severity EU MDR migration gaps (Rule 11, Annex II §4 GSPR checklist, Basic UDI-DI/EUDAMED, PRRC Art. 15, AFAP policy) |
| **AI Requirement Classification** | `12 / 12` accurately classified as `PARTIAL_GAP` (strong US FDA technical/clinical/risk substance, concrete EU MDR-specific gaps identified) |
| **Programmatic Quote Verification** | **`35 / 35` (100%)** verbatim quotes verified in exact `(source_file, page_number)` PDF text |
| **Programmatic Statutory Citation Verification** | **`31 / 31` (100%)** EU MDR & MDCG citations verified in embedded SQLite DB |
| **Total Tokens & Cost** | `51,562` tokens (~`$0.014` per full 118-page dossier) |

> A cached JSON snapshot of this real run is bundled at [`data/sample_dossier/tidepool_loop_audit_cache.json`](data/sample_dossier/tidepool_loop_audit_cache.json), so launching the Streamlit UI works immediately at **$0.00** without requiring an API key to explore the split-screen evidence viewer and `.docx`/`.xlsx` exports.

---

## Quickstart

### 1. Install
```bash
uv sync
cp .env.example .env
# Add your OPENAI_API_KEY in .env (only required for Layer 2 AI audit; CLI check, SQLite search, tests & MCP tools run $0 offline)
```

### 2. Build the Embedded SQLite Statutory DB (~2 seconds, $0.00)
```bash
uv run samd-verifier build-db
```

### 3. Run Zero-LLM Deterministic Checks on the Real Tidepool Loop Dossier ($0.00)
```bash
uv run samd-verifier check
```

### 4. Launch the 1-Page Reviewer UI
```bash
uv run streamlit run app.py
```

### 5. Run Full AI Pre-Audit + Export Real Word & Excel Reports (~$0.015 with `gpt-4o-mini`)
```bash
uv run samd-verifier audit data/sample_dossier/tidepool_loop --save-as-sample-cache
```

### 6. Use as a Local MCP Server in Claude Desktop or Cursor ($0.00 OpenAI Cost!)
Because all 6 MCP tools run locally over SQLite FTS5 + PyMuPDF + deterministic Python checks, you can plug `samd-verifier-mcp` directly into Claude Desktop or Cursor so your IDE/assistant audits local folders privately with zero cloud uploads:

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

**Exposed MCP Tools:**
- `search_eu_mdr` — BM25 full-text search across EU MDR Articles, Definitions, Annex I GSPRs, Annex VIII Rules, and MDCG guidance
- `get_statutory_clause` — Retrieve full statutory text + incoming/outgoing cross-reference edges
- `verify_regulatory_citation` — Programmatically verify whether an MDR/MDCG citation exists
- `run_dossier_deterministic_checks` — Run Annex II, EU MDR marker, FMEA, SOUP, and ID traceability checks on any local folder
- `search_dossier_pages` — BM25 search across all PDF/DOCX/XLSX pages in a local dossier folder
- `verify_dossier_quote` — Programmatically check whether a verbatim quote exists on a specific file & page

---

## Running Tests
```bash
uv run pytest -v
```

---

## Attribution & Disclaimer
- **Public EU Legislation & Guidance:** EU MDR 2017/745 (EUR-Lex) and MDCG 2018-1, 2019-11, 2019-16, 2020-1, 2020-3, 2021-24 (European Commission).
- **Sample Real SaMD Dossier:** Tidepool Loop FDA 510(k) K203689 & Q-Submission documents by [Tidepool Project](https://www.tidepool.org/documents), licensed under Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0).
- **Regulatory Disclaimer:** Decision-support portfolio tool only; not a certified eQMS or substitute for review by a qualified Person Responsible for Regulatory Compliance (PRRC) under EU MDR Article 15.
