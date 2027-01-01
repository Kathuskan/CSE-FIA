# CSE-FIA Offline Ingestion, Extraction, Normalization & Validation CLI (`cse-fia-ingest`)

Offline, sequential annual-report ingestion, extraction, CSE financial normalization, and automated accounting validation CLI engineered for **macOS MacBook Air M3** unified-memory constraints (`ADR-002`, `ADR-003`, `AR-09`, `DI-001`–`DI-009`).

## Implemented Pipeline Stages (`T-005`, `T-006`, `T-007` & `T-008`)

| Stage | Module | Behavior |
| :--- | :--- | :--- |
| **Stage 1 — Document Ingestion** | `stage1_2.py` | Streaming SHA-256 deduplication, `report_version` resolution, and `ANNUAL_REPORT` registration in `STAGED`. |
| **Stage 2 — Validation & Scan Detection** | `pdf_validator.py`, `stage1_2.py` | PDF magic-header, page-tree, and password-encryption checks; flags `< 50` extractable chars/page as `SCANNED_PAGE` in `INGESTION_EXCEPTION`; transitions `STAGED → PROCESSING \| REJECTED`. |
| **Stage 3 — Primary Extraction, Targeted OCR & Page Mapper** | `page_mapper.py`, `ocr_engine.py`, `stage3_4.py` | Sequential 1-PDF-at-a-time Docling extraction (`900s` per-PDF timeout, global OCR disabled), targeted OCR strictly on `T-005` `SCANNED_PAGE` pages (`ocrmac` macOS Vision primary → `RapidOCR`/ONNX fallback), and 1-based physical `pdf_page_index` ↔ `printed_page_label` mapping (Arabic, Roman front matter, unnumbered cover/dividers, non-guessed ambiguities & discontinuities). |
| **Stage 4 — Table Confidence & `pdfplumber` Fallback** | `table_fallback.py`, `extraction_cache.py`, `stage3_4.py` | Exact `Decimal` structural table confidence scoring, selective `pdfplumber` surgical fallback on low-confidence or missed financial-statement grids, `INGESTION_EXCEPTION` logging for ambiguous/unreadable tables, and atomic `data/cache/parsed/<file_sha256>/` persistence. |
| **Stage 5 — CSE Normalization & Restatement Resolver** | `cell_normalizer.py`, `header_and_unit_parser.py`, `metric_mapper.py`, `restatement_resolver.py`, `stage5.py` | Applies `DI-001`–`DI-009`, `DEC-009`–`DEC-012` (`G.1`–`G.4`), and `PO-DEC-13`–`PO-DEC-15`: `Group` vs. `Company`/`Bank` scope separation, independent statement-level `GROUP`/`COMPANY` detection (Balance Sheet, Income Statement, Cash Flow) persisted atomically to `AnnualReport.group_statement_availability` and `group_statement_evidence_json` with exception-to-metric linkage, exact `Decimal` unit scaling (`LKR`/`LKR_000`/`LKR_MN` → `LKR_MN`), verbatim accounting sign preservation, `M-01` multi-number cell rejection into `INGESTION_EXCEPTION`, non-destructive comparative restatement lineage with direct `PUBLISHED` authority linkage (`PO-DEC-13`), primary-scope-only `UNAVAILABLE` fact persistence (`COMPANY` for `NOT_DETECTED`; `GROUP` otherwise), and `PROCESSING → EXTRACTED` transition. |
| **Stage 6 — Automated Accounting & Provenance Gate** | `stage6.py` | Exact `Decimal` verification of `Total Assets == Total Liabilities + Total Equity` (`<= 0.1%` tolerance) and `PBT - Income Tax ≈ Total PAT` (`<= 0.1%` tolerance via `max(abs(PBT), abs(PAT))`, respecting `DEC-010` sign notation and failing closed on ambiguous tax descriptions per `PO-DEC-05`) across comparative restatement lineage (`SKIPPED_COMPARATIVE_PARITY`, `DEC-009`, and `PO-DEC-13` direct `PUBLISHED` authoritative identity + three-way `period_end_date` equality), approved ratio & domain bounds (`PO-DEC-01`–`PO-DEC-12`: `Total CAR >= Tier 1 CAR`, `Tier 1 CAR` `0%–50%`, `CASA` `0%–100%`, `NIM` `0%–25%`, `Cost-to-Income` `0%–150%`, `CASA Deposits <= Total Deposits`, `Total Assets > 0`, `Revenue >= 0`, non-negative deposit/IEA/debt stocks), persisted statement-availability primary-scope selection (`PO-DEC-14`–`PO-DEC-16`: `NOT_DETECTED -> COMPANY`, `DETECTED -> GROUP`, `INDETERMINATE -> GROUP` fail-closed, `NULL -> GROUP` fail-closed human review), independent `BALANCE_SHEET` / `INCOME_STMT` / `CASH_FLOW` evidence, cross-statement scope consistency, and live `OPEN` extraction-failure metadata/ownership checks (including `BANK` Cash Flow), `100%` provenance & primary-scope catalog coverage checks, deterministic `OPEN` `INGESTION_EXCEPTION` logging with 1-based physical `pdf_page_index` vs. `printed_page_label` provenance, and `EXTRACTED → VERIFICATION_REQUIRED` transition. |

## Approved Stage 3–6 Configuration & Safeguards (`T-006`..`T-008`)

* **Per-PDF Timeout:** `900` seconds (`15` minutes); timeouts or unrecoverable parser errors purge partial cache output, log `PARSER_ERROR` in `INGESTION_EXCEPTION`, and transition `PROCESSING → REJECTED`.
* **OCR Routing:** Runs **exclusively** on 1-based pages recorded as `SCANNED_PAGE` by `T-005`; uses `ocrmac` (`Vision.framework`) first on macOS and falls back to `RapidOCR` (`onnxruntime`).
* **Deterministic Cache:** Stored under git-ignored `data/cache/parsed/<file_sha256>/` (`manifest.json`, `document.json`, `document.md`) with pinned package versions (`docling`, `docling-core`, `pdfplumber`, `pypdfium2`, `rapidocr`, `onnxruntime`, `ocrmac`), canonical config fingerprint, and SHA-256 artifact digest verification.
* **Zero Guessing & `M-01` Multi-Number Guard (`T-007`):** Collapsed multi-number cells (e.g., `"5,394,658 7,261,728"`), malformed numeric cells, ambiguous column scopes, conflicting unit scales, and ambiguous printed page labels never produce guessed `FINANCIAL_FACT` rows; they create `OPEN` `INGESTION_EXCEPTION` records with raw text and 1-based page provenance.
* **Non-Destructive Restatement Lineage (`DI-004`, `G.1`, `G.4`):** Prior `FINANCIAL_FACT` rows are never overwritten or deleted. Comparative restatements insert new `RESTATED` rows with `supersedes_fact_id` set, promoting `is_authoritative = true` immediately for unpublished superseded reports and deferring authority promotion until Stage 9 when the superseded report is already `PUBLISHED`, while respecting a `0.5 LKR_MN` display-rounding tolerance across different printed scales unless explicitly marked `Restated`, `Reclassified`, or `Adjusted`.
* **Stage 6 Accounting & Provenance Gate (`T-008`, `PO-DEC-01`–`PO-DEC-16`):** Never overwrites, deletes, or silently repairs `REPORTED` facts, never infers primary reporting scope from the mere presence of `REPORTED` facts, and never converts missing, quarantined, or lineage-invalid equation components into an assumed pass. Stage 6 enforces direct `supersedes_fact_id == auth_fact.fact_id` identity and three-way `period_end_date` equality on deferred `RESTATED` facts (`PO-DEC-13`), selects primary reporting scope strictly from persisted `AnnualReport.group_statement_availability` (`PO-DEC-14`–`PO-DEC-16`), validates persisted statement-level evidence and live `OPEN` extraction-failure linkage/ownership across `BALANCE_SHEET`, `INCOME_STMT`, and `CASH_FLOW` (ignoring human-resolved `RESOLVED` / `ACCEPTED_UNAVAILABLE` records and non-catalogue `ROW`/`CELL` exceptions while catching `BANK` Cash Flow table-level failures), and transitions `EXTRACTED → VERIFICATION_REQUIRED` with `OPEN` `INGESTION_EXCEPTION` records halting progression until Stage 7 human review.

## CLI Subcommands

```bash
# 1. Stage 1-2: Ingest & validate a single annual report PDF
uv run cse-fia-ingest ingest \
  --ticker ACL \
  --fiscal-year 2025 \
  --period-end-date 2025-03-31 \
  --report-title "ACL Cables PLC Annual Report 2024/25" \
  --pdf-path data/raw/annual_reports/batch1/ACL/ACL_Cables_AR_2024_25.pdf \
  --official-source-url "https://acl.lk/front_img/1756729434ACL_Cables_AR_2024_25_compressed.pdf" \
  --json

# 2. Stage 1-2: Ingest all reports from a manifest sequentially (1 PDF at a time)
uv run cse-fia-ingest ingest-manifest \
  --manifest docs/acquisition/T-002-batch1/sources.json \
  --json

# 3. Stage 3-4: Extract prose, tables, OCR & page map for one PROCESSING report
uv run cse-fia-ingest extract \
  --report-id ACL_AR_2025_V1 \
  --timeout-seconds 900 \
  --cache-dir data/cache/parsed \
  --json

# 4. Stage 3-4: Sequentially extract all eligible PROCESSING reports (1 PDF at a time)
uv run cse-fia-ingest extract-pending \
  --ticker ACL \
  --limit 1 \
  --json

# 5. Stage 5: Normalize extracted financial tables & resolve restatements for one report
uv run cse-fia-ingest normalize \
  --report-id ACL_AR_2025_V1 \
  --cache-dir data/cache/parsed \
  --json

# 6. Stage 5: Sequentially normalize all eligible PROCESSING reports chronologically
uv run cse-fia-ingest normalize-pending \
  --ticker ACL \
  --json

# 7. Stage 6: Run automated accounting equation, ratio-bound & provenance checks on one report
uv run cse-fia-ingest validate \
  --report-id ACL_AR_2025_V1 \
  --json

# 8. Stage 6: Sequentially validate all eligible EXTRACTED reports chronologically
uv run cse-fia-ingest validate-pending \
  --ticker ACL \
  --json

# 9. Inspect report lifecycle states and open INGESTION_EXCEPTION counts
uv run cse-fia-ingest status --json
```

## Exit Codes

* `0` — All processed reports completed their stage transition (`PROCESSING` in Stages 1–2; `EXTRACTED_TO_CACHE` / `CACHE_HIT` in Stages 3–4; `EXTRACTED` in Stage 5; `VERIFICATION_REQUIRED` in Stage 6).
* `2` — One or more reports transitioned to `REJECTED` (duplicate SHA-256, corrupt/encrypted PDF, timeout, or unrecoverable extraction failure).
* `1` — Invalid CLI flags, illegal lifecycle state transition, or missing configuration/file error.
