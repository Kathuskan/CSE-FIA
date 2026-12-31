# Database Schema Specification

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Logical Schema) / `PROPOSED` (Physical SQLite/PostgreSQL Column Types) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 8.4–8.5) |

*Note: This is a logical/physical schema specification only—no executable SQL migrations are generated in Stage 04.*

## Core Tables & Constraints

| Table | Primary Key | Key Unique / Integrity Constraints | Purpose |
| :--- | :--- | :--- | :--- |
| **`PUBLICATION_RELEASE`** | `release_id` | At most one row with `is_active_prod = true`. | Coordinates atomic visibility across SQL and Qdrant `cse_narrative_prod`. |
| **`COMPANY`** | `ticker` | `sector_schema IN ('BANK','CORPORATE')`, `rollout_batch IN (1,2)`. | Curated 11-company registry and fiscal calendar metadata. |
| **`ANNUAL_REPORT`** | `report_id` | `UNIQUE(file_sha256)`, `UNIQUE(ticker, fiscal_year, report_version)`, `group_statement_availability IN ('DETECTED','NOT_DETECTED','INDETERMINATE')` (nullable). | Tracks PDF integrity, lifecycle state, public URL, missing-year notes, and Stage 5 statement-level `GROUP` availability evidence (`group_statement_availability`, `group_statement_evidence_json`). |
| **`METRIC_DEFINITION`** | `metric_code` | `applicable_schema IN ('BANK','CORPORATE','BOTH')`. | Canonical registry of all 19 metrics and current `formula_version`. |
| **`FINANCIAL_FACT`** | `fact_id` | Partial unique index on `(ticker, fiscal_year, metric_code, reporting_scope) WHERE is_authoritative = true`; non-null provenance check when `value_status = 'REPORTED'`. | Immutable store of every reported, derived, or unavailable financial figure. |
| **`CALCULATION_LINEAGE`** | `lineage_id` | Foreign keys to `derived_fact_id` and `input_fact_id`. | Directed graph tracing every derived ratio back to verified input facts. |
| **`NARRATIVE_CHUNK`** | `chunk_id` | Links `report_id`, `release_id`, and `qdrant_point_id`. | Tracks narrative passages, printed page labels, and index state (`STAGED`/`PUBLISHED`/`RETIRED`). |
| **`COMPANY_PROFILE_ITEM`** | `item_id` | `item_type IN ('OVERVIEW','SEGMENT','RISK','SHARE_INFO')`. | Layer 1 & 2 plain-English company overviews, segments, risks, and Share Info highs/lows. |
| **`GLOSSARY_TOOLTIP`** | `metric_code` | 1:1 foreign key to `METRIC_DEFINITION`. | Inline beginner-friendly definitions and interpretation guides. |
| **`INGESTION_EXCEPTION`** | `exception_id` | `resolution_status IN ('OPEN','RESOLVED','ACCEPTED_UNAVAILABLE')`. | Audit log of scanned pages, equation failures, and ambiguous tables blocking publication. |

## Numeric Precision Convention

* **Monetary amounts:** Exact `Decimal` scaled to `LKR_MN` (4 decimal places) with `original_value` + `original_unit` preserved verbatim.
* **Ratios & per-share values:** Exact `Decimal` (up to 6 decimal places internally, formatted to 2 decimal places in UI).
