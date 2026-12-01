# Human Verification Procedure

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Mandatory Gate) / `PROPOSED` (Checklist Template) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9.1, Section 15.1) |

## Zero-Unverified-Publication Rule

Automated extraction accuracy (proposed `>= 95%`) is strictly an engineering productivity metric—it **never** authorizes publishing unverified figures. **100% of core published metrics must pass human spot-verification** by the solo developer before publication.

## Solo-Developer Verification Steps (~5–10 Minutes per Report)

1. Generate the CLI verification sheet (`VERIFICATION_REQUIRED` state) listing:
   * All 8 schema metrics (Bank or Corporate) + Basic EPS, NAV per share, and Share Info highs/lows.
   * Extracted value, unit, `GROUP`/`COMPANY` scope, `printed_page_label`, and `pdf_page_index`.
   * Any open `INGESTION_EXCEPTION` items (scanned pages, equation warnings, restated comparatives).
2. Open the internal PDF directly to each listed `pdf_page_index` and confirm exact match on digit, sign (parentheses), unit scale, and Group column.
3. Resolve every open exception (`RESOLVED` after correction, or `ACCEPTED_UNAVAILABLE` if genuinely absent from the report).
4. Record verification sign-off in the CLI to transition `ANNUAL_REPORT.lifecycle_state` from `VERIFICATION_REQUIRED` to `VERIFIED`.
