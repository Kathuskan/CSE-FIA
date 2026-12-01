# 7. AI Agent Delegation Strategy

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Governance Rule** | Single clear owner per task; **Antigravity** is the primary coding agent; **Product Owner** retains final authority and mandatory human data-verification sign-off. |

## Role & Authority Boundaries

| Role / Agent | Authorized Responsibilities | Explicit Restrictions |
| :--- | :--- | :--- |
| **Product Owner (Human)** | Final approval of requirements, stage gates, vendor/budget choices, PDF acquisition sign-off, **Stage 7 human financial spot-checks (`T-010`, `T-029`)**, beginner walkthroughs (`T-030`), and Go-Live (`M7`). | Never delegate financial data publication sign-off to an AI agent. |
| **ChatGPT (VCOS Orchestrator)** | Coordinates stage transitions, validates deliverables against VCOS checklists, tracks milestone completion. | Does not write application code or silently override Product Owner decisions. |
| **Gemini (Analysis & Planning)** | Supports technical analysis, golden dataset drafting review, beginner glossary copy drafting, MLflow benchmark analysis, and troubleshooting research. | Does not directly commit production application code alongside Antigravity (prevents conflicting ownership). |
| **Antigravity (Primary Coding Agent)** | Executes all implementation tasks (`T-001`, `T-003`–`T-009`, `T-011`–`T-020`, `T-022`–`T-028`, `T-031`–`T-033`) strictly after Stage 05 approval. | Must follow `coding-conventions.md` (zero float math, zero LLM imports in `calculations/`, zero raw LLM SQL); cannot self-approve `VERIFIED → PUBLISHED` data gates. |

## Work Package Delegation Table

| Work Package Group | Primary Owner | Required Input Context | Expected Deliverable | Verification Method |
| :--- | :--- | :--- | :--- | :--- |
| **Repo, Schema, Ingestion CLI (`T-001`, `T-003`–`T-009`, `T-015`)** | **Antigravity** | `docs/03-data/`, `docs/04-ingestion/`, `docs/09-development/` | Python modules, SQLAlchemy models, offline CLI, unit tests. | `pytest`, `ruff`, `mypy`, accounting equation gate, rollback test. |
| **Batch 1 & 2 PDF Acquisition & Human Spot-Check (`T-002`, `T-010`, `T-029`)** | **Product Owner** *(assisted by Antigravity CLI)* | Official CSE/IR PDFs, `human-verification-procedure.md` | Verified PDF manifest & signed-off Batch 1/2 verification sheets. | 100% visual check of core metrics against original PDF pages. |
| **Calc Engine, Peer Compare, Citations & Core API (`T-011`–`T-014`)** | **Antigravity** | `financial-metric-catalog.md`, `citation-model.md`, `docs/06-api/` | Pure Python calc library, FastAPI endpoints, comprehensive `pytest` suite. | 100% `pytest` pass + static zero-LLM-import check. |
| **Hybrid Retrieval, LangGraph, Guardrails & LLM Adapter (`T-017`–`T-020`, `T-023`)** | **Antigravity** | `docs/05-ai-and-retrieval/`, `ADR-004`–`ADR-007` | Qdrant retriever, Thin LangGraph DAG, guardrails, citation verifier, ONNX toggle. | Integration tests, adversarial refusal tests, citation audit. |
| **Golden Dataset & RAGAS/MLflow Analysis (`T-021`, `T-022`, `T-023`)** | **Antigravity** (harness) + **Product Owner & Gemini** (dataset review & benchmark analysis) | `docs/07-evaluation/`, published Batch 1 DB | Verified `golden_cse_v1.jsonl` + reproducible MLflow comparison runs. | Product Owner reviews MLflow metrics against Deliverable E thresholds (`M4`). |
| **React Frontend & Public Beta Hardening (`T-024`–`T-028`, `T-031`–`T-032`)** | **Antigravity** *(Product Owner leads `T-030` usability)* | `docs/06-api/`, `component-architecture.md`, `docs/08-security-and-operations/` | React UI, Dockerized monolith, rate limiting, backup scripts. | 9-journey E2E checklist, LLM-outage fault test, `tsc`/lint, beginner walkthroughs. |
