# 10. Planning Assumptions, Confirmed Decisions & Open Questions

| Metadata | Value |
| :--- | :--- |
| **Status** | `APPROVED` (Stage 05 Plan Approved; Deferred Operational Choices Tracked in Section 4) |
| **Source of Truth** | Product Owner explicit Stage 04 approval, Approved PRD v1.1, Approved Architecture v1.1 |

## 1. Confirmed Decisions Carried Into Stage 05 (`CONFIRMED BY PRODUCT OWNER`)
* **Stage 04 Documentation Baseline:** Explicitly approved by Product Owner (including `OQ-008` metric tie-breakers—Basic EPS for P/E, Declared Total Annual DPS for Dividend Yield, Attributable PAT for Net Margin, labeled Closing-Equity fallback—and `OQ-010` REST API contracts in `docs/06-api/`).
* **Catalog & Phased Rollout:** 11 CSE companies; Batch 1 (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — 3 latest consecutive annual reports each, up to 18) validated end-to-end before Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME` — available official CSE annual reports only).
* **Approved Architecture (`ADR-001`–`ADR-010`):** FastAPI modular monolith, SQLite/SQLAlchemy exact `Decimal` (non-destructive restatement lineage), Docling + `pdfplumber` offline 9-stage ingestion with human spot-check gate, Qdrant hybrid search with two-phase `PUBLICATION_RELEASE`, benchmark-gated ONNX Cross-Encoder, Thin LangGraph DAG, Swappable Ollama/Cloud LLM adapter, React+Vite+TS+Tailwind, Local-First → Lightweight Public Beta, RAGAS + MLflow + custom evaluators.
* **Approved Quality Thresholds (`Deliverable E`):** 100% verified published core metrics (`>=95%` automated pre-review efficiency), 100% deterministic math, `>=98%` citation accuracy (`0%` fabricated pages), `>=85%` Context Recall (`>=+15%` lift over Naive RAG), `>=0.90` Faithfulness, `>=50%` hallucination reduction, 100% adversarial refusal accuracy, `>=4/5` beginner clarity, `<2s` dashboard / `<10s` median AI response.

## 2. Planning Recommendations (`RECOMMENDATION`)
* Execute Phases 0–5 locally on MacBook Air M3 to ship a complete **Batch 1 End-to-End MVP (`M5`)** before investing time in Batch 2 (`M6`) or cloud beta hosting (`M7`).
* Build Track B (`T-011`–`T-014` Deterministic Calc Engine & Core APIs) and Track C (`T-018` LLM Adapter) in parallel with Track A (`T-005`–`T-009` PDF Ingestion CLI) using `Antigravity` to compress wall-clock solo effort.

## 3. Planning Assumptions (`ASSUMPTION`)
* **`ASM-P01`:** Official digital PDFs for all 18 Batch 1 reports are obtainable during Phase 0 (`T-002`) with predominantly machine-readable text/tables (`ASM-001`).
* **`ASM-P02`:** Solo developer operates on **macOS MacBook Air M3** with `Antigravity` as primary coding agent and sequential offline PDF processing to respect memory/thermal limits.
* **`ASM-P03`:** Human verification (`T-010`, `T-029`) and golden dataset auditing (`T-021`) are budgeted as human-bound effort (~30–60 min per report) and cannot be compressed purely by AI coding speed.
* **`ASM-P04`:** No calendar deadline has been mandated; milestones are gated by objective completion evidence rather than arbitrary dates.

## 4. Remaining Open Questions / Operational Selections (`PENDING PRODUCT OWNER APPROVAL`)

| ID | Item Requiring Product Owner Selection | When Needed | Impact if Unselected |
| :--- | :--- | :--- | :--- |
| **OQ-009A** | **Specific Cloud LLM Vendor & Exact Monthly Spend Cap:** Stage 04 approved the swappable cloud LLM strategy, but the exact vendor name (e.g., Gemini Flash vs. GPT-4o-mini vs. Claude Haiku) and exact hard monthly dollar ceiling (e.g., `$10/mo` vs. `$20/mo`) have not yet been named. | Prior to `T-018` cloud adapter config & `T-022` RAGAS evals. | Local Ollama development can proceed (`T-001`–`T-017`), but cloud grounding adapter & RAGAS runs need the named provider key & cap. |
| **OQ-011** | **Specific Public Beta Hosting Providers:** Exact free/low-cost hosting vendors for static frontend (Cloudflare Pages vs. Vercel), backend container (Railway vs. Render vs. Fly.io vs. VPS), and Qdrant Cloud Free Tier. | Prior to `T-032` (Phase 7). | Zero impact on Phases 0–6 (local-first Batch 1 & Batch 2 build). |
