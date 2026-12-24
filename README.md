# SaMD EU MDR Verifier

**Pre-audit medical software (SaMD) technical files against European medical device law (EU MDR 2017/745 & EU AI Act) — catching structural bugs in pure Python (`$0`) and verifying every AI quote and legal citation in code.**

Tested on a real public FDA-cleared medical device submission: [Tidepool Loop (510(k) K203689)](https://www.tidepool.org/documents) — 10 authentic PDFs, 118 pages.

---

## The Problem (and Why a Normal Chatbot Isn't Enough)

Before medical software can be sold in Europe (**CE Marking**), engineers must check hundreds of pages of PDFs, Word specs, Excel risk tables (FMEAs), and open-source dependency lists against EU MDR & EU AI Act rules.

Generic AI chatbots fail here — they hallucinate legal articles, miss broken Excel risk rows, and can't prove where a quote came from.

| What Fails in a Generic RAG Chatbot | How This Verifier Fixes It |
|---|---|
| Misses broken spreadsheets & dependencies | **Pure-Python Gate (`$0`, CI-ready):** catches `"Unacceptable"` FMEA risks, broken `HAZ → TEST` links, undocumented/unpinned SOUP packages, `DRAFT`/`TBD` markers, legacy standards (`93/42/EEC`), and optional OSV CVEs |
| Invents legal articles or over-approves prose | **Code-Verified Guardrails:** verifies every verbatim quote in the exact `(file, page)` text, checks every legal citation in SQLite, and **hard-caps verdicts** so an LLM can't pass a requirement with a failed Layer-1 blocker |
| Blind 4-chunk retrieval per prompt | **Bounded Lookup + Cross-Check:** gives the LLM a Dossier Map + targeted page reads, then runs 1 final pass hunting for contradictions *between* documents |
| Static checklist & stateless chat | **Auto EU AI Act + Diff CLI:** activates 3 EU AI Act checks (`MDCG 2025-6`) only when ML/AI is detected; `samd-verifier diff` tracks fixes/regressions; `OPENAI_BASE_URL` supports local/private LLMs |

---

## Real Gaps Caught on Tidepool Loop (118-Page FDA 510(k))

With zero synthetic hints added to Tidepool Loop's public US FDA files, the verifier caught real US-to-EU CE Marking gaps:
- **Missing EU Classification (`SAMD-02`):** Only US FDA Class II (`21 CFR 862.1356`) is present — zero EU MDR Annex VIII Rule 11 / MDCG 2019-11 analysis.
- **Clinical Equivalence Trap (`SAMD-11`):** The 483 person-year study (`NCT03838900`) evaluated **DIY Loop**, not commercial Tidepool Loop 1.0, requiring formal EU MDR equivalence justification.
- **Wireless Testing Gap (`SAMD-06`):** Found `10_Wireless_Test_Strategy.pdf` (p. 3), where system-level wireless coexistence testing is listed as `"None planned"`.
- **Caught an LLM Hallucination:** Flagged `"EU MDR Annex ZA"` (the MDR only has Annexes I–XVII) automatically against the local SQLite law DB.

---

## Screenshots

### 1. Readiness Matrix & 3-Layer Pipeline (Tidepool Loop)
Switch between Tidepool Loop (`12 EU MDR Reqs`), CardioTriage AI (`15 Reqs` — EU AI Act auto-activated via `onnxruntime`), or your own uploaded files, and export native **Word (`.docx`)** & **Excel (`.xlsx`)** reports in one click.

![EU MDR Readiness Matrix](docs/screenshots/01_overview_gap_matrix.png)

### 2. Split-Screen Evidence & Hallucination Catching
Every finding links directly to its exact source page with yellow verbatim highlighting and code-verified legal citations (including automatically catching `"EU MDR Annex ZA"`).

![Split-Screen Evidence Viewer](docs/screenshots/02_split_screen_evidence.png)

### 3. Zero-LLM Deterministic Checks & Parsed FMEA Integrity (`$0.00`)
Pure Python catches `"Unacceptable"` Excel FMEA risks, blank mitigations/verifications, undocumented/unpinned SOUP packages, and auto-detects ML dependencies.

![Zero-LLM Deterministic Checks](docs/screenshots/03_deterministic_checks.png)

<details>
<summary>4. Offline Statutory &amp; Guidance Explorer (642 SQLite nodes: EU MDR, EU AI Act, MDCG 2025-6 &amp; ISO/IEC Checklists)</summary>

![Statutory & Standards Explorer](docs/screenshots/04_statutory_explorer.png)

</details>

---

## How It Works (3 Simple Layers)

```
Your SaMD Folder (PDFs, Word .docx, Excel FMEA .xlsx, requirements.txt / pyproject.toml / package.json)
       │
       ▼
1. Pure-Python Gate ($0)         FMEA risks & links · SOUP diff & pinning · drafts/legacy lint · CI exit code
       │ (blockers feed into & hard-cap Layer 2)
       ▼
2. Grounded AI + Bounded Lookup  1 SQLite law DB (642 nodes) · Dossier Map + targeted reads · auto EU AI Act
       │
       ▼
3. Proof, Cross-Check & Export   Code-verified quotes & citations · cross-doc contradiction check · UI / DOCX / XLSX / MCP
```

**Deliberately KISS:** 1 embedded SQLite file (~4 MB) instead of Neo4j/vector DBs · Python stdlib for diffing & OSV CVE scans · 100% public EU law/MDCG data + original non-verbatim ISO/IEC checklists · zero silent mocks. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the package map and per-module Mermaid diagrams.

---

## Validation & Honest Limitations

- **36 automated offline tests (`$0.00`) + GitHub Actions CI:** Covers SQLite law ingestion, fake-citation rejection, ISO 14971 `"Unacceptable"` safety regression, Layer 1→2 hard status capping, bounded lookup, cross-doc findings, conditional EU AI Act activation, CI exit codes, `diff` regression checks, native `.docx`/`.xlsx` exports, MCP tools, and FastAPI endpoints.
- **Real-world model check on Tidepool Loop (118 pages):**

| Metric | `gpt-6-luna` *(Bundled Cache)* | `gpt-4o-mini` *(Baseline)* |
|---|---|---|
| **Verdicts (12 Reqs)** | `0 Covered` · `11 Partial Gap` · `1 Missing` | `3 Covered` · `8 Partial Gap` · `1 Missing` |
| **Quotes / Citations Verified** | `34/34` (100%) · `47/50` (caught `Annex ZA`) | `33/35` (94%) · `28/28` (shallower) |
| **Quality / Cost** | **Zero false passes** (`52,574` tokens) | 3 false passes (`$0.0080`) |

*Limitations:* Decision support only (a qualified PRRC under EU MDR Art. 15 must make final conformity decisions); scanned PDF pages are flagged rather than OCR'd; bounded lookups trade exhaustive 500-page reading for fast, predictable token cost.

---

## Quickstart (2 Minutes)

```bash
git clone https://github.com/Tobitopia/samd-mdr-verifier.git
cd samd-mdr-verifier
uv sync --group dev

# 1. Launch the Web UI ($0.00 — works immediately with bundled Tidepool cache)
uv run samd-verifier ui                      # http://127.0.0.1:8000

# 2. Run all 36 offline tests ($0.00)
uv run --group dev pytest -v

# 3. Run deterministic CI gate ($0.00 — exits 1 on high blockers; add --check-cves for OSV)
uv run samd-verifier check --fail-on high --json

# 4. Diff two audit reports to track fixes & fail on regressions ($0.00)
uv run samd-verifier diff reports/v1.json reports/v2.json --fail-on-regression
```

To run a live AI audit on your own folder (works with OpenAI or any `OPENAI_BASE_URL` such as Azure EU / Ollama):
```bash
cp .env.example .env   # set OPENAI_API_KEY (and optional OPENAI_MODEL / OPENAI_BASE_URL)
uv run samd-verifier audit ./path/to/your_samd_folder --out-dir reports/
```

<details>
<summary>Use as a Local MCP Server in Claude Desktop / Cursor ($0.00)</summary>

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

</details>

---

**License & Attribution:** MIT License ([LICENSE](LICENSE)) · Public EU MDR/AI Act & MDCG documents (EUR-Lex / EC) · Sample dossier from [Tidepool Project](https://www.tidepool.org/documents) (CC BY-SA 4.0) · Educational/portfolio decision-support tool only.
