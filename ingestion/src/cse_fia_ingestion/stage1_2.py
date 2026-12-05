"""Stage 1 & Stage 2 offline PDF ingestion pipeline (T-005, AR-09, DI-008).

Implements the first two stages of the 9-stage CSE-FIA offline ingestion state machine
(``docs/04-ingestion/ingestion-workflow.md``, ``docs/04-ingestion/pdf-processing.md``):

  * **Stage 1 — Document Ingestion (``[*] -> STAGED``):**
    Computes streaming ``file_sha256``, enforces SHA-256 duplicate detection
    (logging a ``DUPLICATE`` ``INGESTION_EXCEPTION`` and rejecting duplicate binaries
    safely without mutating existing reports), resolves ``report_version``, and
    persists ``ANNUAL_REPORT`` in ``lifecycle_state = 'STAGED'``.

  * **Stage 2 — Document Validation & Scan Detection (``STAGED -> PROCESSING | REJECTED``):**
    Validates PDF magic header, page tree readability, and non-encrypted open access.
    Corrupt, empty, non-PDF, zero-page, or password-encrypted files transition
    ``STAGED -> REJECTED`` with an ``OPEN`` ``PARSER_ERROR`` exception.
    Valid PDFs transition ``STAGED -> PROCESSING`` while every page with strictly
    fewer than ``50`` extractable characters is logged to ``INGESTION_EXCEPTION``
    with ``exception_type = 'SCANNED_PAGE'`` and ``resolution_status = 'OPEN'``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cse_fia.db.enums import (
    ExceptionResolutionStatus,
    ExceptionType,
    ReportLifecycleState,
)
from cse_fia.db.models import AnnualReport, Company, IngestionException
from cse_fia.seeds import seed_reference_data
from cse_fia_ingestion.pdf_validator import (
    SCANNED_PAGE_CHAR_THRESHOLD,
    PdfFailureCode,
    compute_file_sha256,
    inspect_pdf_integrity_and_density,
)


class IngestionError(RuntimeError):
    """Base domain error for offline PDF ingestion."""


class InvalidLifecycleTransitionError(IngestionError):
    """Raised when attempting an illegal ``AnnualReport`` lifecycle transition."""


class IngestionOutcome(StrEnum):
    """Terminal Stage 1-2 outcome for a single ingestion invocation."""

    PROCESSING = "PROCESSING"
    REJECTED = "REJECTED"
    DUPLICATE_REJECTED = "DUPLICATE_REJECTED"


@dataclass(frozen=True, slots=True)
class PdfIngestionRequest:
    """Parameters describing one official annual report PDF to ingest."""

    ticker: str
    fiscal_year: int
    period_end_date: date
    report_title: str
    pdf_path: Path
    official_source_url: str
    report_id: str | None = None
    report_publication_date: date | None = None
    report_version: int | None = None


@dataclass(frozen=True, slots=True)
class Stage1Result:
    """Result of Stage 1 (acquisition registration & SHA-256 deduplication)."""

    staged: bool
    report_id: str
    ticker: str
    fiscal_year: int
    report_version: int
    file_sha256: str
    lifecycle_state: str
    duplicate_of_report_id: str | None = None
    duplicate_exception_id: str | None = None


@dataclass(frozen=True, slots=True)
class Stage2Result:
    """Result of Stage 2 (PDF validity, encryption check & scan detection)."""

    report_id: str
    previous_state: str
    lifecycle_state: str
    page_count: int
    total_extractable_chars: int
    scanned_page_indices: tuple[int, ...]
    exception_ids: tuple[str, ...]
    failure_code: PdfFailureCode | None = None
    failure_detail: str | None = None


@dataclass(frozen=True, slots=True)
class IngestionRunResult:
    """Combined Stage 1 + Stage 2 outcome returned by ``ingest_and_validate_pdf``."""

    outcome: IngestionOutcome
    report_id: str
    ticker: str
    fiscal_year: int
    report_version: int
    file_sha256: str
    lifecycle_state: str
    page_count: int
    scanned_page_count: int
    scanned_page_indices: tuple[int, ...]
    exception_ids: tuple[str, ...]
    duplicate_of_report_id: str | None = None
    failure_code: str | None = None
    failure_detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["scanned_page_indices"] = list(self.scanned_page_indices)
        payload["exception_ids"] = list(self.exception_ids)
        return payload


def _next_duplicate_exception_id(session: Session, existing_report_id: str) -> str:
    prefix = f"EXC_{existing_report_id}_DUP_"
    existing_count = (
        session.scalar(
            select(func.count())
            .select_from(IngestionException)
            .where(IngestionException.exception_id.like(f"{prefix}%"))
        )
        or 0
    )
    return f"{prefix}{existing_count + 1:03d}"


def _resolve_report_version(
    session: Session,
    ticker: str,
    fiscal_year: int,
    requested_version: int | None,
) -> int:
    if requested_version is not None:
        if requested_version < 1:
            raise ValueError("report_version must be >= 1")
        conflict = session.scalar(
            select(AnnualReport).where(
                AnnualReport.ticker == ticker,
                AnnualReport.fiscal_year == fiscal_year,
                AnnualReport.report_version == requested_version,
            )
        )
        if conflict is not None:
            raise IngestionError(
                f"AnnualReport ({ticker}, FY {fiscal_year}, v{requested_version}) "
                f"already exists as '{conflict.report_id}'; omit --report-version or "
                "increment version to re-ingest an updated PDF."
            )
        return requested_version

    max_ver = session.scalar(
        select(func.max(AnnualReport.report_version)).where(
            AnnualReport.ticker == ticker,
            AnnualReport.fiscal_year == fiscal_year,
        )
    )
    return 1 if max_ver is None else int(max_ver) + 1


def _build_report_id(
    ticker: str, fiscal_year: int, report_version: int, explicit_id: str | None
) -> str:
    if explicit_id is not None and explicit_id.strip():
        base_id = explicit_id.strip()
        if report_version > 1 and not base_id.upper().endswith(f"_V{report_version}"):
            return f"{base_id}_V{report_version}"
        return base_id
    return f"{ticker}_AR_{fiscal_year}_V{report_version}"


def stage_document_ingestion(session: Session, request: PdfIngestionRequest) -> Stage1Result:
    """Execute Stage 1: SHA-256 deduplication check and ``STAGED`` registration."""
    if not request.pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {request.pdf_path}")

    source_url = request.official_source_url.strip()
    if not source_url:
        raise ValueError("official_source_url must be a non-empty public CSE or IR URL.")

    report_title = request.report_title.strip()
    if not report_title:
        raise ValueError("report_title must not be empty.")

    ticker = request.ticker.strip().upper()
    company = session.get(Company, ticker)
    if company is None:
        raise IngestionError(
            f"Unknown company ticker '{ticker}'. Seed curated company catalog first."
        )

    file_sha256 = compute_file_sha256(request.pdf_path)

    # SHA-256 duplicate check across all previously registered reports
    existing_by_sha = session.scalar(
        select(AnnualReport).where(AnnualReport.file_sha256 == file_sha256)
    )
    if existing_by_sha is not None:
        dup_exc_id = _next_duplicate_exception_id(session, existing_by_sha.report_id)
        session.add(
            IngestionException(
                exception_id=dup_exc_id,
                report_id=existing_by_sha.report_id,
                pdf_page_index=None,
                exception_type=ExceptionType.DUPLICATE.value,
                details=(
                    f"Duplicate PDF binary rejected (SHA-256 {file_sha256[:16]}... "
                    f"matches existing report '{existing_by_sha.report_id}' for "
                    f"{existing_by_sha.ticker} FY {existing_by_sha.fiscal_year}; "
                    f"submitted path='{request.pdf_path.name}', "
                    f"submitted ticker='{ticker}', FY={request.fiscal_year})."
                ),
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )
        session.commit()
        return Stage1Result(
            staged=False,
            report_id=existing_by_sha.report_id,
            ticker=existing_by_sha.ticker,
            fiscal_year=existing_by_sha.fiscal_year,
            report_version=existing_by_sha.report_version,
            file_sha256=file_sha256,
            lifecycle_state=existing_by_sha.lifecycle_state,
            duplicate_of_report_id=existing_by_sha.report_id,
            duplicate_exception_id=dup_exc_id,
        )

    version = _resolve_report_version(session, ticker, request.fiscal_year, request.report_version)
    report_id = _build_report_id(ticker, request.fiscal_year, version, request.report_id)
    if session.get(AnnualReport, report_id) is not None:
        raise IngestionError(f"AnnualReport with report_id='{report_id}' already exists.")

    report = AnnualReport(
        report_id=report_id,
        ticker=ticker,
        fiscal_year=request.fiscal_year,
        period_end_date=request.period_end_date,
        report_publication_date=request.report_publication_date,
        report_title=report_title,
        report_version=version,
        internal_pdf_path=str(request.pdf_path),
        official_source_url=source_url,
        file_sha256=file_sha256,
        lifecycle_state=ReportLifecycleState.STAGED.value,
        is_missing_year=False,
    )
    session.add(report)
    session.commit()

    return Stage1Result(
        staged=True,
        report_id=report.report_id,
        ticker=report.ticker,
        fiscal_year=report.fiscal_year,
        report_version=report.report_version,
        file_sha256=file_sha256,
        lifecycle_state=report.lifecycle_state,
    )


def validate_staged_document(
    session: Session,
    report_id: str,
    *,
    pdf_path: Path | None = None,
    min_chars_per_page: int = SCANNED_PAGE_CHAR_THRESHOLD,
) -> Stage2Result:
    """Execute Stage 2: ``STAGED -> PROCESSING | REJECTED`` + scan detection."""
    report = session.get(AnnualReport, report_id)
    if report is None:
        raise IngestionError(f"AnnualReport '{report_id}' does not exist.")

    previous_state = report.lifecycle_state
    if previous_state != ReportLifecycleState.STAGED.value:
        raise InvalidLifecycleTransitionError(
            f"Stage 2 validation requires lifecycle_state='STAGED', "
            f"but report '{report_id}' is in '{previous_state}'."
        )

    resolved_path = pdf_path if pdf_path is not None else Path(report.internal_pdf_path or "")
    probe = inspect_pdf_integrity_and_density(
        resolved_path,
        min_chars_per_page=min_chars_per_page,
    )

    if not probe.is_valid:
        failure_code = probe.failure_code or PdfFailureCode.CORRUPT_PDF
        exc_id = f"EXC_{report.report_id}_STAGE2_{failure_code.value}"
        existing_exc = session.get(IngestionException, exc_id)
        detail_msg = f"[{failure_code.value}] {probe.failure_detail}"
        if existing_exc is None:
            session.add(
                IngestionException(
                    exception_id=exc_id,
                    report_id=report.report_id,
                    pdf_page_index=probe.failed_page_index,
                    exception_type=ExceptionType.PARSER_ERROR.value,
                    details=detail_msg,
                    resolution_status=ExceptionResolutionStatus.OPEN.value,
                )
            )
        report.lifecycle_state = ReportLifecycleState.REJECTED.value
        session.commit()

        return Stage2Result(
            report_id=report.report_id,
            previous_state=previous_state,
            lifecycle_state=report.lifecycle_state,
            page_count=probe.page_count,
            total_extractable_chars=probe.total_extractable_chars,
            scanned_page_indices=(),
            exception_ids=(exc_id,),
            failure_code=failure_code,
            failure_detail=probe.failure_detail,
        )

    exception_ids: list[str] = []
    scanned_indices: list[int] = []

    for low_page in probe.low_density_pages:
        exc_id = f"EXC_{report.report_id}_SCAN_P{low_page.pdf_page_index:04d}"
        scanned_indices.append(low_page.pdf_page_index)
        exception_ids.append(exc_id)
        detail = (
            f"Page {low_page.pdf_page_index} contains {low_page.extractable_char_count} "
            f"extractable characters (< {min_chars_per_page} threshold); "
            "flagged for OCR fallback and mandatory human spot-check."
        )
        existing_exc = session.get(IngestionException, exc_id)
        if existing_exc is None:
            session.add(
                IngestionException(
                    exception_id=exc_id,
                    report_id=report.report_id,
                    pdf_page_index=low_page.pdf_page_index,
                    exception_type=ExceptionType.SCANNED_PAGE.value,
                    details=detail,
                    resolution_status=ExceptionResolutionStatus.OPEN.value,
                )
            )

    report.lifecycle_state = ReportLifecycleState.PROCESSING.value
    session.commit()

    return Stage2Result(
        report_id=report.report_id,
        previous_state=previous_state,
        lifecycle_state=report.lifecycle_state,
        page_count=probe.page_count,
        total_extractable_chars=probe.total_extractable_chars,
        scanned_page_indices=tuple(scanned_indices),
        exception_ids=tuple(exception_ids),
    )


def ingest_and_validate_pdf(
    session: Session,
    request: PdfIngestionRequest,
    *,
    min_chars_per_page: int = SCANNED_PAGE_CHAR_THRESHOLD,
    ensure_seeded: bool = True,
) -> IngestionRunResult:
    """Run Stage 1 (``STAGED``) followed immediately by Stage 2 (``PROCESSING`` / ``REJECTED``)."""
    if ensure_seeded:
        seed_reference_data(session, preserve_active_flags=True)

    stage1 = stage_document_ingestion(session, request)
    if not stage1.staged:
        return IngestionRunResult(
            outcome=IngestionOutcome.DUPLICATE_REJECTED,
            report_id=stage1.report_id,
            ticker=stage1.ticker,
            fiscal_year=stage1.fiscal_year,
            report_version=stage1.report_version,
            file_sha256=stage1.file_sha256,
            lifecycle_state=stage1.lifecycle_state,
            page_count=0,
            scanned_page_count=0,
            scanned_page_indices=(),
            exception_ids=(
                (stage1.duplicate_exception_id,) if stage1.duplicate_exception_id else ()
            ),
            duplicate_of_report_id=stage1.duplicate_of_report_id,
            failure_code="DUPLICATE_SHA256",
            failure_detail=(
                f"Duplicate PDF binary matches existing report '{stage1.duplicate_of_report_id}'."
            ),
        )

    stage2 = validate_staged_document(
        session,
        stage1.report_id,
        pdf_path=request.pdf_path,
        min_chars_per_page=min_chars_per_page,
    )
    outcome = (
        IngestionOutcome.PROCESSING
        if stage2.lifecycle_state == ReportLifecycleState.PROCESSING.value
        else IngestionOutcome.REJECTED
    )
    return IngestionRunResult(
        outcome=outcome,
        report_id=stage2.report_id,
        ticker=stage1.ticker,
        fiscal_year=stage1.fiscal_year,
        report_version=stage1.report_version,
        file_sha256=stage1.file_sha256,
        lifecycle_state=stage2.lifecycle_state,
        page_count=stage2.page_count,
        scanned_page_count=len(stage2.scanned_page_indices),
        scanned_page_indices=stage2.scanned_page_indices,
        exception_ids=stage2.exception_ids,
        failure_code=stage2.failure_code.value if stage2.failure_code else None,
        failure_detail=stage2.failure_detail,
    )


def _parse_manifest_fiscal_year(entry: dict[str, Any], period_end: date) -> int:
    raw_fy = str(entry.get("fiscal_year") or entry.get("financial_year") or "").strip()
    if raw_fy.isdigit():
        return int(raw_fy)
    # Split-year CSE convention e.g. "2024/25" ended 2025-03-31 -> closing year 2025
    return period_end.year


def load_requests_from_manifest(
    manifest_path: Path, *, repo_root: Path | None = None
) -> list[PdfIngestionRequest]:
    """Parse sequential ``PdfIngestionRequest`` items from a T-002 JSON manifest."""
    payload = json.loads(manifest_path.read_text())
    entries = payload.get("reports")
    if not isinstance(entries, list):
        raise ValueError(f"Manifest {manifest_path} must contain a top-level 'reports' list.")

    base_dir = repo_root if repo_root is not None else Path.cwd()
    requests: list[PdfIngestionRequest] = []

    for item in entries:
        period_end_str = str(item.get("period_end_date") or item.get("fiscal_year_end")).strip()
        period_end = date.fromisoformat(period_end_str)
        fy_int = _parse_manifest_fiscal_year(item, period_end)

        pub_raw = str(item.get("report_publication_date") or item.get("publication_date") or "")
        pub_date = date.fromisoformat(pub_raw.strip()) if pub_raw.strip() else None

        raw_local = Path(str(item["local_path"]))
        resolved_pdf = raw_local if raw_local.is_absolute() else (base_dir / raw_local)

        requests.append(
            PdfIngestionRequest(
                report_id=str(item["report_id"]).strip() if item.get("report_id") else None,
                ticker=str(item["ticker"]).strip().upper(),
                fiscal_year=fy_int,
                period_end_date=period_end,
                report_publication_date=pub_date,
                report_title=str(item["report_title"]).strip(),
                pdf_path=resolved_pdf,
                official_source_url=str(item["official_source_url"]).strip(),
            )
        )
    return requests


def ingest_manifest_sequentially(
    session: Session,
    manifest_path: Path,
    *,
    repo_root: Path | None = None,
    min_chars_per_page: int = SCANNED_PAGE_CHAR_THRESHOLD,
) -> list[IngestionRunResult]:
    """Sequentially run Stage 1-2 one PDF at a time (MacBook Air M3 safe)."""
    seed_reference_data(session, preserve_active_flags=True)
    requests = load_requests_from_manifest(manifest_path, repo_root=repo_root)
    results: list[IngestionRunResult] = []
    for req in requests:
        result = ingest_and_validate_pdf(
            session,
            req,
            min_chars_per_page=min_chars_per_page,
            ensure_seeded=False,
        )
        results.append(result)
    return results
