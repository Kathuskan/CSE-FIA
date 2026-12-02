# CSE Financial Intelligence Agent (CSE-FIA)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Baseline Index) |
| **Version** | v1.0 |
| **Date** | December 1, 2026 |
| **Authoritative Sources** | Approved PRD v1.1, Approved Technical Architecture Proposal v1.1 |

## Overview

The **CSE Financial Intelligence Agent (CSE-FIA)** is a beginner-friendly, facts-only fundamental financial intelligence platform for Sri Lankan individual retail investors. It transforms dense Colombo Stock Exchange (CSE) annual reports (250–450 pages each) into verified financial snapshots, plain-English explanations, sector-aware peer comparisons, manual share-price valuations, and citation-backed AI answers.

**Core Boundaries:**
* **Facts & Education Only:** Strictly no Buy/Sell/Hold recommendations, target-price predictions, live market-price feeds, or personalized investment advice.
* **Annual Reports Exclusive (MVP):** All data derives from official CSE annual reports across **11 curated CSE-listed companies** rolled out in two batches (Batch 1: `COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL`; Batch 2: `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`).
* **Zero LLM Arithmetic:** All financial ratios, growth calculations, and valuations run in deterministic Python over human-verified relational records.

## Documentation Navigation

| Section | Directory | Purpose |
| :--- | :--- | :--- |
| **00 — Project Overview** | [docs/00-project-overview/project-overview.md](docs/00-project-overview/project-overview.md) | Vision, scope, beginner glossary, and phased roadmap. |
| **01 — Requirements** | [docs/01-requirements/prd-reference.md](docs/01-requirements/prd-reference.md) | PRD reference, MoSCoW MVP spec, and full traceability matrix. |
| **02 — Architecture** | [docs/02-architecture/architecture-overview.md](docs/02-architecture/architecture-overview.md) | System context, component diagrams, data flows, deployment, and ADRs. |
| **03 — Data** | [docs/03-data/data-architecture.md](docs/03-data/data-architecture.md) | Schema, ER diagram, data dictionary, 19-metric catalog, restatements, citations. |
| **04 — Ingestion** | [docs/04-ingestion/ingestion-workflow.md](docs/04-ingestion/ingestion-workflow.md) | 9-stage offline pipeline, PDF safeguards, human verification, two-phase publish. |
| **05 — AI & Retrieval** | [docs/05-ai-and-retrieval/ai-analyst-workflow.md](docs/05-ai-and-retrieval/ai-analyst-workflow.md) | Thin LangGraph workflow, Qdrant hybrid search, reranking, guardrails. |
| **06 — API** | [docs/06-api/api-overview.md](docs/06-api/api-overview.md) | Proposed REST API conventions, endpoint specs, and error contracts. |
| **07 — Evaluation** | [docs/07-evaluation/evaluation-strategy.md](docs/07-evaluation/evaluation-strategy.md) | Golden dataset, RAGAS + MLflow benchmarking, and quality gates. |
| **08 — Security & Ops** | [docs/08-security-and-operations/security-model.md](docs/08-security-and-operations/security-model.md) | Access boundaries, privacy, logging, backups, and operational runbook. |
| **09 — Development** | [docs/09-development/development-environment.md](docs/09-development/development-environment.md) | MacBook Air M3 environment, local setup, conventions, testing, workflow. |
| **10 — Governance** | [docs/10-governance/documentation-index.md](docs/10-governance/documentation-index.md) | Master doc index, decision log, assumptions, open questions, risks. |

## Project Lifecycle Status

* **Stage 01 — DISCOVER:** Completed
* **Stage 02 — DEFINE (PRD & MVP Spec v1.1):** Approved
* **Stage 03 — DESIGN (Technical Architecture v1.1):** Approved
* **Stage 04 — DOCUMENT (Documentation Baseline v1.0):** Approved
* **Stage 05 — PLAN (Implementation Plan & Roadmap v1.0):** Approved
* **Stage 06 — BUILD:** Authorized / In Progress
