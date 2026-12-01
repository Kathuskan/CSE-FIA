# Ingestion Architecture Overview

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9, ADR-003, ADR-004) |

## Offline Processing & Publication Isolation

Annual report ingestion runs strictly offline on the solo developer's **macOS MacBook Air M3**—never in the public serving container. This guarantees that heavy PDF parsing never affects online latency and that unverified financial numbers or narrative chunks can never reach production users.

```mermaid
sequenceDiagram
    actor Dev as Solo Developer
    participant CLI as Offline Ingestion CLI
    participant Parser as Docling + pdfplumber
    participant DB as Relational DB
    participant QStage as Qdrant Staging
    participant QProd as Qdrant Prod

    Dev->>CLI: Ingest Official CSE PDF + Source URL
    CLI->>DB: Create ANNUAL_REPORT (STAGED, SHA-256 check)
    CLI->>Parser: Validate PDF, Detect Scans, Extract Tables & Text
    Parser-->>CLI: Structured Tables + Page Map + Narrative Chunks
    CLI->>DB: Normalize & Save FinancialFacts (EXTRACTED)
    CLI->>CLI: Run Accounting Equation & Consistency Checks
    CLI->>DB: Update state -> VERIFICATION_REQUIRED + Export Spot-Check Sheet
    CLI->>QStage: Index Narrative Chunks (Isolated Staging Collection)
    Dev->>CLI: Review Exceptions & Approve Spot-Check Sign-Off
    CLI->>DB: Update state -> VERIFIED
    CLI->>QProd: Phase 1: Promote Verified Chunks tagged with release_id
    CLI->>QProd: Verify Point Count Parity
    CLI->>DB: Phase 2: Atomic SQL Commit (PUBLISHED + active_release_id)
```

## Detailed Ingestion Documentation

For full operational details, refer to `docs/04-ingestion/`:
* [Ingestion Workflow](../04-ingestion/ingestion-workflow.md)
* [PDF Processing Safeguards](../04-ingestion/pdf-processing.md)
* [Extraction and Validation](../04-ingestion/extraction-and-validation.md)
* [Human Verification Procedure](../04-ingestion/human-verification-procedure.md)
* [Publication and Rollback](../04-ingestion/publication-and-rollback.md)
