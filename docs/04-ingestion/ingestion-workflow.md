# Annual Report Ingestion Workflow

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9) |

## Seven-State Document Lifecycle

```mermaid
stateDiagram-v2
    [*] --> STAGED : 1. Acquisition & SHA-256 Check
    STAGED --> PROCESSING : 2. PDF Validity & Scan Detection Pass
    STAGED --> REJECTED : Duplicate / Corrupted PDF
    PROCESSING --> EXTRACTED : 3-5. Parse, Table Extract & Normalize
    PROCESSING --> REJECTED : Unrecoverable Error / Timeout
    EXTRACTED --> VERIFICATION_REQUIRED : 6. Automated Accounting & Consistency Checks
    VERIFICATION_REQUIRED --> VERIFIED : 7. Human Spot-Check Sign-Off
    VERIFICATION_REQUIRED --> REJECTED : Unresolvable Integrity Failure
    VERIFIED --> PUBLISHED : 8-9. Narrative Staging -> Two-Phase Release
    PUBLISHED --> STAGED : New Report Version (Reprocessing)
```

## Nine Processing Stages

1. **Document Ingestion (`STAGED`):** Store official PDF internally, compute `file_sha256`, verify no duplicate hash exists, record `official_source_url` and `report_version`.
2. **Document Validation (`PROCESSING` / `REJECTED`):** Check PDF magic bytes, encryption lock, page count, and per-page text density.
3. **PDF Parsing & Extraction:** Run **Docling** with pinned versions, timeout (15 min/doc), and M3 RAM ceiling; map `printed_page_label` to 1-based `pdf_page_index`.
4. **Financial Table Extraction:** Extract financial statements and Share Info tables; invoke **pdfplumber** surgical fallback on complex layouts.
5. **Data Normalization (`EXTRACTED`):** Apply `DI-001`–`DI-009` (Group/Company, units, negative parentheses, restatements, exact `Decimal`).
6. **Automated Accounting & Consistency Checks (`VERIFICATION_REQUIRED`):** Run balance-sheet equation checks, PBT−Tax≈PAT checks, ratio bounds, and provenance completeness checks.
7. **Human Verification Gate (`VERIFIED` / `REJECTED`):** Solo developer audits verification summary sheet and resolves all open `INGESTION_EXCEPTION` items.
8. **Narrative Processing & Indexing:** Chunk verified prose/footnotes and index dense + BM25 vectors into isolated **`cse_narrative_staging`**.
9. **Final Coordinated Publication (`PUBLISHED`):** Promote verified chunks to `cse_narrative_prod` under a new `release_id` and atomically commit `PUBLICATION_RELEASE` in SQL.
