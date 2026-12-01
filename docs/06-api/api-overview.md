# API Overview

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (Granular Endpoint Contracts — `PENDING PRODUCT OWNER APPROVAL`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 13, ADR-001) |

## Design Principles

* **Versioned REST JSON:** All endpoints live under `/api/v1/` served by the `FastAPI` modular monolith.
* **Strict Zero-LLM Isolation:** Catalog, Company Profile (Layer 1), Financial Health (Layer 2), Valuation Calculator, Peer Comparison, Glossary, and Citation endpoints have **zero** LLM dependencies and stay 100% operational if `/analyst/query` degrades.
* **Read-Only Data Boundary:** All API handlers use a read-only database session; no public endpoint can mutate stored financial data.

## Endpoint Summary

| Endpoint | Method | LLM Required | Purpose |
| :--- | :--- | :--- | :--- |
| `/api/v1/companies` | `GET` | No | Curated company directory & coverage metadata. |
| `/api/v1/companies/{ticker}/profile` | `GET` | No | Layer 1 Company Basics + citations. |
| `/api/v1/companies/{ticker}/financials` | `GET` | No | Layer 2 verified Group-default financial metrics, risks, and Share Info. |
| `/api/v1/companies/{ticker}/valuation` | `POST` | No | Deterministic manual share-price valuation calculator. |
| `/api/v1/compare` | `POST` | No | Layer 3 Peer Comparison with mismatch warnings. |
| `/api/v1/glossary` | `GET` | No | Beginner tooltips & starter prompts. |
| `/api/v1/citations/{citation_id}` | `GET` | No | Citation provenance record, short excerpt, derived lineage, official URL. |
| `/api/v1/analyst/query` | `POST` | Yes | Routed AI Analyst Q&A with guardrails & citations (IP rate-limited). |
| `/api/v1/health` | `GET` | Independent | Separate health statuses for `structured_core` and `ai_analyst`. |

## Related Documents

* [API Conventions](api-conventions.md)
* [Endpoint Specification](endpoint-specification.md)
* [Error Handling](error-handling.md)
