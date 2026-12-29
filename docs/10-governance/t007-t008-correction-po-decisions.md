# T-007 / T-008 Correction Product Owner Decisions (`PO-DEC-13` – `PO-DEC-16`)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Task-Specific Product Owner Decision Record) |
| **Task Scope** | `T-007` Correction (PR 1) & `T-008` Stage 6 Validation (PR 2) |
| **Approved Date** | 2026-12-11 |
| **Related Governance Baseline** | [decision-log.md](decision-log.md) (`DEC-001`–`DEC-012`), [database-schema.md](../03-data/database-schema.md), [restatement-and-provenance.md](../03-data/restatement-and-provenance.md) |

## Approved Decisions (`PO-DEC-13` – `PO-DEC-16`)

| ID | Scope | Approved Product Owner Decision | Status |
| :--- | :--- | :--- | :--- |
| **PO-DEC-13** | Restatement Identity Verification (`T-007` + `T-008`) | Every deferred `RESTATED` fact (when the authoritative report is `PUBLISHED` under `DEC-009`) must set `supersedes_fact_id` directly to the authoritative `PUBLISHED` fact ID. Stage 6 must enforce exact `fact_id` equality (`superseded.fact_id == auth_fact.fact_id`) and three-way matching `period_end_date` across current, superseded, and authoritative facts, never silently accepting an invalid restatement. | `APPROVED` (2026-12-11) |
| **PO-DEC-14** | Explicit GROUP Statement Availability Detection (`T-007` + `T-008`) | Stage 5 must independently detect `GROUP`/`COMPANY` scope for Balance Sheet, Income Statement, and Cash Flow Statement and persist statement-level evidence (including exact exception-to-metric linkage). Stage 6 must use this persisted evidence for primary-scope selection (`COMPANY` fallback only for `NOT_DETECTED`; `GROUP` extraction failures reported explicitly without promoting `COMPANY`). | `APPROVED` (2026-12-11) |
| **PO-DEC-15** | `AnnualReport` Schema Columns (`T-007` PR 1) | Add nullable `AnnualReport.group_statement_availability` (`DETECTED`, `NOT_DETECTED`, `INDETERMINATE` with DB `CHECK` constraint) and companion nullable `AnnualReport.group_statement_evidence_json` (`TEXT`) with an idempotent SQLite compatibility migration preserving existing rows. Generate Stage 5 `UNAVAILABLE` placeholders strictly for the resolved primary scope (`COMPANY` for `NOT_DETECTED`; `GROUP` for `DETECTED`, `INDETERMINATE`, and legacy `NULL`). | `APPROVED` (2026-12-11) |
| **PO-DEC-16** | Legacy `NULL` Availability Fail-Closed (`T-008`) | Legacy `AnnualReport` rows with `group_statement_availability IS NULL` must fail closed: `GROUP` remains primary, a human-review finding and `OPEN` exception are created, and `COMPANY` fallback is strictly prohibited. | `APPROVED` (2026-12-11) |
