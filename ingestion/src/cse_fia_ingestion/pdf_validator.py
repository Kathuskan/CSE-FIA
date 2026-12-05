"""Sequential, low-memory PDF integrity and scanned-page inspector (Stage 2, AR-09, DI-008).

Designed for macOS MacBook Air M3 unified memory discipline:
  * Streams SHA-256 hashing in 1 MiB chunks without loading full PDFs into RAM.
  * Opens 1 PDF at a time via ``pypdfium2`` and closes every ``PdfPage`` /
    ``PdfTextPage`` handle immediately after inspecting its character count.
  * Rejects missing/empty files, non-PDF files (missing ``%PDF-`` magic bytes, e.g.
    HTML error pages), corrupted/malformed PDFs, zero-page PDFs, and user-password
    encrypted PDFs.
  * Flags pages with strictly fewer than ``SCANNED_PAGE_CHAR_THRESHOLD`` (50)
    extractable characters so Stage 2 records ``SCANNED_PAGE`` exceptions for OCR
    and mandatory human review.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]

SCANNED_PAGE_CHAR_THRESHOLD = 50
HASH_CHUNK_BYTES = 1 << 20  # 1 MiB


class PdfFailureCode(StrEnum):
    """Deterministic classification when Stage 2 rejects a PDF."""

    FILE_NOT_FOUND = "FILE_NOT_FOUND"
    EMPTY_FILE = "EMPTY_FILE"
    INVALID_PDF_HEADER = "INVALID_PDF_HEADER"
    ENCRYPTED_PDF = "ENCRYPTED_PDF"
    CORRUPT_PDF = "CORRUPT_PDF"
    ZERO_PAGES = "ZERO_PAGES"


@dataclass(frozen=True, slots=True)
class LowDensityPage:
    """1-based page index and extractable character count below threshold."""

    pdf_page_index: int
    extractable_char_count: int


@dataclass(frozen=True, slots=True)
class PdfValidationProbe:
    """Result of Stage 2 PDF validity, encryption, and scan-density inspection."""

    is_valid: bool
    file_size_bytes: int
    page_count: int
    total_extractable_chars: int
    low_density_pages: tuple[LowDensityPage, ...]
    failure_code: PdfFailureCode | None = None
    failure_detail: str | None = None
    failed_page_index: int | None = None


def compute_file_sha256(pdf_path: Path) -> str:
    """Compute hex SHA-256 digest of ``pdf_path`` in streaming 1 MiB chunks."""
    digest = hashlib.sha256()
    with pdf_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def count_extractable_chars(raw_page_text: str) -> int:
    """Count extractable characters after collapsing whitespace runs."""
    return len(" ".join(raw_page_text.split()))


def _classify_pdfium_open_error(exc: Exception) -> tuple[PdfFailureCode, str]:
    msg = str(exc)
    low = msg.lower()
    if "password" in low or "security" in low:
        return (
            PdfFailureCode.ENCRYPTED_PDF,
            f"PDF is password-protected or uses an unsupported encryption lock: {msg}",
        )
    return (
        PdfFailureCode.CORRUPT_PDF,
        f"PDF failed integrity check and could not be opened by PDFium: {msg}",
    )


def inspect_pdf_integrity_and_density(
    pdf_path: Path,
    *,
    min_chars_per_page: int = SCANNED_PAGE_CHAR_THRESHOLD,
) -> PdfValidationProbe:
    """Validate PDF header, encryption, page tree, and per-page text density."""
    if min_chars_per_page < 1:
        raise ValueError("min_chars_per_page must be >= 1")

    if not pdf_path.is_file():
        return PdfValidationProbe(
            is_valid=False,
            file_size_bytes=0,
            page_count=0,
            total_extractable_chars=0,
            low_density_pages=(),
            failure_code=PdfFailureCode.FILE_NOT_FOUND,
            failure_detail=f"PDF file does not exist: {pdf_path}",
        )

    file_size = pdf_path.stat().st_size
    if file_size == 0:
        return PdfValidationProbe(
            is_valid=False,
            file_size_bytes=0,
            page_count=0,
            total_extractable_chars=0,
            low_density_pages=(),
            failure_code=PdfFailureCode.EMPTY_FILE,
            failure_detail="PDF file is empty (0 bytes).",
        )

    with pdf_path.open("rb") as handle:
        magic = handle.read(5)
    if magic != b"%PDF-":
        return PdfValidationProbe(
            is_valid=False,
            file_size_bytes=file_size,
            page_count=0,
            total_extractable_chars=0,
            low_density_pages=(),
            failure_code=PdfFailureCode.INVALID_PDF_HEADER,
            failure_detail=(
                "File does not start with %PDF- magic bytes "
                "(likely an HTML error page or non-PDF binary)."
            ),
        )

    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as exc:
        code, detail = _classify_pdfium_open_error(exc)
        return PdfValidationProbe(
            is_valid=False,
            file_size_bytes=file_size,
            page_count=0,
            total_extractable_chars=0,
            low_density_pages=(),
            failure_code=code,
            failure_detail=detail,
        )

    try:
        page_count = len(doc)
        if page_count <= 0:
            return PdfValidationProbe(
                is_valid=False,
                file_size_bytes=file_size,
                page_count=0,
                total_extractable_chars=0,
                low_density_pages=(),
                failure_code=PdfFailureCode.ZERO_PAGES,
                failure_detail="PDF contains 0 pages.",
            )

        total_chars = 0
        low_pages: list[LowDensityPage] = []

        for zero_idx in range(page_count):
            one_based_page = zero_idx + 1
            page = None
            textpage = None
            try:
                page = doc[zero_idx]
                textpage = page.get_textpage()
                raw_text = str(textpage.get_text_bounded())
            except Exception as exc:
                return PdfValidationProbe(
                    is_valid=False,
                    file_size_bytes=file_size,
                    page_count=page_count,
                    total_extractable_chars=total_chars,
                    low_density_pages=tuple(low_pages),
                    failure_code=PdfFailureCode.CORRUPT_PDF,
                    failure_detail=(
                        f"Corrupted page tree or unreadable content stream on page "
                        f"{one_based_page}: {exc}"
                    ),
                    failed_page_index=one_based_page,
                )
            finally:
                if textpage is not None:
                    textpage.close()
                if page is not None:
                    page.close()

            char_count = count_extractable_chars(raw_text)
            total_chars += char_count
            if char_count < min_chars_per_page:
                low_pages.append(
                    LowDensityPage(
                        pdf_page_index=one_based_page,
                        extractable_char_count=char_count,
                    )
                )

        return PdfValidationProbe(
            is_valid=True,
            file_size_bytes=file_size,
            page_count=page_count,
            total_extractable_chars=total_chars,
            low_density_pages=tuple(low_pages),
        )
    finally:
        doc.close()
