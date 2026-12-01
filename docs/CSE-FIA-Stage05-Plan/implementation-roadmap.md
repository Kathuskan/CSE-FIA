# 1. Implementation Roadmap

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Source of Truth** | Approved PRD v1.1, Approved Architecture v1.1, Approved Stage 04 Baseline |
| **Schedule Model** | **Effort-based roadmap** *(no arbitrary calendar deadline invented)* |

## Overall Implementation Strategy (`RECOMMENDATION`)

Build CSE-FIA as a **vertical-slice, Batch-1-first solo execution** on **macOS MacBook Air M3**:
1. **Prove Data Integrity First:** Acquire, audit, parse, normalize, and human-verify the 18 **Batch 1** CSE annual reports (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL`) before wiring AI synthesis.
2. **Lock the Zero-LLM Core Early:** Deliver the verified relational database, pure Python 19-metric calculation engine, and Layers 1–2 REST APIs so the deterministic product works end-to-end with 0% LLM dependency.
3. **Prove Retrieval & Grounding Quantitatively:** Stand up Qdrant hybrid retrieval (Config A), Thin LangGraph DAG, swappable LLM adapter, and citation verifier, then benchmark against Naive RAG and **ONNX Cross-Encoder (Config C)** in RAGAS + MLflow.
4. **Ship Batch 1 MVP Before Batch 2:** Complete the React beginner UI and end-to-end Batch 1 validation before running **Batch 2** (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`) through the proven pipeline and promoting to the lightweight public beta.

## Effort-Based Phased Sequence (Covering All 18 Required Areas)

| Phase | Milestone | Covered Roadmap Areas (1–18) | Primary Outcome | Estimated Effort Range |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 0** | `M0` — Prep & Batch 1 PDF Audit | (1) Dev environment & repo preparation; (3) Annual report collection | Clean M3 repo, pinned lockfile, all 18 Batch 1 PDFs hashed & audited, official URLs verified. | 1.5–2.5 days (12–20h) |
| **Phase 1** | `M1` — Data Foundation & Verified Batch 1 Ingestion | (2) DB & core models; (3) Ingestion CLI; (4) PDF parsing & table extraction; (5) Validation & human verification; (6) Structured storage | 9-stage offline CLI, exact `Decimal` SQLite/SQLAlchemy schema, 100% human-verified Batch 1 `FinancialFact`s published locally. | 5.5–9.0 days (44–72h) |
| **Phase 2** | `M2` — Deterministic Calc Engine & Zero-LLM Core API | (7) Financial metric calculations; (14) Core REST APIs (Catalog, Layers 1–2, Valuation, Compare, Citations) | Pure Python 19-metric engine (`100%` pytest pass) + fast `<2s` deterministic FastAPI endpoints. | 3.0–5.0 days (24–40h) |
| **Phase 3** | `M3` — Hybrid Retrieval, LangGraph & Grounded AI Analyst | (8) Document chunking & metadata; (9) Hybrid retrieval (Qdrant Dense+BM25); (11) Thin LangGraph DAG; (12) Swappable LLM adapter; (13) Citation generation & verification; (14) `/analyst/query` API | Isolated `staging → prod` two-phase Qdrant indexing, Thin LangGraph workflow, guardrails, Ollama + Cloud LLM adapter, pre-response citation verifier. | 4.5–7.5 days (36–60h) |
| **Phase 4** | `M4` — RAGAS/MLflow Benchmarking & Reranker Gate | (10) Cross-Encoder reranking (benchmark-gated ONNX Config C); (16) Evaluation & benchmarking | Golden dataset (50–60 cases + 15–20 refusals), Naive RAG vs. Config A vs. Config C logged in MLflow; all quality gates verified. | 2.5–4.5 days (20–36h) |
| **Phase 5** | `M5` — Beginner Frontend & Batch 1 E2E Integration | (15) User interface implementation (React + Vite + TS + Tailwind); (17) End-to-end integration | Directory, 3-layer Company Profile, Tooltips, Citation Drawer, Valuation Calc, Peer Compare, AI Chat, and LLM-outage graceful degradation verified. | 4.5–7.0 days (36–56h) |
| **Phase 6** | `M6` — Batch 2 Catalog Expansion | (3–6, 8) Repeat verified offline pipeline for `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME` | Full 11-company catalog human-verified and published via two-phase release. | 2.5–4.5 days (20–36h) |
| **Phase 7** | `M7` — Usability Check & MVP Release Prep | (18) MVP release preparation (beginner walkthroughs, rate limits, spend caps, beta deploy) | 3–5 beginner walkthroughs (`>= 4/5` clarity), IP rate limiting, backups, lightweight public beta live. | 2.0–3.5 days (16–28h) |

**Total Estimated Effort (Solo Developer + AI Coding Assistance):** **26.0–43.5 working days (208–348 hours)** across Batch 1 MVP + Batch 2 + Public Beta Prep *(Batch 1 Local End-to-End MVP alone: **21.5–35.5 days / 172–284 hours**)*.

## Cross-Links
* Detailed tasks: [work-breakdown-structure.md](work-breakdown-structure.md)
* Critical path & graph: [task-dependency-matrix.md](task-dependency-matrix.md)
* Stage gates: [milestones-and-stage-gates.md](milestones-and-stage-gates.md)
