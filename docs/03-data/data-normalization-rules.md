# Data Normalization Rules (CSE-Specific)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (`DI-001`–`DI-009`), Approved Technical Architecture v1.1 (Section 9.1) |

## Mandatory CSE Normalization Controls

| Rule ID | CSE Challenge | Deterministic Normalization Rule |
| :--- | :--- | :--- |
| **DI-001 / DI-006** | Group vs. Company Columns | Flatten multi-row headers into `(entity_scope, fiscal_year)` tuples (`GROUP` vs. `COMPANY`). Unambiguous mapping is mandatory; ambiguous headers halt into `INGESTION_EXCEPTION`. |
| **DI-002** | Unit Scaling (`LKR '000`, `LKR Mn`, `Rs.`) | Detect table-level and footnote-level scale headers per table (never assume a single global unit for a PDF). Multiply to canonical `LKR_MN` using `Decimal` while preserving `original_value` and `original_unit`. |
| **DI-003** | Accounting Parentheses Negatives | Parse `(1,250)` or `(1,250.50)` as `-1250` / `-1250.50` and set `sign_representation = 'NEGATIVE_PARENTHESES'`. Never strip brackets into positive numbers. |
| **DI-004** | Restated Comparative Columns | Compare prior-year comparative columns in newer reports against previously ingested `ORIGINAL` rows; insert new `RESTATED` rows without overwriting history (see [restatement-and-provenance.md](restatement-and-provenance.md)). |
| **DI-005** | Dec 31 vs. Mar 31 Calendars | Store exact `period_end_date` (`YYYY-MM-DD`) on every fact and propagate calendar-mismatch warnings whenever Dec 31 and Mar 31 companies are compared. |
| **DI-007** | Printed Page vs. PDF Page Index | Extract printed page labels (Arabic or Roman numerals like `xii`) separately from 1-based physical `pdf_page_index`. |
| **DI-008** | Scanned / Ambiguous Tables | Flag low-text-density pages (`< 50 chars/page`) for OCR and route malformed/low-confidence tables to `INGESTION_EXCEPTION`. |
| **DI-009** | Definition Variances Across Peers | Store company-specific accounting notes in `definition_variance_note` and surface footnotes in Peer Comparison views. |
