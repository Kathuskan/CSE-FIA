# Coding Conventions

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 4, 10, 18) |

## Non-Negotiable Engineering Rules

1. **Zero Float Financial Math:** Every monetary figure, ratio, and per-share value in Python must use `decimal.Decimal`—never `float`.
2. **Zero LLM Imports in Calculation Engine:** `cse_fia.calculations` must remain 100% pure Python with zero LLM, Qdrant, or HTTP imports.
3. **Zero Raw LLM-Generated SQL:** All DB access goes through typed, parameterized repository functions.
4. **Strict Separation of Business Logic & LangGraph:** Keep LangGraph nodes as thin wrappers calling independently testable Python service functions.
5. **Typed Contracts Everywhere:** Use Pydantic v2 models for all API schemas, `FinancialFact` DTOs, `CitationRecord`s, and LLM structured outputs; strict TypeScript types on the frontend.
6. **Linting & Formatting:** `ruff` + `mypy` (Python) and `eslint` + `prettier` + `tsc --noEmit` (TypeScript).
