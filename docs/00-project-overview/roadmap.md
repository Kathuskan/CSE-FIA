# Project Roadmap

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (High-Level Phases) / `PROPOSED` (Detailed Sequencing) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture v1.1 (Section 22) |

## Implementation Phases (Post-Stage 04 Approval)

| Phase | Milestone | Key Deliverables | Exit Gate |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Stage 04 Sign-Off & Batch 1 PDF Audit | Product Owner approves documentation baseline & open decisions (`OQ-008`, cloud LLM vendor); acquire & inspect 18 Batch 1 PDFs. | All 18 Batch 1 PDFs hashed, readability audited, official URLs verified. |
| **Phase 1** | Data Schema & Offline Ingestion (Batch 1) | Relational schema (`FinancialFact`, `PUBLICATION_RELEASE`), 9-stage CLI, CSE normalizers, accounting checks, human spot-check gate. | Batch 1 structured facts 100% human-verified and published to local DB. |
| **Phase 2** | Deterministic Calc Engine & Zero-LLM Core API | Pure Python 19-metric calculator, manual valuation endpoint, peer comparison mismatch warnings, glossary, Layers 1–2 REST APIs. | 100% `pytest` pass on all metrics & edge cases; `< 2s` local dashboard response. |
| **Phase 3** | Hybrid Retrieval, AI Analyst & Citation Verifier | Staging→Prod Qdrant indexing, Thin LangGraph DAG, refusal guardrails, swappable LLM adapter (Ollama + cloud API), pre-response citation verifier. | End-to-end grounded Q&A operational on Batch 1 with zero fabricated citations. |
| **Phase 4** | RAGAS + MLflow Benchmarking (Batch 1 Gate) | Golden CSE dataset, Naive RAG baseline vs. Config A (Hybrid) vs. Config C (ONNX Reranker) logged in MLflow. | Meets approved Section 15.1 quality gates; reranker promotion decision finalized. |
| **Phase 5** | Frontend Application & Graceful Degradation | React + Vite + TS + Tailwind beginner UI (Directory, 3-layer Profile, Tooltips, Citation Drawer, Valuation Calc, Peer Compare, AI Chat). | Layers 1 & 2 100% operational during simulated LLM outage. |
| **Phase 6** | Batch 2 Expansion & Lightweight Public Beta | Ingest/verify Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`), run 3–5 beginner usability walkthroughs, deploy rate-limited public beta. | ≥ 4/5 beginner clarity rating; public beta live with IP rate limits & spend cap. |

## V2 Horizon (Deferred)

* Full Beginner Financial Knowledge Base articles.
* Quarterly interim financial statements and CSE corporate announcements.
* Wider CSE sector coverage beyond the initial 11 stocks.
* Optional user-uploaded PDF analysis, Group/Company UI toggle, and Sinhala/Tamil evaluation.
