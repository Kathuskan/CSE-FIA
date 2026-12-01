# Architecture Decision Records Index

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 19) |

## ADR Registry

| ADR ID | Decision Area | Selected Option | Status | Relevant Documentation |
| :--- | :--- | :--- | :--- | :--- |
| **ADR-001** | System Topology | Modular Monolith (`FastAPI` runtime + offline CLI) | `APPROVED` | [architecture-overview.md](../architecture-overview.md), [component-architecture.md](../component-architecture.md) |
| **ADR-002** | Structured Database | `SQLite` via `SQLAlchemy` ORM (exact `Decimal` adapters; portable to PostgreSQL) | `APPROVED` | [data-architecture.md](../../03-data/data-architecture.md), [database-schema.md](../../03-data/database-schema.md) |
| **ADR-003** | PDF Table Extraction | `Docling` (primary) + `pdfplumber` (surgical fallback) + OCR fallback | `APPROVED` | [pdf-processing.md](../../04-ingestion/pdf-processing.md), [extraction-and-validation.md](../../04-ingestion/extraction-and-validation.md) |
| **ADR-004** | Hybrid Narrative Store | `Qdrant` (Dense + BM25 Sparse, isolated staging/prod collections, two-phase release) | `APPROVED` | [hybrid-retrieval.md](../../05-ai-and-retrieval/hybrid-retrieval.md), [publication-and-rollback.md](../../04-ingestion/publication-and-rollback.md) |
| **ADR-005** | Reranking Strategy | Hybrid Baseline (Config A) → Benchmark-Gated **ONNX Cross-Encoder** (Config C) | `APPROVED` | [reranking.md](../../05-ai-and-retrieval/reranking.md), [benchmark-methodology.md](../../07-evaluation/benchmark-methodology.md) |
| **ADR-006** | AI Orchestration | **Thin LangGraph DAG** wrapping pure Python services | `APPROVED` | [ai-analyst-workflow.md](../../05-ai-and-retrieval/ai-analyst-workflow.md) |
| **ADR-007** | LLM Provider Strategy | Swappable Adapter (`Ollama` local dev + low-cost Cloud LLM API prod) | `APPROVED` *(Vendor `PENDING PRODUCT OWNER APPROVAL`)* | [llm-provider-integration.md](../../05-ai-and-retrieval/llm-provider-integration.md) |
| **ADR-008** | Frontend Framework | `React` + `Vite` + `TypeScript` + `Tailwind CSS` | `APPROVED` | [component-architecture.md](../component-architecture.md), [development-environment.md](../../09-development/development-environment.md) |
| **ADR-009** | Deployment Model | Local-First (Batch 1 validation) → Lightweight Public Web Beta (no login, IP rate-limited) | `APPROVED` *(Hosting vendor `PROPOSED`)* | [deployment-architecture.md](../deployment-architecture.md), [operational-runbook.md](../../08-security-and-operations/operational-runbook.md) |
| **ADR-010** | Evaluation Stack | `RAGAS` + local `MLflow` + custom Python numeric/citation/refusal evaluators | `APPROVED` | [evaluation-strategy.md](../../07-evaluation/evaluation-strategy.md), [ragas-and-mlflow.md](../../07-evaluation/ragas-and-mlflow.md) |
