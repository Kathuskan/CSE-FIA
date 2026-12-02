#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["pypdfium2==4.30.0"]
# ///
"""T-002 Batch 1 annual-report validation and inventory builder (offline, read-only).

Reads ``docs/acquisition/T-002-batch1/sources.json`` and inspects every locally
acquired PDF under ``data/raw/annual_reports/batch1/`` (git-ignored). Produces
committable ``manifest.json`` and ``manifest.csv`` containing provenance,
checksums, completeness, reporting-scope flags, and integrity validation results
without copying raw PDF content or extracting financial figures.

Usage (pypdfium2 is resolved ephemerally by uv; not a runtime project dependency):
    uv run --no-project scripts/audit_annual_reports.py \
        --sources docs/acquisition/T-002-batch1/sources.json \
        --out-dir docs/acquisition/T-002-batch1
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-not-found]

REPO_ROOT = Path(__file__).resolve().parent.parent
LOW_DENSITY_CHARS = 50
IDENTITY_SCAN_PAGES = 15


@dataclass
class AuditResult:
    report_id: str
    ticker: str
    company_name: str
    financial_year: str
    fiscal_year_end: str
    report_title: str
    document_type: str
    reporting_scope: str
    source_type: str
    official_source_url: str
    publication_date: str
    auditor_signoff_date: str
    download_date: str
    local_path: str
    original_filename: str
    filename_anomaly: str = ""
    exists: bool = False
    file_size_bytes: int = 0
    file_sha256: str = ""
    pdf_header: str = ""
    pdf_magic_ok: bool = False
    opens_ok: bool = False
    encrypted: bool = False
    page_count: int = 0
    pages_low_text_density: int = 0
    pages_zero_text: int = 0
    low_density_ratio: float = 0.0
    total_text_chars: int = 0
    has_auditor_report: bool = False
    has_income_or_pl_statement: bool = False
    has_financial_position_statement: bool = False
    has_cash_flow_statement: bool = False
    has_consolidated_group_scope: bool = False
    has_standalone_company_or_bank_scope: bool = False
    complete_annual_report: bool = False
    identity_company_match: bool = False
    identity_year_match: bool = False
    identity_evidence: list[str] = field(default_factory=list)
    duplicate_of: str = ""
    validation_status: str = "PENDING"
    validation_notes: list[str] = field(default_factory=list)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def detect_filename_anomaly(filename: str) -> str:
    issues: list[str] = []
    if filename != filename.strip():
        issues.append("leading_or_trailing_whitespace")
    if filename.lower().endswith(".pdf.pdf"):
        issues.append("double_pdf_extension")
    return ",".join(issues)


def inspect_pdf(path: Path, result: AuditResult, entry: dict[str, Any]) -> None:
    with path.open("rb") as handle:
        head_bytes = handle.read(8)
    result.pdf_header = head_bytes.decode("latin1", errors="replace").strip()
    result.pdf_magic_ok = head_bytes.startswith(b"%PDF-")
    if not result.pdf_magic_ok:
        result.validation_notes.append("missing %PDF- header (HTML error page or non-PDF)")
        return

    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        result.encrypted = "password" in str(exc).lower()
        result.validation_notes.append(f"PDFium failed to open: {exc}")
        return

    try:
        result.opens_ok = True
        result.page_count = len(doc)
        head_text: list[str] = []

        for index in range(result.page_count):
            page = doc[index]
            textpage = page.get_textpage()
            text = str(textpage.get_text_bounded())
            textpage.close()
            page.close()

            stripped = text.strip()
            chars = len(stripped)
            result.total_text_chars += chars
            if chars < LOW_DENSITY_CHARS:
                result.pages_low_text_density += 1
            if chars == 0:
                result.pages_zero_text += 1
            if index < IDENTITY_SCAN_PAGES:
                head_text.append(stripped)

            low = stripped.lower()
            if "independent auditor" in low:
                result.has_auditor_report = True
            if (
                "income statement" in low
                or "statement of profit or loss" in low
                or "statement of comprehensive income" in low
            ):
                result.has_income_or_pl_statement = True
            if "statement of financial position" in low:
                result.has_financial_position_statement = True
                if "group" in low or "consolidated" in low:
                    result.has_consolidated_group_scope = True
                if "company" in low or "bank" in low:
                    result.has_standalone_company_or_bank_scope = True
            if "statement of cash flows" in low:
                result.has_cash_flow_statement = True

        if result.page_count > 0:
            result.low_density_ratio = round(result.pages_low_text_density / result.page_count, 4)

        result.complete_annual_report = (
            result.page_count >= 150
            and result.has_auditor_report
            and result.has_income_or_pl_statement
            and result.has_financial_position_statement
            and result.has_cash_flow_statement
        )

        haystack = " ".join(" ".join(head_text).split()).lower()
        for needle in entry.get("identity_terms", []):
            if needle.lower() in haystack:
                result.identity_evidence.append(f"company:'{needle}'")
                result.identity_company_match = True
        for needle in entry.get("year_terms", []):
            if needle.lower() in haystack:
                result.identity_evidence.append(f"year:'{needle}'")
                result.identity_year_match = True
    finally:
        doc.close()


def audit(sources: list[dict[str, Any]]) -> list[AuditResult]:
    results: list[AuditResult] = []
    for entry in sources:
        local = REPO_ROOT / entry["local_path"]
        orig_name = Path(entry["local_path"]).name
        anomaly = detect_filename_anomaly(orig_name)
        result = AuditResult(
            report_id=entry["report_id"],
            ticker=entry["ticker"],
            company_name=entry["company_name"],
            financial_year=entry["financial_year"],
            fiscal_year_end=entry["fiscal_year_end"],
            report_title=entry["report_title"],
            document_type=entry["document_type"],
            reporting_scope=entry["reporting_scope"],
            source_type=entry["source_type"],
            official_source_url=entry["official_source_url"],
            publication_date=entry.get("publication_date", ""),
            auditor_signoff_date=entry.get("auditor_signoff_date", ""),
            download_date=entry.get("download_date", ""),
            local_path=entry["local_path"],
            original_filename=orig_name,
            filename_anomaly=anomaly,
        )
        if anomaly:
            result.validation_notes.append(f"filename_anomaly:{anomaly} (preserved as downloaded)")
        result.exists = local.is_file()
        if result.exists:
            result.file_size_bytes = local.stat().st_size
            result.file_sha256 = sha256_of(local)
            inspect_pdf(local, result, entry)
        else:
            result.validation_notes.append("file not found locally")
        results.append(result)

    by_hash: dict[str, list[AuditResult]] = defaultdict(list)
    for result in results:
        if result.file_sha256:
            by_hash[result.file_sha256].append(result)
    for group in by_hash.values():
        for dup in group[1:]:
            dup.duplicate_of = group[0].report_id
            dup.validation_notes.append(f"duplicate SHA-256 of {group[0].report_id}")

    for result in results:
        passed = (
            result.exists
            and result.pdf_magic_ok
            and result.opens_ok
            and not result.encrypted
            and result.complete_annual_report
            and result.has_consolidated_group_scope
            and result.has_standalone_company_or_bank_scope
            and result.identity_company_match
            and result.identity_year_match
            and not result.duplicate_of
        )
        result.validation_status = "VALID" if passed else "FAILED"
        if result.low_density_ratio > 0.10:
            result.validation_notes.append(
                f"{result.pages_low_text_density} low-text pages (<{LOW_DENSITY_CHARS} chars); "
                "OCR candidates for T-006"
            )
    return results


CSV_FIELDS = [
    "report_id",
    "ticker",
    "company_name",
    "financial_year",
    "fiscal_year_end",
    "report_title",
    "document_type",
    "reporting_scope",
    "source_type",
    "official_source_url",
    "publication_date",
    "auditor_signoff_date",
    "download_date",
    "local_path",
    "original_filename",
    "filename_anomaly",
    "file_size_bytes",
    "file_sha256",
    "pdf_header",
    "pdf_magic_ok",
    "opens_ok",
    "encrypted",
    "page_count",
    "pages_low_text_density",
    "pages_zero_text",
    "low_density_ratio",
    "total_text_chars",
    "complete_annual_report",
    "has_consolidated_group_scope",
    "has_standalone_company_or_bank_scope",
    "identity_company_match",
    "identity_year_match",
    "duplicate_of",
    "validation_status",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    sources = json.loads(args.sources.read_text())["reports"]
    results = audit(sources)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    valid_count = sum(1 for r in results if r.validation_status == "VALID")
    payload = {
        "manifest": "CSE-FIA Batch 1 Annual Report Validation & Provenance Manifest (T-002)",
        "target_report_count": 18,
        "acquired_report_count": len(results),
        "valid_report_count": valid_count,
        "unique_sha256_count": len({r.file_sha256 for r in results if r.file_sha256}),
        "duplicate_count": sum(1 for r in results if r.duplicate_of),
        "pdf_engine": f"pypdfium2 {pdfium.V_PYPDFIUM2} (libpdfium {pdfium.V_LIBPDFIUM})",
        "low_density_threshold_chars": LOW_DENSITY_CHARS,
        "reports": [asdict(r) for r in results],
    }
    (args.out_dir / "manifest.json").write_text(json.dumps(payload, indent=2) + "\n")
    with (args.out_dir / "manifest.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for result in results:
            writer.writerow(asdict(result))

    for r in results:
        notes = "; ".join(r.validation_notes)
        print(
            f"{r.validation_status:6} {r.report_id:15} pages={r.page_count:4} "
            f"low={r.pages_low_text_density:2} size={r.file_size_bytes:>10} "
            f"{r.file_sha256[:12]} {notes}"
        )
    print(f"{valid_count}/{len(results)} reports VALID")
    return 0 if valid_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
