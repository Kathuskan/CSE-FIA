"""Deterministic Stage 3-4 parsed-document disk cache (T-006).

Approved cache specification:
  * **Location:** ``data/cache/parsed/<file_sha256>/``
  * **Invalidation:** Keyed deterministically on ``file_sha256`` plus parser and
    extraction configuration version metadata (``docling``, ``docling-core``,
    ``pdfplumber``, ``pypdfium2``, ``rapidocr``, ``onnxruntime``, ``ocrmac``,
    and canonical extraction configuration fingerprint).
  * **Zero partial output:** Writes into a temporary staging directory first and
    atomically promotes into ``<file_sha256>/`` only after ``document.md``,
    ``document.json``, and ``manifest.json`` (with ``artifact_sha256`` and
    ``completeness_marker='COMPLETE'``) are completely flushed.
"""

from __future__ import annotations

import hashlib
import importlib.metadata as importlib_md
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from cse_fia_ingestion.ocr_engine import OcrPageResult
from cse_fia_ingestion.page_mapper import DocumentPageMap
from cse_fia_ingestion.table_fallback import ResolvedTableArtifact

CACHE_SCHEMA_VERSION = "1.0.0"
DEFAULT_PARSE_CACHE_ROOT = Path("data/cache/parsed")


class CacheLookupStatus(StrEnum):
    """Result of inspecting ``data/cache/parsed/<file_sha256>/``."""

    HIT = "HIT"
    MISS = "MISS"
    INVALIDATED_VERSION_MISMATCH = "INVALIDATED_VERSION_MISMATCH"
    INVALIDATED_CONFIG_MISMATCH = "INVALIDATED_CONFIG_MISMATCH"
    INVALIDATED_CORRUPT = "INVALIDATED_CORRUPT"


@dataclass(frozen=True, slots=True)
class ExtractionConfigSpec:
    """Canonical configuration parameters governing cache invalidation."""

    timeout_seconds: int
    ocr_primary_engine: str
    ocr_fallback_engine: str
    ocr_render_scale: str
    scanned_page_indices: tuple[int, ...]
    table_fallback_threshold: Decimal
    min_acceptable_table_confidence: Decimal
    page_range: tuple[int, int] | None = None

    def to_canonical_dict(self) -> dict[str, Any]:
        # Note: timeout_seconds does not alter deterministic parse output when successful,
        # whereas OCR backends, render scale, flagged pages, table thresholds, and page_range do.
        return {
            "ocr_primary_engine": self.ocr_primary_engine,
            "ocr_fallback_engine": self.ocr_fallback_engine,
            "ocr_render_scale": self.ocr_render_scale,
            "scanned_page_indices": list(sorted(set(self.scanned_page_indices))),
            "table_fallback_threshold": str(self.table_fallback_threshold),
            "min_acceptable_table_confidence": str(self.min_acceptable_table_confidence),
            "page_range": list(self.page_range) if self.page_range is not None else None,
        }

    def fingerprint(self) -> str:
        encoded = json.dumps(self.to_canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CacheVersionMetadata:
    """Parser package versions and configuration fingerprint stored in cache manifest."""

    cache_schema_version: str
    docling_version: str
    docling_core_version: str
    pdfplumber_version: str
    pypdfium2_version: str
    rapidocr_version: str
    onnxruntime_version: str
    ocrmac_version: str
    config_fingerprint: str
    config_snapshot: dict[str, Any]

    def parser_tuple(self) -> tuple[str, ...]:
        return (
            self.cache_schema_version,
            self.docling_version,
            self.docling_core_version,
            self.pdfplumber_version,
            self.pypdfium2_version,
            self.rapidocr_version,
            self.onnxruntime_version,
            self.ocrmac_version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "cache_schema_version": self.cache_schema_version,
            "docling_version": self.docling_version,
            "docling_core_version": self.docling_core_version,
            "pdfplumber_version": self.pdfplumber_version,
            "pypdfium2_version": self.pypdfium2_version,
            "rapidocr_version": self.rapidocr_version,
            "onnxruntime_version": self.onnxruntime_version,
            "ocrmac_version": self.ocrmac_version,
            "config_fingerprint": self.config_fingerprint,
            "config_snapshot": self.config_snapshot,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> CacheVersionMetadata:
        return cls(
            cache_schema_version=str(payload["cache_schema_version"]),
            docling_version=str(payload["docling_version"]),
            docling_core_version=str(payload["docling_core_version"]),
            pdfplumber_version=str(payload["pdfplumber_version"]),
            pypdfium2_version=str(payload["pypdfium2_version"]),
            rapidocr_version=str(payload["rapidocr_version"]),
            onnxruntime_version=str(payload["onnxruntime_version"]),
            ocrmac_version=str(payload["ocrmac_version"]),
            config_fingerprint=str(payload["config_fingerprint"]),
            config_snapshot=dict(payload.get("config_snapshot") or {}),
        )


def _installed_version(dist_name: str) -> str:
    try:
        return importlib_md.version(dist_name)
    except importlib_md.PackageNotFoundError:
        return "not-installed"


def build_runtime_cache_metadata(config: ExtractionConfigSpec) -> CacheVersionMetadata:
    """Capture current installed parser/OCR versions and config fingerprint."""
    return CacheVersionMetadata(
        cache_schema_version=CACHE_SCHEMA_VERSION,
        docling_version=_installed_version("docling"),
        docling_core_version=_installed_version("docling-core"),
        pdfplumber_version=_installed_version("pdfplumber"),
        pypdfium2_version=_installed_version("pypdfium2"),
        rapidocr_version=_installed_version("rapidocr"),
        onnxruntime_version=_installed_version("onnxruntime"),
        ocrmac_version=_installed_version("ocrmac"),
        config_fingerprint=config.fingerprint(),
        config_snapshot=config.to_canonical_dict(),
    )


@dataclass(frozen=True, slots=True)
class ProseSegmentArtifact:
    """Extracted prose or heading block retaining dual page provenance."""

    segment_id: str
    pdf_page_index: int
    printed_page_label: str | None
    display_page_label: str
    segment_type: str
    text: str
    source_engine: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "pdf_page_index": self.pdf_page_index,
            "printed_page_label": self.printed_page_label,
            "display_page_label": self.display_page_label,
            "segment_type": self.segment_type,
            "text": self.text,
            "source_engine": self.source_engine,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ProseSegmentArtifact:
        raw_printed = payload.get("printed_page_label")
        return cls(
            segment_id=str(payload["segment_id"]),
            pdf_page_index=int(payload["pdf_page_index"]),
            printed_page_label=str(raw_printed) if raw_printed is not None else None,
            display_page_label=str(payload["display_page_label"]),
            segment_type=str(payload["segment_type"]),
            text=str(payload["text"]),
            source_engine=str(payload["source_engine"]),
        )


@dataclass(frozen=True, slots=True)
class ParsedPageSummary:
    """Per-page summary preserving physical index, printed label, prose & table counts."""

    pdf_page_index: int
    printed_page_label: str | None
    display_page_label: str
    label_kind: str
    prose_char_count: int
    table_count: int
    was_ocr_targeted: bool
    ocr_engine_used: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pdf_page_index": self.pdf_page_index,
            "printed_page_label": self.printed_page_label,
            "display_page_label": self.display_page_label,
            "label_kind": self.label_kind,
            "prose_char_count": self.prose_char_count,
            "table_count": self.table_count,
            "was_ocr_targeted": self.was_ocr_targeted,
            "ocr_engine_used": self.ocr_engine_used,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ParsedPageSummary:
        raw_printed = payload.get("printed_page_label")
        raw_ocr = payload.get("ocr_engine_used")
        return cls(
            pdf_page_index=int(payload["pdf_page_index"]),
            printed_page_label=str(raw_printed) if raw_printed is not None else None,
            display_page_label=str(payload["display_page_label"]),
            label_kind=str(payload["label_kind"]),
            prose_char_count=int(payload["prose_char_count"]),
            table_count=int(payload["table_count"]),
            was_ocr_targeted=bool(payload["was_ocr_targeted"]),
            ocr_engine_used=str(raw_ocr) if raw_ocr is not None else None,
        )


@dataclass(frozen=True, slots=True)
class ParsedDocumentArtifact:
    """Complete Stage 3-4 extracted artifact persisted in ``document.json``."""

    report_id: str
    ticker: str
    fiscal_year: int
    file_sha256: str
    page_count: int
    extracted_page_range: tuple[int, int]
    page_map: DocumentPageMap
    pages: tuple[ParsedPageSummary, ...]
    prose_segments: tuple[ProseSegmentArtifact, ...]
    tables: tuple[ResolvedTableArtifact, ...]
    ocr_results: tuple[OcrPageResult, ...]
    table_exceptions: tuple[tuple[int, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "ticker": self.ticker,
            "fiscal_year": self.fiscal_year,
            "file_sha256": self.file_sha256,
            "page_count": self.page_count,
            "extracted_page_range": list(self.extracted_page_range),
            "page_map": self.page_map.to_dict(),
            "pages": [p.to_dict() for p in self.pages],
            "prose_segments": [s.to_dict() for s in self.prose_segments],
            "tables": [t.to_dict() for t in self.tables],
            "ocr_results": [o.to_dict() for o in self.ocr_results],
            "table_exceptions": [
                {"pdf_page_index": idx, "details": msg} for idx, msg in self.table_exceptions
            ],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ParsedDocumentArtifact:
        pr = payload["extracted_page_range"]
        return cls(
            report_id=str(payload["report_id"]),
            ticker=str(payload["ticker"]),
            fiscal_year=int(payload["fiscal_year"]),
            file_sha256=str(payload["file_sha256"]),
            page_count=int(payload["page_count"]),
            extracted_page_range=(int(pr[0]), int(pr[1])),
            page_map=DocumentPageMap.from_dict(payload["page_map"]),
            pages=tuple(ParsedPageSummary.from_dict(x) for x in payload["pages"]),
            prose_segments=tuple(
                ProseSegmentArtifact.from_dict(x) for x in payload["prose_segments"]
            ),
            tables=tuple(ResolvedTableArtifact.from_dict(x) for x in payload["tables"]),
            ocr_results=tuple(OcrPageResult.from_dict(x) for x in payload["ocr_results"]),
            table_exceptions=tuple(
                (int(item["pdf_page_index"]), str(item["details"]))
                for item in payload.get("table_exceptions", [])
            ),
        )

    def render_markdown(self) -> str:
        """Render human-inspectable Markdown preserving page index & printed labels."""
        start_r, end_r = self.extracted_page_range
        lines: list[str] = [
            f"# {self.ticker} FY{self.fiscal_year} ({self.report_id})",
            "",
            f"- **SHA-256:** `{self.file_sha256}`",
            f"- **Total Pages:** {self.page_count}",
            f"- **Extracted Page Range:** {start_r}-{end_r}",
            "",
        ]
        prose_by_page: dict[int, list[ProseSegmentArtifact]] = {}
        for seg in self.prose_segments:
            prose_by_page.setdefault(seg.pdf_page_index, []).append(seg)

        tables_by_page: dict[int, list[ResolvedTableArtifact]] = {}
        for tbl in self.tables:
            tables_by_page.setdefault(tbl.pdf_page_index, []).append(tbl)

        start_p, end_p = self.extracted_page_range
        for page_summary in self.pages:
            idx = page_summary.pdf_page_index
            if idx < start_p or idx > end_p:
                continue
            lines.append(f"## PDF Page {idx} | Printed Page: {page_summary.display_page_label}")
            lines.append("")
            for seg in prose_by_page.get(idx, []):
                lines.append(seg.text)
                lines.append("")
            for tbl in tables_by_page.get(idx, []):
                lines.append(
                    f"### Table `{tbl.table_id}` ({tbl.extraction_method}, "
                    f"confidence={tbl.confidence})"
                )
                lines.append("")
                if tbl.rows:
                    header = tbl.rows[0]
                    lines.append("| " + " | ".join(header) + " |")
                    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
                    for row in tbl.rows[1:]:
                        lines.append("| " + " | ".join(row) + " |")
                    lines.append("")
        return "\n".join(lines).rstrip() + "\n"


@dataclass(frozen=True, slots=True)
class CacheLookupResult:
    """Outcome of looking up ``data/cache/parsed/<file_sha256>/``."""

    status: CacheLookupStatus
    cache_dir: Path
    artifact: ParsedDocumentArtifact | None = None
    version_metadata: CacheVersionMetadata | None = None
    invalidation_reason: str | None = None


def _compute_artifact_digest(doc_json_bytes: bytes, doc_md_bytes: bytes) -> str:
    hasher = hashlib.sha256()
    hasher.update(doc_json_bytes)
    hasher.update(b"\n---MD---\n")
    hasher.update(doc_md_bytes)
    return hasher.hexdigest()


class ParsedDocumentCache:
    """Manages deterministic Stage 3-4 parsed artifacts under ``data/cache/parsed/``."""

    def __init__(self, cache_root: Path = DEFAULT_PARSE_CACHE_ROOT) -> None:
        self.cache_root = cache_root

    def entry_dir(self, file_sha256: str) -> Path:
        clean_sha = file_sha256.strip().lower()
        if len(clean_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_sha):
            raise ValueError(f"file_sha256 must be a 64-char hex digest, got {file_sha256!r}")
        return self.cache_root / clean_sha

    def purge_entry(self, file_sha256: str) -> None:
        """Remove any cached or incomplete directory for ``file_sha256``."""
        target = self.entry_dir(file_sha256)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        if self.cache_root.is_dir():
            prefix = f".staging_{file_sha256.strip().lower()}_"
            for child in self.cache_root.iterdir():
                if child.name.startswith(prefix):
                    shutil.rmtree(child, ignore_errors=True)

    def lookup(
        self,
        file_sha256: str,
        expected_metadata: CacheVersionMetadata,
    ) -> CacheLookupResult:
        """Validate cached manifest, parser versions, config fingerprint, and SHA-256."""
        target = self.entry_dir(file_sha256)
        if not target.is_dir():
            return CacheLookupResult(status=CacheLookupStatus.MISS, cache_dir=target)

        manifest_path = target / "manifest.json"
        doc_json_path = target / "document.json"
        doc_md_path = target / "document.md"

        if not (manifest_path.is_file() and doc_json_path.is_file() and doc_md_path.is_file()):
            self.purge_entry(file_sha256)
            return CacheLookupResult(
                status=CacheLookupStatus.INVALIDATED_CORRUPT,
                cache_dir=target,
                invalidation_reason=(
                    "Incomplete cache directory missing manifest or artifact files."
                ),
            )

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("completeness_marker") != "COMPLETE":
                raise ValueError("completeness_marker != 'COMPLETE'")
            if str(manifest.get("file_sha256", "")).lower() != file_sha256.strip().lower():
                raise ValueError("manifest file_sha256 mismatch")

            stored_meta = CacheVersionMetadata.from_dict(manifest["version_metadata"])
            doc_json_bytes = doc_json_path.read_bytes()
            doc_md_bytes = doc_md_path.read_bytes()
            actual_digest = _compute_artifact_digest(doc_json_bytes, doc_md_bytes)
            if manifest.get("artifact_sha256") != actual_digest:
                raise ValueError("artifact_sha256 integrity mismatch")
        except Exception as exc:
            self.purge_entry(file_sha256)
            return CacheLookupResult(
                status=CacheLookupStatus.INVALIDATED_CORRUPT,
                cache_dir=target,
                invalidation_reason=f"Corrupt or tampered cache entry purged: {exc}",
            )

        if stored_meta.parser_tuple() != expected_metadata.parser_tuple():
            self.purge_entry(file_sha256)
            return CacheLookupResult(
                status=CacheLookupStatus.INVALIDATED_VERSION_MISMATCH,
                cache_dir=target,
                version_metadata=stored_meta,
                invalidation_reason=(
                    f"Parser version changed from {stored_meta.parser_tuple()} "
                    f"to {expected_metadata.parser_tuple()}."
                ),
            )

        if stored_meta.config_fingerprint != expected_metadata.config_fingerprint:
            self.purge_entry(file_sha256)
            return CacheLookupResult(
                status=CacheLookupStatus.INVALIDATED_CONFIG_MISMATCH,
                cache_dir=target,
                version_metadata=stored_meta,
                invalidation_reason=(
                    f"Extraction configuration fingerprint changed from "
                    f"{stored_meta.config_fingerprint[:12]} to "
                    f"{expected_metadata.config_fingerprint[:12]}."
                ),
            )

        try:
            artifact = ParsedDocumentArtifact.from_dict(json.loads(doc_json_bytes.decode("utf-8")))
        except Exception as exc:
            self.purge_entry(file_sha256)
            return CacheLookupResult(
                status=CacheLookupStatus.INVALIDATED_CORRUPT,
                cache_dir=target,
                invalidation_reason=f"Invalid document.json schema purged: {exc}",
            )

        return CacheLookupResult(
            status=CacheLookupStatus.HIT,
            cache_dir=target,
            artifact=artifact,
            version_metadata=stored_meta,
        )

    def store(
        self,
        artifact: ParsedDocumentArtifact,
        version_metadata: CacheVersionMetadata,
    ) -> Path:
        """Atomically persist ``document.json``, ``document.md``, and ``manifest.json``."""
        self.cache_root.mkdir(parents=True, exist_ok=True)
        clean_sha = artifact.file_sha256.strip().lower()
        final_dir = self.entry_dir(clean_sha)
        staging_dir = self.cache_root / f".staging_{clean_sha}_{uuid.uuid4().hex}"

        try:
            staging_dir.mkdir(parents=True, exist_ok=False)
            doc_json_bytes = (
                json.dumps(artifact.to_dict(), indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")
            doc_md_bytes = artifact.render_markdown().encode("utf-8")
            artifact_digest = _compute_artifact_digest(doc_json_bytes, doc_md_bytes)

            manifest_payload: dict[str, Any] = {
                "completeness_marker": "COMPLETE",
                "file_sha256": clean_sha,
                "report_id": artifact.report_id,
                "ticker": artifact.ticker,
                "fiscal_year": artifact.fiscal_year,
                "page_count": artifact.page_count,
                "extracted_page_range": list(artifact.extracted_page_range),
                "prose_segment_count": len(artifact.prose_segments),
                "table_count": len(artifact.tables),
                "ocr_page_count": len(artifact.ocr_results),
                "artifact_sha256": artifact_digest,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "version_metadata": version_metadata.to_dict(),
            }
            manifest_bytes = (json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n").encode(
                "utf-8"
            )

            (staging_dir / "document.json").write_bytes(doc_json_bytes)
            (staging_dir / "document.md").write_bytes(doc_md_bytes)
            (staging_dir / "manifest.json").write_bytes(manifest_bytes)

            if final_dir.exists():
                backup_dir = self.cache_root / f".old_{clean_sha}_{uuid.uuid4().hex}"
                os.replace(final_dir, backup_dir)
                try:
                    os.replace(staging_dir, final_dir)
                finally:
                    shutil.rmtree(backup_dir, ignore_errors=True)
            else:
                os.replace(staging_dir, final_dir)

            return final_dir
        except Exception:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise
