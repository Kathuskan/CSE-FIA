# Testing Strategy

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Deliverables C & E), Approved Technical Architecture v1.1 (Sections 10, 15, 18) |

## Four-Layer Test Pyramid

| Test Layer | Scope | Target |
| :--- | :--- | :--- |
| **1. Deterministic Unit Tests (`pytest`)** | All 19 metric formulas, YoY growth, parentheses-to-negative parsing, unit scaling, restatement selection, edge cases (`EPS<=0`, `NAV<=0`, zero finance costs, invalid price). | **100%** pass (`< 10s` local run). |
| **2. Integration & Isolation Tests** | Staging-vs-Prod Qdrant isolation, two-phase publication & rollback, Bank-vs-Corporate & Dec-vs-Mar comparison warnings, read-only DB enforcement, LLM-disabled graceful degradation. | **100%** pass on Batch 1 fixture DB. |
| **3. AI & Evaluation Benchmarks (RAGAS + MLflow)** | Golden dataset (~50–60 cases) + 15–20 adversarial refusal prompts comparing Naive RAG vs. Config A vs. Config C. | Meets all approved [quality-gates.md](../07-evaluation/quality-gates.md). |
| **4. Beginner Usability Walkthrough** | Structured walkthrough with 3–5 Sri Lankan retail investor beginners covering Directory, Layer 1/2 tooltips, Valuation Calculator, Peer Compare, and AI Chat. | **≥ 4/5** clarity rating. |
