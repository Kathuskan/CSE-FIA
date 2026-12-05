"""Comprehensive unit and CLI integration tests for T-005 Stage 1-2 PDF ingestion.

Verifies:
  1. Valid PDF transitions ``[*] -> STAGED -> PROCESSING`` with zero exceptions.
  2. Scanned-page detection uses the confirmed ``< 50`` extractable characters/page
     threshold (``0`` and ``49`` flagged to ``INGESTION_EXCEPTION`` as ``SCANNED_PAGE`` /
     ``OPEN`` with 1-based ``pdf_page_index``; ``50`` and ``120`` pass unflagged).
  3. SHA-256 duplicate PDFs are rejected safely (``DUPLICATE_REJECTED``), preserve the
     existing ``AnnualReport`` state, and log an ``OPEN`` ``DUPLICATE`` exception.
  4. Empty files, HTML error pages saved as ``.pdf``, and corrupted PDFs transition
     ``STAGED -> REJECTED`` cleanly with ``PARSER_ERROR`` exceptions.
  5. Password-encrypted PDFs transition ``STAGED -> REJECTED`` cleanly with
     ``ENCRYPTED_PDF`` ``PARSER_ERROR`` exceptions.
  6. State-machine transition guard rejects calling Stage 2 on non-``STAGED`` reports,
     and updated PDFs for the same ``(ticker, fiscal_year)`` auto-increment
     ``report_version`` (``V1 -> V2``).
  7. Offline CLI subcommands (``ingest``, ``ingest-manifest``, ``status``) and JSON/text
     outputs work deterministically with synthetic test PDFs (zero private PDFs needed).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from cse_fia.db import (
    AnnualReport,
    ExceptionResolutionStatus,
    ExceptionType,
    IngestionException,
    ReportLifecycleState,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia.seeds import seed_reference_data
from cse_fia_ingestion import (
    SCANNED_PAGE_CHAR_THRESHOLD,
    IngestionError,
    IngestionOutcome,
    InvalidLifecycleTransitionError,
    PdfFailureCode,
    PdfIngestionRequest,
    ingest_and_validate_pdf,
    stage_document_ingestion,
    validate_staged_document,
)
from cse_fia_ingestion.cli import EXIT_ERROR, EXIT_OK, EXIT_REJECTED
from cse_fia_ingestion.cli import main as cli_main


def build_synthetic_text_pdf(page_texts: list[str]) -> bytes:
    """Construct a valid uncompressed PDF 1.4 with exact Helvetica text per page."""
    n = len(page_texts)
    objs: list[bytes] = []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {n} >>\nendobj\n".encode("ascii"))
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for i, txt in enumerate(page_texts):
        page_obj_num = 4 + 2 * i
        stream_obj_num = page_obj_num + 1
        escaped = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_data = f"BT /F1 12 Tf 36 700 Td ({escaped}) Tj ET".encode("latin1")
        page_obj = (
            f"{page_obj_num} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_obj_num} 0 R >>\nendobj\n"
        ).encode("ascii")
        stream_obj = (
            f"{stream_obj_num} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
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


def build_synthetic_encrypted_pdf() -> bytes:
    """Construct a minimal PDF 1.4 locked with a Standard security handler."""
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>\nendobj\n",
        (
            b"4 0 obj\n<< /Filter /Standard /V 1 /R 2 /Length 40 "
            b"/O <" + b"11" * 32 + b"> /U <" + b"22" * 32 + b"> /P -4 >>\nendobj\n"
        ),
    ]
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
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Encrypt 4 0 R "
        f"/ID [<{'aa' * 16}> <{'aa' * 16}>] >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")
    return body + xref + trailer


@pytest.fixture
def db_session_factory(tmp_path: Path) -> sessionmaker[Session]:
    engine = create_write_engine(f"sqlite:///{tmp_path / 'ingest_test.db'}")
    init_db(engine)
    factory = create_write_session_factory(engine)
    with factory() as session:
        seed_reference_data(session)
    return factory


def test_confirmed_scan_threshold_constant() -> None:
    assert SCANNED_PAGE_CHAR_THRESHOLD == 50


def test_stage1_staged_to_stage2_processing_and_exact_50_char_scan_threshold(
    tmp_path: Path, db_session_factory: sessionmaker[Session]
) -> None:
    # Page 1: 0 chars (flagged), Page 2: 49 chars (flagged),
    # Page 3: 50 chars (passes), Page 4: 90 chars (passes)
    pdf_file = tmp_path / "comb_2024.pdf"
    pdf_file.write_bytes(
        build_synthetic_text_pdf(["", "X" * 49, "Y" * 50, "Commercial Bank Report " * 4])
    )

    req = PdfIngestionRequest(
        ticker="COMB",
        fiscal_year=2024,
        period_end_date=date(2024, 12, 31),
        report_publication_date=date(2025, 3, 7),
        report_title="Commercial Bank of Ceylon PLC Annual Report 2024",
        pdf_path=pdf_file,
        official_source_url="https://www.combank.lk/ar2024.pdf",
    )

    with db_session_factory() as session:
        # Step-by-step verification of STAGED -> PROCESSING transition
        s1 = stage_document_ingestion(session, req)
        assert s1.staged is True
        assert s1.lifecycle_state == ReportLifecycleState.STAGED.value
        assert s1.report_id == "COMB_AR_2024_V1"

        staged_row = session.get(AnnualReport, s1.report_id)
        assert staged_row is not None
        assert staged_row.lifecycle_state == ReportLifecycleState.STAGED.value

        s2 = validate_staged_document(session, s1.report_id)
        assert s2.previous_state == ReportLifecycleState.STAGED.value
        assert s2.lifecycle_state == ReportLifecycleState.PROCESSING.value
        assert s2.page_count == 4
        assert s2.scanned_page_indices == (1, 2)
        assert len(s2.exception_ids) == 2

        exceptions = session.scalars(
            select(IngestionException)
            .where(IngestionException.report_id == s1.report_id)
            .order_by(IngestionException.pdf_page_index)
        ).all()
        assert len(exceptions) == 2
        assert [e.pdf_page_index for e in exceptions] == [1, 2]
        assert all(e.exception_type == ExceptionType.SCANNED_PAGE.value for e in exceptions)
        assert all(e.resolution_status == ExceptionResolutionStatus.OPEN.value for e in exceptions)
        assert "0 extractable characters (< 50 threshold)" in exceptions[0].details
        assert "49 extractable characters (< 50 threshold)" in exceptions[1].details

        # Re-running Stage 2 on a PROCESSING report must be blocked by state-machine guard
        with pytest.raises(InvalidLifecycleTransitionError):
            validate_staged_document(session, s1.report_id)


def test_duplicate_sha256_handled_safely_and_version_increment(
    tmp_path: Path, db_session_factory: sessionmaker[Session]
) -> None:
    pdf_v1 = tmp_path / "hnb_2024_v1.pdf"
    pdf_v1.write_bytes(build_synthetic_text_pdf(["Hatton National Bank Annual Report 2024 " * 3]))

    pdf_dup_copy = tmp_path / "hnb_2024_duplicate_copy.pdf"
    pdf_dup_copy.write_bytes(pdf_v1.read_bytes())

    pdf_v2 = tmp_path / "hnb_2024_v2_revised.pdf"
    pdf_v2.write_bytes(
        build_synthetic_text_pdf(["Hatton National Bank Revised Annual Report 2024 " * 3])
    )

    with db_session_factory() as session:
        first = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="HNB",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="HNB Annual Report 2024",
                pdf_path=pdf_v1,
                official_source_url="https://www.hnb.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )
        assert first.outcome == IngestionOutcome.PROCESSING
        assert first.report_version == 1
        assert first.scanned_page_count == 0

        # Submitting identical SHA-256 binary (even under another ticker/year) is rejected safely
        dup = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="SAMP",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="Accidental Duplicate Upload",
                pdf_path=pdf_dup_copy,
                official_source_url="https://www.sampath.lk/ar2024.pdf",
            ),
            ensure_seeded=False,
        )
        assert dup.outcome == IngestionOutcome.DUPLICATE_REJECTED
        assert dup.duplicate_of_report_id == first.report_id
        assert dup.failure_code == "DUPLICATE_SHA256"

        # Original report remains in PROCESSING; DUPLICATE exception logged as OPEN
        orig_report = session.get(AnnualReport, first.report_id)
        assert orig_report is not None
        assert orig_report.lifecycle_state == ReportLifecycleState.PROCESSING.value
        dup_excs = session.scalars(
            select(IngestionException).where(
                IngestionException.report_id == first.report_id,
                IngestionException.exception_type == ExceptionType.DUPLICATE.value,
            )
        ).all()
        assert len(dup_excs) == 1
        assert dup_excs[0].resolution_status == ExceptionResolutionStatus.OPEN.value

        # Explicit conflicting version=1 with a different PDF raises clean IngestionError
        with pytest.raises(IngestionError, match="already exists"):
            ingest_and_validate_pdf(
                session,
                PdfIngestionRequest(
                    ticker="HNB",
                    fiscal_year=2024,
                    period_end_date=date(2024, 12, 31),
                    report_title="HNB Annual Report 2024 Conflicting V1",
                    report_version=1,
                    pdf_path=pdf_v2,
                    official_source_url="https://www.hnb.lk/ar2024_v2.pdf",
                ),
                ensure_seeded=False,
            )

        # Auto-versioned re-ingestion of revised PDF succeeds as V2
        second = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="HNB",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title="HNB Annual Report 2024 Revised",
                pdf_path=pdf_v2,
                official_source_url="https://www.hnb.lk/ar2024_v2.pdf",
            ),
            ensure_seeded=False,
        )
        assert second.outcome == IngestionOutcome.PROCESSING
        assert second.report_version == 2
        assert second.report_id == "HNB_AR_2024_V2"


@pytest.mark.parametrize(
    ("filename", "payload", "expected_code"),
    [
        ("empty.pdf", b"", PdfFailureCode.EMPTY_FILE),
        (
            "html_error.pdf",
            b"<!DOCTYPE html><html><body>404 Not Found</body></html>",
            PdfFailureCode.INVALID_PDF_HEADER,
        ),
        (
            "corrupt.pdf",
            b"%PDF-1.7\n1 0 obj\n<<corrupted xref stream>>",
            PdfFailureCode.CORRUPT_PDF,
        ),
        (
            "encrypted.pdf",
            build_synthetic_encrypted_pdf(),
            PdfFailureCode.ENCRYPTED_PDF,
        ),
    ],
)
def test_corrupt_html_empty_and_encrypted_pdfs_transition_staged_to_rejected(
    tmp_path: Path,
    db_session_factory: sessionmaker[Session],
    filename: str,
    payload: bytes,
    expected_code: PdfFailureCode,
) -> None:
    bad_pdf = tmp_path / filename
    bad_pdf.write_bytes(payload)

    with db_session_factory() as session:
        result = ingest_and_validate_pdf(
            session,
            PdfIngestionRequest(
                ticker="DIAL",
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                report_title=f"Bad Report ({filename})",
                pdf_path=bad_pdf,
                official_source_url=f"https://www.dialog.lk/{filename}",
            ),
            ensure_seeded=False,
        )
        assert result.outcome == IngestionOutcome.REJECTED
        assert result.lifecycle_state == ReportLifecycleState.REJECTED.value
        assert result.failure_code == expected_code.value

        db_report = session.get(AnnualReport, result.report_id)
        assert db_report is not None
        assert db_report.lifecycle_state == ReportLifecycleState.REJECTED.value

        excs = session.scalars(
            select(IngestionException).where(IngestionException.report_id == result.report_id)
        ).all()
        assert len(excs) == 1
        assert excs[0].exception_type == ExceptionType.PARSER_ERROR.value
        assert excs[0].resolution_status == ExceptionResolutionStatus.OPEN.value
        assert expected_code.value in excs[0].details


def test_offline_cli_ingest_manifest_and_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_url = f"sqlite:///{tmp_path / 'cli.db'}"

    jkh_pdf = tmp_path / "jkh_2025_26.pdf"
    jkh_pdf.write_bytes(
        build_synthetic_text_pdf(["", "John Keells Holdings PLC Annual Report 2025/26 " * 3])
    )
    acl_pdf = tmp_path / "acl_2025_26.pdf"
    acl_pdf.write_bytes(build_synthetic_text_pdf(["ACL Cables PLC Annual Report 2025/26 " * 3]))

    # 1. Single PDF CLI ingestion with --json
    rc_single = cli_main(
        [
            "ingest",
            "--ticker",
            "JKH",
            "--fiscal-year",
            "2026",
            "--period-end-date",
            "2026-03-31",
            "--publication-date",
            "2026-05-26",
            "--report-title",
            "John Keells Holdings PLC Annual Report 2025/26",
            "--pdf-path",
            str(jkh_pdf),
            "--official-source-url",
            "https://www.keells.com/jkh_2025_26.pdf",
            "--report-id",
            "JKH_AR_2025_26",
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_single == EXIT_OK
    single_out = json.loads(capsys.readouterr().out)
    assert single_out["outcome"] == "PROCESSING"
    assert single_out["report_id"] == "JKH_AR_2025_26"
    assert single_out["scanned_page_indices"] == [1]

    # 2. Duplicate submission via CLI returns EXIT_REJECTED (2)
    rc_dup = cli_main(
        [
            "ingest",
            "--ticker",
            "JKH",
            "--fiscal-year",
            "2026",
            "--period-end-date",
            "2026-03-31",
            "--report-title",
            "Duplicate JKH Upload",
            "--pdf-path",
            str(jkh_pdf),
            "--official-source-url",
            "https://www.keells.com/jkh_2025_26.pdf",
            "--database-url",
            db_url,
        ]
    )
    assert rc_dup == EXIT_REJECTED
    _ = capsys.readouterr()

    # 3. Manifest ingestion (split-year "2025/26" -> closing year 2026)
    manifest_file = tmp_path / "mini_manifest.json"
    manifest_file.write_text(
        json.dumps(
            {
                "reports": [
                    {
                        "report_id": "ACL_AR_2025_26",
                        "ticker": "ACL",
                        "financial_year": "2025/26",
                        "fiscal_year_end": "2026-03-31",
                        "publication_date": "2026-08-31",
                        "report_title": "ACL Cables PLC Annual Report 2025/26",
                        "local_path": acl_pdf.name,
                        "official_source_url": "https://acl.lk/ar_2025_26.pdf",
                    }
                ]
            }
        )
    )
    rc_manifest = cli_main(
        [
            "ingest-manifest",
            "--manifest",
            str(manifest_file),
            "--repo-root",
            str(tmp_path),
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_manifest == EXIT_OK
    manifest_out = json.loads(capsys.readouterr().out)
    assert manifest_out["processing"] == 1
    assert manifest_out["results"][0]["fiscal_year"] == 2026

    # 4. Status subcommand lists both ingested reports and open exceptions
    rc_status = cli_main(["status", "--database-url", db_url, "--json"])
    assert rc_status == EXIT_OK
    status_out = json.loads(capsys.readouterr().out)
    by_id = {r["report_id"]: r for r in status_out["reports"]}
    assert set(by_id.keys()) == {"ACL_AR_2025_26", "JKH_AR_2025_26"}
    # JKH has 1 SCANNED_PAGE + 1 DUPLICATE = 2 open exceptions; ACL has 0
    assert by_id["JKH_AR_2025_26"]["open_exceptions"] == 2
    assert by_id["ACL_AR_2025_26"]["open_exceptions"] == 0

    # 5. Missing PDF path returns EXIT_ERROR (1)
    rc_missing = cli_main(
        [
            "ingest",
            "--ticker",
            "COMB",
            "--fiscal-year",
            "2025",
            "--period-end-date",
            "2025-12-31",
            "--report-title",
            "Missing File",
            "--pdf-path",
            str(tmp_path / "does_not_exist.pdf"),
            "--official-source-url",
            "https://www.combank.lk/missing.pdf",
            "--database-url",
            db_url,
        ]
    )
    assert rc_missing == EXIT_ERROR
