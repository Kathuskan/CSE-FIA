"""Comprehensive unit and CLI integration tests for T-006 Stage 3-4 extraction & page mapper.

Covers all required T-006 verification dimensions:
  1. Approved configuration defaults (900s timeout, ocrmac -> RapidOCR/ONNX, cache path).
  2. Arabic, Roman front matter, unnumbered cover/divider, discontinuity, and ambiguous
     page-label mapping without guessing (both pure signals and real PDF margin/catalog).
  3. Deterministic parsed-document cache write, hit, parser-version invalidation,
     configuration-fingerprint invalidation, and corrupt/incomplete cache purging.
  4. Targeted OCR strictly on T-005 SCANNED_PAGE indices (never on digital pages),
     ocrmac primary -> RapidOCR/ONNX fallback (including live ONNX OCR check), and
     explicit INGESTION_EXCEPTION logging when OCR fails.
  5. Financial-table Decimal confidence scoring, real pdfplumber surgical fallback on
     vector tables, zero value invention/repair, and ambiguous table exception logging.
  6. Per-PDF timeout and unrecoverable failure handling (PROCESSING -> REJECTED,
     INGESTION_EXCEPTION logged, zero partial cache output left on disk).
  7. Sequential CLI subcommands (extract, extract-pending) and lifecycle guards.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from cse_fia.db import (
    AnnualReport,
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    IngestionException,
    ReportLifecycleState,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia.seeds import seed_reference_data
from cse_fia_ingestion import (
    DEFAULT_DOCUMENT_TIMEOUT_SECONDS,
    DEFAULT_PARSE_CACHE_ROOT,
    SCANNED_PAGE_CHAR_THRESHOLD,
    CacheLookupStatus,
    DoclingExtractionPayload,
    ExtractionConfigSpec,
    ExtractionFailureError,
    InvalidLifecycleTransitionError,
    OcrEngineName,
    OcrRecognitionLine,
    OcrStatus,
    PageLabelKind,
    PageLabelSource,
    PageMappingIssueType,
    PageMarginSignals,
    ParsedDocumentCache,
    PdfIngestionRequest,
    RapidOcrOnnxBackend,
    RawExtractedTable,
    RawProseBlock,
    Stage34Outcome,
    build_page_map_from_signals,
    build_runtime_cache_metadata,
    extract_page_tables_with_pdfplumber,
    extract_processing_report,
    extract_processing_reports_sequentially,
    ingest_and_validate_pdf,
    int_to_roman,
    map_pdf_page_labels,
    read_pdf_catalog_page_labels,
    resolve_document_tables,
    roman_to_int,
    score_table_structure,
)
from cse_fia_ingestion.cli import EXIT_ERROR, EXIT_OK, EXIT_REJECTED
from cse_fia_ingestion.cli import main as cli_main


def build_positioned_pdf(
    pages_spec: list[list[tuple[float, float, str]]],
    *,
    extra_lines_per_page: dict[int, list[tuple[float, float, float, float]]] | None = None,
) -> bytes:
    """Build a valid uncompressed PDF 1.4 with positioned text & optional vector lines.

    Coordinates follow PDF user space ``(x, y)`` on ``612 x 792`` Letter pages
    (``y=760`` top header margin, ``y=36`` bottom footer margin).
    """
    n = len(pages_spec)
    objs: list[bytes] = []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {n} >>\nendobj\n".encode("ascii"))
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    line_map = extra_lines_per_page or {}
    for idx, items in enumerate(pages_spec):
        one_based = idx + 1
        page_obj_num = 4 + 2 * idx
        stream_obj_num = page_obj_num + 1
        ops: list[str] = []

        for x0, y0, x1, y1 in line_map.get(one_based, []):
            ops.append(f"0.5 w {x0:.1f} {y0:.1f} m {x1:.1f} {y1:.1f} l S")

        for x, y, txt in items:
            escaped = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT /F1 10 Tf 1 0 0 1 {x:.1f} {y:.1f} Tm ({escaped}) Tj ET")

        stream_bytes = "\n".join(ops).encode("latin1")
        page_obj = (
            f"{page_obj_num} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_obj_num} 0 R >>\nendobj\n"
        ).encode("ascii")
        stream_obj = (
            f"{stream_obj_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objs.extend([page_obj, stream_obj])

    body = b"%PDF-1.4\n"
    offsets: list[int] = []
    for obj in objs:
        offsets.append(len(body))
        body += obj
    xref_pos = len(body)
    xref = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii")
    for off in offsets:
        xref += f"{off:010d} 00000 n \n".encode("ascii")
    trailer = (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")
    return body + xref + trailer


class StubDoclingParser:
    """Deterministic test double implementing ``DoclingParserProtocol``."""

    def __init__(
        self,
        payload: DoclingExtractionPayload,
        *,
        sleep_seconds: float = 0.0,
        fail_with: Exception | None = None,
    ) -> None:
        self.payload = payload
        self.sleep_seconds = sleep_seconds
        self.fail_with = fail_with
        self.call_count = 0
        self.called_paths: list[Path] = []

    def extract_pdf(
        self,
        pdf_path: Path,
        *,
        timeout_seconds: float,
        page_range: tuple[int, int] | None = None,
    ) -> DoclingExtractionPayload:
        _ = (timeout_seconds, page_range)
        self.call_count += 1
        self.called_paths.append(pdf_path)
        if self.sleep_seconds > 0:
            time.sleep(self.sleep_seconds)
        if self.fail_with is not None:
            raise self.fail_with
        return self.payload


class StubOcrBackend:
    """Deterministic OCR backend test double recording which pages were OCR'd."""

    def __init__(
        self,
        name: OcrEngineName,
        *,
        available: bool = True,
        lines_by_call: list[tuple[OcrRecognitionLine, ...] | Exception] | None = None,
    ) -> None:
        self._name = name
        self._available = available
        self._lines_by_call = list(lines_by_call or [])
        self.calls = 0

    @property
    def engine_name(self) -> OcrEngineName:
        return self._name

    def is_available(self) -> bool:
        return self._available

    def recognize_image(self, image: Image.Image) -> tuple[OcrRecognitionLine, ...]:
        _ = image
        self.calls += 1
        if not self._lines_by_call:
            return (OcrRecognitionLine(text="Scanned Note Text", confidence=Decimal("0.9800")),)
        nxt = self._lines_by_call.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@pytest.fixture
def db_session_factory(tmp_path: Path) -> sessionmaker[Session]:
    engine = create_write_engine(f"sqlite:///{tmp_path / 'stage34_test.db'}")
    init_db(engine)
    factory = create_write_session_factory(engine)
    with factory() as session:
        seed_reference_data(session)
    return factory


def test_approved_t006_configuration_constants() -> None:
    assert DEFAULT_DOCUMENT_TIMEOUT_SECONDS == 900
    assert str(DEFAULT_PARSE_CACHE_ROOT) == "data/cache/parsed"
    assert SCANNED_PAGE_CHAR_THRESHOLD == 50
    assert OcrStatus.FAILED.value == "FAILED"


def test_roman_numeral_conversions_and_strict_validation() -> None:
    assert int_to_roman(1) == "i"
    assert int_to_roman(12) == "xii"
    assert int_to_roman(24, lowercase=False) == "XXIV"
    assert roman_to_int("xii") == 12
    assert roman_to_int("XXIV") == 24
    # Non-canonical or mixed-case tokens are rejected rather than guessed
    assert roman_to_int("iiii") is None
    assert roman_to_int("in") is None
    assert roman_to_int("Iv") is None
    assert roman_to_int("") is None


def test_pdf_page_mapper_arabic_roman_unnumbered_cover_and_running_footers(
    tmp_path: Path,
) -> None:
    # Build an 8-page PDF exercising cover + Roman front matter + unnumbered divider + Arabic body
    pages = [
        # Page 1: Unnumbered cover (zero page number in margins)
        [(72.0, 500.0, "ACL Cables PLC Annual Report 2024/25 - Connection of Power")],
        # Page 2: Roman 'i' in footer alongside running report year
        [
            (72.0, 620.0, "Contents and Corporate Vision " * 3),
            (72.0, 40.0, "ACL Cables PLC | Annual Report 2024/25 | i"),
        ],
        # Page 3: Roman 'ii'
        [
            (72.0, 620.0, "About Our Integrated Report " * 3),
            (72.0, 40.0, "ii | ACL Cables PLC Annual Report 2024/25"),
        ],
        # Page 4: Roman 'iii' via explicit Page prefix
        [
            (72.0, 620.0, "Performance Highlights " * 3),
            (480.0, 755.0, "Page iii"),
        ],
        # Page 5: Unnumbered full-bleed section divider
        [(120.0, 400.0, "FINANCIAL REPORTS SECTION DIVIDER")],
        # Page 6: Arabic '1' restarting main body
        [
            (72.0, 620.0, "Chairman's Message and Review of Operations " * 2),
            (72.0, 40.0, "ACL Cables PLC | Annual Report 2024/25 | 1"),
        ],
        # Page 7: Arabic '2'
        [
            (72.0, 620.0, "Managing Director's Review " * 3),
            (520.0, 40.0, "2"),
        ],
        # Page 8: Arabic '3'
        [
            (72.0, 620.0, "Board of Directors Profile " * 3),
            (72.0, 755.0, "3 Commercial Bank / Peer Comparison Reference Annual Report 2024"),
        ],
    ]
    pdf_file = tmp_path / "acl_sample.pdf"
    pdf_file.write_bytes(build_positioned_pdf(pages))

    pmap = map_pdf_page_labels(pdf_file)
    assert pmap.page_count == 8
    assert len(pmap.issues) == 0

    # Verify 1-based physical indices & printed labels
    assert pmap.entry_for_pdf_page(1).printed_page_label is None
    assert pmap.entry_for_pdf_page(1).display_page_label == "Unnumbered — Cover"
    assert pmap.entry_for_pdf_page(1).label_kind == PageLabelKind.UNNUMBERED

    assert pmap.printed_label_for_pdf_page(2) == "i"
    assert pmap.printed_label_for_pdf_page(3) == "ii"
    assert pmap.printed_label_for_pdf_page(4) == "iii"
    assert pmap.entry_for_pdf_page(4).label_kind == PageLabelKind.ROMAN

    # Interior divider stays unnumbered (never interpolated)
    assert pmap.printed_label_for_pdf_page(5) is None
    assert pmap.display_label_for_pdf_page(5) == "Unnumbered"

    assert pmap.printed_label_for_pdf_page(6) == "1"
    assert pmap.printed_label_for_pdf_page(7) == "2"
    assert pmap.printed_label_for_pdf_page(8) == "3"

    # Reverse lookup printed -> 1-based physical PDF page
    assert pmap.pdf_pages_for_printed_label("ii") == (3,)
    assert pmap.pdf_pages_for_printed_label("II") == (3,)
    assert pmap.pdf_pages_for_printed_label("2") == (7,)
    assert pmap.pdf_pages_for_printed_label("999") == ()


def test_page_mapper_ambiguities_discontinuities_and_catalog_labels_never_guess() -> None:
    signals = [
        PageMarginSignals(pdf_page_index=1),
        PageMarginSignals(pdf_page_index=2, footer_lines=("1",)),
        # Conflicting page candidates ("2" in header, "19" in footer) -> AMBIGUOUS, None
        PageMarginSignals(pdf_page_index=3, header_lines=("2",), footer_lines=("19",)),
        # Discontinuity jump from 1 (page 2) to 10 (page 4)
        PageMarginSignals(pdf_page_index=4, footer_lines=("10",)),
        # Backward jump from 10 (page 4) to 7 (page 5)
        PageMarginSignals(pdf_page_index=5, footer_lines=("7",)),
    ]
    pmap = build_page_map_from_signals(signals)

    ambig_entry = pmap.entry_for_pdf_page(3)
    assert ambig_entry.label_kind == PageLabelKind.AMBIGUOUS
    assert ambig_entry.label_source == PageLabelSource.AMBIGUOUS_CONFLICT
    assert ambig_entry.printed_page_label is None
    assert ambig_entry.display_page_label == "Ambiguous"

    issue_types = [(i.pdf_page_index, i.issue_type) for i in pmap.issues]
    assert (3, PageMappingIssueType.AMBIGUOUS_PAGE_LABEL) in issue_types
    assert (4, PageMappingIssueType.NUMBERING_DISCONTINUITY) in issue_types
    assert (5, PageMappingIssueType.NUMBERING_DISCONTINUITY) in issue_types

    # Trivial default [0 << /S /D /St 1 >>] catalog is ignored as unstructured
    trivial_specs, trivial_structured = read_pdf_catalog_page_labels(
        {"PageLabels": {"Nums": [0, {"S": "D", "St": 1}]}}, page_count=4
    )
    assert trivial_specs == ()
    assert trivial_structured is False

    # Structured catalog (Cover + Roman front matter + Arabic starting at 1) is honored
    cat_specs, is_structured = read_pdf_catalog_page_labels(
        {
            "PageLabels": {
                "Nums": [
                    0,
                    {"P": "Cover"},
                    1,
                    {"S": "r", "St": 1},
                    3,
                    {"S": "D", "St": 1},
                ]
            }
        },
        page_count=5,
    )
    assert is_structured is True
    assert cat_specs[0].label is None  # Cover -> unnumbered
    assert cat_specs[1].label == "i"
    assert cat_specs[2].label == "ii"
    assert cat_specs[3].label == "1"
    assert cat_specs[4].label == "2"


def test_deterministic_cache_write_hit_and_invalidation_on_version_config_or_tamper(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
) -> None:
    pdf_file = tmp_path / "comb_cache_test.pdf"
    pdf_file.write_bytes(
        build_positioned_pdf(
            [
                [
                    (72.0, 620.0, "Commercial Bank of Ceylon PLC Annual Report 2024 " * 3),
                    (520.0, 40.0, "1"),
                ]
            ]
        )
    )
    cache_root = tmp_path / "cache" / "parsed"
    parser = StubDoclingParser(
        DoclingExtractionPayload(
            prose_blocks=(
                RawProseBlock(
                    pdf_page_index=1,
                    segment_type="TEXT",
                    text="Net interest income grew steadily during FY 2024.",
                ),
            ),
            tables=(),
        )
    )

    with db_session_factory() as session:
        ing = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="COMB",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="ComBank AR 2024",
                pdf_path=pdf_file,
                official_source_url="https://www.combank.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )

        # 1. Initial write (CACHE MISS -> EXTRACTED_TO_CACHE)
        r1 = extract_processing_report(
            session,
            ing.report_id,
            cache_root=cache_root,
            docling_parser=parser,
        )
        assert r1.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        assert r1.cache_status == CacheLookupStatus.MISS.value
        assert parser.call_count == 1
        entry_dir = cache_root / ing.file_sha256
        assert (entry_dir / "manifest.json").is_file()
        assert (entry_dir / "document.json").is_file()
        assert (entry_dir / "document.md").is_file()

        # 2. Second call hits deterministic cache without re-invoking Docling
        r2 = extract_processing_report(
            session,
            ing.report_id,
            cache_root=cache_root,
            docling_parser=parser,
        )
        assert r2.outcome == Stage34Outcome.CACHE_HIT
        assert r2.cache_status == CacheLookupStatus.HIT.value
        assert parser.call_count == 1

        # 3. Direct cache lookup invalidates when parser version changes
        cache = ParsedDocumentCache(cache_root=cache_root)
        cfg = ExtractionConfigSpec(
            timeout_seconds=900,
            ocr_primary_engine="OCRMAC_VISION",
            ocr_fallback_engine="RAPIDOCR_ONNX",
            ocr_render_scale="2.00",
            scanned_page_indices=(),
            table_fallback_threshold=Decimal("0.7500"),
            min_acceptable_table_confidence=Decimal("0.5500"),
        )
        upgraded_meta = replace(build_runtime_cache_metadata(cfg), docling_version="99.0.0")
        inv_ver = cache.lookup(ing.file_sha256, upgraded_meta)
        assert inv_ver.status == CacheLookupStatus.INVALIDATED_VERSION_MISMATCH
        assert not entry_dir.exists()

        # Re-populate cache, then change extraction configuration threshold -> invalidates
        r3 = extract_processing_report(
            session,
            ing.report_id,
            cache_root=cache_root,
            docling_parser=parser,
        )
        assert r3.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        assert parser.call_count == 2

        r4 = extract_processing_report(
            session,
            ing.report_id,
            cache_root=cache_root,
            table_fallback_threshold=Decimal("0.8500"),
            docling_parser=parser,
        )
        assert r4.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        assert r4.cache_status == CacheLookupStatus.INVALIDATED_CONFIG_MISMATCH.value
        assert parser.call_count == 3

        # 4. Tampering with document.json invalidates via artifact_sha256 check
        (entry_dir / "document.json").write_text('{"corrupted": true}\n', encoding="utf-8")
        r5 = extract_processing_report(
            session,
            ing.report_id,
            cache_root=cache_root,
            table_fallback_threshold=Decimal("0.8500"),
            docling_parser=parser,
        )
        assert r5.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        assert r5.cache_status == CacheLookupStatus.INVALIDATED_CORRUPT.value
        assert parser.call_count == 4


def test_targeted_ocr_only_on_t005_scanned_pages_with_fallback_and_failure_logging(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
) -> None:
    # 4-page PDF: pages 1 and 3 have < 50 chars (flagged SCANNED_PAGE by T-005);
    # pages 2 and 4 have > 50 chars (must NEVER be passed to OCR).
    pdf_file = tmp_path / "samp_mixed_scan.pdf"
    pdf_file.write_bytes(
        build_positioned_pdf(
            [
                [(72.0, 500.0, "Scan1")],  # Page 1: < 50 chars -> SCANNED_PAGE
                [
                    (72.0, 620.0, "Sampath Bank PLC Digital Narrative Page Two " * 3),
                    (520.0, 40.0, "2"),
                ],
                [(72.0, 500.0, "Scan3"), (520.0, 40.0, "3")],  # Page 3: < 50 chars -> SCANNED_PAGE
                [
                    (72.0, 620.0, "Sampath Bank PLC Digital Narrative Page Four " * 3),
                    (520.0, 40.0, "4"),
                ],
            ]
        )
    )

    rendered_pages: list[int] = []

    def tracking_renderer(_path: Path, page_idx: int) -> Image.Image:
        rendered_pages.append(page_idx)
        img = Image.new("RGB", (360, 90), "white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), f"OCR Recovered Page {page_idx}", fill="black")
        return img

    stub_docling = StubDoclingParser(
        DoclingExtractionPayload(
            prose_blocks=(
                RawProseBlock(pdf_page_index=2, segment_type="TEXT", text="Digital page 2"),
                RawProseBlock(pdf_page_index=4, segment_type="TEXT", text="Digital page 4"),
            ),
            tables=(),
        )
    )

    with db_session_factory() as session:
        ing = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="SAMP",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="Sampath Bank AR 2024",
                pdf_path=pdf_file,
                official_source_url="https://www.sampath.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )
        assert ing.scanned_page_indices == (1, 3)

        # Case A: Primary ocrmac fails on page 1 -> live RapidOCR/ONNX fallback succeeds;
        # Primary ocrmac succeeds on page 3 -> fallback not needed.
        primary_stub = StubOcrBackend(
            OcrEngineName.OCRMAC_VISION,
            available=True,
            lines_by_call=[
                RuntimeError("Simulated Vision framework error"),
                (OcrRecognitionLine(text="Vision Primary Page 3", confidence=Decimal("0.9900")),),
            ],
        )
        live_rapid_fallback = RapidOcrOnnxBackend()

        res = extract_processing_report(
            session,
            ing.report_id,
            cache_root=tmp_path / "cache_a",
            docling_parser=stub_docling,
            ocr_primary_backend=primary_stub,
            ocr_fallback_backend=live_rapid_fallback,
            ocr_page_renderer=tracking_renderer,
        )
        assert res.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        # Strictly pages 1 & 3 were rendered/OCR'd; digital pages 2 & 4 untouched
        assert rendered_pages == [1, 3]
        assert res.ocr_targeted_page_count == 2
        assert res.ocr_failed_page_count == 0

        doc_json = json.loads(
            (Path(res.cache_dir or "") / "document.json").read_text(encoding="utf-8")
        )
        ocr_items = doc_json["ocr_results"]
        assert ocr_items[0]["pdf_page_index"] == 1
        assert ocr_items[0]["engine_used"] == "RAPIDOCR_ONNX"
        assert ocr_items[0]["fallback_used"] is True
        assert "OCR Recovered Page 1" in ocr_items[0]["extracted_text"]

        assert ocr_items[1]["pdf_page_index"] == 3
        assert ocr_items[1]["printed_page_label"] == "3"
        assert ocr_items[1]["engine_used"] == "OCRMAC_VISION"
        assert ocr_items[1]["fallback_used"] is False

        # Case B: Both primary and fallback OCR fail on page 3 -> logged to INGESTION_EXCEPTION
        both_fail_primary = StubOcrBackend(
            OcrEngineName.OCRMAC_VISION,
            lines_by_call=[
                (OcrRecognitionLine(text="Cover Title", confidence=Decimal("0.9500")),),
                RuntimeError("Vision crash on page 3"),
            ],
        )
        both_fail_fallback = StubOcrBackend(
            OcrEngineName.RAPIDOCR_ONNX,
            lines_by_call=[RuntimeError("ONNX crash on page 3")],
        )
        res_fail = extract_processing_report(
            session,
            ing.report_id,
            cache_root=tmp_path / "cache_b",
            force_reextract=True,
            docling_parser=stub_docling,
            ocr_primary_backend=both_fail_primary,
            ocr_fallback_backend=both_fail_fallback,
            ocr_page_renderer=tracking_renderer,
        )
        assert res_fail.ocr_failed_page_count == 1
        ocr_exc = session.get(IngestionException, f"EXC_{ing.report_id}_OCR_FAIL_P0003")
        assert ocr_exc is not None
        assert ocr_exc.pdf_page_index == 3
        assert ocr_exc.resolution_status == ExceptionResolutionStatus.OPEN.value
        assert "[OCR_FAILURE]" in ocr_exc.details


def test_table_confidence_real_pdfplumber_fallback_and_ambiguous_exception_logging(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
) -> None:
    # Page 1 has a ruled 3x3 Consolidated Income Statement grid (with negative parentheses)
    # Page 2 has an ambiguous collapsed table where fallback finds nothing
    xs = [60.0, 280.0, 420.0, 550.0]
    ys = [640.0, 610.0, 580.0, 550.0]
    grid_lines: list[tuple[float, float, float, float]] = []
    for y in ys:
        grid_lines.append((xs[0], y, xs[-1], y))
    for x in xs:
        grid_lines.append((x, ys[0], x, ys[-1]))

    pdf_file = tmp_path / "hnb_tables.pdf"
    pdf_file.write_bytes(
        build_positioned_pdf(
            [
                [
                    (60.0, 680.0, "Statement of Profit or Loss (Rs. '000) - Hatton National Bank"),
                    (70.0, 620.0, "Line Item"),
                    (295.0, 620.0, "Group 2024"),
                    (435.0, 620.0, "Group 2023"),
                    (70.0, 590.0, "Net Interest Income"),
                    (295.0, 590.0, "108,450"),
                    (435.0, 590.0, "94,210"),
                    (70.0, 560.0, "Impairment Charges"),
                    (295.0, 560.0, "(12,340)"),
                    (435.0, 560.0, "(18,900)"),
                    (520.0, 40.0, "114"),
                ],
                [
                    (60.0, 680.0, "Statement of Financial Position (Rs. '000) Unreadable Scan"),
                    (520.0, 40.0, "115"),
                ],
            ],
            extra_lines_per_page={1: grid_lines},
        )
    )

    # Verify standalone real pdfplumber extraction preserves exact strings like "(12,340)"
    plumber_tables = extract_page_tables_with_pdfplumber(pdf_file, 1)
    assert len(plumber_tables) == 1
    assert plumber_tables[0].rows[2] == ("Impairment Charges", "(12,340)", "(18,900)")
    clean_score = score_table_structure(plumber_tables[0].rows, page_text="Income Statement")
    assert clean_score.confidence == Decimal("1.0000")

    # Simulate Docling collapsing both pages into low-confidence 1-column tables:
    # - Page 1 recovers cleanly via real pdfplumber surgical fallback!
    # - Page 2 has no recoverable vector grid -> stays low-confidence & logs TABLE_AMBIGUOUS!
    collapsed_docling = StubDoclingParser(
        DoclingExtractionPayload(
            prose_blocks=(
                RawProseBlock(
                    pdf_page_index=1,
                    segment_type="SECTION_HEADER",
                    text="Statement of Profit or Loss (Rs. '000)",
                ),
                RawProseBlock(
                    pdf_page_index=2,
                    segment_type="SECTION_HEADER",
                    text="Statement of Financial Position (Rs. '000)",
                ),
            ),
            tables=(
                RawExtractedTable(
                    pdf_page_index=1,
                    table_index_on_page=1,
                    title="Statement of Profit or Loss",
                    rows=(
                        ("Net Interest Income 108,450 94,210",),
                        ("Impairment Charges (12,340) (18,900)",),
                    ),
                    extraction_method=ExtractionMethod.DOCLING,
                ),
                RawExtractedTable(
                    pdf_page_index=2,
                    table_index_on_page=1,
                    title="Statement of Financial Position",
                    rows=(("Total Assets 1,950,200 1,810,400",),),
                    extraction_method=ExtractionMethod.DOCLING,
                ),
            ),
        )
    )

    with db_session_factory() as session:
        ing = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="HNB",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="HNB Annual Report 2024",
                pdf_path=pdf_file,
                official_source_url="https://www.hnb.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )

        res = extract_processing_report(
            session,
            ing.report_id,
            cache_root=tmp_path / "cache_tbl",
            docling_parser=collapsed_docling,
        )
        assert res.outcome == Stage34Outcome.EXTRACTED_TO_CACHE
        assert res.table_count == 2
        assert res.fallback_table_count == 2
        assert res.ambiguous_table_count == 1

        cached = json.loads(
            (Path(res.cache_dir or "") / "document.json").read_text(encoding="utf-8")
        )
        tbl1, tbl2 = cached["tables"]
        assert tbl1["pdf_page_index"] == 1
        assert tbl1["printed_page_label"] == "114"
        assert tbl1["extraction_method"] == "PDFPLUMBER"
        assert tbl1["fallback_triggered"] is True
        assert tbl1["is_ambiguous"] is False
        assert tbl1["confidence"] == "1.0000"
        assert tbl1["rows"][2] == ["Impairment Charges", "(12,340)", "(18,900)"]

        assert tbl2["pdf_page_index"] == 2
        assert tbl2["printed_page_label"] == "115"
        assert tbl2["is_ambiguous"] is True
        # Raw collapsed string is preserved untouched rather than inventing split numbers
        assert tbl2["rows"] == [["Total Assets 1,950,200 1,810,400"]]

        tbl_excs = session.scalars(
            select(IngestionException).where(
                IngestionException.report_id == ing.report_id,
                IngestionException.exception_type == ExceptionType.PARSER_ERROR.value,
            )
        ).all()
        assert len(tbl_excs) == 1
        assert tbl_excs[0].pdf_page_index == 2
        assert "[TABLE_AMBIGUOUS]" in tbl_excs[0].details


def test_timeout_and_unrecoverable_failure_reject_report_and_leave_zero_partial_cache(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
) -> None:
    pdf_a = tmp_path / "dial_timeout.pdf"
    pdf_a.write_bytes(
        build_positioned_pdf([[(72.0, 620.0, "Dialog Axiata PLC Annual Report 2024 " * 3)]])
    )
    pdf_b = tmp_path / "dial_crash.pdf"
    pdf_b.write_bytes(
        build_positioned_pdf([[(72.0, 620.0, "Dialog Axiata PLC Annual Report 2025 " * 3)]])
    )
    cache_root = tmp_path / "cache_fail"

    with db_session_factory() as session:
        ing_a = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="DIAL",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="Dialog AR 2024",
                pdf_path=pdf_a,
                official_source_url="https://www.dialog.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )
        ing_b = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="DIAL",
                fiscal_year=2025,
                period_end_date=date(2025, 12, 31),
                report_title="Dialog AR 2025",
                pdf_path=pdf_b,
                official_source_url="https://www.dialog.lk/ar2025.pdf",
            ),
            ensure_seeded=False,
        )

        # 1. Timeout -> REJECTED + PARSER_ERROR + zero cache files
        slow_parser = StubDoclingParser(
            DoclingExtractionPayload(prose_blocks=(), tables=()),
            sleep_seconds=1.4,
        )
        res_timeout = extract_processing_report(
            session,
            ing_a.report_id,
            cache_root=cache_root,
            timeout_seconds=1,
            docling_parser=slow_parser,
        )
        assert res_timeout.outcome == Stage34Outcome.REJECTED
        assert res_timeout.failure_code == "EXTRACTION_TIMEOUT"
        assert not (cache_root / ing_a.file_sha256).exists()

        rep_a = session.get(AnnualReport, ing_a.report_id)
        assert rep_a is not None
        assert rep_a.lifecycle_state == ReportLifecycleState.REJECTED.value
        exc_a = session.get(IngestionException, f"EXC_{ing_a.report_id}_STAGE34_EXTRACTION_TIMEOUT")
        assert exc_a is not None
        assert exc_a.resolution_status == ExceptionResolutionStatus.OPEN.value

        # Calling Stage 3-4 again on a REJECTED report raises InvalidLifecycleTransitionError
        with pytest.raises(InvalidLifecycleTransitionError):
            extract_processing_report(
                session,
                ing_a.report_id,
                cache_root=cache_root,
                docling_parser=slow_parser,
            )

        # 2. Unrecoverable parser error -> REJECTED + PARSER_ERROR + zero cache files
        crashing_parser = StubDoclingParser(
            DoclingExtractionPayload(prose_blocks=(), tables=()),
            fail_with=ExtractionFailureError("Corrupted XObject stream in PDF body"),
        )
        res_crash = extract_processing_report(
            session,
            ing_b.report_id,
            cache_root=cache_root,
            docling_parser=crashing_parser,
        )
        assert res_crash.outcome == Stage34Outcome.REJECTED
        assert res_crash.failure_code == "EXTRACTION_FAILED"
        assert not (cache_root / ing_b.file_sha256).exists()

        rep_b = session.get(AnnualReport, ing_b.report_id)
        assert rep_b is not None
        assert rep_b.lifecycle_state == ReportLifecycleState.REJECTED.value


def test_sequential_extract_pending_and_cli_subcommands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_url = f"sqlite:///{tmp_path / 'cli_stage34.db'}"
    cache_dir = tmp_path / "cli_cache"

    pdf_1 = tmp_path / "acl_2024.pdf"
    pdf_1.write_bytes(
        build_positioned_pdf(
            [[(72.0, 620.0, "ACL Cables PLC Annual Report 2023/24 " * 3), (520.0, 40.0, "1")]]
        )
    )
    pdf_2 = tmp_path / "jkh_2025.pdf"
    pdf_2.write_bytes(
        build_positioned_pdf(
            [
                [
                    (72.0, 620.0, "John Keells Holdings PLC Annual Report 2024/25 " * 3),
                    (520.0, 40.0, "1"),
                ]
            ]
        )
    )

    for ticker, fy, ped, path in [
        ("ACL", "2024", "2024-03-31", pdf_1),
        ("JKH", "2025", "2025-03-31", pdf_2),
    ]:
        rc = cli_main(
            [
                "ingest",
                "--ticker",
                ticker,
                "--fiscal-year",
                fy,
                "--period-end-date",
                ped,
                "--report-title",
                f"{ticker} Annual Report {fy}",
                "--pdf-path",
                str(path),
                "--official-source-url",
                f"https://example.com/{ticker.lower()}_{fy}.pdf",
                "--database-url",
                db_url,
            ]
        )
        assert rc == EXIT_OK
    _ = capsys.readouterr()

    # Patch DoclingPrimaryParser.extract_pdf so CLI test runs fast in unit suite
    order_called: list[str] = []

    def fake_extract(
        self: object,
        pdf_path: Path,
        *,
        timeout_seconds: float,
        page_range: tuple[int, int] | None = None,
    ) -> DoclingExtractionPayload:
        _ = (self, timeout_seconds, page_range)
        order_called.append(pdf_path.name)
        return DoclingExtractionPayload(
            prose_blocks=(
                RawProseBlock(
                    pdf_page_index=1,
                    segment_type="TEXT",
                    text=f"Extracted prose from {pdf_path.name}",
                ),
            ),
            tables=(),
        )

    monkeypatch.setattr(
        "cse_fia_ingestion.stage3_4.DoclingPrimaryParser.extract_pdf",
        fake_extract,
    )

    # 1. Single report CLI extract
    rc_ext = cli_main(
        [
            "extract",
            "--report-id",
            "ACL_AR_2024_V1",
            "--cache-dir",
            str(cache_dir),
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_ext == EXIT_OK
    ext_out = json.loads(capsys.readouterr().out)
    assert ext_out["outcome"] == "EXTRACTED_TO_CACHE"
    assert ext_out["prose_segment_count"] == 1

    # 2. extract-pending processes ACL (CACHE_HIT) then JKH (EXTRACTED_TO_CACHE) 1-at-a-time
    rc_pending = cli_main(
        [
            "extract-pending",
            "--cache-dir",
            str(cache_dir),
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_pending == EXIT_OK
    pend_out = json.loads(capsys.readouterr().out)
    assert pend_out["total"] == 2
    assert pend_out["succeeded"] == 2
    assert [r["outcome"] for r in pend_out["results"]] == ["CACHE_HIT", "EXTRACTED_TO_CACHE"]
    assert order_called == ["acl_2024.pdf", "jkh_2025.pdf"]

    # 3. Unknown report_id -> EXIT_ERROR (1); missing PDF -> EXIT_REJECTED (2)
    rc_bad = cli_main(
        [
            "extract",
            "--report-id",
            "DOES_NOT_EXIST",
            "--cache-dir",
            str(cache_dir),
            "--database-url",
            db_url,
        ]
    )
    assert rc_bad == EXIT_ERROR
    _ = capsys.readouterr()

    pdf_2.unlink()
    rc_rej = cli_main(
        [
            "extract",
            "--report-id",
            "JKH_AR_2025_V1",
            "--cache-dir",
            str(cache_dir),
            "--force",
            "--database-url",
            db_url,
        ]
    )
    assert rc_rej == EXIT_REJECTED
    _ = capsys.readouterr()

    # Verify direct Python sequential helper ticker & limit filters on ACL report
    engine = create_write_engine(db_url)
    try:
        factory = create_write_session_factory(engine)
        with factory() as session:
            filtered = extract_processing_reports_sequentially(
                session,
                ticker="ACL",
                limit=1,
                cache_root=cache_dir,
            )
            assert len(filtered) == 1
            assert filtered[0].ticker == "ACL"
            assert filtered[0].outcome == Stage34Outcome.CACHE_HIT
    finally:
        engine.dispose()


def test_table_fallback_rejects_header_stubs_and_truncated_subgrids_preserving_full_table(
    tmp_path: Path,
) -> None:
    """Regression test (ACL p.126 / p.167 / p.196): header boxes & partial sub-grids never
    truncate a full multi-row Docling financial table, while clean borderless grids behind a
    ruled header box can still recover collapsed 1-column Docling tables.
    """
    # Build a synthetic PDF page with horizontal/vertical rules ONLY around a 2-row header box
    # and clean borderless body rows underneath.
    hx = [60.0, 280.0, 420.0, 550.0]
    hy = [650.0, 625.0, 600.0]
    header_box_lines: list[tuple[float, float, float, float]] = [
        (hx[0], hy[0], hx[-1], hy[0]),
        (hx[0], hy[1], hx[-1], hy[1]),
        (hx[0], hy[2], hx[-1], hy[2]),
        (hx[0], hy[0], hx[0], hy[2]),
        (hx[1], hy[0], hx[1], hy[2]),
        (hx[2], hy[0], hx[2], hy[2]),
        (hx[3], hy[0], hx[3], hy[2]),
    ]
    pdf_file = tmp_path / "acl_header_box_balance_sheet.pdf"
    pdf_file.write_bytes(
        build_positioned_pdf(
            [
                [
                    (70.0, 632.0, "Line Item"),
                    (295.0, 632.0, "Group"),
                    (435.0, 632.0, "Company"),
                    (70.0, 607.0, "As at 31 March"),
                    (295.0, 607.0, "2025"),
                    (435.0, 607.0, "2025"),
                    (70.0, 575.0, "Property plant"),
                    (295.0, 575.0, "6,125,116"),
                    (435.0, 575.0, "2,403,622"),
                    (70.0, 550.0, "Inventories"),
                    (295.0, 550.0, "14,820,410"),
                    (435.0, 550.0, "7,912,300"),
                    (70.0, 525.0, "Trade receivables"),
                    (295.0, 525.0, "11,204,900"),
                    (435.0, 525.0, "5,310,115"),
                    (520.0, 40.0, "124"),
                ]
            ],
            extra_lines_per_page={1: header_box_lines},
        )
    )
    pmap = map_pdf_page_labels(pdf_file)

    # 1. Verify header-only 2x3 stub is penalized & filtered by extract_page_tables_with_pdfplumber
    stub_score = score_table_structure(
        (("Group", "", "Company"), ("2025", "2024", "2025")),
        page_text="Statement of Financial Position",
    )
    assert "HEADER_ONLY_TABLE_STUB" in stub_score.issues
    assert stub_score.confidence == Decimal("0.5000")

    extracted_plumber = extract_page_tables_with_pdfplumber(pdf_file, 1)
    assert all(len(t.rows) >= 4 for t in extracted_plumber)

    # 2. Full 10x6 Docling Balance Sheet with 4 bottom collapsed cells (conf=0.5500) must NOT
    #    be overwritten by a 2x3 header stub or an 8x4 label-less numeric sub-box.
    full_docling_rows = (
        ("", "", "Group", "Group", "Company", "Company"),
        ("As at 31 March", "Note", "2025", "2024", "2025", "2024"),
        ("Property, plant and equipment", "12", "6,125,116", "6,238,948", "2,403,622", "2,510,769"),
        ("Capital work in progress", "13", "336,298", "284,813", "-", "-"),
        ("Investment properties", "14", "1,828,750", "1,743,000", "639,750", "607,000"),
        ("Intangible assets", "15", "68,281", "68,281", "-", "-"),
        ("Inventories", "20", "14,820,410", "12,410,100", "7,912,300", "6,810,200"),
        ("Trade receivables", "21", "11,204,900", "9,880,120", "5,310,115", "4,902,400"),
        (
            "Total liabilities",
            "",
            "5,753,613",
            "5,394,658 7,261,728",
            "4,396,969",
            "5,061,500 5,949,147",
        ),
        (
            "Total equity and liabilities",
            "",
            "7,633,711 43,653,798",
            "38,268,232",
            "5,187,741 18,710,440",
            "17,381,407",
        ),
    )
    doc_table = RawExtractedTable(
        pdf_page_index=1,
        table_index_on_page=1,
        title="Statement of Financial Position",
        rows=full_docling_rows,
        extraction_method=ExtractionMethod.DOCLING,
    )

    def stub_and_labelless_plumber(_path: Path, page_idx: int) -> tuple[RawExtractedTable, ...]:
        return (
            RawExtractedTable(
                pdf_page_index=page_idx,
                table_index_on_page=1,
                title=None,
                rows=(("Group", "", "Company"), ("2025", "2024", "2025")),
                extraction_method=ExtractionMethod.PDFPLUMBER,
            ),
            RawExtractedTable(
                pdf_page_index=page_idx,
                table_index_on_page=2,
                title=None,
                rows=(
                    ("12", "6,125,116", "6,238,948", "2,403,622"),
                    ("13", "336,298", "284,813", "-"),
                    ("14", "1,828,750", "1,743,000", "639,750"),
                    ("15", "68,281", "68,281", "-"),
                    ("20", "14,820,410", "12,410,100", "7,912,300"),
                    ("21", "11,204,900", "9,880,120", "5,310,115"),
                    ("26", "5,753,613", "5,394,658", "4,396,969"),
                    ("27", "43,653,798", "38,268,232", "18,710,440"),
                ),
                extraction_method=ExtractionMethod.PDFPLUMBER,
            ),
        )

    resolved, excs = resolve_document_tables(
        pdf_file,
        report_id="ACL_AR_2025_V1",
        page_map=pmap,
        page_prose_by_index={1: "Statement of Financial Position (all amounts in LKR '000)"},
        docling_tables=(doc_table,),
        pdfplumber_extractor=stub_and_labelless_plumber,
    )
    assert len(resolved) == 1
    assert len(excs) == 0
    preserved = resolved[0]
    assert preserved.extraction_method == "DOCLING"
    assert preserved.fallback_triggered is True
    assert preserved.num_rows == 10
    assert preserved.num_cols == 6
    assert preserved.rows[2][0] == "Property, plant and equipment"
    assert preserved.rows[9][0] == "Total equity and liabilities"


def test_table_fallback_rejects_word_sliced_and_two_column_narrative_prose_and_scores_ranges(
    tmp_path: Path,
) -> None:
    """Regression test (ACL p.140): quantitative range schedules ('25 - 40') score 1.0000,
    and neither Case A nor Case B classifies word-sliced or 2-column narrative prose as tables.
    """
    # 1. Useful-life range schedule scores 1.0000 even when page prose mentions P&L
    useful_lives_rows = (
        ("Asset", "Years"),
        ("Factory buildings", "25 - 40"),
        ("Plant, machinery and accessories", "8 - 45"),
        ("Factory equipment", "8 - 10"),
        ("Motor vehicles", "4 - 5"),
    )
    range_score = score_table_structure(
        useful_lives_rows,
        page_text="Gains and losses on disposals are included in statement of profit or loss.",
    )
    assert range_score.confidence == Decimal("1.0000")
    assert range_score.numeric_cell_count == 4
    assert range_score.issues == ()

    # 2. Word-sliced text-gutter grid and clean 2-column prose grid both score < 0.5500
    word_sliced_rows = (
        ("", "Gains and losse", "s on dis", "posals are d", "etermined", "by 2.10"),
        ("", "comparing proc", "eeds wi", "th carrying a", "mount. Th", "ese are"),
        ("", "included in profi", "t or los", "s when rev", "alued asse", "ts are"),
        ("", "in other reserve", "s in res", "pect of thos", "e assets to", "retained"),
    )
    sliced_score = score_table_structure(word_sliced_rows)
    assert sliced_score.confidence < Decimal("0.5500")
    assert any(iss.startswith("WORD_SLICED_TEXT_COLUMNS(") for iss in sliced_score.issues)

    two_col_prose_rows = (
        (
            "Property plant and equipment are stated at historical cost less depreciation.",
            "Intangible assets acquired separately are measured on initial recognition at cost.",
        ),
        (
            "Subsequent costs are included in the asset carrying amount when probable.",
            "After initial recognition intangible assets are carried at cost less amortisation.",
        ),
        (
            "Land is not depreciated whereas buildings are depreciated on straight line basis.",
            "Gains or losses from derecognition are recognized in statement of profit or loss.",
        ),
        (
            "The assets residual values and useful lives are reviewed at each reporting date.",
            "Borrowing costs directly attributable to acquisition are capitalised under SLFRS.",
        ),
    )
    prose_score = score_table_structure(two_col_prose_rows, is_text_alignment_grid=True)
    assert prose_score.confidence < Decimal("0.5500")
    assert "NARRATIVE_PROSE_PSEUDO_TABLE" in prose_score.issues

    # Visual/ruled qualitative tables (e.g. Risk Matrix / Governance Checklist) stay 1.0000
    qualitative_docling_score = score_table_structure(two_col_prose_rows)
    assert qualitative_docling_score.confidence == Decimal("1.0000")

    # 3. Pure 2-column narrative PDF page mentioning "statement of profit or loss" & "Rs. '000"
    #    with 0 Docling tables must produce ZERO false-positive pdfplumber tables in Case A.
    prose_pdf = tmp_path / "acl_two_column_policies.pdf"
    prose_pdf.write_bytes(
        build_positioned_pdf(
            [
                [
                    (50.0, 700.0, "Accounting policies for statement of profit or loss (Rs. '000)"),
                    (50.0, 660.0, "Gains and losses on disposals are determined by comparing"),
                    (320.0, 660.0, "Intangible assets are recognized when future economic"),
                    (50.0, 640.0, "proceeds with carrying amount and recognized in profit"),
                    (320.0, 640.0, "benefits associated with the asset will flow to Group"),
                    (50.0, 620.0, "or loss during the reporting period under SLFRS rules"),
                    (320.0, 620.0, "and the cost of the asset can be reliably measured"),
                    (50.0, 600.0, "Residual values and useful lives are reviewed annually"),
                    (320.0, 600.0, "by management at the end of each financial reporting year"),
                    (520.0, 40.0, "138"),
                ]
            ]
        )
    )
    pmap = map_pdf_page_labels(prose_pdf)
    assert extract_page_tables_with_pdfplumber(prose_pdf, 1) == ()

    resolved_case_a, excs_case_a = resolve_document_tables(
        prose_pdf,
        report_id="ACL_AR_2025_V1",
        page_map=pmap,
        page_prose_by_index={1: "Accounting policies for statement of profit or loss (Rs. '000)"},
        docling_tables=(),
    )
    assert resolved_case_a == ()
    assert excs_case_a == ()
