# Extraction and Automated Validation

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9.1, Section 15.1) |

## Automated Validation Gate (Stage 6)

Every extracted report must pass five automated checks before advancing to human sign-off:
1. **Accounting Equation Check:** `Total Assets == Total Liabilities + Total Equity` within `<= 0.1%` rounding tolerance.
2. **Income Statement Consistency:** `Profit Before Tax - Income Tax Expense ≈ Profit After Tax` within rounding tolerance.
3. **Domain & Sign Bounds:** Validate `Total_CAR >= Tier1_CAR`, `0% <= CASA <= 100%`, `Revenue >= 0`, and verify parentheses `(x)` mapped to negative `Decimal`.
4. **Reporting-Period Continuity:** Verify `period_end_date` matches company FYE (`12-31` or `03-31`) and detect comparative restatements cleanly.
5. **100% Provenance Completeness:** Reject any `REPORTED` row missing `source_report_id`, `printed_page_label`, `pdf_page_index`, `original_value`, or `original_unit`.

## Partial Extraction Failure Policy

* If an individual non-critical metric is genuinely undisclosed or unreadable after OCR/manual inspection, the exception is resolved as `ACCEPTED_UNAVAILABLE` and the metric is stored with `value_status = 'UNAVAILABLE'` plus an explicit `unavailable_reason`.
* If core financial statements fail accounting checks and cannot be reconciled against the source PDF, the report cannot be published and transitions to `REJECTED`.
