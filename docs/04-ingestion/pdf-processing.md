# PDF Processing Safeguards

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Controls) / `PROPOSED` (Specific Numeric Timeout/Density Thresholds) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9.1, Section 16, ADR-003) |

## Tool Stack (`ADR-003`)
* **Primary Parser:** `Docling` (local, open-source, layout-aware multi-column table recovery + built-in OCR fallback).
* **Secondary / Surgical Fallback:** `pdfplumber` for coordinate-precise extraction on clean vector financial statements.

## Mandatory Processing Safeguards (`AR-09`)

| Safeguard | Implementation Policy |
| :--- | :--- |
| **Integrity & Deduplication** | Compute SHA-256 hash on acquisition; reject duplicate `file_sha256` binaries; track re-ingests via `report_version`. |
| **PDF Validity Checks** | Validate PDF header, readable page tree, and non-encrypted status before parsing; corrupt/locked PDFs transition immediately to `REJECTED`. |
| **Scanned-Page Detection & OCR** | Flag pages with `< 50` extractable characters as scanned; route only flagged pages to OCR and log to `INGESTION_EXCEPTION` for mandatory human review. |
| **Timeouts & Resource Limits** | Enforce per-document timeout (proposed: 15 minutes) and sequential 1-PDF-at-a-time processing on MacBook Air M3 to prevent swap pressure and thermal throttling. |
| **Reproducibility** | Pin exact parser/OCR package versions and extraction configs in lockfile; cache intermediate parsed JSON/Markdown per `file_sha256`. |
| **Unreadable / Ambiguous Tables** | Never guess or coerce uncertain extractions into verified facts; log to `INGESTION_EXCEPTION` and mark unresolvable metrics `UNAVAILABLE`. |
