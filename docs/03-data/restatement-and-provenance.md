# Restatement and Provenance Model

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 8.1, 8.3, 8.7) |

## Non-Destructive Historical Preservation

CSE companies periodically restate prior-year comparative numbers in a subsequent annual report (e.g., due to SLFRS 5 discontinued operations or accounting policy revisions). CSE-FIA **never overwrites** an original as-published record.

## Authoritative Selection Algorithm

1. Query `FINANCIAL_FACT` rows linked to `ANNUAL_REPORT.lifecycle_state = 'PUBLISHED'`.
2. Every `(ticker, fiscal_year, metric_code, reporting_scope)` tuple has **at most one** row with `is_authoritative = true`.
3. When a newer annual report restates a prior fiscal year:
   * A **new** row is inserted with `restatement_status = 'RESTATED'`, `is_comparative_column = true`, `supersedes_fact_id = <original_fact_id>`, and `is_authoritative = true`.
   * The original row remains intact with `restatement_status = 'ORIGINAL'` and only its pointer updates to `is_authoritative = false`.
4. Dashboards, Python calculations, and the AI Analyst automatically consume `is_authoritative = true`, display a **`Restated in <Year> AR`** badge, and expose the original as-published value and citation inside the provenance drawer.

## Illustrative Restatement Example

| `fact_id` | `source_report_id` | `fiscal_year` | `normalized_value` | `restatement_status` | `supersedes_fact_id` | `is_authoritative` | `printed_page_label` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `FF_X_2023_REV_ORIG` | `X_2023_AR_V1` | `2023` | `100000.0000` | `ORIGINAL` | `NULL` | `false` | `"110"` |
| `FF_X_2023_REV_REST` | `X_2024_AR_V1` | `2023` | `94500.0000` | `RESTATED` | `FF_X_2023_REV_ORIG` | `true` | `"112"` |
