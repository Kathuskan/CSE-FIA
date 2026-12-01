# CSE Financial Intelligence Agent (CSE-FIA) — Technical Architecture Proposal (v1.1)

## 1. Document Control and Revision History

| Field | Value |
| :--- | :--- |
| **Product Name** | CSE Financial Intelligence Agent (CSE-FIA) |
| **Document Title** | Technical Architecture Proposal — Stage 03 Revision & Review Resolution |
| **Version** | **v1.1** |
| **Date** | December 1, 2026 |
| **Author Role** | Solution Architect |
| **Requirements Baseline** | `CSE_FIA_PRD_and_MVP_Specification.md` |
| **Development Hardware Context** | Solo developer with AI coding assistance on **macOS MacBook Air M3** |
| **Approval Status** | **Submitted for VCOS & Product Owner Evaluation** *(Not authorization to begin coding)* |

### Revision History

| Version | Date | Summary of Changes |
| :--- | :--- | :--- |
| **v1.0** | December 1, 2026 | Initial Stage 03 Technical Architecture Proposal based on PRD baseline. |
| **v1.1** | December 1, 2026 | Comprehensive revision resolving all 10 VCOS independent architecture review findings (`AR-01` through `AR-10`), adding exact financial provenance & non-destructive restatement modeling, two-phase coordinated SQL+Qdrant publication, complete 19-metric calculation specification, reranker and LangGraph trade-off evaluations, MacBook Air M3 feasibility analysis, revised ADR register with strict status taxonomy, and closing Review Resolution & Decision reports. |

### Governance Status Taxonomy (Used Throughout This Document)

* **`CONFIRMED BY PRODUCT OWNER`** — Product requirement or scope item explicitly established in the PRD baseline.
* **`PROPOSED`** — Technical design or architectural mechanism proposed by the Solution Architect.
* **`PENDING PRODUCT OWNER APPROVAL`** — Architectural, technology, threshold, or scope-impacting choice requiring explicit Product Owner sign-off before implementation.
* **`DEFERRED`** — Capability intentionally scheduled for V2 or a later incremental phase.
* **`REJECTED BY PRODUCT OWNER`** — Option formally ruled out by the Product Owner.

---

## 2. Executive Summary

This revised Technical Architecture Proposal (**v1.1**) resolves all ten independent review findings (`AR-01`–`AR-10`) raised against v1.0 while preserving 100% of the CSE-FIA PRD scope: a beginner-friendly, facts-only fundamental financial intelligence platform for Sri Lankan retail investors covering **11 curated Colombo Stock Exchange (CSE) listed companies** across two rollout batches (Batch 1: `COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — targeting 3 latest consecutive annual reports each, up to 18 reports; Batch 2: `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`).

Key architectural upgrades in **v1.1** include:
1. **Audit-Grade Financial Data Model (`AR-01`):** Exact fixed-point decimal storage (zero floating-point drift), 18-attribute `FinancialFact` provenance including table/row/column/cell coordinates, and **append-only historical preservation** where original published figures are never overwritten by later restatements.
2. **Coordinated Cross-Store Publication Safety (`AR-02`):** A 7-state document lifecycle (`STAGED` → `PUBLISHED` / `REJECTED`) with isolated staging storage for *both* relational records and Qdrant narrative vectors, promoted via a two-phase versioned release pointer (`PUBLICATION_RELEASE`) so unverified data can never leak into production retrieval.
3. **Complete 19-Metric Deterministic Calculation Spec (`AR-03`):** Formal definitions, formulas, edge-case rules, and formula versioning for all 3 Valuation, 8 Banking, and 8 Corporate metrics, executed exclusively in pure Python.
4. **Transparent Evaluation of Reranking (`AR-04`) and LangGraph (`AR-05`):** Preserves both Cross-Encoder reranking and LangGraph in the architectural options with objective side-by-side comparisons, benchmark-gated activation rules, and explicit `PENDING PRODUCT OWNER APPROVAL` gates.
5. **Grounded Sri Lankan Context (`AR-08`) & M3 Solo-Dev Feasibility:** Removes unsupported regulatory claims, aligns terminology to CSE / SLFRS / LKAS / CBSL reporting realities, and validates memory, CPU, and workflow feasibility on a **macOS MacBook Air M3**.

---

## 3. Product and Architecture Context

* **Target Audience (`CONFIRMED BY PRODUCT OWNER`):** Sri Lankan individual retail investors, particularly beginners in financial analysis, who want to understand company fundamentals from official CSE annual reports without reading 250–450 page PDFs.
* **Product Boundaries (`CONFIRMED BY PRODUCT OWNER`):** Factual fundamental analysis and plain-English financial education only. Strictly **no** Buy/Sell/Hold recommendations, target-price predictions, live market-price feeds, fabricated figures, or personalized investment advice.
* **Data Scope (`CONFIRMED BY PRODUCT OWNER`):**
  * **Batch 1 (Validated End-to-End First):** `COMB`, `HNB`, `SAMP` (Banks, Dec 31 FYE); `DIAL` (Corporate, Dec 31 FYE); `JKH`, `ACL` (Corporate, Mar 31 FYE) — 3 latest consecutive annual reports per company (18 expected if available; gaps explicitly documented).
  * **Batch 2 (Post-Batch 1 Validation):** `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME` (Corporate, Mar 31 FYE; `PKME` shorter listed history documented explicitly).
  * Raw PDFs remain strictly internal for offline processing; public citations link to official CSE or company Investor Relations URLs.
* **Core Capabilities (`CONFIRMED BY PRODUCT OWNER`):** Structured financial database, deterministic Python calculations, hybrid narrative retrieval, page-level citations, Layer 1 Company Basics, Layer 2 Financial Health Snapshot (with beginner tooltips & manual share-price valuation calculator), Layer 3 Peer Comparison (with mismatch warnings) & AI Analyst, and RAGAS + MLflow benchmarking.

---

## 4. Architecture Principles

1. **PRD as Single Requirements Baseline:** Preserve all functional, non-functional, and CSE data-integrity requirements without weakening scope.
2. **Strict Truth vs. Synthesis Separation:** Hard financial figures and ratios come exclusively from verified relational tables and deterministic Python code—never from LLM memory or LLM arithmetic.
3. **Zero Unverified Leakage:** Neither structured financial facts nor narrative chunks may be queried by production users until automated accounting checks and human verification gates pass.
4. **Immutable Historical Provenance:** Original as-published figures and later restated comparative figures coexist in the database without destructive overwrites.
5. **Solo-Developer Modularity:** Favor a clean modular monolith over microservices, keeping local execution on a MacBook Air M3 fast, predictable, and low-cost.
6. **Governance Transparency:** Separate `CONFIRMED BY PRODUCT OWNER` mandates from `PROPOSED` / `PENDING PRODUCT OWNER APPROVAL` technical choices.

---

## 5. System Context Diagram

```mermaid
flowchart LR
    Investor["Sri Lankan Retail Investor\n(Beginner User)"]
    Operator["Solo Developer / Operator\n(macOS MacBook Air M3)"]
    CSE["Official CSE & Company IR\n(Annual Report PDFs & Public URLs)"]
    LLMCloud["Swappable LLM Provider\n(Local Ollama Dev / Low-Cost Cloud API)"]

    subgraph CSEFIA["CSE Financial Intelligence Agent (CSE-FIA)"]
        Online["Online Web Application\n(Layers 1, 2, 3 + Citations + Guardrails)"]
        Offline["Offline Ingestion, Verification\n& RAGAS/MLflow Evaluation Suite"]
    end

    Investor -->|"Views Basics, Financials,\nValuation, Peer Comps & AI Q&A"| Online
    Online -.->|"Public Citation Links\n(No PDF Re-hosting)"| CSE
    Online <-->|"Grounded Synthesis Only\n(Zero LLM Math)"| LLMCloud
    Operator -->|"Acquires PDFs, Reviews Exceptions,\nApproves Publication, Runs Evals"| Offline
    CSE -->|"Official Annual Report PDFs\n(Internal Processing Only)"| Offline
    Offline -->|"Atomic Verified Release"| Online
```

---

## 6. High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph OfflinePlane["1. Offline Ingestion & Verification Plane (Local M3 CLI)"]
        Ingest["Document Ingestion &\nIntegrity/Duplicate Check"]
        Parse["Table-Aware PDF Parser\n& Scanned/OCR Detector"]
        Norm["CSE Normalizer\n(Units, Negatives, Scope, Pages)"]
        AutoCheck["Automated Accounting &\nConsistency Gate"]
        HumanGate["Human Spot-Check &\nException Resolution"]
        NarrIdx["Narrative Chunker &\nHybrid Embedder"]
        PubCoord["Two-Phase Publication\nCoordinator"]
    end

    subgraph DataPlane["2. Isolated Staging & Production Data Stores"]
        SQL[("Relational Financial DB\n(SQLite / PostgreSQL)\nDECIMAL Exact Storage +\nPUBLICATION_RELEASE Pointer")]
        QStage[("Qdrant Staging Collection\ncse_narrative_staging\n(Inaccessible to Prod)")]
        QProd[("Qdrant Production Collection\ncse_narrative_prod\n(Filtered by active_release_id)")]
    end

    subgraph ServingPlane["3. Online Serving Plane (Modular Monolith — FastAPI)"]
        FE["Web Frontend\n(Composable Layer 1/2/3 Views\nNav Decoupled from OQ-001)"]
        GW["API Gateway + Rate Limiter\n(Read-Only DB Connection)"]
        Dash["Catalog, Dashboard &\nPeer Comparison Service"]
        Calc["Pure Python Calculation Engine\n(Zero LLM / Network Imports)"]
        Orch["AI Analyst Orchestrator\n(LangGraph or Plain Python —\nPENDING PO APPROVAL)"]
        Guard["Pre- & Post-Generation\nGuardrail & Citation Verifier"]
        Rerank["Optional Cross-Encoder Reranker\n(Benchmark-Gated — AR-04)"]
        LLMAdapt["Swappable LLM Adapter\n(Ollama / Cloud API)"]
    end

    subgraph EvalPlane["4. Offline Evaluation Plane"]
        Golden["Manually Verified\nGolden CSE Dataset"]
        Naive["Naive RAG Baseline"]
        RAGAS["RAGAS + Custom Python\nEvaluators"]
        MLF["MLflow Tracking Server"]
    end

    Ingest --> Parse --> Norm --> AutoCheck
    AutoCheck -->|"Pass"| HumanGate
    AutoCheck -->|"Fail / Low Conf"| HumanGate
    HumanGate -->|"VERIFIED"| PubCoord
    Parse --> NarrIdx --> QStage
    QStage -->|"Verified Chunks Only"| PubCoord
    PubCoord -->|"Phase 1: Tag release_id"| QProd
    PubCoord -->|"Phase 2: Atomic SQL Flip"| SQL

    FE <-->|"REST JSON"| GW
    GW --> Dash
    GW --> Orch
    Dash --> SQL
    Dash --> Calc
    Orch --> Guard
    Guard --> SQL
    Guard --> QProd
    QProd --> Rerank --> Orch
    Orch --> Calc
    Orch --> LLMAdapt

    Golden --> Naive --> RAGAS
    Golden --> Orch
    Orch --> RAGAS --> MLF
```

---

## 7. Detailed Component Architecture

| Component | Responsibility | Runtime Isolation & Interface | Status |
| :--- | :--- | :--- | :--- |
| **Offline Ingestion & Verification CLI** | Acquires/hashes PDFs, runs validity & scanned-page checks, extracts tables/text, normalizes CSE conventions, executes accounting checks, exports human verification sheets, and runs two-phase publication. | Runs strictly offline on developer machine; writes to staging tables & `cse_narrative_staging`. | `PROPOSED` |
| **Relational Financial DB** | Stores company catalog, annual report versions, immutable `FinancialFact` records, calculation lineage, profile items, glossary tooltips, exceptions, and `PUBLICATION_RELEASE` pointer. | Online app connects using a **read-only** connection/role; only offline publisher writes. | `CONFIRMED BY PRODUCT OWNER` *(Engine `PENDING PRODUCT OWNER APPROVAL`)* |
| **Hybrid Vector Store (Qdrant)** | Stores dense embeddings + BM25 sparse vectors for narrative chunks (`Chairman`, `Risks`, `Footnotes`, `Segments`) across isolated `staging` and `prod` collections. | Production retrieval queries *only* `cse_narrative_prod` filtered by `release_id <= active_release_id` and `is_active = true`. | `PENDING PRODUCT OWNER APPROVAL` |
| **Deterministic Calculation Engine** | Stateless Python package (`cse_fia.calculations`) executing all 19 Bank, Corporate, and Valuation metrics, YoY growth, and peer comparability checks using `decimal.Decimal`. | Zero LLM or network imports; shared by Dashboard Service and AI Analyst. | `CONFIRMED BY PRODUCT OWNER` |
| **Catalog, Dashboard & Peer Service** | Serves Layer 1 (Basics), Layer 2 (Financial Snapshot + Valuation Calculator + Tooltips), and Layer 3 (Peer Comparison with mismatch warnings). | 100% independent of LLM provider; remains fully operational during LLM outages. | `PROPOSED` |
| **AI Analyst Orchestrator & Guardrails** | Enforces refusal boundaries, routes queries (`STRUCTURED`, `NARRATIVE`, `HYBRID`), invokes DB + Python math + hybrid retrieval, synthesizes plain-English output, and runs post-generation citation verification. | Orchestration engine (LangGraph vs. Plain Python) is `PENDING PRODUCT OWNER APPROVAL`. | `PENDING PRODUCT OWNER APPROVAL` |
| **Citation & Provenance Manager** | Formats standardized `[Company Year AR, p. X]` badges, resolves official external URLs, serves short verified excerpts, and enforces zero-fabrication checks. | Shared internal service across all API endpoints. | `CONFIRMED BY PRODUCT OWNER` |
| **Swappable LLM Adapter** | Abstract interface decoupling synthesis from specific vendors (local Ollama for offline dev, low-cost cloud API for production grounding). | Configured via environment variables; enforces timeouts, retries, and circuit breaker. | `CONFIRMED BY PRODUCT OWNER` *(Cloud vendor `PENDING PRODUCT OWNER APPROVAL`)* |
| **Web Frontend** | Renders beginner-friendly views, inline tooltips, manual valuation calculator, citation excerpt drawer, mismatch warnings, and AI Analyst panel. | Consumes versioned REST API; navigation shell decoupled from `OQ-001`. | `PENDING PRODUCT OWNER APPROVAL` |
| **Evaluation Harness (RAGAS + MLflow)** | Runs reproducible benchmarks comparing Naive RAG, Hybrid (Config A), and Hybrid+Reranker (Config B/C) across extraction, retrieval, calculation, citation, and refusal dimensions. | Offline CLI logging metrics/artifacts to local MLflow. | `CONFIRMED BY PRODUCT OWNER` |

---

## 8. Financial Data Model and ER Diagram (Resolves `AR-01`)

### 8.1 Temporal & Provenance Distinctions
To eliminate ambiguity across Sri Lankan annual reports, the schema strictly separates six distinct temporal/versioning concepts:
1. **Fiscal Year Label (`fiscal_year`):** Integer financial year label (e.g., `2024` for FY 2023/24 ending `2024-03-31`, or FY 2024 ending `2024-12-31`).
2. **Financial Period End Date (`period_end_date`):** Exact balance-sheet / period close date (`YYYY-MM-DD`, e.g., `2024-12-31` or `2024-03-31`).
3. **Report Publication Date (`report_publication_date`):** Date the annual report was authorized/published (e.g., `2025-02-28`), used to determine temporal precedence and data freshness.
4. **Comparative Financial Period (`is_comparative_column`):** Boolean indicating whether the value was extracted from the report's *current-year* column (`false`) or its *prior-year comparative* column (`true`).
5. **Original As-Published Figure (`restatement_status = 'ORIGINAL'`):** The figure as initially reported in that fiscal year's own annual report. **Never overwritten or deleted.**
6. **Later Restated Comparative Figure (`restatement_status = 'RESTATED'`):** A revised figure for an earlier `fiscal_year` published in a subsequent annual report's comparative column, linked via `supersedes_fact_id` to the original record.

### 8.2 Exact Decimal Precision Policy
* **Never use IEEE-754 floating-point (`FLOAT`/`REAL`)** for stored financial values.
* **PostgreSQL:** Use `NUMERIC(20, 4)` for monetary values and `NUMERIC(12, 6)` for ratios/per-share figures.
* **SQLite:** Store canonical exact decimal strings (`TEXT` validated via regex + Python `decimal.Decimal` adapters) alongside integer minor-unit columns where sorting/indexing is needed, guaranteeing zero binary rounding drift.

### 8.3 Authoritative Figure Selection Rule (Preserving Full History)
For any query requesting `(ticker, fiscal_year, metric_code, reporting_scope)`:
1. Filter `FINANCIAL_FACT` to rows belonging to a `PUBLISHED` `ANNUAL_REPORT`.
2. If only an `ORIGINAL` row exists → it has `is_authoritative = true`.
3. If a later published annual report contains a `RESTATED` comparative row for that same `(ticker, fiscal_year, metric_code, reporting_scope)` → the system inserts a **new** `FinancialFact` row with `restatement_status = 'RESTATED'`, `supersedes_fact_id = <original_fact_id>`, `is_authoritative = true`, and updates only the pointer flag `is_authoritative = false` on the superseded row (keeping its value, page, and source intact).
4. **Default UI & Calculation Engine behavior:** Reads `is_authoritative = true` and displays a `Restated in <Year> AR` badge whenever `restatement_status = 'RESTATED'`, while exposing the original as-published value and citation in the provenance drawer for full auditability.

### 8.4 Revised Entity Relationship Diagram

```mermaid
erDiagram
    PUBLICATION_RELEASE ||--o{ ANNUAL_REPORT : activates
    COMPANY ||--o{ ANNUAL_REPORT : issues
    COMPANY ||--o{ FINANCIAL_FACT : reports
    COMPANY ||--o{ COMPANY_PROFILE_ITEM : described_by
    ANNUAL_REPORT ||--o{ FINANCIAL_FACT : sources
    ANNUAL_REPORT ||--o{ NARRATIVE_CHUNK : contains
    ANNUAL_REPORT ||--o{ INGESTION_EXCEPTION : records
    ANNUAL_REPORT ||--o{ COMPANY_PROFILE_ITEM : evidences
    METRIC_DEFINITION ||--o{ FINANCIAL_FACT : classifies
    METRIC_DEFINITION ||--o{ GLOSSARY_TOOLTIP : explains
    FINANCIAL_FACT ||--o{ CALCULATION_LINEAGE : derived_from
    FINANCIAL_FACT ||--o| FINANCIAL_FACT : supersedes

    PUBLICATION_RELEASE {
        string release_id PK
        int release_number
        datetime published_at
        string qdrant_collection_name
        boolean is_active_prod
        string release_notes
    }

    COMPANY {
        string ticker PK
        string legal_name
        string sector_schema "BANK | CORPORATE"
        string gics_sector
        string fiscal_year_end_mmdd "12-31 | 03-31"
        int rollout_batch "1 | 2"
        boolean is_active
    }

    ANNUAL_REPORT {
        string report_id PK
        string ticker FK
        int fiscal_year
        date period_end_date
        date report_publication_date "Nullable if undisclosed"
        string report_title
        int report_version "1, 2... for re-ingestion"
        string internal_pdf_path "Offline only"
        string official_source_url "Public CSE/IR URL"
        string file_sha256 UK
        string lifecycle_state "STAGED|PROCESSING|EXTRACTED|VERIFICATION_REQUIRED|VERIFIED|PUBLISHED|REJECTED"
        string release_id FK
        boolean is_missing_year
        string missing_year_note
    }

    METRIC_DEFINITION {
        string metric_code PK
        string display_name
        string applicable_schema "BANK | CORPORATE | BOTH"
        string canonical_unit "LKR_MN | PERCENT | RATIO | LKR_PER_SHARE"
        string default_value_origin "REPORTED | DERIVED"
        string current_formula_version
        string formula_expression
    }

    FINANCIAL_FACT {
        string fact_id PK
        string ticker FK
        string source_report_id FK
        string metric_code FK
        int fiscal_year
        date period_end_date
        date report_publication_date
        string reporting_scope "GROUP | COMPANY"
        string statement_section "INCOME_STMT|BALANCE_SHEET|CASH_FLOW|RATIOS|NOTES|SHARE_INFO"
        decimal original_value "Exact fixed-point"
        string original_unit "LKR|LKR_000|LKR_MN|PERCENT|RATIO"
        string original_currency "LKR"
        decimal normalized_value "Exact fixed-point, nullable"
        string normalized_unit "LKR_MN|PERCENT|RATIO|LKR_PER_SHARE"
        string sign_representation "POSITIVE|NEGATIVE_PARENTHESES|NEGATIVE_MINUS|ZERO"
        string value_status "REPORTED | DERIVED | UNAVAILABLE"
        string unavailable_reason
        string printed_page_label "e.g. 114 or xii"
        int pdf_page_index "1-based"
        string table_cell_ref "Table/Row/Col ref"
        string extraction_method "DOCLING|PDFPLUMBER|MANUAL_VERIFIED|PYTHON_CALC"
        decimal extraction_confidence "0.00 to 1.00"
        boolean is_comparative_column
        string restatement_status "ORIGINAL | RESTATED | NOT_APPLICABLE"
        string supersedes_fact_id FK "Nullable"
        boolean is_authoritative
        string formula_version "Nullable for REPORTED"
        string definition_variance_note
        string source_excerpt
    }

    CALCULATION_LINEAGE {
        string lineage_id PK
        string derived_fact_id FK
        string input_fact_id FK
        string input_role
        string formula_version
    }

    NARRATIVE_CHUNK {
        string chunk_id PK
        string report_id FK
        string release_id FK
        string ticker
        int fiscal_year
        string section_type "CHAIRMAN|RISK|FOOTNOTE|SEGMENT|POLICY"
        string reporting_scope "GROUP|COMPANY|GENERAL"
        string printed_page_label
        int pdf_page_index
        text chunk_text
        string qdrant_point_id
        string index_state "STAGED | PUBLISHED | RETIRED"
    }

    COMPANY_PROFILE_ITEM {
        string item_id PK
        string ticker FK
        string source_report_id FK
        string item_type "OVERVIEW|SEGMENT|RISK|SHARE_INFO"
        string title
        text plain_english_content
        string printed_page_label
        int pdf_page_index
        string source_excerpt
    }

    GLOSSARY_TOOLTIP {
        string metric_code PK, FK
        string beginner_summary
        string interpretation_guide
    }

    INGESTION_EXCEPTION {
        string exception_id PK
        string report_id FK
        int pdf_page_index
        string exception_type "SCANNED_PAGE|EQUATION_FAIL|UNIT_AMBIGUOUS|DUPLICATE|PARSER_ERROR"
        text details
        string resolution_status "OPEN|RESOLVED|ACCEPTED_UNAVAILABLE"
    }
```

### 8.5 Key Relational Constraints
* **Duplicate Prevention:** `UNIQUE(file_sha256)` on `ANNUAL_REPORT` prevents ingesting identical PDF binaries twice; `UNIQUE(ticker, fiscal_year, report_version)` tracks intentional re-ingestion versions cleanly.
* **Single Authoritative Fact Constraint:** Partial unique index ensuring at most one row has `is_authoritative = true` for any `(ticker, fiscal_year, metric_code, reporting_scope)` among published reports.
* **Non-Null Provenance Constraint:** Check constraint enforcing that whenever `value_status = 'REPORTED'`, `source_report_id`, `printed_page_label`, `pdf_page_index`, `original_value`, and `original_unit` must all be non-null.

### 8.6 Example `FinancialFact` Records (Illustrative Schema Instances)

| Field | Example 1 (Reported Bank Metric) | Example 2 (Derived Corporate Metric) | Example 3 (Unavailable Metric) |
| :--- | :--- | :--- | :--- |
| `fact_id` | `FF_COMB_2024_NIM_GRP_V1` | `FF_JKH_2025_OPM_GRP_V1` | `FF_PKME_2025_DPS_GRP_V1` |
| `ticker` / `source_report_id` | `COMB` / `COMB_2024_AR_V1` | `JKH` / `JKH_2025_AR_V1` | `PKME` / `PKME_2025_AR_V1` |
| `metric_code` | `BANK_NIM` | `CORP_OPERATING_MARGIN` | `COMMON_DPS` |
| `fiscal_year` / `period_end_date` | `2024` / `2024-12-31` | `2025` / `2025-03-31` | `2025` / `2025-03-31` |
| `report_publication_date` | `2025-02-28` | `2025-05-22` | `2025-06-15` |
| `reporting_scope` / `statement_section` | `GROUP` / `RATIOS` | `GROUP` / `INCOME_STMT` | `GROUP` / `NOTES` |
| `original_value` / `original_unit` | `4.12` / `PERCENT` | `NULL` *(Derived)* | `NULL` |
| `normalized_value` / `normalized_unit` | `4.1200` / `PERCENT` | `9.8400` / `PERCENT` | `NULL` / `LKR_PER_SHARE` |
| `sign_representation` | `POSITIVE` | `POSITIVE` | `NULL` |
| `value_status` / `unavailable_reason` | `REPORTED` / `NULL` | `DERIVED` / `NULL` | `UNAVAILABLE` / `Not disclosed in FY2025 annual report` |
| `printed_page_label` / `pdf_page_index` | `"18"` / `22` | `"142"` / `146` *(via lineage)* | `NULL` / `NULL` |
| `table_cell_ref` | `Financial Highlights \| Net Interest Margin \| Group 2024` | `Derived from EBIT & Revenue` | `NULL` |
| `restatement_status` / `is_authoritative` | `ORIGINAL` / `true` | `ORIGINAL` / `true` | `NOT_APPLICABLE` / `true` |
| `formula_version` | `NULL` | `corp_opm_v1.0` | `NULL` |

*(Note: Numeric values above are purely illustrative schema examples, not extracted CSE figures.)*

### 8.7 Example Restatement Scenario (Non-Destructive Historical Preservation)
Suppose **Company X** originally published FY 2023 Group Revenue as **LKR 100,000 Mn** in its **2023 Annual Report** (printed p. 110, PDF p. 114). In its **2024 Annual Report** (printed p. 112, PDF p. 116), due to a discontinued operation under SLFRS 5, the comparative 2023 Group Revenue column is restated to **LKR 94,500 Mn**.

| `fact_id` | `source_report_id` | `fiscal_year` | `is_comparative_column` | `normalized_value` | `restatement_status` | `supersedes_fact_id` | `is_authoritative` | `printed_page_label` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `FF_X_2023_REV_ORIG` | `X_2023_AR_V1` | `2023` | `false` | `100000.0000` | `ORIGINAL` | `NULL` | **`false`** | `"110"` |
| `FF_X_2023_REV_REST` | `X_2024_AR_V1` | `2023` | `true` | `94500.0000` | `RESTATED` | `FF_X_2023_REV_ORIG` | **`true`** | `"112"` |

* **Result:** Multi-year charts, Python growth calculations, and AI Analyst answers automatically use `94,500 Mn` (`is_authoritative = true`), label it **`Restated [X 2024 AR, p. 112]`**, and allow users inspecting provenance to see that the original as-published figure was `100,000 Mn [X 2023 AR, p. 110]`. Zero historical data is ever lost.

---

## 9. Data Ingestion, Verification and Publication Pipeline (Resolves `AR-02` & `AR-09`)

### 9.1 Nine-Stage Offline Pipeline & Seven-State Machine

```mermaid
stateDiagram-v2
    [*] --> STAGED : 1. Document Ingestion & SHA-256 Check
    STAGED --> PROCESSING : 2. PDF Validity & Scanned Check Pass
    STAGED --> REJECTED : Duplicate / Corrupted PDF
    PROCESSING --> EXTRACTED : 3-5. Parse, Table Extract & Normalize
    PROCESSING --> REJECTED : Unrecoverable Parser Error / Timeout
    EXTRACTED --> VERIFICATION_REQUIRED : 6. Automated Accounting & Consistency Checks
    VERIFICATION_REQUIRED --> VERIFIED : 7. Human Spot-Check Sign-Off + All Open Exceptions Resolved
    VERIFICATION_REQUIRED --> REJECTED : Unresolvable Data Integrity Failure
    VERIFIED --> PUBLISHED : 8-9. Narrative Promote + Two-Phase Atomic Release
    PUBLISHED --> STAGED : New Report Version (Reprocessing)
```

| Stage | Activities | Output State | Safeguards (`AR-09`) |
| :--- | :--- | :--- | :--- |
| **1. Document Ingestion** | Acquire official PDF, compute `file_sha256`, record `official_source_url` and `report_version`. | `STAGED` | Duplicate SHA-256 check; immutable internal file store. |
| **2. Document Validation** | Validate PDF magic bytes, page count, encryption lock, and per-page text density. | `PROCESSING` or `REJECTED` | Rejects corrupt/password-locked PDFs; flags scanned pages (`< 50 chars/page`) for OCR. |
| **3. PDF Parsing & Extraction** | Run **Docling** (primary) with per-document timeout (e.g., 15 min) and RAM cap; map `printed_page_label` (including Roman numerals) to 1-based `pdf_page_index`. | `PROCESSING` | Pinned library versions for reproducible runs; OCR fallback only on flagged pages. |
| **4. Financial Table Extraction** | Extract Income Statement, Balance Sheet, Cash Flow, Ratios, and Share Info tables; use **pdfplumber** surgical fallback on complex grids. | `PROCESSING` | Table structure confidence score; unreadable/ambiguous tables logged to `INGESTION_EXCEPTION` (never guessed). |
| **5. Data Normalization** | Separate `GROUP` vs. `COMPANY`, normalize `LKR '000`/`LKR Mn`, convert `(1,250)` → `-1250`, resolve comparative restatements, store exact `Decimal` values. | `EXTRACTED` | Ambiguous units or unmapped column headers trigger `INGESTION_EXCEPTION`. |
| **6. Automated Accounting & Consistency Checks** | Run deterministic validation: `Assets == Liabilities + Equity` (<=0.1% rounding tolerance), `PBT - Tax ≈ PAT`, ratio bounds, non-null provenance, and fiscal-period checks. | `VERIFICATION_REQUIRED` | Any failed check blocks progression until inspected. |
| **7. Human Verification Gate** | CLI exports a concise report verification sheet (core metrics + page numbers + open exceptions). Solo developer verifies against original PDF pages and signs off. | `VERIFIED` or `REJECTED` | **Zero unverified facts may bypass this gate.** Unresolvable metrics are explicitly marked `UNAVAILABLE`. |
| **8. Narrative Processing & Indexing** | Chunk verified report prose/footnotes (`Chairman`, `Risks`, `Footnotes`, `Segments`) with exact `printed_page_label` & `pdf_page_index`; generate dense + BM25 sparse vectors into **`cse_narrative_staging`**. | `VERIFIED` | Staging collection is physically isolated from production retrieval. |
| **9. Final Coordinated Publication** | Execute Two-Phase Publication to promote structured facts and narrative chunks together under a new `release_id`. | `PUBLISHED` | Prevents partial or inconsistent publication across SQL + Qdrant. |

### 9.2 Coordinated Two-Phase Publication & Rollback (Solving Non-Atomic SQL + Qdrant)
Because a relational database (SQLite/PostgreSQL) and Qdrant do not share a distributed XA transaction, CSE-FIA uses a **Release-Pointer Two-Phase Publication Pattern** `[PROPOSED]`:
1. **Prepare Phase (Qdrant First — Invisible to Production):**
   * Generate a new `release_id` (e.g., `REL_20261201_001`).
   * Copy verified narrative chunks from `cse_narrative_staging` into `cse_narrative_prod` with payload fields `{release_id: "REL_20261201_001", report_id: "...", is_active: true}`.
   * Verify point count in `cse_narrative_prod` for `REL_20261201_001` equals the expected SQL `NARRATIVE_CHUNK` count.
   * *Why safe:* Production Qdrant queries **always** filter by `release_id IN (SELECT release_id FROM active published releases)`—so newly uploaded vectors are completely invisible until Phase 2 commits!
2. **Commit Phase (Single Atomic SQL Transaction):**
   * Inside one ACID SQL transaction: update `ANNUAL_REPORT.lifecycle_state = 'PUBLISHED'`, set `release_id = 'REL_20261201_001'`, update `is_authoritative` pointers for any restated comparative rows, and insert/activate `PUBLICATION_RELEASE(is_active_prod = true)`.
3. **Failure Handling & Rollback:**
   * *If Phase 1 fails:* Delete any partial points with `release_id = REL_20261201_001` from `cse_narrative_prod`; SQL remains untouched.
   * *If Phase 2 fails:* SQL transaction rolls back automatically; cleanup job deletes orphaned `REL_20261201_001` points from Qdrant.
   * *Post-Publish Rollback:* To roll back a bad release instantly, flip `PUBLICATION_RELEASE.is_active_prod` back to the prior `release_id` and revert `ANNUAL_REPORT.lifecycle_state` in one SQL transaction—immediately hiding both the structured facts and narrative chunks from production users.
4. **Reprocessing & Versioning:** Re-ingesting a corrected report increments `report_version` (e.g., `V1` → `V2`) through the full staging/verification pipeline and retires `V1` chunks upon Phase 2 commit.

---

## 10. Financial Calculation Engine (Resolves `AR-03`)

### 10.1 Core Calculation Rules & Formula Versioning
* **Zero LLM Arithmetic (`CONFIRMED BY PRODUCT OWNER`):** All math runs in `cse_fia.calculations` using Python `decimal.Decimal` (`ROUND_HALF_UP`).
* **Formula Versioning:** Every derived metric stores `formula_version` (e.g., `val_pe_v1.0`, `corp_roe_v1.0`) so formula refinements remain auditable.
* **Annual vs. Comparative & Growth Calculations:**
  * YoY Growth = `(Current_FY - Prior_FY) / abs(Prior_FY) × 100%`. If `Prior_FY == 0` or `Prior_FY` is `UNAVAILABLE`, return `UNAVAILABLE` (reason: `Zero or missing prior-period denominator`).
  * Only compute YoY growth across **consecutive** fiscal years; never compute a 1-year growth rate across a missing gap year.
* **Average vs. Closing Balance Rule (`PENDING PRODUCT OWNER APPROVAL`):**
  * For ROE (when derived rather than bank/company-disclosed), standard accounting uses **Average Shareholders' Equity** (`(Opening + Closing) / 2`).
  * *Edge Case (Earliest Loaded Year):* Extract the prior year's closing equity from the earliest report's comparative Balance Sheet column so Average Equity is computable for all 3 loaded years; if unavailable, either mark `UNAVAILABLE` or fall back to Closing Equity with an explicit `Closing-Equity Basis` badge *(fallback behavior `PENDING PRODUCT OWNER APPROVAL`)*.
* **Zero-Denominator & Negative-Value Handling:** Division by zero is caught explicitly and returns `UNAVAILABLE` / `N/A` with a human-readable explanation—never `Infinity` or `NaN`.

### 10.2 Valuation Metrics Specification (Manual User Share Price)

| Metric | Business Meaning | Formula & Version | Required Source Fields | Scope & Period | Unit | Missing / Negative / Edge Handling | Origin & Citation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **P/E Ratio** *(PO Confirm: Basic vs. Diluted EPS)* | Price paid per LKR 1 of annual earnings. | `User_Share_Price / Basic_EPS` (`val_pe_v1.0`) *(Recommend Basic EPS; Diluted EPS optional — `PENDING PRODUCT OWNER APPROVAL`)* | Manual `share_price > 0`; latest authoritative `BASIC_EPS` | Group default; latest published FY | `x` (Multiple) | Reject `share_price <= 0`; if `EPS <= 0` return `N/A (Loss-making period)`; if EPS missing return `UNAVAILABLE`. | `DERIVED`; cite EPS report & printed page + period-end date. |
| **P/B Ratio** | Share price relative to net accounting asset value per share. | `User_Share_Price / NAV_Per_Share` (`val_pb_v1.0`) | Manual `share_price > 0`; latest authoritative `NAV_PER_SHARE` | Group default; as at latest `period_end_date` | `x` (Multiple) | If `NAV <= 0` return `N/A (Negative book value)`; if NAV missing return `UNAVAILABLE`. | `DERIVED`; cite NAV report, printed page & exact balance-sheet date. |
| **Dividend Yield** *(PO Confirm: Declared vs. Paid DPS)* | Annual cash return as a % of entered share price. | `(Annual_DPS / User_Share_Price) × 100` (`val_dy_v1.0`) *(Recommend Total Declared Annual DPS for FY — `PENDING PRODUCT OWNER APPROVAL`)* | Manual `share_price > 0`; latest authoritative `COMMON_DPS` | Group/Ordinary voting share; latest published FY | `%` | If `DPS == 0` return `0.00%`; if DPS missing return `UNAVAILABLE`; label whether interim+final or scrip included. | `DERIVED`; cite DPS note/page & exact FY alignment. |

### 10.3 Banking Metrics Specification (`COMB`, `HNB`, `SAMP` — Dec 31 FYE, Group Default)

| Metric | Business Meaning | Formula / Basis | Required Source Fields | Origin | Validation & Edge Handling | Citation Requirement |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Net Interest Margin (NIM)** | Core lending profitability spread over interest-earning assets. | Prefer CBSL-basis disclosed NIM; fallback `NII / Avg_Interest_Earning_Assets × 100` (`bank_nim_v1.0`). | Disclosed `NIM` or `NII`, `Interest_Earning_Assets` | `REPORTED` (preferred) / `DERIVED` | Bounds `0%–25%`; flag negative NIM; mark `UNAVAILABLE` if undisclosed and inputs missing. | Exact AR & printed page (and lineage if derived). |
| **Cost-to-Income Ratio** | Operating efficiency (lower = more efficient). | Prefer disclosed ratio; fallback `Operating_Expenses / Total_Operating_Income × 100` (`bank_cti_v1.0`). | Disclosed `CTI` or `OpEx`, `Total_Op_Income` | `REPORTED` (preferred) / `DERIVED` | Bounds `0%–150%`; record `definition_variance_note` if bank includes/excludes VAT/SSCL on financial services. | Exact AR & printed page + definition note. |
| **Stage 3 Impaired Loans** | Credit quality / share of impaired loans under SLFRS 9. | CBSL/SLFRS 9 disclosed Stage 3 ratio (`Stage_3_Loans / Gross_Loans × 100`). | Disclosed `STAGE_3_RATIO` | `REPORTED` only | Never substitute legacy NPL ratios silently; label Gross vs. Net of impairment allowance explicitly. | Exact SLFRS 9 / Risk note page. |
| **Tier 1 CAR** | Core regulatory capital buffer against risk-weighted assets. | CBSL Basel III disclosed `Tier_1_Capital / RWA × 100`. | Disclosed `TIER1_CAR` | `REPORTED` only | Bounds `0%–50%`; never estimate if omitted. | Exact Capital Adequacy note page. |
| **Total CAR** | Total regulatory capital buffer (Tier 1 + Tier 2). | CBSL Basel III disclosed `Total_Capital / RWA × 100`. | Disclosed `TOTAL_CAR` | `REPORTED` only | Must satisfy `Total_CAR >= Tier1_CAR`. | Exact Capital Adequacy note page. |
| **CASA Ratio** | Share of low-cost Current & Savings deposits. | Prefer disclosed CASA; fallback `(Current + Savings) / Total_Deposits × 100` (`bank_casa_v1.0`). | Disclosed `CASA` or deposit breakdown | `REPORTED` (preferred) / `DERIVED` | Bounds `0%–100%`; if `Total_Deposits == 0` or breakdown absent → `UNAVAILABLE`. | Exact Deposits note / highlights page. |
| **ROE** | Profit generated per LKR 100 of shareholders' equity. | Prefer disclosed ROE; fallback `PAT_Attributable / Avg_Equity_Attributable × 100` (`bank_roe_v1.0`). | Disclosed `ROE` or `PAT_Attr`, `Equity_Attr` | `REPORTED` (preferred) / `DERIVED` | If `Avg_Equity <= 0` → `N/A (Negative equity)`; negative PAT displays negative ROE clearly. | Exact AR & printed page. |
| **DPS** | Annual dividend declared per ordinary voting share. | Disclosed total annual DPS (cash/scrip noted) for voting shares. | Disclosed `COMMON_DPS` | `REPORTED` only | Distinguish Voting vs. Non-Voting shares; `0.00` only if explicitly zero. | Exact Dividend note / Share Info page. |

### 10.4 Corporate Metrics Specification (`DIAL`, `JKH`, `ACL`, `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME` — Group Default)

| Metric | Business Meaning | Formula / Basis | Required Source Fields | Origin | Validation & Edge Handling | Citation Requirement |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Revenue** | Top-line sales from continuing operations. | Consolidated Revenue / Turnover (`LKR_MN`). | `REVENUE` | `REPORTED` | Must be `>= 0`; flag discontinued operations separately if restated. | Income Statement printed page. |
| **Operating Margin** | Core operating profit per LKR 100 of sales. | `Operating_Profit_EBIT / Revenue × 100` (`corp_opm_v1.0`). | `EBIT`, `REVENUE` | `DERIVED` (or `REPORTED`) | If `Revenue == 0` → `UNAVAILABLE`; negative EBIT displays negative margin clearly. | Income Statement page + lineage. |
| **Net Profit Margin** | Bottom-line profit kept per LKR 100 of sales. | `PAT / Revenue × 100` (`corp_npm_v1.0`) *(specify Total PAT vs. Attributable to Owners — `PENDING PRODUCT OWNER APPROVAL`)*. | `PAT`, `REVENUE` | `DERIVED` (or `REPORTED`) | If `Revenue == 0` → `UNAVAILABLE`; negative PAT displays negative margin. | Income Statement page + lineage. |
| **Debt-to-Equity** | Financial leverage (borrowed capital vs. owners' equity). | `Total_Interest_Bearing_Debt / Total_Equity` (`corp_dte_v1.0`) *(note Lease Liabilities inclusion per SLFRS 16)*. | `TOTAL_DEBT`, `TOTAL_EQUITY` | `DERIVED` (or `REPORTED`) | If `Total_Equity <= 0` → `N/A (Negative equity — high distress risk)`; if Debt = 0 → `0.00x`. | Balance Sheet + Borrowings note page. |
| **Interest Coverage** | Ability to pay interest costs from operating profit. | `Operating_Profit_EBIT / Finance_Costs` (`corp_ic_v1.0`). | `EBIT`, `FINANCE_COSTS` | `DERIVED` | If `Finance_Costs <= 0` (net finance income / zero debt) → `N/A (No finance cost)`; if EBIT < 0 → display negative multiple with warning. | Income Statement + Finance Costs note page. |
| **Operating Cash Flow** | Actual cash generated from core operations (vs. paper profit). | Reported `OCF` (`LKR_MN`), plus derived `FCF = OCF - CapEx` & `OCF / PAT` quality ratio (`corp_cf_v1.0`). | `OCF`, `CAPEX`, `PAT` | `REPORTED` & `DERIVED` | Preserve negative OCF `(parentheses)`; if `PAT <= 0`, omit `OCF/PAT` ratio as `N/A`. | Cash Flow Statement printed page. |
| **ROE** | Profit generated per LKR 100 of owners' equity. | `PAT_Attributable / Avg_Equity_Attributable × 100` (`corp_roe_v1.0`). | `PAT_Attr`, `Equity_Attr` | `DERIVED` (or `REPORTED`) | If `Avg_Equity <= 0` → `N/A (Negative equity)`. | Income Statement + Balance Sheet pages. |
| **DPS** | Annual dividend declared per ordinary share. | Disclosed total annual DPS for the fiscal year. | `COMMON_DPS` | `REPORTED` | `0.00` only if explicitly declared zero; otherwise `UNAVAILABLE`. | Dividend note / Share Info page. |

---

## 11. Hybrid Retrieval and AI Analyst (Resolves `AR-04`, `AR-05` & `AR-08`)

### 11.1 Cross-Encoder Reranker Evaluation (`AR-04`)
Reranking remains part of the CSE-FIA product vision and is evaluated here across three concrete configurations on a **macOS MacBook Air M3**:

| Criterion | Config A: Hybrid Only (Qdrant Dense + BM25 + RRF, No Reranker) | Config B: Hybrid + Lightweight PyTorch Cross-Encoder (e.g., `ms-marco-MiniLM-L-6-v2`) | Config C: Hybrid + ONNX-Quantized Cross-Encoder (e.g., `FastEmbed` / `ONNX Runtime` INT8) |
| :--- | :--- | :--- | :--- |
| **Retrieval Quality (Top-5 Precision)** | Good on direct keyword/section queries; moderate on subtle footnote disambiguation. | High precision on dense 350-page reports; separates similar risk/policy paragraphs cleanly. | Near-identical precision to Config B (< 1% MRR/NDCG variance). |
| **Recall (Top-20 → Top-5)** | High Top-20 recall; Top-5 recall depends on RRF ordering. | High Top-5 recall by promoting buried exact evidence into top-5 context. | High Top-5 recall (matching Config B). |
| **Added Query Latency (M3 Air)** | ~20–60 ms (vector + BM25 + RRF). | ~300–900 ms for 20 candidates (CPU/MPS). | ~80–250 ms for 20 candidates (CPU/ONNX Runtime). |
| **Memory & Package Footprint** | Minimal (~100–250 MB). | Heavy (PyTorch + transformers ≈ 1.5–3 GB disk, ~600 MB–1.2 GB RAM). | Lean (ONNX Runtime ≈ 150–300 MB disk, ~150–300 MB RAM). |
| **Local Complexity & Maintenance** | Lowest; zero extra model runtime. | Medium; PyTorch/MPS version drift & large Docker images if deployed. | Low-Medium; clean ARM64/x86 portability and small container image. |
| **Solo-Dev Suitability** | Ideal initial baseline. | Practical only if GPU/large RAM container is used. | Best production reranker choice if benchmark proves lift. |

* **Incremental Benchmark Strategy (`PROPOSED` / `PENDING PRODUCT OWNER APPROVAL`):**
  1. Ship **Config A (Hybrid Dense + BM25 + RRF)** as the initial Batch 1 baseline and log RAGAS metrics in MLflow.
  2. Immediately benchmark **Config C (ONNX Cross-Encoder)** (and optionally Config B) on the exact same golden CSE dataset in MLflow.
  3. **Promotion Gate:** Enable **Config C** in production if it delivers **≥ +5% absolute gain in Context Precision or Top-5 Context Recall** (or lifts Faithfulness toward ≥ 0.90) while keeping median AI Analyst latency **< 10s** and container memory within budget.

### 11.2 LangGraph vs. Plain Python Orchestration (`AR-05`)
Because the original product vision explicitly specifies **LangGraph**, removing it silently is prohibited. Below is a candid architectural comparison:

| Criterion | Option A: LangGraph From the Beginning | Option B: Plain Python Routed Pipeline (Later LangGraph Migration) |
| :--- | :--- | :--- |
| **Workflow Complexity** | Defines explicit typed `AgentState` and directed nodes (`classify → retrieve → calculate → verify → synthesize`) from Day 1; small upfront learning curve. | Minimal boilerplate; standard Python functions and `if/else` routing. |
| **Conditional Routing** | First-class conditional edges (e.g., short-circuiting refusals, branching `STRUCTURED` vs. `NARRATIVE` vs. `HYBRID`, looping once on citation verification failure). | Easy for linear flows, becomes tangled if retry/fallback loops are added. |
| **State Management** | Built-in immutable state transitions and checkpointing across nodes. | Manual state dict/Pydantic passing between functions. |
| **Error Handling & Retries** | Native node-level retry policies and fallback edges. | Standard `try/except` blocks; straightforward but manual. |
| **Observability** | Clean per-node execution traces (compatible with MLflow tracing / OpenTelemetry). | Requires manual structured logging per step. |
| **Human-in-the-Loop Workflows** | Supports native interrupt/resume if future interactive workflows are added (note: offline ingestion verification is a CLI batch gate, not a live chat interrupt). | Handled cleanly via CLI scripts for offline ingestion. |
| **Testing & Maintainability** | High **if** business logic (SQL queries, Python math, guardrails) lives in pure Python modules and LangGraph is kept as a thin orchestration shell. | Very high simplicity and zero framework dependency upgrades. |
| **Migration Cost** | Zero future migration cost; honors original vision immediately. | Moderate refactoring cost later if multi-hop agentic workflows are introduced in V2. |

* **Architectural Recommendation (`PENDING PRODUCT OWNER APPROVAL`):** Adopt **Option A — Thin LangGraph Orchestration** from the beginning, strictly structured as a **4–5 node deterministic DAG** wrapping pure, framework-agnostic Python services (never an open-ended autonomous loop). This preserves the original product vision, avoids future migration cost, enables clean per-node MLflow tracing and citation-retry edges, and keeps core math/DB logic 100% independently testable. *Alternative Option B remains viable if the Product Owner prefers zero orchestration framework dependencies in MVP.*

### 11.3 Sri Lankan Financial Context & Refusal Guardrails (`AR-08`)
* **Terminology & Context:** All prompts, UI notices, and refusal messages are grounded strictly in the **Colombo Stock Exchange (CSE)**, **Sri Lankan listed companies**, **SLFRS / LKAS** accounting standards, and **CBSL** banking disclosure conventions. Unsupported regulatory compliance claims (such as claiming formal SEC compliance certification without legal review) are **removed**.
* **Enforced Product Boundaries (`CONFIRMED BY PRODUCT OWNER`):**
  1. No Buy, Sell, or Hold recommendations.
  2. No target-price predictions or market-timing advice.
  3. No unsupported live market-price claims (direct users to the manual valuation calculator instead).
  4. No fabricated financial figures or unverified extrapolations.
  5. No unsupported financial conclusions—strictly factual analysis and plain-English educational explanations.
* **Two-Stage Guardrail Execution:**
  * *Pre-Generation Gate:* Deterministic pattern/classifier check intercepts advice, target-price, live-price, and uncovered-ticker queries before calling retrieval or synthesis, returning a helpful factual redirection.
  * *Post-Generation Gate:* Verifies citation integrity, numeric fidelity against DB/Python outputs, and absence of prescriptive trading language, appending the standard factual/educational notice (*"For informational and educational purposes only. Data is extracted from official CSE annual reports and does not constitute personalized investment advice or a recommendation to buy, sell, or hold any security."*).

---

## 12. Citation and Provenance Architecture (Resolves `AR-10`)

### 12.1 Unified Citation Model
Every material financial figure, risk bullet, and AI Analyst claim references a structured `CitationRecord`:
* `report_title` & `fiscal_year` (e.g., `"Commercial Bank of Ceylon PLC Annual Report 2024"`)
* `official_source_url` (public CSE or company IR link; never an internal file path)
* `printed_page_label` (string preserving exact document numbering, including **Roman numerals** like `"iv"`, `"xii"`, or `"Unnumbered — Cover"`)
* **`pdf_page_index` Convention (Explicitly Defined):** **1-based integer** (`1` = first physical page of the PDF file), matching standard PDF viewers and human visual verification.
* `evidence_type`: `STRUCTURED_FACT` | `DERIVED_CALCULATION` | `NARRATIVE_CHUNK`
* `table_cell_ref`: Optional exact location (e.g., `"Consolidated Income Statement | Revenue | Group 2024"`)
* `lineage_refs`: For derived calculations, the list of underlying `input_fact_id`s and their citations.
* `source_excerpt`: Short verbatim text snippet (<= 300 chars) for quick user verification.

### 12.2 Pre-Response Citation Verification Gate
Before any AI Analyst answer is returned to the user:
1. Extract all inline citation tokens (e.g., `[COMB 2024 AR, p. 114]` or `[E1]`).
2. Verify 100% of cited tokens exist in the current request's retrieved `EvidenceBundle` (SQL facts + reranked chunks).
3. Verify that any monetary figure or ratio in the answer matches a verified SQL/Python output or retrieved passage.
4. **Failure Action:** Never fabricate a citation. If an answer contains an invalid page reference or uncited material claim, either trigger one strict regeneration pass with the violation flagged, or strip/replace the ungrounded sentence with *"Verified evidence for this detail was not found in the loaded annual reports."*

---

## 13. API Architecture

A single **FastAPI** modular monolith exposes versioned JSON endpoints using a **read-only** database connection:

| Endpoint | Method | LLM Needed? | Function |
| :--- | :--- | :--- | :--- |
| `/api/v1/companies` | `GET` | No | Lists published companies, batch/sector/FYE metadata, and documented missing years. |
| `/api/v1/companies/{ticker}/profile` | `GET` | No | Returns Layer 1 Basics (overview, segments, available reports) + citations. |
| `/api/v1/companies/{ticker}/financials` | `GET` | No | Returns Layer 2 verified authoritative metrics (default `GROUP`, optional `scope` param decoupled from `OQ-002`), restatement badges, `Reported/Derived/Unavailable` tags, and risks. |
| `/api/v1/companies/{ticker}/valuation` | `POST` | No | Validates manual `share_price > 0`, returns deterministic P/E, P/B, Dividend Yield + period/basis/citations. |
| `/api/v1/compare` | `POST` | No | Side-by-side verified comparison for `tickers[]` with automated sector/calendar/period mismatch warnings. |
| `/api/v1/glossary` | `GET` | No | Returns beginner tooltips and curated starter prompts. |
| `/api/v1/citations/{citation_id}` | `GET` | No | Returns full provenance record, short excerpt, derived lineage, and official external URL. |
| `/api/v1/analyst/query` | `POST` | Yes | Executes routed AI Analyst workflow with rate limiting, guardrails, and verified citations. |
| `/api/v1/health` | `GET` | Independent | Reports `structured_core: ok` separately from `ai_analyst: ok \| degraded`. |

---

## 14. Frontend Architecture

* **Stack Recommendation (`PENDING PRODUCT OWNER APPROVAL`):** **React + Vite + TypeScript + Tailwind CSS** (clean beginner UX, accessible hover/click tooltips, citation preview drawers, and \$0 static hosting if public beta is chosen). *Alternative: Streamlit if strictly local-only prototyping is prioritized.*
* **Navigation Decoupling (`OQ-001`):** Frontend views are built as modular components (`CompanyCatalog`, `CompanyBasics`, `FinancialHealthSnapshot`, `ValuationCalculator`, `PeerComparison`, `CitationDrawer`, `AIAnalystPanel`) so the primary entry point and navigation shell can be wired cleanly once `OQ-001` is formally locked.
* **Graceful Degradation:** If `/analyst/query` returns `503` or `/health` reports `ai_analyst: degraded`, Layers 1, 2, Valuation Calculator, and Structured Peer Comparison remain 100% functional with a non-intrusive status banner.

---

## 15. Evaluation and Benchmarking (Resolves `AR-07`)

### 15.1 Strict Separation of Quality Tiers
> **Critical Integrity Policy:** An automated extraction accuracy target (e.g., **≥ 95%**) measures *parser productivity before human review*—it must **NEVER** be interpreted as permission to publish incorrect financial figures. **Published core metrics must achieve 100% human-verified accuracy** against source PDFs before transitioning from `VERIFICATION_REQUIRED` to `VERIFIED` and `PUBLISHED`.

| Quality Tier | What Is Measured | Evaluation Method | Recommended Target (`PENDING PRODUCT OWNER APPROVAL`) |
| :--- | :--- | :--- | :--- |
| **Tier 1: Automated Extraction & Table Quality** | Pre-review parser accuracy on tables, units, signs, and Group/Company columns. | Python benchmark comparing raw parser output vs. manually verified ground truth on Batch 1 sample. | ≥ 95% automated pre-review cell accuracy (strictly an engineering efficiency metric, never a publish gate). |
| **Tier 2: Published Financial Data Integrity** | Exact-match accuracy of published `FinancialFact` records against source PDFs. | Mandatory accounting sanity checks + 100% human spot-check on core published metrics. | **100%** accuracy on all published core metrics (`0` unverified facts in prod). |
| **Tier 3: Calculation Correctness** | Deterministic Python math across all 19 metrics, YoY growth, and edge cases. | Automated `pytest` suite against independently verified test vectors. | **100%** deterministic match (`0` arithmetic errors). |
| **Tier 4: Retrieval Quality** | Context Recall & Context Precision on golden CSE narrative/hybrid questions. | **RAGAS** logged in **MLflow** comparing Naive RAG vs. Config A (Hybrid) vs. Config B/C (Reranker). | ≥ 85% Context Recall; ≥ +15% relative lift over Naive RAG baseline. |
| **Tier 5: Citation, Faithfulness & Refusal Quality** | Citation page accuracy, RAGAS Faithfulness, hallucination reduction, adversarial refusals, and end-to-end beginner clarity. | **RAGAS** + custom Python citation/numeric/refusal evaluators logged in **MLflow** + 3–5 beginner walkthroughs. | ≥ 98% citation accuracy (`0%` fabricated pages); ≥ 0.90 Faithfulness; ≥ 50% hallucination reduction vs. Naive RAG; **100%** adversarial refusal accuracy; ≥ 4/5 beginner clarity. |

### 15.2 Reproducible RAGAS + MLflow Workflow
1. Maintain a version-controlled **Manually Verified Golden Dataset** (`eval/golden_cse_v1.jsonl`: ~50–60 items covering single-company facts, multi-year trends, qualitative risks/footnotes, cross-company comparisons, restated/missing-data cases, and 15–20 adversarial refusal prompts).
2. Run a single CLI command executing **Naive RAG Baseline**, **Config A (Hybrid)**, and **Config C (Hybrid + ONNX Reranker)** against the exact same golden dataset.
3. Log parameters (`git_sha`, `release_id`, `chunk_size`, `embedding_model`, `reranker_enabled`, `llm_model`, `orchestrator_mode`), aggregate metrics, and per-case failure CSVs to local **MLflow** for objective side-by-side comparison.

---

## 16. Security and Data Integrity (Resolves `AR-09`)

* **PDF Processing Safeguards:** SHA-256 checksums, duplicate rejection, PDF header/encryption validation, scanned-page detection, pinned parser versions, per-file CPU/memory/timeout ceilings, and mandatory exception routing for unreadable or ambiguous tables.
* **Access & Secret Management:** Raw PDFs never enter the online serving container; `.env` (gitignored) locally and platform secret vaults in public beta; zero LLM API keys exposed to the browser.
* **Database & Injection Protection:** Online API uses a read-only DB connection; zero LLM-generated SQL (strictly parameterized predefined query functions); input sanitization on manual prices and chat text.
* **Backups & Auditability:** Git-versioned verified data exports + automated SQLite/Postgres snapshots before every publication release; structured JSON operational logs (query route, latency, citation verification status, refusal trigger—zero PII).

---

## 17. Deployment Architecture (Resolves `AR-06`)

*Deployment model selection remains `PENDING PRODUCT OWNER APPROVAL` (`OQ-003`). Five distinct environments are defined:*

1. **Local Development (MacBook Air M3):** FastAPI + React dev servers, local SQLite (or Postgres Docker), local Qdrant (embedded/Docker), Ollama local LLM, local MLflow.
2. **Offline Ingestion (MacBook Air M3):** Isolated CLI running Docling/pdfplumber, accounting checks, human spot-check export, staging Qdrant indexing, and two-phase publisher.
3. **Local Testing & Evaluation:** `pytest` unit/integration suite + RAGAS/MLflow benchmarking against golden dataset.
4. **Production Serving (Local-Only Option):** Containerized `docker-compose` stack running locally on developer hardware (`$0` hosting).
5. **Future Public Beta (Lightweight Web Option):** Static frontend on Cloudflare Pages / Vercel (free tier) + single low-cost API container (Railway / Render / Fly.io / VPS) + SQLite volume or managed Postgres free tier + Qdrant Cloud Free Tier (1 GB) + low-cost cloud LLM API.

### Architecture Delta: Local-Only vs. Public Web Beta

| Component / Concern | Local-Only Deployment | Public Web Beta Deployment | Changes Required for Public Beta |
| :--- | :--- | :--- | :--- |
| **Database Access** | Local SQLite file (read-only mount for API). | Persistent volume SQLite or managed PostgreSQL (free tier) with read-only app role. | Add automated remote snapshot backups. |
| **Qdrant Deployment** | Local embedded mode or single Docker container. | Qdrant Cloud Free Tier (1 GB) or persistent container volume. | Add API key auth & TLS connection to Qdrant. |
| **LLM Provider Access** | Local Ollama + optional low-cost cloud API for evals. | Low-cost cloud LLM API with hard monthly billing cap. | Enable circuit breaker, timeout, and spend alerts. |
| **API Security & Rate Limiting** | Localhost-only; minimal exposure. | HTTPS, strict CORS allowlist, **IP-based rate limiting** on `/analyst/query`. | Add SlowAPI / reverse-proxy rate limiter. |
| **Secrets, Logging & Privacy** | Local `.env`; console/file logs; zero PII. | Hosting secret manager; centralized JSON logs; zero login / zero PII. | Move secrets to host vault; scrub IP hashes in logs. |
| **Estimated Monthly Cost** | **\$0** hosting (+ small eval API spend). | **~\$5–\$20/month** (low-cost container + capped cloud LLM API). | Monthly budget monitoring required. |

---

## 18. Resource and Feasibility Assessment (macOS MacBook Air M3)

| Assessment Area | MacBook Air M3 Reality & Solo-Dev Impact | Mitigation / Staged Strategy |
| :--- | :--- | :--- |
| **Unified Memory (8–24 GB RAM)** | Running Docker + Qdrant + Docling + Ollama + PyTorch simultaneously can trigger memory pressure / swap on 8–16 GB M3 models. | **Never run ingestion and online LLM serving concurrently.** Run Docling offline in batches of 1–3 PDFs; use Qdrant embedded/lightweight Docker; prefer ONNX over PyTorch; use low-cost cloud LLM API when running heavy RAGAS evals. |
| **Thermal Throttling (Fanless M3)** | Parsing 18 large PDFs (350+ pages each) back-to-back will heat-throttle CPU. | Process Batch 1 sequentially (1 report at a time with checkpointing) and cache parsed artifacts to disk so normalization/validation re-runs take seconds. |
| **ARM64 Compatibility** | All recommended tools (Python 3.11+, FastAPI, SQLite/Postgres, Qdrant ARM64, ONNX Runtime, Ollama Metal, Docling, React/Node) run natively on Apple Silicon. | Pin ARM64-compatible wheels in `pyproject.toml` / lockfile. |
| **Essential vs. Incremental Split** | Building everything at once risks solo burnout. | **Essential First:** Structured DB + Ingestion/Verification + Calc Engine + Layers 1/2 API + Config A Hybrid RAG + Citation Verifier. **Incremental:** ONNX Reranker (benchmark-gated), Batch 2 expansion, Public Beta hardening. |
| **Testing & Maintenance Burden** | Solo dev + AI coding agents thrive on strict typed schemas and deterministic tests. | Keep pure Python calculation & validation suites fast (`pytest` < 10s), modular monolith structure, and single-command MLflow eval runs. |

---

## 19. Revised ADR Register

*Strict Status Taxonomy: `CONFIRMED BY PRODUCT OWNER` | `PROPOSED` | `PENDING PRODUCT OWNER APPROVAL` | `DEFERRED` | `REJECTED BY PRODUCT OWNER`.*

| ADR ID | Problem Statement | Options Considered | Advantages | Disadvantages | Technical & Operational Consequences | Recommended Option | Decision Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **ADR-001** | Choose backend system topology for a solo developer. | A: Modular Monolith (FastAPI)<br>B: Microservices | A: Simple deploy, fast local dev, zero inter-service latency.<br>B: Independent scaling. | A: Shared process boundary.<br>B: High ops overhead, slow solo iteration. | Single repo/container with clean internal modules and offline CLI. | **Option A: Modular Monolith (FastAPI)** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-002** | Select relational database for verified `FinancialFact` & provenance storage. | A: SQLite + SQLAlchemy (exact `Decimal` text adapters)<br>B: PostgreSQL + SQLAlchemy (`NUMERIC(20,4)`) | A: \$0, zero ops, instant file backups.<br>B: Native `NUMERIC`, multi-writer concurrency. | A: Single-writer lock (fine since writes are offline only).<br>B: Requires Docker/managed service. | Using SQLAlchemy keeps schema portable; SQLite fits read-only serving cleanly. | **Option A: SQLite** (via SQLAlchemy ORM for easy Postgres migration) | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-003** | Select offline table-aware PDF extraction stack for CSE annual reports. | A: Docling + pdfplumber fallback<br>B: LlamaParse (Cloud)<br>C: pdfplumber only | A: \$0, local, strong table/OCR recovery.<br>B: High accuracy on messy scans.<br>C: Lightweight. | A: Higher offline CPU.<br>B: Paid per page + external PDF upload.<br>C: Weak on complex CSE spreads. | Offline CLI parses once and caches outputs; human spot-check guarantees 100% published accuracy. | **Option A: Docling + pdfplumber** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-004** | Select hybrid narrative retrieval store (dense + BM25 + metadata filters). | A: Qdrant (Dense + BM25 Sparse, isolated staging/prod collections)<br>B: PostgreSQL (`pgvector` + FTS)<br>C: SQLite-vec + FTS5 | A: Native hybrid search + payload filters + free 1 GB cloud tier.<br>B: Single DB engine.<br>C: Zero extra service. | A: Second data store requiring two-phase publication.<br>B/C: More manual RRF/hybrid plumbing. | Coordinated two-phase publication via `PUBLICATION_RELEASE` solves cross-store consistency. | **Option A: Qdrant** (local dev; Qdrant Cloud Free Tier for beta) | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-005** | Decide Cross-Encoder reranking implementation & MVP activation (`AR-04`). | A: Hybrid-only baseline first, then benchmark-gated ONNX Cross-Encoder<br>B: Raw PyTorch Cross-Encoder from Day 1<br>C: Permanently omit reranker | A: Fast MVP + evidence-driven optimization + low M3 RAM.<br>B: Immediate precision.<br>C: Lowest latency. | A: Two-step eval.<br>B: Heavy 2–4 GB image, slow CPU.<br>C: Sacrifices potential precision gain. | Preserves reranker in product vision; enables ONNX reranker upon proving MLflow lift. | **Option A: Hybrid Baseline → Benchmark-Gated ONNX Cross-Encoder** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-006** | Select AI Analyst orchestration engine (`AR-05`). | A: Thin LangGraph DAG wrapping pure Python services<br>B: Plain Python routed pipeline (migrate to LangGraph later) | A: Honors original vision, clean state/retry edges, zero migration cost.<br>B: Zero orchestration library dependency. | A: Small LangGraph learning/dependency overhead.<br>B: Future refactor cost; diverges from original vision. | Business logic stays 100% pure Python regardless of wrapper choice. | **Option A: Thin LangGraph DAG** *(or Option B if PO prefers zero framework)* | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-007** | Select LLM provider strategy for offline dev vs. production grounding. | A: Swappable Adapter (Ollama dev + low-cost cloud API prod)<br>B: Local Ollama only<br>C: Single hardcoded cloud vendor | A: \$0 offline dev + high citation/faithfulness in prod.<br>B: Zero API spend.<br>C: Simple setup. | A: Requires API spend cap.<br>B: Weak grounding & expensive GPU hosting.<br>C: Vendor lock-in. | Environment-driven provider swap with circuit breaker & graceful degradation. | **Option A: Swappable Adapter (Ollama + Low-Cost Cloud API)** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-008** | Select frontend framework for beginner-friendly UX. | A: React + Vite + TypeScript + Tailwind<br>B: Streamlit (Python-only) | A: Superior tooltips, citation drawers, responsive beta UX, \$0 static host.<br>B: Fastest single-language prototype. | A: Separate JS/TS build.<br>B: Rigid UX & weaker public-beta concurrency. | Frontend stays strictly decoupled from backend REST API and `OQ-001` nav choice. | **Option A: React + Vite + TypeScript + Tailwind** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-009** | Select MVP deployment model (`AR-06` / `OQ-003`). | A: Local-First (Batch 1) → Lightweight Public Web Beta<br>B: Local-Only permanently | A: Zero hosting cost during build; validates with real retail users later.<br>B: \$0 ongoing ops. | A: Needs rate limiting, TLS, ~\$5–\$20/mo hosting.<br>B: No external user testing. | Same containerized monolith serves both; public beta adds rate limiter + cloud vault. | **Option A: Local-First → Lightweight Public Beta** | `PENDING PRODUCT OWNER APPROVAL` |
| **ADR-010** | Select evaluation & experiment tracking stack (`AR-07`). | A: RAGAS + local MLflow + custom Python evaluators<br>B: Custom Python scripts only | A: Standardized RAG metrics + reproducible experiment tracking.<br>B: Lighter setup. | A: Small eval LLM token cost.<br>B: Non-standard metrics, harder comparison. | Quantitatively benchmarks Naive RAG vs. Hybrid vs. Reranker with full auditability. | **Option A: RAGAS + Local MLflow + Custom Python Evaluators** | `PENDING PRODUCT OWNER APPROVAL` |

---

## 20. Open Questions and Product Owner Decisions

| ID | Unresolved Question | Work That Proceeds INDEPENDENTLY | Work That DEPENDS on Final PO Sign-Off | Status |
| :--- | :--- | :--- | :--- | :--- |
| **OQ-001** | Primary application entry point & navigation structure. | Entire backend API, DB schema, ingestion, calculations, retrieval, and evaluation. | Frontend landing route and top-level navigation shell. | `PENDING PRODUCT OWNER APPROVAL` *(Directory home recommended)* |
| **OQ-002** | `GROUP`-only default vs. `GROUP`/`COMPANY` UI toggle in MVP. | Dual-scope extraction (`DI-001`), DB schema, accounting checks, and calculation engine. | Exposing a `scope=COMPANY` selector in frontend UI. | `PENDING PRODUCT OWNER APPROVAL` *(GROUP default recommended)* |
| **OQ-003** | Local-only deployment vs. lightweight public web beta. | All local dev, Batch 1 ingestion/verification, API/UI build, and RAGAS benchmarking. | Cloud hosting setup, IP rate limiting, HTTPS/CORS, and billing caps. | `PENDING PRODUCT OWNER APPROVAL` *(Local-first → Public beta recommended)* |
| **OQ-005** | English-only vs. multilingual MVP. | Relational DB schema, PDF ingestion, Python calculation engine, and provenance model. | Embedding model choice, BM25 tokenizer, UI i18n, and multilingual eval set. | `PENDING PRODUCT OWNER APPROVAL` *(English-only V1 recommended)* |
| **OQ-007** | Final numeric MVP success thresholds (Section 15.1). | Building golden dataset, Naive RAG baseline, and MLflow evaluation scripts. | Automated pass/fail exit gates for Batch 1 → Batch 2 promotion. | `PENDING PRODUCT OWNER APPROVAL` *(Section 15.1 thresholds recommended)* |
| **OQ-008** | Metric conventions (`AR-03`): Basic vs. Diluted EPS for P/E; Declared vs. Paid DPS for Dividend Yield; Total PAT vs. Attributable PAT for Net Margin; Closing Equity fallback for Year 1 ROE. | Core calculation engine framework and unit test harness. | Final locked formula constants in `cse_fia.calculations`. | `PENDING PRODUCT OWNER APPROVAL` *(Basic EPS, Declared DPS, Attributable PAT recommended)* |

---

## 21. Architecture Risks and Mitigations

| Risk ID | Risk | Likelihood | Impact | Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **RSK-T01** | Heavily designed or partially scanned CSE annual reports lower automated table extraction below 95%. | High | High | Combine Docling + pdfplumber + OCR fallback; never bypass human verification gate; log unreadable tables as `UNAVAILABLE` rather than guessing. |
| **RSK-T02** | Cross-store drift between SQLite/Postgres and Qdrant during ingestion or rollback. | Medium | High | Enforce two-phase `PUBLICATION_RELEASE` pointer with point-count parity verification and asynchronous orphan cleanup. |
| **RSK-T03** | Official CSE/company external PDF URLs change or expire over time (link rot). | Medium | Medium | Periodic URL health check script; fallback link to company's official Investor Relations archive page + preserved short verbatim excerpt. |
| **RSK-T04** | Memory pressure or thermal throttling on MacBook Air M3 during heavy PDF parsing + local LLM testing. | Medium | Medium | Isolate offline ingestion from runtime serving; process PDFs sequentially with disk checkpoints; prefer ONNX over PyTorch and low-cost cloud API for production/evals. |
| **RSK-T05** | Low-cost cloud LLM still occasionally drops or misformats citation badges. | Medium | High | Strict post-generation citation verifier (`Section 12.2`) with single-pass regeneration and deterministic fallback to verified evidence only. |

---

## 22. Implementation Dependencies and Recommended Sequence

1. **Gate 0 — Product Owner Sign-Off:** Approve ADRs (`ADR-001`–`ADR-010`) and open decisions (`OQ-001`–`OQ-008`).
2. **Phase 1 — Batch 1 PDF Audit & Data Schema:** Acquire the 18 Batch 1 PDFs (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL`), verify text/table readability and official URLs, and stand up the relational schema (`FinancialFact`, `PUBLICATION_RELEASE`).
3. **Phase 2 — Ingestion, Normalization & Human Verification Gate (Batch 1):** Build the 9-stage offline CLI, accounting sanity checks, exception queue, and human spot-check workflow; publish verified Batch 1 structured facts.
4. **Phase 3 — Deterministic Calculation Engine & Zero-LLM Core API:** Build and unit-test all 19 metrics, YoY growth, manual valuation calculator, peer mismatch warnings, glossary tooltips, and Layers 1–2 REST endpoints.
5. **Phase 4 — Hybrid Retrieval, AI Analyst & Citation Verifier:** Index verified Batch 1 chunks into `cse_narrative_prod` via two-phase release, wire the approved orchestrator (`ADR-006`), refusal guardrails, swappable LLM adapter, and post-generation citation verifier.
6. **Phase 5 — RAGAS + MLflow Benchmarking (Batch 1 Gate):** Run Naive RAG vs. Config A (Hybrid) vs. Config C (ONNX Reranker) on the manually verified golden dataset; confirm all approved Section 15.1 thresholds.
7. **Phase 6 — Frontend, Batch 2 Expansion & Deployment:** Build the beginner-friendly frontend with graceful degradation, ingest/verify Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`), run 3–5 beginner usability walkthroughs, and deploy per approved `OQ-003`.

---

## 23. Traceability Matrix: Review Findings → Resolution → Architecture Section

| Finding ID | Review Finding | Resolution Summary | Architecture Section(s) |
| :--- | :--- | :--- | :--- |
| **AR-01** | Financial Data Model Integrity | Expanded `FinancialFact` to 18 provenance/temporal attributes, exact fixed-point `Decimal` storage, append-only restatement preservation (`supersedes_fact_id`, `is_authoritative`), revised ER diagram, example records, and restatement walkthrough. | Section 8 (8.1–8.7) |
| **AR-02** | Ingestion, Verification & Publication Safety | Defined 9-stage pipeline, 7-state lifecycle machine, isolated staging Qdrant collection, and two-phase `PUBLICATION_RELEASE` pointer handling non-atomic SQL+Qdrant commits, rollbacks, duplicates, and versioning. | Section 6, Section 9 (9.1–9.2) |
| **AR-03** | Financial Calculation Definitions | Documented all 19 metrics (3 Valuation, 8 Bank, 8 Corporate) with formulas, inputs, scope, units, missing/negative/zero-denominator rules, formula versioning, and PO confirmation flags. | Section 10 (10.1–10.4) |
| **AR-04** | Cross-Encoder Reranker & MVP Feasibility | Compared Configs A, B, and C across 8 dimensions on M3 Air; preserved reranking in vision with MLflow benchmark-gated promotion from Config A baseline to Config C (ONNX). | Section 11.1, Section 19 (`ADR-005`) |
| **AR-05** | LangGraph vs. Plain Python Orchestration | Restored transparent evaluation comparing Thin LangGraph DAG vs. Plain Python across 9 dimensions; prevented silent removal and marked final choice `PENDING PRODUCT OWNER APPROVAL`. | Section 11.2, Section 19 (`ADR-006`) |
| **AR-06** | Deployment Architecture | Distinguished 5 environments and built a 12-dimension Local-Only vs. Public-Beta delta table covering security, rate limits, secrets, backups, privacy, and cost without assuming approval. | Section 17, Section 19 (`ADR-009`) |
| **AR-07** | Evaluation Framework & Quality Gates | Designed 9-component solo-dev eval strategy separating automated extraction (≥95% efficiency metric) from human-verified publication (**100% integrity gate**), retrieval, and answer quality in RAGAS + MLflow. | Section 15 (15.1–15.2), Section 19 (`ADR-010`) |
| **AR-08** | Sri Lankan Financial Context & Refusal Rules | Removed unsupported SEC compliance framing; grounded terminology in CSE, SLFRS/LKAS, and CBSL disclosures; enforced strict facts-only non-advice refusal guardrails. | Section 3, Section 11.3 |
| **AR-09** | PDF Processing & Data Integrity Controls | Added SHA-256 hashing, duplicate detection, PDF validity/scanned checks, timeouts, resource caps, confidence scoring, reproducible versions, and exception routing for unreadable tables. | Section 9.1, Section 16 |
| **AR-10** | Citation & Provenance Architecture | Defined unified `CitationRecord`, explicit 1-based `pdf_page_index`, Roman numeral `printed_page_label` support, table/cell refs, derived lineage, and pre-response citation verification gate. | Section 8.4, Section 12 (12.1–12.2) |

---

## 24. Final Architecture Readiness Assessment

### A. Review Resolution Report

| Finding | What Changed in v1.1 | Where Addressed | Status |
| :--- | :--- | :--- | :--- |
| **AR-01** | Added full 18-field `FinancialFact`, exact `Decimal` precision, non-destructive restatement model, revised ER diagram, example records, and restatement example. | Section 8 | Resolved |
| **AR-02** | Added 9-stage pipeline, 7 explicit states, staging Qdrant isolation, and coordinated two-phase `PUBLICATION_RELEASE` & rollback strategy. | Section 6, Section 9 | Resolved |
| **AR-03** | Added complete 19-metric calculation specification, YoY/average-balance/zero-denominator rules, and formula versioning. | Section 10 | Resolved |
| **AR-04** | Added Config A/B/C comparison on M3 Air and benchmark-gated promotion rule preserving reranking in vision. | Section 11.1, `ADR-005` | Resolved |
| **AR-05** | Added 9-dimension LangGraph vs. Plain Python evaluation; marked final orchestration choice `PENDING PRODUCT OWNER APPROVAL`. | Section 11.2, `ADR-006` | Resolved |
| **AR-06** | Added 5-environment deployment architecture and Local-Only vs. Public-Beta component delta table. | Section 17, `ADR-009` | Resolved |
| **AR-07** | Separated automated extraction efficiency from 100% human-verified publication integrity; detailed RAGAS + MLflow workflow. | Section 15, `ADR-010` | Resolved |
| **AR-08** | Removed unsupported regulatory compliance claims; aligned refusal boundaries and terminology to CSE/SLFRS/CBSL context. | Section 3, Section 11.3 | Resolved |
| **AR-09** | Added comprehensive PDF integrity, duplicate, OCR, timeout, resource-cap, and unreadable-table exception controls. | Section 9.1, Section 16 | Resolved |
| **AR-10** | Defined explicit 1-based PDF indexing, Roman numeral printed labels, table/cell refs, derived lineage, and pre-response citation verifier. | Section 12 | Resolved |

### B. Product Owner Decision List (Genuinely Requiring Your Approval)

| Decision | Options | Concise Consequence |
| :--- | :--- | :--- |
| **1. Core Tech Stack (`ADR-001`–`ADR-004`, `ADR-007`, `ADR-008`, `ADR-010`)** | Approve recommended lean stack (**FastAPI + SQLite/SQLAlchemy + Docling/pdfplumber + Qdrant + Swappable Ollama/Cloud LLM + React/Vite + RAGAS/MLflow**) or substitute specific components (e.g., PostgreSQL or Streamlit). | Locks in the solo-dev local-first toolchain for MacBook Air M3 before coding starts. |
| **2. Orchestration Engine (`ADR-006` / `AR-05`)** | **A:** Thin LangGraph DAG from Day 1 *(Recommended)*<br>**B:** Plain Python router first, migrate later. | Option A preserves the original product vision with zero future migration; Option B removes one library dependency initially. |
| **3. Reranker Activation (`ADR-005` / `AR-04`)** | **A:** Start with Hybrid baseline (Config A), enable ONNX Cross-Encoder (Config C) when MLflow proves ≥ +5% precision/recall lift *(Recommended)*<br>**B:** Enable ONNX Cross-Encoder immediately from Day 1. | Option A ships Batch 1 faster and proves reranker ROI quantitatively; Option B adds ONNX setup upfront. |
| **4. Metric Conventions (`OQ-008` / `AR-03`)** | Confirm **Basic EPS** (P/E), **Declared Total Annual DPS** (Dividend Yield), **Attributable PAT** (Net Margin), and **Closing-Equity fallback** (labeled) if earliest year lacks opening equity. | Locks exact formulas in `cse_fia.calculations` so unit tests match your financial intent. |
| **5. Final Lock-In of Open Product Questions (`OQ-001`, `OQ-002`, `OQ-003`, `OQ-005`, `OQ-007`)** | Formally confirm: Curated Directory home (`OQ-001`), `GROUP`-only MVP default (`OQ-002`), Local-first → Lightweight Public Beta (`OQ-003`), English-only V1 (`OQ-005`), and Section 15.1 numeric thresholds (`OQ-007`). | Unblocks frontend navigation shell, embedding model choice, beta hosting/rate-limiting, and MLflow pass/fail gates. |

### C. Remaining Technical Risks (Unresolved Until Phase 1 Validation)
1. **Batch 1 PDF Scanned/Layout Variance (`RSK-T01`):** Exact automated table extraction yield cannot be known until the 18 real Batch 1 CSE PDFs are inspected in Phase 1.
2. **External CSE/IR Citation Link Stability (`RSK-T03`):** Official URL persistence across 3-year historical reports must be verified during Batch 1 acquisition.
3. **Low-Cost Cloud LLM Citation Fidelity (`RSK-T05`):** Actual Faithfulness (`≥ 0.90`) and citation accuracy (`≥ 98%`) of the chosen low-cost cloud model must be empirically confirmed during Phase 5 RAGAS benchmarking.

### D. Architecture Readiness
**Assessment:** **READY FOR PRODUCT OWNER & VCOS SIGN-OFF** *(Conditional on resolving the 5 items in Section B above)*. All ten independent review findings (`AR-01`–`AR-10`) are fully resolved with concrete data models, non-destructive restatement lineage, isolated staging-to-production publication safety, deterministic calculation rules, and MacBook Air M3 solo-developer feasibility. No application code, database migrations, or implementation files have been generated.
