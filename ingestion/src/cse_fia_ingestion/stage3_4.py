"""Stage 3 & Stage 4 offline PDF extraction orchestrator (T-006, ADR-003, DI-007, DI-008).

Executes sequential 1-PDF-at-a-time extraction on ``ANNUAL_REPORT`` rows in
``lifecycle_state = 'PROCESSING'`` within MacBook Air M3 unified memory limits:

  * **Stage 3 - Primary Extraction, Targeted OCR & Page Mapping:**
    - Enforces the Product Owner-approved ``900``-second (15-minute) per-PDF timeout.
    - Checks ``data/cache/parsed/<file_sha256>/`` with deterministic parser and
      configuration version metadata before running heavy parsing.
    - Maps 1-based physical ``pdf_page_index`` values to ``printed_page_label``
      (Arabic, Roman front matter, unnumbered cover/dividers, and non-guessed
      ambiguities/discontinuities).
    - Runs Docling primary extraction with global OCR disabled so digital pages
      are never OCR'd unnecessarily.
    - Runs targeted OCR (`ocrmac` macOS Vision primary -> `RapidOCR`/ONNX fallback)
      strictly on pages flagged ``SCANNED_PAGE`` by Stage 2 (``T-005``).

  * **Stage 4 - Financial-Table Confidence & ``pdfplumber`` Surgical Fallback:**
    - Scores structural confidence (exact ``Decimal``) on every extracted table.
    - Invokes ``pdfplumber`` selectively on low-confidence tables or missed
      financial-statement grids without inventing, repairing, or inferring values.
    - Logs unreadable/ambiguous tables, OCR failures, and ambiguous page mappings
      to ``INGESTION_EXCEPTION`` as ``OPEN`` records.
    - Transitions ``PROCESSING -> REJECTED`` on timeout or unrecoverable failure
      and purges any incomplete cache artifact so partial output can never be
      mistaken for a successfully processed report.
"""

from __future__ import annotations

import gc
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from cse_fia.db.enums import (
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    ReportLifecycleState,
)
from cse_fia.db.models import AnnualReport, IngestionException
from cse_fia_ingestion.extraction_cache import (
    DEFAULT_PARSE_CACHE_ROOT,
    CacheLookupStatus,
    ExtractionConfigSpec,
    ParsedDocumentArtifact,
    ParsedDocumentCache,
    ParsedPageSummary,
    ProseSegmentArtifact,
    build_runtime_cache_metadata,
)
from cse_fia_ingestion.ocr_engine import (
    DEFAULT_OCR_RENDER_SCALE,
    OcrBackendProtocol,
    OcrEngineName,
    OcrPageResult,
    OcrStatus,
    run_targeted_ocr_on_flagged_pages,
)
from cse_fia_ingestion.page_mapper import (
    DocumentPageMap,
    PageMappingIssueType,
    map_pdf_page_labels,
)
from cse_fia_ingestion.pdf_validator import compute_file_sha256
from cse_fia_ingestion.stage1_2 import IngestionError, InvalidLifecycleTransitionError
from cse_fia_ingestion.table_fallback import (
    DEFAULT_MIN_ACCEPTABLE_CONFIDENCE,
    DEFAULT_TABLE_FALLBACK_THRESHOLD,
    RawExtractedTable,
    resolve_document_tables,
)

DEFAULT_DOCUMENT_TIMEOUT_SECONDS = 900


class ExtractionFailureError(IngestionError):
    """Raised when Stage 3-4 parsing fails unrecoverably."""


class ExtractionTimeoutError(ExtractionFailureError):
    """Raised when per-PDF Stage 3-4 extraction exceeds ``timeout_seconds``."""


class Stage34Outcome(StrEnum):
    """Outcome of a Stage 3-4 extraction run for one ``AnnualReport``."""

    EXTRACTED_TO_CACHE = "EXTRACTED_TO_CACHE"
    CACHE_HIT = "CACHE_HIT"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class RawProseBlock:
    """Raw prose/heading block emitted by the primary Docling parser."""

    pdf_page_index: int
    segment_type: str
    text: str


@dataclass(frozen=True, slots=True)
class DoclingExtractionPayload:
    """Structured output returned by ``DoclingParserProtocol``."""

    prose_blocks: tuple[RawProseBlock, ...]
    tables: tuple[RawExtractedTable, ...]


class DoclingParserProtocol(Protocol):
    """Protocol for primary document extraction (Docling in production or test double)."""

    def extract_pdf(
        self,
        pdf_path: Path,
        *,
        timeout_seconds: float,
        page_range: tuple[int, int] | None = None,
    ) -> DoclingExtractionPayload: ...


@dataclass(frozen=True, slots=True)
class Stage34RunResult:
    """Result summary returned by ``extract_processing_report``."""

    outcome: Stage34Outcome
    report_id: str
    ticker: str
    fiscal_year: int
    file_sha256: str
    lifecycle_state: str
    cache_status: str
    cache_dir: str | None
    page_count: int
    extracted_page_range: tuple[int, int] | None
    prose_segment_count: int
    table_count: int
    fallback_table_count: int
    ambiguous_table_count: int
    ocr_targeted_page_count: int
    ocr_failed_page_count: int
    page_mapping_issue_count: int
    new_exception_ids: tuple[str, ...]
    elapsed_seconds: Decimal
    failure_code: str | None = None
    failure_detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["extracted_page_range"] = (
            list(self.extracted_page_range) if self.extracted_page_range is not None else None
        )
        payload["new_exception_ids"] = list(self.new_exception_ids)
        payload["elapsed_seconds"] = str(self.elapsed_seconds)
        return payload


class _DeadlineGuard:
    """Tracks monotonic per-PDF wall-clock deadline."""

    def __init__(self, timeout_seconds: float) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        self.timeout_seconds = timeout_seconds
        self.started_monotonic = time.monotonic()
        self.deadline_monotonic = self.started_monotonic + timeout_seconds

    def remaining_seconds(self) -> float:
        rem = self.deadline_monotonic - time.monotonic()
        if rem <= 0:
            raise ExtractionTimeoutError(
                f"Per-PDF extraction exceeded {self.timeout_seconds:.1f}s timeout."
            )
        return rem

    def check(self) -> None:
        _ = self.remaining_seconds()

    def elapsed_decimal(self) -> Decimal:
        elapsed = max(0.0, time.monotonic() - self.started_monotonic)
        return Decimal(f"{elapsed:.3f}")


class DoclingPrimaryParser:
    """Sequential Apple Silicon M3-safe Docling PDF parser with global OCR disabled."""

    def __init__(self) -> None:
        self._converter_by_timeout: dict[int, Any] = {}

    def _get_converter(self, timeout_seconds: float) -> Any:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import (
            PdfPipelineOptions,
            TableFormerMode,
            TableStructureOptions,
        )
        from docling.document_converter import DocumentConverter, PdfFormatOption

        bucket = max(1, int(timeout_seconds))
        cached = self._converter_by_timeout.get(bucket)
        if cached is not None:
            return cached

        pipeline_opts = PdfPipelineOptions(
            do_ocr=False,
            do_table_structure=True,
            table_structure_options=TableStructureOptions(mode=TableFormerMode.ACCURATE),
            document_timeout=float(bucket),
            enable_remote_services=False,
            allow_external_plugins=False,
            generate_page_images=False,
            generate_picture_images=False,
            generate_table_images=False,
            layout_batch_size=2,
            table_batch_size=2,
        )
        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_opts),
            }
        )
        self._converter_by_timeout.clear()
        self._converter_by_timeout[bucket] = converter
        return converter

    def extract_pdf(
        self,
        pdf_path: Path,
        *,
        timeout_seconds: float,
        page_range: tuple[int, int] | None = None,
    ) -> DoclingExtractionPayload:
        from docling.datamodel.base_models import ConversionStatus
        from docling_core.types.doc.items.table.table import TableItem
        from docling_core.types.doc.items.text import SectionHeaderItem, TextItem

        converter = self._get_converter(timeout_seconds)

        convert_kwargs: dict[str, Any] = {"raises_on_error": False}
        if page_range is not None:
            convert_kwargs["page_range"] = page_range

        conv_result = converter.convert(pdf_path, **convert_kwargs)

        if conv_result.status == ConversionStatus.PARTIAL_SUCCESS:
            err_msgs = "; ".join(str(e.error_message) for e in (conv_result.errors or []))
            raise ExtractionTimeoutError(
                f"Docling conversion terminated with PARTIAL_SUCCESS (timeout/limit "
                f"{timeout_seconds:.1f}s): {err_msgs or 'incomplete document conversion'}"
            )

        if conv_result.status != ConversionStatus.SUCCESS:
            err_msgs = "; ".join(str(e.error_message) for e in (conv_result.errors or []))
            raise ExtractionFailureError(
                f"Docling conversion failed with status={conv_result.status.value}: "
                f"{err_msgs or 'unrecoverable parser failure'}"
            )

        doc = conv_result.document
        prose_blocks: list[RawProseBlock] = []
        raw_tables: list[RawExtractedTable] = []
        table_counts_by_page: dict[int, int] = {}

        for node, _level in doc.iterate_items():
            if isinstance(node, TableItem):
                if not node.prov:
                    continue
                page_no = int(node.prov[0].page_no)
                table_counts_by_page[page_no] = table_counts_by_page.get(page_no, 0) + 1
                grid_rows: list[tuple[str, ...]] = []
                for cell_row in node.data.grid:
                    cleaned_row = tuple(" ".join(str(cell.text).split()) for cell in cell_row)
                    if any(cleaned_row):
                        grid_rows.append(cleaned_row)
                caption_str = " ".join(node.caption_text(doc).split()) or None
                raw_tables.append(
                    RawExtractedTable(
                        pdf_page_index=page_no,
                        table_index_on_page=table_counts_by_page[page_no],
                        title=caption_str,
                        rows=tuple(grid_rows),
                        extraction_method=ExtractionMethod.DOCLING,
                    )
                )
            elif isinstance(node, (SectionHeaderItem, TextItem)):
                text_val = " ".join(str(node.text).split())
                if not text_val or not node.prov:
                    continue
                page_no = int(node.prov[0].page_no)
                seg_type = (
                    "SECTION_HEADER"
                    if isinstance(node, SectionHeaderItem)
                    else str(getattr(node.label, "value", node.label)).upper()
                )
                prose_blocks.append(
                    RawProseBlock(
                        pdf_page_index=page_no,
                        segment_type=seg_type,
                        text=text_val,
                    )
                )

        return DoclingExtractionPayload(
            prose_blocks=tuple(prose_blocks),
            tables=tuple(raw_tables),
        )


def _run_with_wall_timeout(
    fn: Callable[[], DoclingExtractionPayload],
    timeout_seconds: float,
) -> DoclingExtractionPayload:
    """Execute ``fn`` on a daemon worker thread under a strict wall-clock timeout.

    Using a daemon thread ensures CLI ``sys.exit`` never blocks in Python's
    non-daemon ``ThreadPoolExecutor`` ``atexit`` join handler if a native C++
    call exceeds ``timeout_seconds``.
    """
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["result"] = fn()
        except BaseException as exc:
            box["error"] = exc

    worker = threading.Thread(target=_target, name="cse-fia-docling-worker", daemon=True)
    worker.start()
    worker.join(timeout=timeout_seconds)
    if worker.is_alive():
        raise ExtractionTimeoutError(
            f"Docling primary extraction exceeded {timeout_seconds:.1f}s timeout."
        )
    if "error" in box:
        err = box["error"]
        if isinstance(err, Exception):
            raise err
        raise ExtractionFailureError(f"Parser worker terminated abnormally: {err}")
    result: DoclingExtractionPayload = box["result"]
    return result


def _upsert_open_exception(
    session: Session,
    *,
    exception_id: str,
    report_id: str,
    pdf_page_index: int | None,
    exception_type: ExceptionType,
    details: str,
) -> bool:
    """Insert an ``OPEN`` ``IngestionException`` if ``exception_id`` is not yet recorded."""
    existing = session.get(IngestionException, exception_id)
    if existing is not None:
        return False
    session.add(
        IngestionException(
            exception_id=exception_id,
            report_id=report_id,
            pdf_page_index=pdf_page_index,
            exception_type=exception_type.value,
            details=details,
            resolution_status=ExceptionResolutionStatus.OPEN.value,
        )
    )
    return True


def _reconcile_artifact_exceptions(
    session: Session,
    artifact: ParsedDocumentArtifact,
) -> list[str]:
    """Ensure OCR, ambiguous page-mapping, and ambiguous table exceptions are logged."""
    new_ids: list[str] = []

    for issue in artifact.page_map.issues:
        if issue.issue_type == PageMappingIssueType.AMBIGUOUS_PAGE_LABEL:
            exc_id = f"EXC_{artifact.report_id}_PAGEMAP_AMBIG_P{issue.pdf_page_index:04d}"
            if _upsert_open_exception(
                session,
                exception_id=exc_id,
                report_id=artifact.report_id,
                pdf_page_index=issue.pdf_page_index,
                exception_type=ExceptionType.PARSER_ERROR,
                details=f"[AMBIGUOUS_PAGE_LABEL] {issue.details}",
            ):
                new_ids.append(exc_id)

    for ocr_res in artifact.ocr_results:
        if ocr_res.status == OcrStatus.FAILED:
            exc_id = f"EXC_{artifact.report_id}_OCR_FAIL_P{ocr_res.pdf_page_index:04d}"
            detail = (
                f"[OCR_FAILURE] Targeted OCR failed on SCANNED_PAGE "
                f"pdf_page_index={ocr_res.pdf_page_index} "
                f"(printed={ocr_res.display_page_label!r}): "
                f"primary={ocr_res.primary_error}; fallback={ocr_res.fallback_error}"
            )
            if _upsert_open_exception(
                session,
                exception_id=exc_id,
                report_id=artifact.report_id,
                pdf_page_index=ocr_res.pdf_page_index,
                exception_type=ExceptionType.PARSER_ERROR,
                details=detail,
            ):
                new_ids.append(exc_id)

    for idx_num, (page_idx, detail_msg) in enumerate(artifact.table_exceptions, start=1):
        exc_id = f"EXC_{artifact.report_id}_TBL_P{page_idx:04d}_{idx_num:02d}"
        if _upsert_open_exception(
            session,
            exception_id=exc_id,
            report_id=artifact.report_id,
            pdf_page_index=page_idx,
            exception_type=ExceptionType.PARSER_ERROR,
            details=detail_msg,
        ):
            new_ids.append(exc_id)

    return new_ids


def _query_flagged_scanned_pages(
    session: Session,
    report_id: str,
    *,
    page_range: tuple[int, int] | None = None,
) -> tuple[int, ...]:
    """Fetch 1-based page indices flagged ``SCANNED_PAGE`` by Stage 2 (``T-005``)."""
    rows = session.scalars(
        select(IngestionException.pdf_page_index).where(
            IngestionException.report_id == report_id,
            IngestionException.exception_type == ExceptionType.SCANNED_PAGE.value,
            IngestionException.pdf_page_index.is_not(None),
        )
    ).all()
    pages = sorted({int(p) for p in rows if p is not None})
    if page_range is not None:
        lo, hi = page_range
        pages = [p for p in pages if lo <= p <= hi]
    return tuple(pages)


def _reject_report_on_failure(
    session: Session,
    report: AnnualReport,
    *,
    cache: ParsedDocumentCache,
    file_sha256: str,
    failure_code: str,
    failure_detail: str,
    elapsed_seconds: Decimal,
) -> Stage34RunResult:
    """Purge any partial cache, log ``INGESTION_EXCEPTION``, and transition to ``REJECTED``."""
    if len(file_sha256) == 64:
        cache.purge_entry(file_sha256)

    exc_id = f"EXC_{report.report_id}_STAGE34_{failure_code}"
    created = _upsert_open_exception(
        session,
        exception_id=exc_id,
        report_id=report.report_id,
        pdf_page_index=None,
        exception_type=ExceptionType.PARSER_ERROR,
        details=f"[{failure_code}] {failure_detail}",
    )
    report.lifecycle_state = ReportLifecycleState.REJECTED.value
    session.commit()

    return Stage34RunResult(
        outcome=Stage34Outcome.REJECTED,
        report_id=report.report_id,
        ticker=report.ticker,
        fiscal_year=report.fiscal_year,
        file_sha256=file_sha256,
        lifecycle_state=report.lifecycle_state,
        cache_status="PURGED_ON_FAILURE",
        cache_dir=None,
        page_count=0,
        extracted_page_range=None,
        prose_segment_count=0,
        table_count=0,
        fallback_table_count=0,
        ambiguous_table_count=0,
        ocr_targeted_page_count=0,
        ocr_failed_page_count=0,
        page_mapping_issue_count=0,
        new_exception_ids=(exc_id,) if created else (),
        elapsed_seconds=elapsed_seconds,
        failure_code=failure_code,
        failure_detail=failure_detail,
    )


def extract_processing_report(
    session: Session,
    report_id: str,
    *,
    cache_root: Path = DEFAULT_PARSE_CACHE_ROOT,
    timeout_seconds: int = DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
    force_reextract: bool = False,
    page_range: tuple[int, int] | None = None,
    table_fallback_threshold: Decimal = DEFAULT_TABLE_FALLBACK_THRESHOLD,
    min_acceptable_table_confidence: Decimal = DEFAULT_MIN_ACCEPTABLE_CONFIDENCE,
    docling_parser: DoclingParserProtocol | None = None,
    page_mapper_fn: Callable[[Path, tuple[int, int] | None], DocumentPageMap] | None = None,
    ocr_primary_backend: OcrBackendProtocol | None = None,
    ocr_fallback_backend: OcrBackendProtocol | None = None,
    ocr_page_renderer: Callable[[Path, int], Image.Image] | None = None,
    pdfplumber_extractor: Callable[[Path, int], tuple[RawExtractedTable, ...]] | None = None,
) -> Stage34RunResult:
    """Execute Stage 3-4 extraction for one ``PROCESSING`` ``AnnualReport``."""
    if timeout_seconds < 1:
        raise ValueError("timeout_seconds must be >= 1")

    report = session.get(AnnualReport, report_id)
    if report is None:
        raise IngestionError(f"AnnualReport '{report_id}' does not exist.")

    if report.lifecycle_state != ReportLifecycleState.PROCESSING.value:
        raise InvalidLifecycleTransitionError(
            f"Stage 3-4 extraction requires lifecycle_state='PROCESSING', "
            f"but report '{report_id}' is in '{report.lifecycle_state}'."
        )

    deadline = _DeadlineGuard(float(timeout_seconds))
    cache = ParsedDocumentCache(cache_root=cache_root)
    expected_sha = (report.file_sha256 or "").strip().lower()
    pdf_path = Path(report.internal_pdf_path or "")

    if not pdf_path.is_file():
        return _reject_report_on_failure(
            session,
            report,
            cache=cache,
            file_sha256=expected_sha,
            failure_code="PDF_FILE_MISSING",
            failure_detail=f"Source PDF file missing on disk: {pdf_path}",
            elapsed_seconds=deadline.elapsed_decimal(),
        )

    actual_sha = compute_file_sha256(pdf_path).lower()
    if expected_sha and actual_sha != expected_sha:
        return _reject_report_on_failure(
            session,
            report,
            cache=cache,
            file_sha256=expected_sha,
            failure_code="SHA256_MISMATCH",
            failure_detail=(
                f"PDF on disk SHA-256 ({actual_sha[:16]}...) does not match "
                f"staged AnnualReport SHA-256 ({expected_sha[:16]}...)."
            ),
            elapsed_seconds=deadline.elapsed_decimal(),
        )

    flagged_scanned_pages = _query_flagged_scanned_pages(
        session, report.report_id, page_range=page_range
    )

    config_spec = ExtractionConfigSpec(
        timeout_seconds=timeout_seconds,
        ocr_primary_engine=OcrEngineName.OCRMAC_VISION.value,
        ocr_fallback_engine=OcrEngineName.RAPIDOCR_ONNX.value,
        ocr_render_scale=f"{DEFAULT_OCR_RENDER_SCALE:.2f}",
        scanned_page_indices=flagged_scanned_pages,
        table_fallback_threshold=table_fallback_threshold,
        min_acceptable_table_confidence=min_acceptable_table_confidence,
        page_range=page_range,
    )
    runtime_meta = build_runtime_cache_metadata(config_spec)

    cache_status_label = CacheLookupStatus.MISS.value
    if not force_reextract:
        lookup = cache.lookup(actual_sha, runtime_meta)
        cache_status_label = lookup.status.value
        if lookup.status == CacheLookupStatus.HIT and lookup.artifact is not None:
            cached_art = lookup.artifact
            new_exc_ids = _reconcile_artifact_exceptions(session, cached_art)
            if new_exc_ids:
                session.commit()
            return Stage34RunResult(
                outcome=Stage34Outcome.CACHE_HIT,
                report_id=report.report_id,
                ticker=report.ticker,
                fiscal_year=report.fiscal_year,
                file_sha256=actual_sha,
                lifecycle_state=report.lifecycle_state,
                cache_status=CacheLookupStatus.HIT.value,
                cache_dir=str(lookup.cache_dir),
                page_count=cached_art.page_count,
                extracted_page_range=cached_art.extracted_page_range,
                prose_segment_count=len(cached_art.prose_segments),
                table_count=len(cached_art.tables),
                fallback_table_count=sum(1 for t in cached_art.tables if t.fallback_triggered),
                ambiguous_table_count=sum(1 for t in cached_art.tables if t.is_ambiguous),
                ocr_targeted_page_count=len(cached_art.ocr_results),
                ocr_failed_page_count=sum(
                    1 for o in cached_art.ocr_results if o.status == OcrStatus.FAILED
                ),
                page_mapping_issue_count=len(cached_art.page_map.issues),
                new_exception_ids=tuple(new_exc_ids),
                elapsed_seconds=deadline.elapsed_decimal(),
            )
    else:
        cache.purge_entry(actual_sha)
        cache_status_label = "FORCED_REEXTRACT"

    try:
        deadline.check()

        # 1. Printed page label -> 1-based physical PDF page index mapping
        mapper = (
            page_mapper_fn
            if page_mapper_fn is not None
            else (lambda p, pr: map_pdf_page_labels(p, page_range=pr))
        )
        page_map = mapper(pdf_path, page_range)
        effective_range = page_range if page_range is not None else (1, page_map.page_count)

        # 2. Primary Docling extraction under remaining wall-clock timeout
        parser = docling_parser if docling_parser is not None else DoclingPrimaryParser()
        rem_sec = deadline.remaining_seconds()
        docling_payload = _run_with_wall_timeout(
            lambda: parser.extract_pdf(
                pdf_path,
                timeout_seconds=rem_sec,
                page_range=page_range,
            ),
            timeout_seconds=rem_sec,
        )
        deadline.check()

        # 3. Targeted OCR strictly on T-005 SCANNED_PAGE indices
        ocr_results = run_targeted_ocr_on_flagged_pages(
            pdf_path,
            flagged_scanned_pages=flagged_scanned_pages,
            page_map=page_map,
            primary_backend=ocr_primary_backend,
            fallback_backend=ocr_fallback_backend,
            page_renderer=ocr_page_renderer,
            deadline_check=deadline.check,
        )
        deadline.check()

        # Assemble prose segments with dual page provenance (1-based PDF index + printed label)
        prose_segments: list[ProseSegmentArtifact] = []
        page_prose_texts: dict[int, list[str]] = {}
        seg_counter_by_page: dict[int, int] = {}

        for raw_block in docling_payload.prose_blocks:
            entry = page_map.entry_for_pdf_page(raw_block.pdf_page_index)
            seg_counter_by_page[raw_block.pdf_page_index] = (
                seg_counter_by_page.get(raw_block.pdf_page_index, 0) + 1
            )
            seg_num = seg_counter_by_page[raw_block.pdf_page_index]
            seg_id = f"SEG_{report.report_id}_P{raw_block.pdf_page_index:04d}_{seg_num:04d}"
            prose_segments.append(
                ProseSegmentArtifact(
                    segment_id=seg_id,
                    pdf_page_index=raw_block.pdf_page_index,
                    printed_page_label=entry.printed_page_label,
                    display_page_label=entry.display_page_label,
                    segment_type=raw_block.segment_type,
                    text=raw_block.text,
                    source_engine=ExtractionMethod.DOCLING.value,
                )
            )
            page_prose_texts.setdefault(raw_block.pdf_page_index, []).append(raw_block.text)

        ocr_by_page: dict[int, OcrPageResult] = {}
        for ocr_res in ocr_results:
            ocr_by_page[ocr_res.pdf_page_index] = ocr_res
            if ocr_res.status == OcrStatus.SUCCESS and ocr_res.extracted_text.strip():
                seg_counter_by_page[ocr_res.pdf_page_index] = (
                    seg_counter_by_page.get(ocr_res.pdf_page_index, 0) + 1
                )
                seg_num = seg_counter_by_page[ocr_res.pdf_page_index]
                seg_id = f"SEG_{report.report_id}_P{ocr_res.pdf_page_index:04d}_OCR_{seg_num:04d}"
                prose_segments.append(
                    ProseSegmentArtifact(
                        segment_id=seg_id,
                        pdf_page_index=ocr_res.pdf_page_index,
                        printed_page_label=ocr_res.printed_page_label,
                        display_page_label=ocr_res.display_page_label,
                        segment_type="OCR_TEXT",
                        text=ocr_res.extracted_text,
                        source_engine=ocr_res.engine_used.value,
                    )
                )
                page_prose_texts.setdefault(ocr_res.pdf_page_index, []).append(
                    ocr_res.extracted_text
                )

        combined_page_prose = {idx: "\n".join(chunks) for idx, chunks in page_prose_texts.items()}

        # 4. Stage 4 financial-table confidence & targeted pdfplumber fallback
        resolved_tables, table_exceptions = resolve_document_tables(
            pdf_path,
            report_id=report.report_id,
            page_map=page_map,
            page_prose_by_index=combined_page_prose,
            docling_tables=docling_payload.tables,
            fallback_threshold=table_fallback_threshold,
            min_acceptable_confidence=min_acceptable_table_confidence,
            pdfplumber_extractor=pdfplumber_extractor,
            deadline_check=deadline.check,
        )
        deadline.check()

        # Build per-page summary preserving every page 1..page_count
        tables_count_map: dict[int, int] = {}
        for tbl in resolved_tables:
            tables_count_map[tbl.pdf_page_index] = tables_count_map.get(tbl.pdf_page_index, 0) + 1

        pages_summary = tuple(
            ParsedPageSummary(
                pdf_page_index=entry.pdf_page_index,
                printed_page_label=entry.printed_page_label,
                display_page_label=entry.display_page_label,
                label_kind=entry.label_kind.value,
                prose_char_count=len(combined_page_prose.get(entry.pdf_page_index, "")),
                table_count=tables_count_map.get(entry.pdf_page_index, 0),
                was_ocr_targeted=entry.pdf_page_index in ocr_by_page,
                ocr_engine_used=(
                    ocr_by_page[entry.pdf_page_index].engine_used.value
                    if entry.pdf_page_index in ocr_by_page
                    else None
                ),
            )
            for entry in page_map.entries
        )

        artifact = ParsedDocumentArtifact(
            report_id=report.report_id,
            ticker=report.ticker,
            fiscal_year=report.fiscal_year,
            file_sha256=actual_sha,
            page_count=page_map.page_count,
            extracted_page_range=effective_range,
            page_map=page_map,
            pages=pages_summary,
            prose_segments=tuple(prose_segments),
            tables=resolved_tables,
            ocr_results=ocr_results,
            table_exceptions=table_exceptions,
        )

        # 5. Atomic cache commit (partial output impossible)
        stored_dir = cache.store(artifact, runtime_meta)
        new_exc_ids = _reconcile_artifact_exceptions(session, artifact)
        session.commit()

        return Stage34RunResult(
            outcome=Stage34Outcome.EXTRACTED_TO_CACHE,
            report_id=report.report_id,
            ticker=report.ticker,
            fiscal_year=report.fiscal_year,
            file_sha256=actual_sha,
            lifecycle_state=report.lifecycle_state,
            cache_status=cache_status_label,
            cache_dir=str(stored_dir),
            page_count=artifact.page_count,
            extracted_page_range=artifact.extracted_page_range,
            prose_segment_count=len(artifact.prose_segments),
            table_count=len(artifact.tables),
            fallback_table_count=sum(1 for t in artifact.tables if t.fallback_triggered),
            ambiguous_table_count=sum(1 for t in artifact.tables if t.is_ambiguous),
            ocr_targeted_page_count=len(artifact.ocr_results),
            ocr_failed_page_count=sum(
                1 for o in artifact.ocr_results if o.status == OcrStatus.FAILED
            ),
            page_mapping_issue_count=len(artifact.page_map.issues),
            new_exception_ids=tuple(new_exc_ids),
            elapsed_seconds=deadline.elapsed_decimal(),
        )

    except ExtractionTimeoutError as exc:
        return _reject_report_on_failure(
            session,
            report,
            cache=cache,
            file_sha256=actual_sha,
            failure_code="EXTRACTION_TIMEOUT",
            failure_detail=str(exc),
            elapsed_seconds=deadline.elapsed_decimal(),
        )
    except Exception as exc:
        return _reject_report_on_failure(
            session,
            report,
            cache=cache,
            file_sha256=actual_sha,
            failure_code="EXTRACTION_FAILED",
            failure_detail=f"Unrecoverable Stage 3-4 extraction error: {exc}",
            elapsed_seconds=deadline.elapsed_decimal(),
        )
    finally:
        gc.collect()


def extract_processing_reports_sequentially(
    session: Session,
    *,
    ticker: str | None = None,
    limit: int | None = None,
    cache_root: Path = DEFAULT_PARSE_CACHE_ROOT,
    timeout_seconds: int = DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
    force_reextract: bool = False,
    docling_parser: DoclingParserProtocol | None = None,
    page_mapper_fn: Callable[[Path, tuple[int, int] | None], DocumentPageMap] | None = None,
    ocr_primary_backend: OcrBackendProtocol | None = None,
    ocr_fallback_backend: OcrBackendProtocol | None = None,
    ocr_page_renderer: Callable[[Path, int], Image.Image] | None = None,
    pdfplumber_extractor: Callable[[Path, int], tuple[RawExtractedTable, ...]] | None = None,
) -> list[Stage34RunResult]:
    """Process eligible ``PROCESSING`` reports sequentially (1 PDF at a time)."""
    stmt = (
        select(AnnualReport.report_id)
        .where(AnnualReport.lifecycle_state == ReportLifecycleState.PROCESSING.value)
        .order_by(AnnualReport.ticker, AnnualReport.fiscal_year, AnnualReport.report_version)
    )
    if ticker is not None and ticker.strip():
        stmt = stmt.where(AnnualReport.ticker == ticker.strip().upper())
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        stmt = stmt.limit(limit)

    eligible_ids: Sequence[str] = session.scalars(stmt).all()
    shared_parser = docling_parser if docling_parser is not None else DoclingPrimaryParser()
    results: list[Stage34RunResult] = []

    for rep_id in eligible_ids:
        res = extract_processing_report(
            session,
            rep_id,
            cache_root=cache_root,
            timeout_seconds=timeout_seconds,
            force_reextract=force_reextract,
            docling_parser=shared_parser,
            page_mapper_fn=page_mapper_fn,
            ocr_primary_backend=ocr_primary_backend,
            ocr_fallback_backend=ocr_fallback_backend,
            ocr_page_renderer=ocr_page_renderer,
            pdfplumber_extractor=pdfplumber_extractor,
        )
        results.append(res)

    return results
