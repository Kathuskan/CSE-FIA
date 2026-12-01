# Requirements Traceability Matrix (RTM)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Baseline Mapping) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1, Approved Technical Architecture v1.1 (Section 14 & 23) |

## End-to-End Traceability

| PRD Req ID | Architecture Component | Technical Specification Doc | Future Implementation Area | Future Test Coverage |
| :--- | :--- | :--- | :--- | :--- |
| **FR-001, FR-002** | Relational DB (`COMPANY`, `ANNUAL_REPORT`), Catalog Service | [database-schema.md](../03-data/database-schema.md), [endpoint-specification.md](../06-api/endpoint-specification.md) | `backend/catalog/`, DB models | Catalog schema tests; Batch 1/2 publish-flag isolation tests. |
| **FR-003** | Ingestion Pipeline, Dashboard Service, Frontend Layer 1 | [data-dictionary.md](../03-data/data-dictionary.md), [endpoint-specification.md](../06-api/endpoint-specification.md) | `backend/dashboard/`, `frontend/components/CompanyBasics` | Integration tests for overview, segments, FYE, and missing-year notes. |
| **FR-004, FR-005** | Relational DB (`FINANCIAL_FACT`), Calc Engine, Dashboard Service | [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), [restatement-and-provenance.md](../03-data/restatement-and-provenance.md) | `backend/calculations/`, `backend/dashboard/` | Bank vs. Corporate schema tests; restated badge & risk citation tests. |
| **FR-006, FR-019** | Glossary/Metadata Service, Frontend UI | [data-dictionary.md](../03-data/data-dictionary.md), [endpoint-specification.md](../06-api/endpoint-specification.md) | `backend/glossary/`, `frontend/components/Tooltip` | 100% `metric_code` → tooltip coverage test; starter prompt render test. |
| **FR-007, FR-008** | Deterministic Calc Engine, Valuation API, Frontend | [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), [endpoint-specification.md](../06-api/endpoint-specification.md) | `backend/calculations/valuation.py`, `frontend/components/ValuationCalc` | `pytest` edge suite (`price <= 0`, `EPS <= 0`, `NAV <= 0`, `DPS = 0`, missing input). |
| **FR-009, FR-010** | Peer Comparison Service, Calc Engine | [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), [endpoint-specification.md](../06-api/endpoint-specification.md) | `backend/compare/`, `frontend/components/PeerCompare` | Bank-vs-Corp, Dec-vs-Mar, and `PKME` short-history warning tests. |
| **FR-011, FR-012** | AI Analyst Orchestrator (Thin LangGraph DAG), Hybrid Retrieval | [ai-analyst-workflow.md](../05-ai-and-retrieval/ai-analyst-workflow.md), [hybrid-retrieval.md](../05-ai-and-retrieval/hybrid-retrieval.md) | `backend/analyst/`, `backend/retrieval/` | End-to-end golden Q&A tests; route classification unit tests. |
| **FR-013, FR-016** | Pure Python Calculation Engine, `value_status` Enum | [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), [data-architecture.md](../03-data/data-architecture.md) | `backend/calculations/` (zero LLM imports) | Import-boundary lint check + 100% deterministic calculation `pytest` suite. |
| **FR-014, FR-015** | Citation Manager, Pre-Response Citation Verifier, Frontend Drawer | [citation-model.md](../03-data/citation-model.md), [citation-verification.md](../05-ai-and-retrieval/citation-verification.md) | `backend/citations/`, `frontend/components/CitationDrawer` | Citation format regex tests; zero fabricated-page check; excerpt fetch test. |
| **FR-017** | Pre/Post Guardrail Engine | [guardrails-and-refusals.md](../05-ai-and-retrieval/guardrails-and-refusals.md) | `backend/analyst/guardrails.py` | 15–20 adversarial refusal prompts (target: 100% refusal compliance). |
| **FR-018** | Evaluation Harness (RAGAS + MLflow + Custom Evaluators) | [evaluation-strategy.md](../07-evaluation/evaluation-strategy.md), [ragas-and-mlflow.md](../07-evaluation/ragas-and-mlflow.md) | `eval/` CLI & golden dataset | Reproducible MLflow comparison runs (Naive RAG vs. Config A vs. Config C). |
| **FR-020** | Frontend Directory Shell & Top Navigation | [component-architecture.md](../02-architecture/component-architecture.md) | `frontend/pages/Directory`, `frontend/layout/Nav` | UI navigation smoke tests (Banks vs. Non-Banks grouping + search). |
| **DI-001 to DI-009** | Offline 9-Stage Ingestion & Human Verification Pipeline | [data-normalization-rules.md](../03-data/data-normalization-rules.md), [ingestion-workflow.md](../04-ingestion/ingestion-workflow.md) | `ingestion/` CLI pipeline | Parser unit tests (negatives, units, Roman pages), accounting equation gate, human spot-check. |
| **NFR-001 to NFR-010** | Modular Monolith, Swappable LLM Adapter, Rate Limiter, Two-Phase Publisher | [deployment-architecture.md](../02-architecture/deployment-architecture.md), [security-model.md](../08-security-and-operations/security-model.md) | `backend/core/`, `docker-compose.yml` | Latency benchmarks (`<2s`/`<10s`), LLM-disabled fault-injection test, IP rate-limit test. |
