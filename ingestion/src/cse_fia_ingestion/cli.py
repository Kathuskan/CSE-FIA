"""Offline MacBook Air M3 CLI for CSE-FIA Stage 1-6 ingestion & validation (T-005..T-008).

Subcommands:
  * ``ingest``            — Ingest & validate a single official annual-report PDF (Stages 1-2).
  * ``ingest-manifest``   — Sequentially ingest all PDFs in a JSON manifest (1 PDF at a time).
  * ``extract``           — Run Stage 3-4 extraction & page mapping on one ``PROCESSING`` report.
  * ``extract-pending``   — Sequentially extract eligible ``PROCESSING`` reports (1 PDF at a time).
  * ``normalize``         — Run Stage 5 CSE normalization & restatement resolution on one report.
  * ``normalize-pending`` — Sequentially normalize eligible ``PROCESSING`` reports chronologically.
  * ``validate``          — Run Stage 6 accounting equation & provenance checks on one report.
  * ``validate-pending``  — Sequentially validate eligible ``EXTRACTED`` reports chronologically.
  * ``status``            — Inspect ``ANNUAL_REPORT`` lifecycle states and open exceptions.

Exit codes:
  * ``0`` — Command succeeded (no rejected reports).
  * ``2`` — One or more PDFs were rejected (duplicate SHA-256, corrupt, encrypted, or timeout).
  * ``1`` — Invalid CLI invocation or missing file/configuration error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from cse_fia.db import (
    AnnualReport,
    ExceptionResolutionStatus,
    IngestionException,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia_ingestion.extraction_cache import DEFAULT_PARSE_CACHE_ROOT
from cse_fia_ingestion.pdf_validator import SCANNED_PAGE_CHAR_THRESHOLD
from cse_fia_ingestion.stage1_2 import (
    IngestionError,
    IngestionOutcome,
    IngestionRunResult,
    PdfIngestionRequest,
    ingest_and_validate_pdf,
    ingest_manifest_sequentially,
)
from cse_fia_ingestion.stage3_4 import (
    DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
    Stage34Outcome,
    Stage34RunResult,
    extract_processing_report,
    extract_processing_reports_sequentially,
)
from cse_fia_ingestion.stage5 import (
    Stage5RunResult,
    normalize_extracted_report,
    normalize_pending_reports_sequentially,
)
from cse_fia_ingestion.stage6 import (
    Stage6Outcome,
    Stage6RunResult,
    validate_extracted_report,
    validate_extracted_reports_sequentially,
)

DEFAULT_DATABASE_URL = "sqlite:///./data/cse_fia.db"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REJECTED = 2


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        db_file = url.database or ""
        if db_file and db_file != ":memory:" and not db_file.startswith("file:"):
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)


def _format_run_line(res: IngestionRunResult) -> str:
    detail = f" reason={res.failure_code}" if res.failure_code else ""
    dup = f" dup_of={res.duplicate_of_report_id}" if res.duplicate_of_report_id else ""
    return (
        f"[{res.outcome.value}] report_id={res.report_id} ticker={res.ticker} "
        f"fy={res.fiscal_year} v={res.report_version} state={res.lifecycle_state} "
        f"pages={res.page_count} scanned_pages={res.scanned_page_count} "
        f"sha256={res.file_sha256[:12]}{dup}{detail}"
    )


def _format_extract_line(res: Stage34RunResult) -> str:
    detail = f" reason={res.failure_code}" if res.failure_code else ""
    return (
        f"[{res.outcome.value}] report_id={res.report_id} ticker={res.ticker} "
        f"fy={res.fiscal_year} state={res.lifecycle_state} cache={res.cache_status} "
        f"pages={res.page_count} prose={res.prose_segment_count} tables={res.table_count} "
        f"fallback_tables={res.fallback_table_count} ocr_pages={res.ocr_targeted_page_count} "
        f"elapsed={res.elapsed_seconds}s{detail}"
    )


def _format_normalize_line(res: Stage5RunResult) -> str:
    return (
        f"[{res.outcome.value}] report_id={res.report_id} ticker={res.ticker} "
        f"fy={res.fiscal_year} state={res.lifecycle_state} "
        f"reported={res.reported_facts_inserted} comp_orig={res.comparative_originals_inserted} "
        f"restated_promoted={res.restated_facts_promoted} "
        f"restated_deferred={res.restated_facts_deferred} "
        f"parity_skipped={res.comparative_parity_skipped} "
        f"unavailable={res.unavailable_facts_inserted} "
        f"exceptions={len(res.new_exception_ids)} elapsed={res.elapsed_seconds}s"
    )


def _format_validate_line(res: Stage6RunResult) -> str:
    return (
        f"[{res.outcome.value}] report_id={res.report_id} ticker={res.ticker} "
        f"fy={res.fiscal_year} state={res.lifecycle_state} "
        f"passed={res.passed_check_count} failed={res.failed_check_count} "
        f"incomplete={res.incomplete_check_count} "
        f"new_exceptions={len(res.new_exception_ids)} "
        f"total_open_exceptions={res.total_open_exception_count} "
        f"elapsed={res.elapsed_seconds}s"
    )


def _parse_page_range_arg(raw: str | None) -> tuple[int, int] | None:
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    sep = ":" if ":" in text else ("-" if "-" in text else None)
    if sep is None:
        if not text.isdigit():
            raise ValueError(f"Invalid --page-range '{raw}'; expected START:END (1-based).")
        val = int(text)
        if val < 1:
            raise ValueError("--page-range values must be >= 1.")
        return (val, val)
    parts = text.split(sep, 1)
    if not (parts[0].strip().isdigit() and parts[1].strip().isdigit()):
        raise ValueError(f"Invalid --page-range '{raw}'; expected START:END (1-based).")
    start_p, end_p = int(parts[0].strip()), int(parts[1].strip())
    if start_p < 1 or end_p < start_p:
        raise ValueError(f"Invalid 1-based --page-range '{raw}'; require 1 <= START <= END.")
    return (start_p, end_p)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cse-fia-ingest",
        description=(
            "CSE-FIA offline Stage 1-6 PDF ingestion, extraction, normalization & validation CLI."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- Subcommand: ingest --------------------------------------------------
    p_ingest = subparsers.add_parser(
        "ingest", help="Ingest and validate a single annual-report PDF (Stages 1-2)."
    )
    p_ingest.add_argument("--ticker", required=True, help="Curated CSE ticker (e.g., COMB).")
    p_ingest.add_argument("--fiscal-year", type=int, required=True, help="Closing fiscal year.")
    p_ingest.add_argument(
        "--period-end-date",
        required=True,
        help="Exact fiscal period close date YYYY-MM-DD (e.g., 2024-12-31 or 2025-03-31).",
    )
    p_ingest.add_argument("--report-title", required=True, help="Official annual report title.")
    p_ingest.add_argument("--pdf-path", type=Path, required=True, help="Local path to PDF file.")
    p_ingest.add_argument(
        "--official-source-url",
        required=True,
        help="Public CSE or company Investor Relations source URL.",
    )
    p_ingest.add_argument("--report-id", default=None, help="Optional explicit report_id.")
    p_ingest.add_argument(
        "--publication-date",
        default=None,
        help="Optional publication date YYYY-MM-DD.",
    )
    p_ingest.add_argument(
        "--report-version",
        type=int,
        default=None,
        help="Optional explicit report_version (defaults to next sequential version).",
    )
    p_ingest.add_argument(
        "--scan-threshold",
        type=int,
        default=SCANNED_PAGE_CHAR_THRESHOLD,
        help=f"Extractable chars/page threshold (default: {SCANNED_PAGE_CHAR_THRESHOLD}).",
    )
    p_ingest.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_ingest.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    # --- Subcommand: ingest-manifest -----------------------------------------
    p_manifest = subparsers.add_parser(
        "ingest-manifest",
        help="Sequentially ingest all reports from a JSON manifest (1 PDF at a time).",
    )
    p_manifest.add_argument(
        "--manifest",
        type=Path,
        required=True,
        help="Path to T-002 sources.json or manifest.json.",
    )
    p_manifest.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="Base directory for resolving relative local_path entries.",
    )
    p_manifest.add_argument(
        "--scan-threshold",
        type=int,
        default=SCANNED_PAGE_CHAR_THRESHOLD,
        help=f"Extractable chars/page threshold (default: {SCANNED_PAGE_CHAR_THRESHOLD}).",
    )
    p_manifest.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_manifest.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON output."
    )

    # --- Subcommand: extract -------------------------------------------------
    p_extract = subparsers.add_parser(
        "extract",
        help="Run Stage 3-4 Docling + pdfplumber extraction & page mapping on one report.",
    )
    p_extract.add_argument(
        "--report-id",
        required=True,
        help="Target AnnualReport.report_id in lifecycle_state='PROCESSING'.",
    )
    p_extract.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_PARSE_CACHE_ROOT,
        help=f"Parsed-document cache root (default: {DEFAULT_PARSE_CACHE_ROOT}).",
    )
    p_extract.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
        help=(
            f"Per-PDF extraction timeout in seconds (default: {DEFAULT_DOCUMENT_TIMEOUT_SECONDS})."
        ),
    )
    p_extract.add_argument(
        "--page-range",
        default=None,
        help="Optional 1-based inclusive START:END page window (e.g., 1:20).",
    )
    p_extract.add_argument(
        "--force",
        action="store_true",
        help="Bypass existing cached artifact and force fresh re-extraction.",
    )
    p_extract.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_extract.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    # --- Subcommand: extract-pending -----------------------------------------
    p_pending = subparsers.add_parser(
        "extract-pending",
        help="Sequentially run Stage 3-4 extraction on PROCESSING reports (1 PDF at a time).",
    )
    p_pending.add_argument(
        "--ticker",
        default=None,
        help="Optional ticker filter (e.g., ACL, COMB).",
    )
    p_pending.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of PROCESSING reports to extract in this run.",
    )
    p_pending.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_PARSE_CACHE_ROOT,
        help=f"Parsed-document cache root (default: {DEFAULT_PARSE_CACHE_ROOT}).",
    )
    p_pending.add_argument(
        "--timeout-seconds",
        type=int,
        default=DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
        help=(
            f"Per-PDF extraction timeout in seconds (default: {DEFAULT_DOCUMENT_TIMEOUT_SECONDS})."
        ),
    )
    p_pending.add_argument(
        "--force",
        action="store_true",
        help="Bypass existing cached artifacts and force fresh re-extraction.",
    )
    p_pending.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_pending.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    # --- Subcommand: normalize -----------------------------------------------
    p_norm = subparsers.add_parser(
        "normalize",
        help="Run Stage 5 CSE financial normalization & restatement resolution on one report.",
    )
    p_norm.add_argument(
        "--report-id",
        required=True,
        help=(
            "Target AnnualReport.report_id in lifecycle_state='PROCESSING' "
            "(or 'EXTRACTED' with --force)."
        ),
    )
    p_norm.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_PARSE_CACHE_ROOT,
        help=f"Parsed-document cache root (default: {DEFAULT_PARSE_CACHE_ROOT}).",
    )
    p_norm.add_argument(
        "--force",
        action="store_true",
        help="Safely re-normalize an unpublished EXTRACTED report.",
    )
    p_norm.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_norm.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    # --- Subcommand: normalize-pending ---------------------------------------
    p_norm_pending = subparsers.add_parser(
        "normalize-pending",
        help="Sequentially run Stage 5 normalization on PROCESSING reports chronologically.",
    )
    p_norm_pending.add_argument(
        "--ticker",
        default=None,
        help="Optional ticker filter (e.g., ACL, COMB).",
    )
    p_norm_pending.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of reports to normalize in this run.",
    )
    p_norm_pending.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_PARSE_CACHE_ROOT,
        help=f"Parsed-document cache root (default: {DEFAULT_PARSE_CACHE_ROOT}).",
    )
    p_norm_pending.add_argument(
        "--force",
        action="store_true",
        help="Include unpublished EXTRACTED reports for re-normalization.",
    )
    p_norm_pending.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_norm_pending.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON output."
    )

    # --- Subcommand: validate ------------------------------------------------
    p_val = subparsers.add_parser(
        "validate",
        help="Run Stage 6 automated accounting equation & provenance checks on one report.",
    )
    p_val.add_argument(
        "--report-id",
        required=True,
        help=(
            "Target AnnualReport.report_id in lifecycle_state='EXTRACTED' "
            "(or 'VERIFICATION_REQUIRED' with --force)."
        ),
    )
    p_val.add_argument(
        "--force",
        action="store_true",
        help="Safely re-run Stage 6 checks on a VERIFICATION_REQUIRED report.",
    )
    p_val.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_val.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    # --- Subcommand: validate-pending ----------------------------------------
    p_val_pending = subparsers.add_parser(
        "validate-pending",
        help="Sequentially run Stage 6 accounting validation on EXTRACTED reports chronologically.",
    )
    p_val_pending.add_argument(
        "--ticker",
        default=None,
        help="Optional ticker filter (e.g., ACL, COMB).",
    )
    p_val_pending.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of reports to validate in this run.",
    )
    p_val_pending.add_argument(
        "--force",
        action="store_true",
        help="Include VERIFICATION_REQUIRED reports for re-validation.",
    )
    p_val_pending.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_val_pending.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON output."
    )

    # --- Subcommand: status --------------------------------------------------
    p_status = subparsers.add_parser(
        "status", help="Show ingested reports, lifecycle states, and open exceptions."
    )
    p_status.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL,
        help="Target SQLAlchemy DATABASE_URL.",
    )
    p_status.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")

    return parser


def _cmd_ingest(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    pub_date = date.fromisoformat(args.publication_date) if args.publication_date else None
    req = PdfIngestionRequest(
        report_id=args.report_id,
        ticker=args.ticker,
        fiscal_year=args.fiscal_year,
        period_end_date=date.fromisoformat(args.period_end_date),
        report_publication_date=pub_date,
        report_title=args.report_title,
        report_version=args.report_version,
        pdf_path=args.pdf_path,
        official_source_url=args.official_source_url,
    )

    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            result = ingest_and_validate_pdf(
                session,
                req,
                min_chars_per_page=args.scan_threshold,
                ensure_seeded=True,
            )
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(_format_run_line(result))

    return EXIT_OK if result.outcome == IngestionOutcome.PROCESSING else EXIT_REJECTED


def _cmd_ingest_manifest(args: argparse.Namespace) -> int:
    if not args.manifest.is_file():
        raise FileNotFoundError(f"Manifest file not found: {args.manifest}")

    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            results = ingest_manifest_sequentially(
                session,
                args.manifest,
                repo_root=args.repo_root,
                min_chars_per_page=args.scan_threshold,
            )
    finally:
        engine.dispose()

    processing_count = sum(1 for r in results if r.outcome == IngestionOutcome.PROCESSING)
    rejected_count = len(results) - processing_count

    if args.json:
        payload: dict[str, Any] = {
            "total": len(results),
            "processing": processing_count,
            "rejected": rejected_count,
            "results": [r.to_dict() for r in results],
        }
        print(json.dumps(payload, indent=2))
    else:
        for res in results:
            print(_format_run_line(res))
        print(
            f"Summary: total={len(results)} processing={processing_count} rejected={rejected_count}"
        )

    return EXIT_OK if rejected_count == 0 else EXIT_REJECTED


def _cmd_extract(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    page_range = _parse_page_range_arg(args.page_range)

    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            result = extract_processing_report(
                session,
                args.report_id,
                cache_root=args.cache_dir,
                timeout_seconds=args.timeout_seconds,
                force_reextract=bool(args.force),
                page_range=page_range,
            )
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(_format_extract_line(result))

    return EXIT_REJECTED if result.outcome == Stage34Outcome.REJECTED else EXIT_OK


def _cmd_extract_pending(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)

    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            results = extract_processing_reports_sequentially(
                session,
                ticker=args.ticker,
                limit=args.limit,
                cache_root=args.cache_dir,
                timeout_seconds=args.timeout_seconds,
                force_reextract=bool(args.force),
            )
    finally:
        engine.dispose()

    rejected_count = sum(1 for r in results if r.outcome == Stage34Outcome.REJECTED)
    extracted_count = len(results) - rejected_count

    if args.json:
        payload: dict[str, Any] = {
            "total": len(results),
            "succeeded": extracted_count,
            "rejected": rejected_count,
            "results": [r.to_dict() for r in results],
        }
        print(json.dumps(payload, indent=2))
    else:
        for res in results:
            print(_format_extract_line(res))
        print(
            f"Summary: total={len(results)} succeeded={extracted_count} rejected={rejected_count}"
        )

    return EXIT_OK if rejected_count == 0 else EXIT_REJECTED


def _cmd_normalize(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            result = normalize_extracted_report(
                session,
                args.report_id,
                cache_root=args.cache_dir,
                force_renormalize=bool(args.force),
            )
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(_format_normalize_line(result))
    return EXIT_OK


def _cmd_normalize_pending(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            results = normalize_pending_reports_sequentially(
                session,
                ticker=args.ticker,
                limit=args.limit,
                cache_root=args.cache_dir,
                force_renormalize=bool(args.force),
            )
    finally:
        engine.dispose()

    if args.json:
        payload: dict[str, Any] = {
            "total": len(results),
            "normalized": len(results),
            "results": [r.to_dict() for r in results],
        }
        print(json.dumps(payload, indent=2))
    else:
        for res in results:
            print(_format_normalize_line(res))
        print(f"Summary: total={len(results)} normalized={len(results)}")
    return EXIT_OK


def _cmd_validate(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            result = validate_extracted_report(
                session,
                args.report_id,
                force_revalidate=bool(args.force),
            )
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(_format_validate_line(result))
    return EXIT_OK


def _cmd_validate_pending(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            results = validate_extracted_reports_sequentially(
                session,
                ticker=args.ticker,
                limit=args.limit,
                force_revalidate=bool(args.force),
            )
    finally:
        engine.dispose()

    clean_count = sum(1 for r in results if r.outcome == Stage6Outcome.PASSED_CLEAN)
    halted_count = len(results) - clean_count

    if args.json:
        payload: dict[str, Any] = {
            "total": len(results),
            "passed_clean": clean_count,
            "halted_with_exceptions": halted_count,
            "results": [r.to_dict() for r in results],
        }
        print(json.dumps(payload, indent=2))
    else:
        for res in results:
            print(_format_validate_line(res))
        print(
            f"Summary: total={len(results)} passed_clean={clean_count} "
            f"halted_with_exceptions={halted_count}"
        )
    return EXIT_OK


def _cmd_status(args: argparse.Namespace) -> int:
    _ensure_sqlite_parent_dir(args.database_url)
    engine = create_write_engine(args.database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            reports = session.scalars(
                select(AnnualReport).order_by(
                    AnnualReport.ticker, AnnualReport.fiscal_year, AnnualReport.report_version
                )
            ).all()
            open_counts = dict(
                session.execute(
                    select(IngestionException.report_id, func.count())
                    .where(
                        IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value
                    )
                    .group_by(IngestionException.report_id)
                ).all()
            )
            rows = [
                {
                    "report_id": r.report_id,
                    "ticker": r.ticker,
                    "fiscal_year": r.fiscal_year,
                    "report_version": r.report_version,
                    "lifecycle_state": r.lifecycle_state,
                    "open_exceptions": int(open_counts.get(r.report_id, 0)),
                    "file_sha256": r.file_sha256,
                }
                for r in reports
            ]
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps({"reports": rows}, indent=2))
    else:
        for row in rows:
            sha_short = str(row["file_sha256"] or "")[:12]
            print(
                f"{row['report_id']:22} ticker={row['ticker']:4} fy={row['fiscal_year']} "
                f"v={row['report_version']} state={row['lifecycle_state']:21} "
                f"open_exceptions={row['open_exceptions']:3} sha256={sha_short}"
            )
        print(f"Total reports: {len(rows)}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not str(args.database_url).strip():
        parser.error("--database-url must not be empty.")

    try:
        if args.command == "ingest":
            return _cmd_ingest(args)
        if args.command == "ingest-manifest":
            return _cmd_ingest_manifest(args)
        if args.command == "extract":
            return _cmd_extract(args)
        if args.command == "extract-pending":
            return _cmd_extract_pending(args)
        if args.command == "normalize":
            return _cmd_normalize(args)
        if args.command == "normalize-pending":
            return _cmd_normalize_pending(args)
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "validate-pending":
            return _cmd_validate_pending(args)
        if args.command == "status":
            return _cmd_status(args)
    except (FileNotFoundError, IngestionError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
