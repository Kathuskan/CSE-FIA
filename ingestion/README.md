# CSE-FIA Offline Ingestion & Extraction CLI (`cse-fia-ingest`)

Offline, sequential annual-report ingestion and extraction CLI engineered for **macOS MacBook Air M3** unified-memory constraints (`ADR-003`, `AR-09`, `DI-007`, `DI-008`).

## Implemented Pipeline Stages (`T-005` & `T-006`)

| Stage | Module | Behavior |
| :--- | :--- | :--- |
| **Stage 1 — Document Ingestion** | `stage1_2.py` | Streaming SHA-256 deduplication, `report_version` resolution, and `ANNUAL_REPORT` registration in `STAGED`. |
| **Stage 2 — Validation & Scan Detection** | `pdf_validator.py`, `stage1_2.py` | PDF magic-header, page-tree, and password-encryption checks; flags `< 50` extractable chars/page as `SCANNED_PAGE` in `INGESTION_EXCEPTION`; transitions `STAGED → PROCESSING \| REJECTED`. |
| **Stage 3 — Primary Extraction, Targeted OCR & Page Mapper** | `page_mapper.py`, `ocr_engine.py`, `stage3_4.py` | Sequential 1-PDF-at-a-time Docling extraction (`900s` per-PDF timeout, global OCR disabled), targeted OCR strictly on `T-005` `SCANNED_PAGE` pages (`ocrmac` macOS Vision primary → `RapidOCR`/ONNX fallback), and 1-based physical `pdf_page_index` ↔ `printed_page_label` mapping (Arabic, Roman front matter, unnumbered cover/dividers, non-guessed ambiguities & discontinuities). |
| **Stage 4 — Table Confidence & `pdfplumber` Fallback** | `table_fallback.py`, `extraction_cache.py`, `stage3_4.py` | Exact `Decimal` structural table confidence scoring, selective `pdfplumber` surgical fallback on low-confidence or missed financial-statement grids, `INGESTION_EXCEPTION` logging for ambiguous/unreadable tables, and atomic `data/cache/parsed/<file_sha256>/` persistence. |

## Approved Stage 3–4 Configuration (`T-006`)

* **Per-PDF Timeout:** `900` seconds (`15` minutes); timeouts or unrecoverable parser errors purge partial cache output, log `PARSER_ERROR` in `INGESTION_EXCEPTION`, and transition `PROCESSING → REJECTED`.
* **OCR Routing:** Runs **exclusively** on 1-based pages recorded as `SCANNED_PAGE` by `T-005`; uses `ocrmac` (`Vision.framework`) first on macOS and falls back to `RapidOCR` (`onnxruntime`).
* **Deterministic Cache:** Stored under git-ignored `data/cache/parsed/<file_sha256>/` (`manifest.json`, `document.json`, `document.md`) with pinned package versions (`docling`, `docling-core`, `pdfplumber`, `pypdfium2`, `rapidocr`, `onnxruntime`, `ocrmac`), canonical config fingerprint, and SHA-256 artifact digest verification.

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

# 5. Inspect report lifecycle states and open INGESTION_EXCEPTION counts
uv run cse-fia-ingest status --json
```

## Exit Codes

* `0` — All processed reports succeeded (`PROCESSING` in Stages 1–2; `EXTRACTED_TO_CACHE` / `CACHE_HIT` in Stages 3–4).
* `2` — One or more reports transitioned to `REJECTED` (duplicate SHA-256, corrupt/encrypted PDF, timeout, or unrecoverable extraction failure).
* `1` — Invalid CLI flags, illegal lifecycle state transition, or missing configuration/file error.
