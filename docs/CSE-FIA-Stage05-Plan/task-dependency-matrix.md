# 3. Task Dependency Matrix & Critical Path

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Source of Truth** | [work-breakdown-structure.md](work-breakdown-structure.md) |

## Implementation Dependency Graph (Mermaid)

```mermaid
flowchart LR
    T001["T-001
Repo & M3 Env"] --> T002["T-002
Batch 1 PDF Audit"]
    T001 --> T003["T-003
DB Schema"]
    T001 --> T018["T-018
Swappable LLM"]

    T003 --> T004["T-004
Seed Catalog/Glossary"]
    T003 --> T005["T-005
PDF Integrity CLI"]
    T003 --> T011["T-011
Python Calc Engine"]

    T002 --> T006["T-006
Docling/pdfplumber"]
    T005 --> T006 --> T007["T-007
CSE Normalizer"] --> T008["T-008
Accounting Gate"] --> T009["T-009
Human Gate CLI"]
    T004 --> T010["T-010
Batch 1 Verify (18 PDFs)"]
    T009 --> T010

    T011 --> T012["T-012
Peer Compare"]
    T011 --> T013["T-013
Citation Manager"]
    T004 & T011 & T012 & T013 --> T014["T-014
FastAPI Core APIs"]

    T006 & T009 --> T015["T-015
Qdrant Two-Phase Pub"]
    T010 & T015 --> T016["T-016
Publish Batch 1"]

    T015 --> T017["T-017
Hybrid Retrieval"]
    T013 & T017 --> T019["T-019
Guardrails & Verifier"]
    T014 & T017 & T018 & T019 --> T020["T-020
LangGraph + Analyst API"]

    T016 --> T021["T-021
Golden Set & Naive RAG"]
    T020 & T021 --> T022["T-022
RAGAS + MLflow"]
    T017 & T022 --> T023["T-023
ONNX Reranker Gate"]

    T014 --> T024["T-024
Frontend Shell"]
    T024 --> T025["T-025
Layers 1-2 & Drawer"]
    T024 --> T026["T-026
Valuation & Compare"]
    T020 & T024 & T025 --> T027["T-027
AI Chat & Fallback"]

    T023 & T025 & T026 & T027 --> T028["T-028
Batch 1 E2E QA"]
    T028 --> T029["T-029
Batch 2 Rollout"]
    T028 --> T030["T-030
Beginner Usability"]
    T028 --> T031["T-031
Beta Hardening"]
    T029 & T030 & T031 --> T032["T-032
Public Beta Launch"]
```

## Critical Path Analysis

**Primary Critical Path (Longest Sequential Chain):**
`T-001` → `T-003` → `T-005` → `T-006` → `T-007` → `T-008` → `T-009` → `T-010` (Human Verification of 18 PDFs) → `T-016` (Publish Batch 1) → `T-021` (Golden Dataset) → `T-022` (RAGAS/MLflow) → `T-023` (Reranker Gate) → `T-028` (E2E QA) → `T-029/T-031` → `T-032`.

## Parallelization Opportunities (With AI Coding Assistance)

| Track | Tasks That Can Run in Parallel | Prerequisite |
| :--- | :--- | :--- |
| **Track A (Offline Ingestion)** | `T-005 → T-006 → T-007 → T-008 → T-009` | `T-003` (+ `T-002` for `T-006`) |
| **Track B (Deterministic Core & Core API)** | `T-011`, `T-012`, `T-013`, `T-014` (independent of PDF parsing once schema is locked!) | `T-003` |
| **Track C (LLM Adapter)** | `T-018` can be built completely independently right after `T-001`. | `T-001` |
| **Track D (Frontend UI Modules)** | `T-024 → T-025` and `T-026` can proceed against FastAPI mock/fixture DB in parallel with Phase 3–4 AI work. | `T-014` |
| **Track E (Pre-Beta Polish)** | `T-029` (Batch 2), `T-030` (Usability), and `T-031` (Beta Hardening) run concurrently after `T-028`. | `T-028` |

## Key Integration Bottlenecks
1. **`T-010` (Batch 1 Human Verification of 18 PDFs):** Cannot be fully automated; requires focused solo-developer PDF spot-checking.
2. **`T-020` (AI Analyst Convergence Point):** Converges SQL APIs (`T-014`), Qdrant Hybrid Retrieval (`T-017`), Swappable LLM (`T-018`), and Guardrails/Citation Verifier (`T-019`).
3. **`T-021`/`T-022` (Golden Dataset & RAGAS Eval):** Requires published verified Batch 1 data (`T-016`) before quantitative retrieval & faithfulness tuning can conclude.
