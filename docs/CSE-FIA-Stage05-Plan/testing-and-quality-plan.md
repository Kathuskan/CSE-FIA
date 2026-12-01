# 6. Testing, Quality Plan & Traceability Matrix

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` (Test Mapping) / `APPROVED` (Deliverable E Thresholds) |
| **Source of Truth** | Approved PRD v1.1 (Deliverable E), Approved Architecture v1.1 (Section 15), Stage 04 `docs/07-evaluation/` & `docs/09-development/testing-strategy.md` |

## Ten-Dimension Validation Strategy

| Validation Area | Mapped Tasks | Test Method / Tooling | Approved Target / Exit Criterion |
| :--- | :--- | :--- | :--- |
| **1. Unit Testing** | `T-003`, `T-007`, `T-011`, `T-013`, `T-019` | `pytest` (fast local suite `<10s`) | 100% pass across normalizers, exact `Decimal` models, 19 formulas, citation formatter, and refusal rules. |
| **2. Integration Testing** | `T-012`, `T-014`, `T-015`, `T-017`, `T-020` | `pytest` + TestClient + local Qdrant | Staging-vs-Prod isolation, two-phase publication/rollback, read-only DB role, Bank/Corp & calendar mismatch warnings. |
| **3. Data Extraction Validation** | `T-006`–`T-010`, `T-029` | Parser benchmark + automated accounting checks + human spot-check | **≥ 95%** automated pre-review accuracy *(efficiency metric only)*; **100%** human-verified accuracy on published core metrics. |
| **4. Financial Calculation Verification** | `T-011`, `T-014` | Audited `pytest` test vectors + static import check | **100%** deterministic match (`0` arithmetic errors); zero LLM imports in `cse_fia.calculations`. |
| **5. Retrieval Evaluation** | `T-017`, `T-021`–`T-023` | **RAGAS** + **MLflow** (Naive RAG vs. Config A vs. Config C) | **≥ 85%** Context Recall and **≥ +15%** relative lift over Naive RAG baseline. |
| **6. Citation Verification** | `T-013`, `T-019`, `T-022` | Pre-response verifier + golden dataset citation audit | **≥ 98%** citation accuracy; **0%** fabricated page numbers. |
| **7. Hallucination & Refusal Testing** | `T-019`, `T-021`, `T-022` | RAGAS Faithfulness + 15–20 adversarial refusal prompts | **≥ 0.90** Faithfulness; **≥ 50%** hallucination reduction vs. Naive RAG; **100%** refusal accuracy on advice/live-price/uncovered tickers. |
| **8. API Testing** | `T-014`, `T-020`, `T-031` | FastAPI `TestClient` schema & negative-input tests | `400` on invalid share price (`<=0`, text), `404` on uncovered ticker, `429` on rate limit, `503` on LLM failure. |
| **9. End-to-End & Usability Testing** | `T-028`, `T-030`, `T-032` | 9-journey E2E checklist + 3–5 beginner retail walkthroughs | All 9 MVP journeys pass; **100%** tooltip coverage; **≥ 4/5** beginner clarity rating. |
| **10. Performance & Fault-Injection** | `T-028`, `T-031` | Local/beta latency benchmark + LLM-disabled fault test | **< 2s** dashboard load; **< 10s** median AI response; **100%** Layers 1 & 2 uptime during simulated LLM outage. |

## End-to-End Traceability Matrix (Requirements → Architecture → Docs → Tasks → Tests)

| PRD Requirement | Architecture Component | Stage 04 Doc Reference | Implementation Tasks | Future Test Coverage |
| :--- | :--- | :--- | :--- | :--- |
| **FR-001, FR-002** (11-Stock Catalog, Batch 1→2) | Relational DB, Catalog Service | `docs/00-project-overview/product-scope.md`, `docs/03-data/database-schema.md` | `T-002`, `T-003`, `T-004`, `T-010`, `T-029` | Catalog seed & Batch 1/2 isolation tests. |
| **FR-003** (Layer 1 — Company Basics) | Ingestion, Dashboard API, Frontend | `docs/03-data/data-dictionary.md`, `docs/06-api/endpoint-specification.md` | `T-010`, `T-014`, `T-025` | Profile endpoint & missing-year display tests. |
| **FR-004, FR-005** (Layer 2 — Snapshot & Risks) | `FINANCIAL_FACT`, Calc Engine, Dashboard | `docs/03-data/financial-metric-catalog.md`, `docs/03-data/restatement-and-provenance.md` | `T-007`–`T-011`, `T-014`, `T-025` | Bank vs. Corporate schema & restated badge tests. |
| **FR-006, FR-019** (Tooltips & Starter Prompts) | Glossary Service, Frontend UI | `docs/00-project-overview/project-glossary.md`, `docs/06-api/` | `T-004`, `T-014`, `T-025`, `T-027` | 100% `metric_code` → tooltip coverage test. |
| **FR-007, FR-008** (Share Info & Valuation Calc) | Calc Engine, Valuation API, Frontend | `docs/03-data/financial-metric-catalog.md`, `docs/06-api/endpoint-specification.md` | `T-010`, `T-011`, `T-014`, `T-026` | `pytest` edge suite (`price<=0`, `EPS<=0`, `NAV<=0`, `DPS=0`). |
| **FR-009, FR-010** (Peer Compare & Warnings) | Peer Comparison Service, Frontend | `docs/03-data/financial-metric-catalog.md`, `docs/06-api/endpoint-specification.md` | `T-012`, `T-014`, `T-026` | Bank-vs-Corp, Dec-vs-Mar & short-history warning tests. |
| **FR-011, FR-012** (Routed AI Analyst) | Thin LangGraph DAG, Qdrant Hybrid, LLM Adapter | `docs/05-ai-and-retrieval/ai-analyst-workflow.md`, `hybrid-retrieval.md`, `reranking.md` | `T-015`–`T-020`, `T-023`, `T-027` | Route classification, hybrid recall & E2E golden Q&A tests. |
| **FR-013, FR-016** (Python Math & Value Status) | Pure Python Calc Engine, `value_status` | `docs/03-data/data-architecture.md`, `financial-metric-catalog.md` | `T-003`, `T-011` | Zero-LLM-import check + 100% deterministic `pytest` suite. |
| **FR-014, FR-015** (Citations & Excerpt Drawer) | Citation Manager, Verifier, Frontend Drawer | `docs/03-data/citation-model.md`, `docs/05-ai-and-retrieval/citation-verification.md` | `T-013`, `T-019`, `T-025`, `T-027` | Citation regex, `0%` fabricated page & excerpt API tests. |
| **FR-017** (Refusal Guardrails) | Pre/Post Guardrail Engine | `docs/05-ai-and-retrieval/guardrails-and-refusals.md` | `T-019`, `T-020`, `T-021` | 15–20 adversarial refusal prompt suite (`100%` pass). |
| **FR-018** (RAGAS + MLflow Benchmarking) | Evaluation Harness & Naive Baseline | `docs/07-evaluation/` | `T-021`, `T-022`, `T-023` | Reproducible MLflow comparison runs (Naive vs. A vs. C). |
| **FR-020** (Directory Home & Navigation) | React Frontend Shell | `docs/02-architecture/component-architecture.md` | `T-024` | UI routing, grouping & ticker search smoke tests. |
| **DI-001–DI-009** (CSE Data Integrity) | Offline 9-Stage Ingestion & Human Gate | `docs/03-data/data-normalization-rules.md`, `docs/04-ingestion/` | `T-005`–`T-010`, `T-015`, `T-016` | Parser unit tests, accounting equation gate & human spot-check. |
| **NFR-001–NFR-010** (Reliability, Cost, Beta) | Monolith, Circuit Breaker, Rate Limiter | `docs/02-architecture/deployment-architecture.md`, `docs/08-security-and-operations/` | `T-014`, `T-018`, `T-027`, `T-028`, `T-031`, `T-032` | Latency benchmark, LLM-outage fault test & `429` rate-limit test. |
