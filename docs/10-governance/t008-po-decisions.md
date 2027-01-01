# T-008 Product Owner Decisions — Stage 6 Accounting Equation & Automated Validation

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Task-Specific Product Owner Decision Record) |
| **Task Scope** | `T-008` — Stage 6 Accounting Equation & Automated Validation |
| **Approved Date** | 2026-12-10 |
| **Related Governance Baseline** | [decision-log.md](decision-log.md) (`DEC-001`–`DEC-012`), [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), [extraction-and-validation.md](../04-ingestion/extraction-and-validation.md) |

## General Principle

Stage 6 automated validation must never silently alter, normalize, overwrite, or replace reported financial facts (`FINANCIAL_FACT`). Validation failures and ambiguities are surfaced as traceable `OPEN` `INGESTION_EXCEPTION` records for downstream human verification while preserving original reported values verbatim.

## Approved T-008 Product Owner Decisions (`PO-DEC-01` – `PO-DEC-12`)

| ID | Metric / Validation Rule | Approved Product Owner Decision | Status |
| :--- | :--- | :--- | :--- |
| **PO-DEC-01** | Total CAR (`BANK_TOTAL_CAR`) | Remove the undocumented `0%–100%` hard single-metric limit and preserve the reported `BANK_TOTAL_CAR` value without automatically rejecting unusual values solely for falling outside `0%–100%`. Retain the approved Basel III hierarchy relationship `BANK_TOTAL_CAR >= BANK_TIER1_CAR`. | `APPROVED` (2026-12-10) |
| **PO-DEC-02** | Stage 3 Ratio (`BANK_STAGE3_RATIO`) | Remove the undocumented `0%–100%` hard single-metric limit, preserve the reported `BANK_STAGE3_RATIO` value, and do not automatically reject unusual values based on that undocumented range. | `APPROVED` (2026-12-10) |
| **PO-DEC-03** | Dividends Per Share (`COMMON_DPS`) | Remove the undocumented `COMMON_DPS >= 0` hard limit, preserve reported DPS values (including negative values), and do not reject a reported value solely because it is negative. | `APPROVED` (2026-12-10) |
| **PO-DEC-04** | Income Statement Tolerance (`PBT - Tax Expense ≈ PAT`) | Approve the `0.1%` (`Decimal("0.001")`) tolerance for `PBT - Tax Expense ≈ PAT` using denominator `max(abs(PBT), abs(PAT))`, preserving the zero-reference fallback (`abs(Tax)` when both `PBT` and `PAT` are `0`, and `0` when all three are `0`). | `APPROVED` (2026-12-10) |
| **PO-DEC-05** | Unusual Income-Tax Descriptions (`COMMON_INCOME_TAX`) | Do not guess ambiguous tax sign or accounting treatment. When an income-tax row description or sign convention is ambiguous, fail safely by creating an `OPEN` validation exception for human verification while preserving the original reported value without silently reinterpreting its sign. | `APPROVED` (2026-12-10) |
| **PO-DEC-06** | Standalone Financial Statements (`DEC-006` Primary-Scope Fallback) | Apply `DEC-006` reporting-scope fallback consistently: (1) if `GROUP` statements are available, `GROUP` is the primary reporting scope; (2) if `GROUP` statements are unavailable, `COMPANY` becomes the primary reporting scope; (3) sector metric completeness checks use the selected primary scope and must not report missing `GROUP` metrics when `COMPANY` is the approved fallback; (4) never combine `GROUP` and `COMPANY` facts in one accounting equation, and evaluate both scopes separately when both are available. | `APPROVED` (2026-12-10) |
| **PO-DEC-07** | Total Assets (`COMMON_TOTAL_ASSETS`) | Retain `COMMON_TOTAL_ASSETS > 0` for balance-sheet and single-metric validation. Zero or negative values fail validation and are flagged for human review while preserving the original reported value. | `APPROVED` (2026-12-10) |
| **PO-DEC-08** | Total Deposits (`BANK_TOTAL_DEPOSITS`) | Retain `BANK_TOTAL_DEPOSITS >= 0`. Negative values fail validation and are flagged for human review while preserving the original reported value. | `APPROVED` (2026-12-10) |
| **PO-DEC-09** | CASA Deposits (`BANK_CASA_DEPOSITS`) | Retain `BANK_CASA_DEPOSITS >= 0`. Negative values fail validation and are flagged for human review while preserving the original reported value. | `APPROVED` (2026-12-10) |
| **PO-DEC-10** | CASA Deposits vs. Total Deposits | Retain the deposit subset relationship `BANK_CASA_DEPOSITS <= BANK_TOTAL_DEPOSITS`. Violations fail validation and are flagged for human review while preserving both reported values. | `APPROVED` (2026-12-10) |
| **PO-DEC-11** | Interest-Earning Assets (`BANK_INTEREST_EARNING_ASSETS`) | Retain `BANK_INTEREST_EARNING_ASSETS >= 0`. Negative values fail validation and are flagged for human review while preserving the original reported value. | `APPROVED` (2026-12-10) |
| **PO-DEC-12** | Total Debt (`CORP_TOTAL_DEBT`) | Retain `CORP_TOTAL_DEBT >= 0`. Negative values fail validation and are flagged for human review while preserving the original reported value. | `APPROVED` (2026-12-10) |
