# Data Dictionary — `FinancialFact` & Core Entities

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 8.1, 8.4, 8.6) |

## `FINANCIAL_FACT` Field Definitions (All 18+ Required Attributes)

| Column | Type | Nullable | Description & Allowed Values |
| :--- | :--- | :--- | :--- |
| `fact_id` | String (PK) | No | Deterministic unique ID (e.g., `FF_COMB_2024_NIM_GRP_V1`). |
| `ticker` | String (FK) | No | CSE company ticker (`COMB`, `HNB`, `SAMP`, `DIAL`, `JKH`, `ACL`, `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`). |
| `source_report_id` | String (FK) | No | Annual report from which this exact value was extracted. |
| `metric_code` | String (FK) | No | Canonical metric identifier from `METRIC_DEFINITION`. |
| `fiscal_year` | Integer | No | Financial year label (e.g., `2024`). |
| `period_end_date` | Date | No | Exact financial period close date (`YYYY-MM-DD`, e.g., `2024-12-31` or `2025-03-31`). |
| `report_publication_date` | Date | Yes | Date the annual report was authorized/published (if disclosed). |
| `reporting_scope` | Enum | No | `GROUP` (Consolidated) or `COMPANY` (Standalone). |
| `statement_section` | Enum | No | `INCOME_STMT`, `BALANCE_SHEET`, `CASH_FLOW`, `RATIOS`, `NOTES`, or `SHARE_INFO`. |
| `original_value` | Exact Decimal | Yes | Raw numeric figure exactly as printed in the report (null if `DERIVED` or `UNAVAILABLE`). |
| `original_unit` | Enum | Yes | `LKR`, `LKR_000`, `LKR_MN`, `PERCENT`, `RATIO`, `LKR_PER_SHARE`. |
| `original_currency` | String | No | ISO currency code (`LKR` default). |
| `normalized_value` | Exact Decimal | Yes | Canonical normalized value (null only when `value_status = 'UNAVAILABLE'`). |
| `normalized_unit` | Enum | No | Canonical unit (`LKR_MN`, `PERCENT`, `RATIO`, `LKR_PER_SHARE`). |
| `sign_representation` | Enum | Yes | `POSITIVE`, `NEGATIVE_PARENTHESES`, `NEGATIVE_MINUS`, or `ZERO`. |
| `value_status` | Enum | No | `REPORTED`, `DERIVED`, or `UNAVAILABLE`. |
| `unavailable_reason` | String | Yes | Required when `value_status = 'UNAVAILABLE'` (e.g., `"Not disclosed in FY2025 report"`). |
| `printed_page_label` | String | Yes | Exact printed page string (e.g., `"114"`, `"xii"`, `"Unnumbered — Cover"`). |
| `pdf_page_index` | Integer | Yes | **1-based** physical page index inside the PDF (`>= 1`). |
| `table_cell_ref` | String | Yes | Table title, row label, and column header reference where available. |
| `extraction_method` | Enum | No | `DOCLING`, `PDFPLUMBER`, `MANUAL_VERIFIED`, or `PYTHON_CALC`. |
| `extraction_confidence` | Exact Decimal | Yes | Parser confidence score (`0.00` to `1.00`). |
| `is_comparative_column` | Boolean | No | `false` for current-year column; `true` for prior-year comparative column. |
| `restatement_status` | Enum | No | `ORIGINAL`, `RESTATED`, or `NOT_APPLICABLE`. |
| `supersedes_fact_id` | String (FK) | Yes | Points to the original `fact_id` superseded by a restated comparative row. |
| `is_authoritative` | Boolean | No | `true` for the single active figure used in dashboards and calculations. |
| `formula_version` | String | Yes | Version tag for derived metrics (e.g., `corp_opm_v1.0`). |
| `definition_variance_note` | String | Yes | Company-specific accounting note (e.g., VAT/SSCL treatment in Cost-to-Income). |
| `source_excerpt` | Text | Yes | Short verbatim excerpt (`<= 300 chars`) for citation verification drawer. |

## Illustrative Example Record (Reported Bank Metric)

```json
{
  "fact_id": "FF_COMB_2024_NIM_GRP_V1",
  "ticker": "COMB",
  "source_report_id": "COMB_2024_AR_V1",
  "metric_code": "BANK_NIM",
  "fiscal_year": 2024,
  "period_end_date": "2024-12-31",
  "report_publication_date": "2025-02-28",
  "reporting_scope": "GROUP",
  "statement_section": "RATIOS",
  "original_value": "4.12",
  "original_unit": "PERCENT",
  "original_currency": "LKR",
  "normalized_value": "4.1200",
  "normalized_unit": "PERCENT",
  "sign_representation": "POSITIVE",
  "value_status": "REPORTED",
  "printed_page_label": "18",
  "pdf_page_index": 22,
  "table_cell_ref": "Financial Highlights | Net Interest Margin | Group 2024",
  "is_comparative_column": false,
  "restatement_status": "ORIGINAL",
  "is_authoritative": true
}
```
*(Illustrative schema example only—not an extracted CSE figure.)*
