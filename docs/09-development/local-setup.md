# Local Setup Guide

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (Setup Blueprint — No Code Implemented Yet) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 17–18) |

## Environment Variables (Template — Never Commit Real Secrets)

| Variable | Purpose | Example Placeholder |
| :--- | :--- | :--- |
| `APP_ENV` | Runtime mode (`local` or `beta`) | `local` |
| `DATABASE_URL` | Relational DB connection string | `sqlite:///./data/cse_fia.db` |
| `QDRANT_URL` | Local or Cloud Qdrant endpoint | `http://localhost:6333` |
| `QDRANT_API_KEY` | Qdrant Cloud key (empty locally) | `<SET_IN_SECRET_VAULT>` |
| `LLM_PROVIDER` | Active adapter (`ollama` or cloud vendor) | `ollama` |
| `OLLAMA_BASE_URL` | Local Ollama endpoint | `http://localhost:11434` |
| `CLOUD_LLM_API_KEY` | Server-side cloud LLM key | `<SET_IN_ENV_NEVER_COMMIT>` |
| `ENABLE_RERANKER` | Toggle benchmark-gated ONNX reranker | `false` |
| `RATE_LIMIT_PER_MIN` | IP rate limit on `/analyst/query` | `10` |

## Local Service Topology

1. **Relational DB:** Local SQLite file under `data/` (mounted read-only by FastAPI; written only by offline ingestion CLI).
2. **Vector Store:** Local Qdrant (embedded mode or single ARM64 container) hosting `cse_narrative_staging` and `cse_narrative_prod`.
3. **LLM:** Local Ollama for offline dev smoke tests; swappable low-cost cloud API for RAGAS evaluation and production grounding.
4. **MLflow:** Local file-backed MLflow UI (`mlruns/`) for comparing Naive RAG vs. Config A vs. Config C.
