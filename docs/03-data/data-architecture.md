# Data Architecture

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 8, ADR-002, ADR-004) |

## Dual-Store Design

CSE-FIA separates structured numerical truth from unstructured narrative context across two coordinated stores:
1. **Relational Financial Database (`SQLite` via `SQLAlchemy` ORM; PostgreSQL-portable):** Authoritative store for companies, annual report lifecycle state, immutable `FinancialFact` records, calculation lineage, company profile items, glossary tooltips, ingestion exceptions, and the `PUBLICATION_RELEASE` active pointer.
2. **Hybrid Vector Store (`Qdrant`):** Stores narrative chunks (Chairman's review, risk factors, footnotes, segment commentary) with dense embeddings + BM25 sparse vectors across two physically isolated collections: `cse_narrative_staging` (offline only) and `cse_narrative_prod` (online retrieval filtered by `active_release_id`).

## Core Data Integrity Principles

* **Exact Fixed-Point Precision:** Zero IEEE-754 floating-point columns (`FLOAT`/`REAL`) for financial values. SQLite uses validated exact decimal text adapters mapped to Python `decimal.Decimal`; PostgreSQL uses `NUMERIC(20, 4)` / `NUMERIC(12, 6)`.
* **Append-Only Historical Preservation:** Original as-published figures are never overwritten when later annual reports restate comparative periods.
* **Read-Only Online Access:** The online FastAPI monolith connects read-only; only the offline ingestion publisher can write.
* **Atomic Release Visibility:** Online queries filter strictly on `ANNUAL_REPORT.lifecycle_state = 'PUBLISHED'` and `PUBLICATION_RELEASE.is_active_prod = true`.

## Related Documents

* [Database Schema](database-schema.md)
* [Entity Relationship Diagram](entity-relationship-diagram.md)
* [Data Dictionary](data-dictionary.md)
* [Financial Metric Catalog](financial-metric-catalog.md)
* [Data Normalization Rules](data-normalization-rules.md)
* [Restatement and Provenance](restatement-and-provenance.md)
* [Citation Model](citation-model.md)
