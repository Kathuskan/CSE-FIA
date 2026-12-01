# MVP Specification (MoSCoW)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Deliverables B, C, E) |

## MoSCoW Prioritization

### Must-Have (`Must`)
* **MVP-M01:** Curated 11-company catalog with Batch 1 (6 stocks, up to 18 reports) validated end-to-end before Batch 2 (5 stocks).
* **MVP-M02:** Offline ingestion, table-aware parsing, all 9 CSE data integrity rules (`DI-001`–`DI-009`), accounting sanity checks, human verification gate, and verified relational DB storage.
* **MVP-M03:** Curated Company Directory home screen + Layer 1 (Basics) & Layer 2 (Group-default Financial Health Snapshot, Bank vs. Corporate schemas, cited risks).
* **MVP-M04:** Inline hover/click beginner tooltips for every displayed financial metric.
* **MVP-M05:** Manual LKR share-price valuation calculator (P/E, P/B, Dividend Yield) with period/assumption disclosures.
* **MVP-M06:** Layer 3 Peer Comparison with automatic sector, calendar, and missing-period mismatch warnings.
* **MVP-M07:** Layer 3 AI Analyst using Thin LangGraph DAG, hybrid retrieval, deterministic Python math, and swappable LLM provider.
* **MVP-M08:** Exact clickable printed-page citations linking to official CSE/IR URLs, `Reported/Derived/Unavailable` tagging, non-advice disclaimers, and strict refusal guardrails.
* **MVP-M09:** RAGAS + MLflow benchmarking pipeline comparing CSE-FIA against a naive RAG baseline.
* **MVP-M10:** Graceful degradation keeping Layers 1 & 2 functional if LLM API fails, plus IP rate limiting for public beta.

### Should-Have (`Should`)
* **MVP-S01:** Historical annual share-price high/low display from *Share Information* sections.
* **MVP-S02:** Clickable source-excerpt / provenance drawer (`FR-015`).
* **MVP-S03:** Curated beginner starter questions (`FR-019`).
* **MVP-S04:** Automated ingestion exception report & human spot-check verification sheet.

### Could-Have (`Deferred to V2`)
* Full Beginner Financial Knowledge Base articles; quarterly interim reports; wider CSE sectors; optional user PDF uploads; Group/Company UI toggle; Sinhala/Tamil language evaluation.

### Won't-Have (`Explicitly Excluded`)
* Buy/Sell/Hold advice or target prices; personalized portfolio/brokerage integrations; paid live CSE market feeds or price scraping; public re-hosting of full PDFs.

## User Stories Summary

* **US-001:** Browse Directory & View Company Basics (Home → Layer 1)
* **US-002:** Review Verified Financial Health Snapshot & Beginner Tooltips (Layer 2)
* **US-003:** Calculate Valuation Using Manual Share Price (Layer 2)
* **US-004:** Compare Peer Companies Safely with Mismatch Warnings (Layer 3)
* **US-005:** Ask Evidence-Backed Questions to the AI Analyst (Layer 3)
* **US-006:** Enforce Investment Advice & Scope Refusal Guardrails (Layer 3)
* **US-007:** Ingest, Verify, and Benchmark CSE Annual Reports (Solo Developer / Operator)
