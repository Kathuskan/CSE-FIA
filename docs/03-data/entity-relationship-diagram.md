# Entity Relationship Diagram

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 8.4) |

## Logical ER Diagram

```mermaid
erDiagram
    PUBLICATION_RELEASE ||--o{ ANNUAL_REPORT : activates
    COMPANY ||--o{ ANNUAL_REPORT : issues
    COMPANY ||--o{ FINANCIAL_FACT : reports
    COMPANY ||--o{ COMPANY_PROFILE_ITEM : described_by
    ANNUAL_REPORT ||--o{ FINANCIAL_FACT : sources
    ANNUAL_REPORT ||--o{ NARRATIVE_CHUNK : contains
    ANNUAL_REPORT ||--o{ INGESTION_EXCEPTION : records
    ANNUAL_REPORT ||--o{ COMPANY_PROFILE_ITEM : evidences
    METRIC_DEFINITION ||--o{ FINANCIAL_FACT : classifies
    METRIC_DEFINITION ||--o{ GLOSSARY_TOOLTIP : explains
    FINANCIAL_FACT ||--o{ CALCULATION_LINEAGE : derived_from
    FINANCIAL_FACT ||--o| FINANCIAL_FACT : supersedes

    PUBLICATION_RELEASE {
        string release_id PK
        int release_number
        datetime published_at
        string qdrant_collection_name
        boolean is_active_prod
    }

    COMPANY {
        string ticker PK
        string legal_name
        string sector_schema
        string fiscal_year_end_mmdd
        int rollout_batch
        boolean is_active
    }

    ANNUAL_REPORT {
        string report_id PK
        string ticker FK
        int fiscal_year
        date period_end_date
        date report_publication_date
        int report_version
        string official_source_url
        string file_sha256 UK
        string lifecycle_state
        string release_id FK
        boolean is_missing_year
    }

    FINANCIAL_FACT {
        string fact_id PK
        string ticker FK
        string source_report_id FK
        string metric_code FK
        int fiscal_year
        date period_end_date
        string reporting_scope
        string statement_section
        decimal original_value
        string original_unit
        decimal normalized_value
        string normalized_unit
        string sign_representation
        string value_status
        string printed_page_label
        int pdf_page_index
        string table_cell_ref
        string restatement_status
        string supersedes_fact_id FK
        boolean is_authoritative
        string formula_version
    }

    CALCULATION_LINEAGE {
        string lineage_id PK
        string derived_fact_id FK
        string input_fact_id FK
        string input_role
        string formula_version
    }

    NARRATIVE_CHUNK {
        string chunk_id PK
        string report_id FK
        string release_id FK
        string printed_page_label
        int pdf_page_index
        string qdrant_point_id
        string index_state
    }
```

## Key Relationship Notes

* **Non-Destructive Restatement Chain (`FINANCIAL_FACT` self-reference):** `supersedes_fact_id` links a restated comparative record in a newer report back to the original as-published record without deleting or mutating the original value.
* **Derived Provenance (`CALCULATION_LINEAGE`):** Connects every `DERIVED` metric back to all verified `REPORTED` input facts and exact `formula_version`.
* **Coordinated Release (`PUBLICATION_RELEASE`):** Ties SQL `ANNUAL_REPORT` rows and Qdrant `NARRATIVE_CHUNK` payloads to the same immutable `release_id`.
