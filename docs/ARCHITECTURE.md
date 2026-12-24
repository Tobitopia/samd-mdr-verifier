# Architecture Overview

A simple map of how **SaMD EU MDR Verifier** is organized, how data flows through each layer, and where to make changes.

---

## Design Principles

- **Pure Acyclic DAG:** Dependencies only flow downward (Delivery → Orchestration → Domain → Foundation). Zero circular imports.
- **SOLID Without Overengineering:** Small focused files (`~40–280` lines each), plain functions and registries for extensibility, and minimal `Protocol` interfaces only at real boundaries (LLM client, statutory DB, citation lookup).
- **Zero-LLM First:** Everything verifiable in deterministic Python runs before any LLM call and hard-caps AI verdicts.

---

## Package Map

```text
src/samd_verifier/
├── config.py              # Runtime settings (.env, model, data paths)
├── models.py              # Shared Pydantic v2 data contracts
├── verification.py        # Pure quote verification (zero LLM/DB deps)
├── requirements.py        # 12 EU MDR + 3 conditional EU AI Act specs + AI/ML detector
├── diff.py                # Snapshot diffing between two AuditReport JSONs
├── export.py              # Native Word (.docx), Excel (.xlsx), and JSON export
│
├── ingestion/             # Layer 1 · File Parsing & Local Search
│   ├── __init__.py        #   Directory loader (bounded LRU cache) + public facade
│   ├── parsers.py         #   PDF / DOCX / XLSX / text parsers (extension registry)
│   ├── fmea.py            #   ISO 14971 FMEA table parser & acceptability normalizer
│   ├── manifests.py       #   requirements.txt / pyproject.toml / package.json / Swift pins
│   └── index.py           #   In-memory SQLite FTS5 page search (DossierIndex)
│
├── regulatory_db/         # Layer 2 · Embedded EU Law & Citation Store
│   ├── __init__.py        #   Public facade (RegulatoryDB)
│   ├── catalog.py         #   MDCG metadata, supplemental EU refs, ISO/IEC checklists
│   ├── etl.py             #   EUR-Lex HTML (MDR & AI Act) + MDCG PDF parsers
│   ├── store.py           #   SQLite + FTS5 + cross-reference graph repository
│   └── citations.py       #   Ordered citation verifier chain (13 domain resolvers)
│
├── deterministic/         # Layer 2 · Zero-LLM Compliance Gate ($0)
│   ├── __init__.py        #   Check runner (runs registered checks)
│   ├── rules.py           #   Annex II/III pillars, EU markers, draft/legacy regexes
│   ├── checks.py          #   8 small, standalone check functions + DeterministicContext
│   └── osv.py             #   Opt-in OSV.dev batch CVE scanner
│
├── auditor/               # Layer 3 · Evidence-Anchored AI Engine
│   ├── __init__.py        #   Public facade (SaMDAuditor)
│   ├── schemas.py         #   Internal LLM structured-output schemas & token pricing
│   ├── tools.py           #   Bounded DossierIndex lookup tools for the LLM
│   ├── guardrails.py      #   Post-LLM quote check, citation check & L1→L2 status cap
│   ├── llm.py             #   StructuredLLMClient protocol + OpenAI retry adapter
│   └── engine.py          #   SaMDAuditor orchestrator (req eval + cross-doc check)
│
├── cli.py                 # Layer 4 · Typer CLI (check, audit, diff, query-law, build-db, ui)
├── web.py                 # Layer 4 · FastAPI REST API + WorkbenchState + PRESETS
├── mcp_server.py          # Layer 4 · 6 offline stdio MCP tools for IDE / agent workflows
└── static/                # Layer 4 · Zero-build Web UI
    ├── index.html         #   HTML markup
    ├── styles.css         #   Styles
    └── app.js             #   Client logic
```

---

## High-Level Data Flow

```mermaid
flowchart TD
    subgraph Delivery["Layer 4 · Entrypoints"]
        CLI["cli.py"]
        WEB["web.py + static/"]
        MCP["mcp_server.py"]
    end

    subgraph Engine["Layer 3 · Orchestration & Outputs"]
        AUD["auditor/ (SaMDAuditor)"]
        EXP["export.py (DOCX / XLSX / JSON)"]
        DIF["diff.py (Audit Diff)"]
    end

    subgraph Domain["Layer 2 · Domain Logic ($0 Offline)"]
        DET["deterministic/ (8 Checks + OSV)"]
        REQ["requirements.py (MDR + AI Act)"]
        REG["regulatory_db/ (SQLite FTS5)"]
        VER["verification.py (Quote Check)"]
    end

    subgraph Foundation["Layer 1 · Ingestion & Schemas"]
        ING["ingestion/ (Parsers, FMEA, Manifests, FTS5)"]
        MOD["models.py (Pydantic v2)"]
        CFG["config.py"]
    end

    CLI --> ING & DET & AUD & EXP & DIF
    WEB --> ING & DET & AUD & EXP & REG
    MCP --> ING & DET & REG & VER

    AUD --> DET & REQ & REG & ING & VER
    DET --> ING
    REQ --> ING

    ING & DET & EXP & DIF --> MOD
    REG --> CFG
```

---

## Module-by-Module Flows

### 1. `ingestion/` — Files to Pages, FMEA Rows, Dependencies & Search Index

```mermaid
flowchart LR
    IN["Dossier Folder / Upload"] --> LOAD["ingestion/__init__.py (LRU Cache)"]
    LOAD --> PARSE["parsers.py (EXTENSION_PARSERS)"]
    PARSE --> DOCS["list[ParsedDocument]"]
    DOCS --> IDX["index.py (DossierIndex FTS5)"]

    LOAD --> RAW["raw_files: dict[str, bytes]"]
    RAW --> FMEA["fmea.py (parse_fmea_spreadsheet)"]
    FMEA --> ROWS["list[FMEARow]"]
    RAW --> MAN["manifests.py (MANIFEST_PARSERS)"]
    MAN --> DEPS["list[(pkg, version, pinned)]"]
```

### 2. `regulatory_db/` — Public Law ETL to FTS5 Search & Citation Proof

```mermaid
flowchart LR
    SRC["EUR-Lex HTML + MDCG PDFs + catalog.py"] --> ETL["etl.py"]
    ETL -->|"nodes + edges"| DB["store.py (SQLite + FTS5)"]
    DB --> Q["search() / get_node() / get_cross_references()"]
    DB -->|"CitationLookup Protocol"| CIT["citations.py (13 Resolvers)"]
    CIT --> RES["(verified_in_db, title)"]
```

### 3. `deterministic/` — Zero-LLM Compliance Gate

```mermaid
flowchart TD
    IN["ParsedDocument[] + raw_files"] --> CTX["DeterministicContext"]
    CTX --> C1["check_scanned_pages"]
    CTX --> C2["check_draft_markers"]
    CTX --> C3["check_legacy_standards"]
    CTX --> C4["check_annex_ii_coverage"]
    CTX --> C5["check_eu_mdr_markers"]
    CTX --> C6["check_fmea_integrity"]
    CTX --> C7["check_soup_and_cves"]
    CTX --> C8["check_id_traceability"]
    C7 -->|"opt-in --check-cves"| OSV["osv.py (OSV.dev)"]
    C1 & C2 & C3 & C4 & C5 & C6 & C7 & C8 --> OUT["(DeterministicFinding[], FMEARow[])"]
```

### 4. `auditor/` — Grounded AI Evaluation & Code Guardrails

```mermaid
sequenceDiagram
    participant Caller as CLI / Web
    participant Eng as auditor/engine.py
    participant Det as deterministic/
    participant Idx as DossierIndex
    participant DB as RegulatoryDB
    participant LLM as auditor/llm.py
    participant Guard as auditor/guardrails.py

    Caller->>Eng: run_audit_async(docs, raw_files)
    Eng->>Det: run_deterministic_checks()
    Det-->>Eng: findings + fmea_rows

    par Per Requirement (concurrency=4)
        Eng->>Idx: search_pages(query)
        Eng->>DB: get_node(statutory_node_ids)
        Eng->>LLM: parse(prompt + L1 blockers + Dossier Map)
        opt Up to 2 bounded lookup rounds
            LLM-->>Eng: tool_calls (search_dossier_pages / read_dossier_page)
            Eng->>Idx: execute_lookup_tool()
            Eng->>LLM: parse(messages + tool results)
        end
        LLM-->>Eng: _LLMRequirementVerdict
        Eng->>Guard: verify_evidence_quotes() + verify_statutory_citations()
        Eng->>Guard: apply_deterministic_status_cap()
    end

    opt Cross-Document Pass
        Eng->>LLM: parse(all verdicts + L1 findings + FMEA + SOUP)
    end

    Eng-->>Caller: AuditReport
```

---

## Cheat Sheet: Where to Make Common Changes

| What you want to add or change | File to edit |
|---|---|
| Add a new file format (e.g. `.rtf`, `.xml`) | Register a parser in `EXTENSION_PARSERS` in `src/samd_verifier/ingestion/parsers.py` |
| Add a new dependency manifest (e.g. `Cargo.lock`) | Register a parser in `MANIFEST_PARSERS` in `src/samd_verifier/ingestion/manifests.py` |
| Add a new zero-LLM check | Write a `CheckFn` and append it to `DEFAULT_CHECKS` in `src/samd_verifier/deterministic/checks.py` |
| Add a new EU MDR / AI Act requirement | Add a `SaMDRequirementSpec` (with its `deterministic_gate_ids`) in `src/samd_verifier/requirements.py` |
| Support a new legal citation format | Append a resolver to `CITATION_RESOLVERS` in `src/samd_verifier/regulatory_db/citations.py` |
| Swap or mock the LLM backend | Implement `StructuredLLMClient` in `src/samd_verifier/auditor/llm.py` and pass `llm_client=...` to `SaMDAuditor` |
| Add a bundled sample dossier preset | Add a `PresetSpec` entry to `PRESETS` in `src/samd_verifier/web.py` |
