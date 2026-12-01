# PRD Reference Summary

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `REFERENCE` |
| **Version** | v1.0 |
| **Authoritative Source** | `CSE_FIA_PRD_and_MVP_Specification.md` (v1.1, Approved by Product Owner) |

## Purpose

This document indexes the authoritative Functional (`FR`), Non-Functional (`NFR`), and CSE Data Integrity (`DI`) requirements from PRD v1.1 without redefining or duplicating the full PRD prose.

## Functional Requirements Index

| Req ID | Module | Summary | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| **FR-001** | Company Catalog | Maintain 11 curated CSE companies with metadata and documented missing years. | Must | `APPROVED` |
| **FR-002** | Company Catalog | Phased rollout: Batch 1 (6 stocks) validated before Batch 2 (5 stocks). | Must | `APPROVED` |
| **FR-003** | Layer 1 — Basics | Plain-English overview, segments, sector, FYE, report years with citations. | Must | `APPROVED` |
| **FR-004** | Layer 2 — Snapshot | Verified multi-year Group trends (Bank vs. Corporate schemas), cash flow, dividends. | Must | `APPROVED` |
| **FR-005** | Layer 2 — Risks | Plain-English disclosed risks with exact annual report & printed page citations. | Must | `APPROVED` |
| **FR-006** | Layer 2 — Tooltips | Inline hover/click beginner tooltips for every displayed financial metric/term. | Must | `APPROVED` |
| **FR-007** | Layer 2 — Share Info | Historical annual share-price highs/lows from *Share Information* sections. | Should | `APPROVED` |
| **FR-008** | Layer 2 — Valuation | Manual LKR share-price input computing deterministic P/E, P/B, Dividend Yield. | Must | `APPROVED` |
| **FR-009** | Layer 3 — Peer Compare | Side-by-side multi-year verified comparison across 2+ companies. | Must | `APPROVED` |
| **FR-010** | Layer 3 — Guardrails | Automatic mismatch warnings for Bank vs. Corporate, Dec 31 vs. Mar 31, missing years. | Must | `APPROVED` |
| **FR-011** | Layer 3 — AI Analyst | Natural-language Q&A grounded strictly in loaded annual reports. | Must | `APPROVED` |
| **FR-012** | AI Analyst — Routing | Predictable routed flow: Classify → Retrieve → Calculate → Synthesize with Citations. | Must | `APPROVED` |
| **FR-013** | Calculation Engine | 100% deterministic Python math; zero LLM arithmetic. | Must | `APPROVED` |
| **FR-014** | Citation Management | Clickable `[Company Year AR, p. X]` citations linking to official CSE/IR URLs. | Must | `APPROVED` |
| **FR-015** | Citation Management | Clickable source-excerpt / provenance preview drawer. | Should | `APPROVED` |
| **FR-016** | Data Integrity | Explicit `REPORTED`, `DERIVED`, and `UNAVAILABLE` tagging; zero fabrication. | Must | `APPROVED` |
| **FR-017** | Refusal Guardrails | Refuse Buy/Sell/Hold, target prices, live prices, and out-of-scope queries. | Must | `APPROVED` |
| **FR-018** | Evaluation | Offline RAGAS + MLflow benchmarking against naive RAG baseline. | Must | `APPROVED` |
| **FR-019** | Beginner UX | Curated starter questions per company/comparison view. | Should | `APPROVED` |
| **FR-020** | Entry Point & Nav | Curated Company Directory home (Banks vs. Non-Banks + search) + Companies/Compare nav. | Must | `APPROVED` |

## Non-Functional & CSE Data Integrity Requirements

* **NFR-001 to NFR-010 (`APPROVED`):** Zero fabricated numbers (`NFR-001`), `< 2s` dashboard load (`NFR-002`), `< 10s` median AI response (`NFR-003`), local-first low-cost & swappable LLM (`NFR-004`), complete provenance metadata (`NFR-005`), beginner-friendly English (`NFR-006`), solo-dev maintainability (`NFR-007`), Layers 1 & 2 graceful degradation (`NFR-008`), local-first → login-free IP rate-limited public beta (`NFR-009`), English-only V1 (`NFR-010`).
* **DI-001 to DI-009 (`APPROVED`):** Group vs. Company separation (`DI-001`), unit normalization (`DI-002`), parentheses negatives (`DI-003`), restated comparative figures (`DI-004`), Dec 31 vs. Mar 31 calendars (`DI-005`), consolidated vs. standalone labeling (`DI-006`), printed page vs. PDF index (`DI-007`), scanned/illegible table exceptions (`DI-008`), company-specific metric definition notes (`DI-009`).

## Related Documents

* [MVP Specification](mvp-specification.md)
* [Requirements Traceability Matrix](requirements-traceability-matrix.md)
