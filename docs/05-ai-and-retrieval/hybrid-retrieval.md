# Hybrid Narrative Retrieval

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (`ADR-004`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 11.1, ADR-004) |

## Why Hybrid Search Is Mandatory for CSE Filings

Pure dense vector search frequently misses exact Sri Lankan accounting and regulatory identifiers (`SLFRS 9`, `Stage 3`, `Tier 1 CAR`, `SSCL`, `Note 24`). CSE-FIA combines:
1. **Dense Vector Search:** Captures semantic meaning for beginner natural-language questions (e.g., *"Why did bad loans increase?"*).
2. **BM25 Sparse Keyword Search:** Captures exact accounting terms, note numbers, and segment names.
3. **Reciprocal Rank Fusion (RRF):** Merges dense and sparse rankings cleanly without brittle manual weight tuning.

## Production Collection & Payload Filtering

Every production query against `cse_narrative_prod` **must** apply strict Qdrant payload filters:
* `release_id` ∈ active published releases from SQL `PUBLICATION_RELEASE`.
* `is_active == true`.
* `ticker` ∈ requested supported company ticker(s).
* Optional `fiscal_year` and `section_type` (`CHAIRMAN`, `RISK`, `FOOTNOTE`, `SEGMENT`, `POLICY`).

*Staging chunks in `cse_narrative_staging` are never accessible to production retrieval.*
