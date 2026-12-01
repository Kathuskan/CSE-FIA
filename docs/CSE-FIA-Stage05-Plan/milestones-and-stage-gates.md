# 4. Milestones and Stage Gates

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Governance Rule** | No milestone is complete merely because code is written; objective test evidence and (where required) Product Owner sign-off are mandatory. |

## Milestone Summary & Gate Criteria

| Milestone ID | Milestone Name | Included Tasks | Expected Deliverables | Completion Conditions & Required Evidence | PO Approval Required? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **M0** | **Environment Ready & Batch 1 PDF Audit** | `T-001`, `T-002` | Clean monorepo, lockfiles, Batch 1 PDF manifest (SHA-256, scan audit, official URLs). | Lint/test harness runs on M3 Air; all available Batch 1 PDFs (up to 18) cataloged; any missing years documented. | **Yes** — Confirm Batch 1 PDF coverage & any missing-year exceptions. |
| **M1** | **Verified Batch 1 Financial Database** | `T-003`–`T-010` | Relational DB schema, 9-stage CLI (Stages 1–7), signed-off Batch 1 verification sheets. | Accounting equation checks pass (`<=0.1%` tol); **100%** of core Batch 1 metrics human-verified against PDFs; `0` unresolved `OPEN` exceptions. | **Yes** — Human spot-check sign-off on Batch 1 data. |
| **M2** | **Zero-LLM Deterministic Core & APIs** | `T-011`–`T-014` | Pure Python 19-metric engine, Peer Compare service, Citation Manager, FastAPI core endpoints. | **100%** `pytest` pass (incl. edge cases); zero LLM imports in `calculations/`; `< 2s` local API latency verified. | No (verified via automated test report). |
| **M3** | **Grounded AI Analyst Operational (Local)** | `T-015`–`T-020` | Published Batch 1 release (`REL_001`), Qdrant hybrid search, Thin LangGraph DAG, guardrails, citation verifier. | Staging-vs-Prod isolation & rollback test pass; **100%** refusal pass on initial adversarial checks; `0` fabricated page numbers. | No (verified via integration test report). |
| **M4** | **RAGAS + MLflow Benchmark & Reranker Gate** | `T-021`–`T-023` | Golden dataset, Naive RAG baseline, MLflow comparison (Naive vs. Config A vs. Config C ONNX). | Meets approved Deliverable E targets (`>=85%` recall, `>=+15%` lift, `>=0.90` faithfulness, `>=98%` citation, `>=50%` hallucination drop, `100%` refusal). | **Yes** — Approve MLflow benchmark results & Config C ONNX reranker activation. |
| **M5** | **Batch 1 End-to-End Local MVP** | `T-024`–`T-028` | Complete React beginner UI + verified E2E Batch 1 product. | All 9 MVP user journeys pass; 100% tooltip coverage; Layers 1–2 `100%` operational during simulated LLM outage. | **Yes** — Approve Batch 1 MVP before Batch 2 expansion. |
| **M6** | **Full 11-Company Catalog (Batch 2 Published)** | `T-029` | Human-verified Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`) published via two-phase release. | **100%** human-verified core metrics on Batch 2; `PKME` shorter history cleanly labeled; regression tests pass. | **Yes** — Human spot-check sign-off on Batch 2 data. |
| **M7** | **Public Beta Release Readiness** | `T-030`–`T-032` | Beginner usability report, rate-limited container, backups, live lightweight public beta. | `>= 4/5` clarity from 3–5 beginner testers; `429` rate limit & spend cap verified; rollback drill passed; zero PII. | **Yes** — Final Go-Live authorization. |
