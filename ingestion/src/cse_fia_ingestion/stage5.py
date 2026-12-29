"""Stage 5 offline CSE financial normalization & non-destructive restatement orchestrator (T-007).

Consumes verified Stage 3-4 ``ParsedDocumentArtifact`` bundles from
``data/cache/parsed/<file_sha256>/`` for ``ANNUAL_REPORT`` rows in
``lifecycle_state = 'PROCESSING'``, applies ``DI-001``..``DI-009`` and Product Owner
decisions ``G.1``..``G.4`` (``DEC-009``..``DEC-012``), enforces ``M-01`` multi-number
cell rejection into ``INGESTION_EXCEPTION``, persists ``REPORTED`` and explicit
``UNAVAILABLE`` ``FINANCIAL_FACT`` rows using exact ``decimal.Decimal``, and
transitions ``PROCESSING -> EXTRACTED``.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from cse_fia.db.enums import (
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    GroupStatementAvailability,
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
    StatementGroupDetectionState,
    StatementSection,
    ValueStatus,
)
from cse_fia.db.models import (
    AnnualReport,
    CalculationLineage,
    Company,
    FinancialFact,
    IngestionException,
)
from cse_fia_ingestion.cell_normalizer import (
    CellParseStatus,
    UnitCompatibilityError,
    display_scale_ulp_in_lkr_mn,
    has_multiple_numeric_values,
    parse_accounting_cell,
    resolve_effective_original_unit,
    scale_to_canonical_unit,
)
from cse_fia_ingestion.extraction_cache import (
    DEFAULT_PARSE_CACHE_ROOT,
    ParsedDocumentArtifact,
    ParsedDocumentCache,
    ProseSegmentArtifact,
)
from cse_fia_ingestion.header_and_unit_parser import (
    ColumnRole,
    FlattenedColumnSpec,
    FlattenedTableHeaders,
    UnitResolutionStatus,
    detect_header_row_count,
    detect_monetary_or_metric_unit,
    detect_row_unit_override,
    extract_explicit_banner_scope_from_lines,
    extract_positive_title_or_banner_scopes,
    extract_scope_set,
    extract_scope_token,
    extract_unambiguous_page_prose_scope,
    flatten_table_headers,
)
from cse_fia_ingestion.metric_mapper import (
    ClassifiedTableSection,
    RowMetricMatch,
    applicable_reported_metrics_for_sector,
    build_source_excerpt,
    build_table_cell_ref,
    classify_table_section,
    match_row_to_metrics,
    normalize_line_item_label,
)
from cse_fia_ingestion.page_mapper import PageMappingIssueType
from cse_fia_ingestion.restatement_resolver import (
    ReportedFactCandidate,
    ResolutionAction,
    are_values_within_comparative_parity,
    persist_unavailable_fact_if_missing,
    resolve_and_persist_reported_candidate,
)
from cse_fia_ingestion.stage1_2 import IngestionError, InvalidLifecycleTransitionError
from cse_fia_ingestion.table_fallback import ResolvedTableArtifact

_ELAPSED_QUANT = Decimal("0.001")
_RESTATED_ROW_RE = re.compile(
    r"\b(?:restated|reclassified|as\s+restated|adjusted)\b",
    re.IGNORECASE,
)
_EQUITY_CHANGES_TITLE_RE = re.compile(
    r"\bstatements?\s+of\s+changes\s+in\s+equity\b",
    re.IGNORECASE,
)
_INTERIM_HEADING_RE = re.compile(
    r"\b(?:three\s+months|six\s+months|nine\s+months|quarter\s+ended|q[1-4]|interim|unaudited)\b",
    re.IGNORECASE,
)
_PRIMARY_STATEMENT_SECTIONS: tuple[StatementSection, ...] = (
    StatementSection.BALANCE_SHEET,
    StatementSection.INCOME_STMT,
    StatementSection.CASH_FLOW,
)
_STAGE5_EXC_PREFIXES: tuple[str, ...] = (
    "[M-01_MULTI_NUMBER_CELL]",
    "[UNPARSEABLE_METRIC_CELL]",
    "[UNIT_RESOLUTION_FAILED]",
    "[CONFLICTING_EXTRACTED_VALUES]",
    "[TABLE_UNIT_AMBIGUOUS]",
    "[STAGE4_AMBIGUOUS_TABLE]",
    "[AMBIGUOUS_PAGE_PROVENANCE]",
    "[AMBIGUOUS_TABLE_HEADERS]",
    "[PROSE_ONLY_MISSING_TABLE]",
)
_SIGNAL_SOURCE_PRIORITY: dict[str, int] = {
    "NONE": 0,
    "STAGE4_EXCEPTION": 1,
    "PROSE_HEADING": 2,
    "TABLE_CONTEXT": 3,
    "TABLE_HEADER": 4,
}
_NON_HEADING_SEGMENT_TYPES: frozenset[str] = frozenset(
    {
        "CAPTION",
        "CODE",
        "FOOTNOTE",
        "FORMULA",
        "LIST_ITEM",
        "PAGE_FOOTER",
    }
)
_TOC_PAGE_HEADING_RE = re.compile(
    r"(?m)^\s*(?:table\s+of\s+contents|contents|financial\s+contents)\s*$",
    re.IGNORECASE,
)
_TOC_LEADER_RE = re.compile(r"(?:[.\u2026]\s*){2,}|-{3,}")
_CONTINUATION_HEADING_RE = re.compile(r"\b(?:continued|contd\.?)\b", re.IGNORECASE)
_HEADING_SCOPE_EXPR = (
    r"(?:the\s+)?(?:consolidated|group|company|bank|standalone)"
    r"(?:\s*(?:and|&|/|\||,|\s)\s*(?:(?:the\s+)?(?:consolidated|group|company|bank|standalone)|separate))*"
)
_STANDALONE_PRIMARY_STATEMENT_HEADING_RE = re.compile(
    rf"^(?:(?P<lead_scope>{_HEADING_SCOPE_EXPR})\s+)?"
    r"(?:"
    r"(?P<bs>statements?\s+of\s+financial\s+position|balance\s+sheets?)"
    r"|(?P<is>statements?\s+of\s+profit\s+or\s+loss"
    r"(?:\s+and\s+other\s+comprehensive\s+income)?"
    r"|income\s+statements?"
    r"|statements?\s+of\s+comprehensive\s+income)"
    r"|(?P<cf>statements?\s+of\s+cash\s+flows?|cash\s+flow\s+statements?)"
    r")"
    rf"(?:\s*(?:[-\u2013\u2014:/|]\s*|\(){_HEADING_SCOPE_EXPR}\)?)*"
    r"(?:\s*(?:[-\u2013\u2014:/|]\s*)?\(?\s*(?:continued|contd\.?)\s*\)?)?"
    r"(?:\s+(?:as\s+at|for\s+the\s+year\s+ended)\s+"
    r"(?:\d{1,2}(?:st|nd|rd|th)?\s+[a-z]+|[a-z]+\s+\d{1,2})(?:,?\s+20\d{2})?)?"
    r"(?:\s*\((?:all\s+amounts\s+in\s+[^)]+|in\s+[^)]+|rs\.?[^)]*|lkr[^)]*)\))?"
    r"$",
    re.IGNORECASE,
)


class Stage5NormalizationError(IngestionError):
    """Raised when Stage 5 cannot proceed due to missing/corrupt Stage 3-4 cache or state."""


class Stage5Outcome(StrEnum):
    """High-level outcome of normalizing one ``AnnualReport`` in Stage 5."""

    NORMALIZED = "NORMALIZED"


@dataclass(frozen=True, slots=True)
class Stage5RunResult:
    """Structured summary returned by ``normalize_extracted_report``."""

    outcome: Stage5Outcome
    report_id: str
    ticker: str
    fiscal_year: int
    lifecycle_state: str
    reported_facts_inserted: int
    comparative_originals_inserted: int
    restated_facts_promoted: int
    restated_facts_deferred: int
    comparative_parity_skipped: int
    unavailable_facts_inserted: int
    new_exception_ids: tuple[str, ...]
    elapsed_seconds: Decimal
    group_statement_availability: str = GroupStatementAvailability.INDETERMINATE.value
    statement_group_detection: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["new_exception_ids"] = list(self.new_exception_ids)
        payload["elapsed_seconds"] = str(self.elapsed_seconds)
        return payload


@dataclass(slots=True)
class _StatementEvidenceBuilder:
    """Mutable Stage 5 accumulator for one primary statement's scope & failure evidence."""

    has_group_signal: bool = False
    has_company_signal: bool = False
    has_indeterminate_signal: bool = False
    signal_source: str = "NONE"
    pdf_page_indices: list[int] = field(default_factory=list)
    printed_page_labels: list[str] = field(default_factory=list)
    table_ids: list[str] = field(default_factory=list)
    extraction_failures: list[dict[str, Any]] = field(default_factory=list)
    _seen_failure_keys: set[tuple[str, str, str, str | None]] = field(default_factory=set)

    def set_signal_source(self, source: str) -> None:
        if _SIGNAL_SOURCE_PRIORITY.get(source, 0) > _SIGNAL_SOURCE_PRIORITY.get(
            self.signal_source, 0
        ):
            self.signal_source = source

    def record_provenance(
        self,
        *,
        pdf_page_index: int | None,
        printed_page_label: str | None,
        table_id: str | None = None,
    ) -> None:
        if (
            pdf_page_index is not None
            and pdf_page_index >= 1
            and pdf_page_index not in self.pdf_page_indices
        ):
            self.pdf_page_indices.append(pdf_page_index)
        if printed_page_label is not None:
            cleaned = printed_page_label.strip()
            if (
                cleaned
                and cleaned.lower() != "ambiguous"
                and cleaned not in self.printed_page_labels
            ):
                self.printed_page_labels.append(cleaned)
        if table_id is not None and table_id.strip() and table_id not in self.table_ids:
            self.table_ids.append(table_id)

    def record_extraction_failure(
        self,
        *,
        exception_id: str,
        failure_level: str,
        failure_code: str,
        reporting_scopes: Sequence[str],
        table_id: str | None,
        pdf_page_index: int | None,
        printed_page_label: str | None,
        affected_metric_codes: Sequence[str],
    ) -> None:
        norm_scopes = sorted({s for s in reporting_scopes if s})
        norm_metrics = sorted({m for m in affected_metric_codes if m})
        cleaned_printed = (
            printed_page_label.strip()
            if (
                printed_page_label is not None
                and printed_page_label.strip()
                and printed_page_label.strip().lower() != "ambiguous"
            )
            else None
        )
        dedup_key = (exception_id, failure_level, failure_code, table_id)
        if dedup_key in self._seen_failure_keys:
            # Merge additional scopes or metrics onto the existing entry for the same exception
            for entry in self.extraction_failures:
                if (
                    entry["exception_id"] == exception_id
                    and entry["failure_level"] == failure_level
                    and entry["failure_code"] == failure_code
                    and entry["table_id"] == table_id
                ):
                    entry["reporting_scopes"] = sorted(
                        set(entry["reporting_scopes"]) | set(norm_scopes)
                    )
                    entry["affected_metric_codes"] = sorted(
                        set(entry["affected_metric_codes"]) | set(norm_metrics)
                    )
                    return
            return
        self._seen_failure_keys.add(dedup_key)
        self.extraction_failures.append(
            {
                "exception_id": exception_id,
                "failure_level": failure_level,
                "failure_code": failure_code,
                "reporting_scopes": norm_scopes,
                "table_id": table_id,
                "pdf_page_index": (
                    pdf_page_index if (pdf_page_index is not None and pdf_page_index >= 1) else None
                ),
                "printed_page_label": cleaned_printed,
                "affected_metric_codes": norm_metrics,
            }
        )

    def resolve_state(self) -> StatementGroupDetectionState:
        if self.has_group_signal:
            return StatementGroupDetectionState.GROUP_DETECTED
        if self.has_indeterminate_signal:
            return StatementGroupDetectionState.INDETERMINATE
        if self.has_company_signal:
            return StatementGroupDetectionState.COMPANY_ONLY
        return StatementGroupDetectionState.GENUINELY_ABSENT

    def to_payload(self) -> dict[str, Any]:
        return {
            "state": self.resolve_state().value,
            "signal_source": self.signal_source,
            "pdf_page_indices": list(self.pdf_page_indices),
            "printed_page_labels": list(self.printed_page_labels),
            "table_ids": list(self.table_ids),
            "extraction_failures": list(self.extraction_failures),
        }


def _expected_catalog_metrics_for_statement(
    sector_schema: str,
    section: StatementSection,
) -> list[str]:
    """Return applicable sector catalog metrics defaulting to primary statement ``section``."""
    return sorted(
        spec.metric_code
        for spec in applicable_reported_metrics_for_sector(sector_schema)
        if _default_section_for_metric(spec.metric_code) == section
    )


def _rollup_group_statement_availability(
    stmt_states: dict[StatementSection, StatementGroupDetectionState],
) -> GroupStatementAvailability:
    """Deterministically roll up BS/P&L/CF states into report-level availability (PO-DEC-14/15)."""
    values = tuple(stmt_states.values())
    if StatementGroupDetectionState.GROUP_DETECTED in values:
        return GroupStatementAvailability.DETECTED
    if (
        StatementGroupDetectionState.INDETERMINATE in values
        or stmt_states[StatementSection.BALANCE_SHEET]
        == StatementGroupDetectionState.GENUINELY_ABSENT
        or stmt_states[StatementSection.INCOME_STMT]
        == StatementGroupDetectionState.GENUINELY_ABSENT
    ):
        return GroupStatementAvailability.INDETERMINATE
    return GroupStatementAvailability.NOT_DETECTED


def _compute_cache_artifact_digest(doc_json_bytes: bytes, doc_md_bytes: bytes) -> str:
    hasher = hashlib.sha256()
    hasher.update(doc_json_bytes)
    hasher.update(b"\n---MD---\n")
    hasher.update(doc_md_bytes)
    return hasher.hexdigest()


def load_verified_cached_artifact(
    cache_root: Path,
    file_sha256: str,
) -> ParsedDocumentArtifact:
    """Read and integrity-verify ``document.json`` without mutating/purging the Stage 3-4 cache."""
    cache = ParsedDocumentCache(cache_root=cache_root)
    entry_dir = cache.entry_dir(file_sha256)
    manifest_path = entry_dir / "manifest.json"
    doc_json_path = entry_dir / "document.json"
    doc_md_path = entry_dir / "document.md"

    if not (
        entry_dir.is_dir()
        and manifest_path.is_file()
        and doc_json_path.is_file()
        and doc_md_path.is_file()
    ):
        raise Stage5NormalizationError(
            f"Stage 3-4 parsed cache entry not found at '{entry_dir}'. "
            "Run `cse-fia-ingest extract --report-id <REPORT_ID>` before Stage 5 normalization."
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise Stage5NormalizationError(
            f"Corrupt manifest.json in Stage 3-4 cache '{entry_dir}': {exc}"
        ) from exc

    if manifest.get("completeness_marker") != "COMPLETE":
        raise Stage5NormalizationError(
            f"Incomplete Stage 3-4 cache entry at '{entry_dir}' "
            "(completeness_marker != 'COMPLETE')."
        )
    if str(manifest.get("file_sha256", "")).lower() != file_sha256.strip().lower():
        raise Stage5NormalizationError(f"Cache file_sha256 mismatch in '{entry_dir}'.")

    doc_json_bytes = doc_json_path.read_bytes()
    doc_md_bytes = doc_md_path.read_bytes()
    actual_digest = _compute_cache_artifact_digest(doc_json_bytes, doc_md_bytes)
    if manifest.get("artifact_sha256") != actual_digest:
        raise Stage5NormalizationError(
            f"Cache artifact_sha256 integrity mismatch in '{entry_dir}'."
        )

    try:
        return ParsedDocumentArtifact.from_dict(json.loads(doc_json_bytes.decode("utf-8")))
    except Exception as exc:
        raise Stage5NormalizationError(
            f"Invalid document.json schema in '{entry_dir}': {exc}"
        ) from exc


def _build_stage5_exception_id(
    *,
    report_id: str,
    exception_type: ExceptionType,
    pdf_page_index: int | None,
    anchor_key: str,
) -> str:
    """Build deterministic Stage 5 ``exception_id`` guaranteed ``<= 96`` chars."""
    seed = f"{report_id}|{exception_type.value}|{pdf_page_index}|{anchor_key}"
    digest12 = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    page_tag = f"P{pdf_page_index:04d}" if pdf_page_index is not None else "PDOC"
    prefix = f"EXC_{report_id[:44]}_{exception_type.value}_{page_tag}_{digest12}"
    return prefix[:96]


def _upsert_stage5_exception(
    session: Session,
    *,
    report_id: str,
    pdf_page_index: int | None,
    exception_type: ExceptionType,
    anchor_key: str,
    details: str,
    created_ids: list[str],
) -> tuple[str, bool]:
    """Insert or refresh an OPEN Stage 5 exception while preserving human-resolved records.

    Returns ``(exception_id, is_open)``. When an existing row has already been marked
    ``RESOLVED`` or ``ACCEPTED_UNAVAILABLE``, its ``details`` and ``resolution_status``
    are preserved untouched and ``is_open=False`` is returned (DEFECT-PR1-04).
    """
    exc_id = _build_stage5_exception_id(
        report_id=report_id,
        exception_type=exception_type,
        pdf_page_index=pdf_page_index,
        anchor_key=anchor_key,
    )
    existing = session.get(IngestionException, exc_id)
    if existing is None:
        session.add(
            IngestionException(
                exception_id=exc_id,
                report_id=report_id,
                pdf_page_index=pdf_page_index,
                exception_type=exception_type.value,
                details=details,
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )
        session.flush()
        created_ids.append(exc_id)
        return (exc_id, True)
    if existing.resolution_status != ExceptionResolutionStatus.OPEN.value:
        return (exc_id, False)
    if existing.details != details:
        existing.details = details
        session.flush()
    return (exc_id, True)


def _reset_report_stage5_facts_for_force_rerun(
    session: Session,
    report: AnnualReport,
) -> None:
    """Safely unwind unpublished Stage 5 facts, evidence, and stale Stage 5 OPEN exceptions."""
    report_id = report.report_id
    own_facts = list(
        session.scalars(
            select(FinancialFact).where(FinancialFact.source_report_id == report_id)
        ).all()
    )
    if own_facts:
        own_ids = {f.fact_id for f in own_facts}

        # Refuse destructive reset if T-011 CalculationLineage or later reports reference these rows
        has_lineage_refs = session.scalar(
            select(CalculationLineage.lineage_id).where(
                (CalculationLineage.derived_fact_id.in_(own_ids))
                | (CalculationLineage.input_fact_id.in_(own_ids))
            )
        )
        if has_lineage_refs is not None:
            raise Stage5NormalizationError(
                f"Cannot --force re-normalize report '{report_id}' because CalculationLineage "
                "records already reference its FinancialFact rows."
            )

        referenced_by_other_report = session.scalar(
            select(FinancialFact.fact_id).where(
                FinancialFact.supersedes_fact_id.in_(own_ids),
                FinancialFact.source_report_id != report_id,
            )
        )
        if referenced_by_other_report is not None:
            raise Stage5NormalizationError(
                f"Cannot --force re-normalize report '{report_id}' because later report fact "
                f"'{referenced_by_other_report}' already supersedes one of its facts."
            )

        # Restore authority on any prior facts superseded by this report before deleting own facts
        superseded_ids_to_restore: list[str] = [
            f.supersedes_fact_id
            for f in own_facts
            if f.is_authoritative
            and f.supersedes_fact_id is not None
            and f.supersedes_fact_id not in own_ids
        ]
        for f in own_facts:
            if f.is_authoritative:
                f.is_authoritative = False
        session.flush()

        for f in own_facts:
            session.delete(f)
        session.flush()

        for sup_id in superseded_ids_to_restore:
            prior_fact = session.get(FinancialFact, sup_id)
            if prior_fact is not None:
                slot_has_auth = session.scalar(
                    select(FinancialFact.fact_id).where(
                        FinancialFact.ticker == prior_fact.ticker,
                        FinancialFact.fiscal_year == prior_fact.fiscal_year,
                        FinancialFact.metric_code == prior_fact.metric_code,
                        FinancialFact.reporting_scope == prior_fact.reporting_scope,
                        FinancialFact.is_authoritative.is_(True),
                    )
                )
                if slot_has_auth is None:
                    prior_fact.is_authoritative = True
                    session.flush()

    # Clear prior Stage 5 statement-availability evidence so old evidence can never contradict
    # a newer Stage 5 run, and prune stale OPEN Stage 5 exceptions while preserving Stage 2-4
    # exceptions (e.g. SCANNED_PAGE) and any human-resolved exception records.
    report.group_statement_availability = None
    report.group_statement_evidence_json = None
    open_excs = list(
        session.scalars(
            select(IngestionException).where(
                IngestionException.report_id == report_id,
                IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
            )
        ).all()
    )
    for exc in open_excs:
        if any(exc.details.startswith(prefix) for prefix in _STAGE5_EXC_PREFIXES):
            session.delete(exc)
    session.flush()


def _resolve_spread_primary_statement_units(
    tables: Sequence[ResolvedTableArtifact],
    prose_by_page: dict[int, str],
) -> dict[int, OriginalUnit]:
    """Identify explicit monetary units declared on primary audited statement pages.

    Used strictly when a facing primary audited statement page (e.g. a right-hand spread
    Cash Flow Statement immediately adjacent to Income Statement / Balance Sheet /
    Changes in Equity) omits repeating the uniform statement-block banner such as
    ``(all amounts in Sri Lanka Rupees thousands)``. If adjacent primary statement pages
    disagree or none declare a unit, nothing is inherited (fail closed).
    """
    monetary_units = {OriginalUnit.LKR, OriginalUnit.LKR_000, OriginalUnit.LKR_MN}
    page_units: dict[int, OriginalUnit] = {}
    ambiguous_pages: set[int] = set()

    for tbl in tables:
        page_prose = prose_by_page.get(tbl.pdf_page_index, "")
        hdr_cnt = detect_header_row_count(tbl.rows)
        cls_sec = classify_table_section(
            table_title=tbl.title,
            page_prose=page_prose,
            rows=tbl.rows,
            header_row_count=hdr_cnt,
        )
        top_prose = "\n".join(page_prose.splitlines()[:14])
        is_equity_stmt = bool(_EQUITY_CHANGES_TITLE_RE.search(f"{tbl.title or ''}\n{top_prose}"))
        is_primary_face = (
            cls_sec.section
            in {
                StatementSection.INCOME_STMT,
                StatementSection.BALANCE_SHEET,
                StatementSection.CASH_FLOW,
            }
            or is_equity_stmt
        )
        if not is_primary_face:
            continue

        header_blob = " ".join(" ".join(r) for r in tbl.rows[:hdr_cnt])
        det = detect_monetary_or_metric_unit(f"{tbl.title or ''}\n{header_blob}")
        if det.status == UnitResolutionStatus.NOT_FOUND and top_prose:
            det = detect_monetary_or_metric_unit(top_prose)

        if det.status == UnitResolutionStatus.AMBIGUOUS:
            ambiguous_pages.add(tbl.pdf_page_index)
        elif det.status == UnitResolutionStatus.RESOLVED and det.unit in monetary_units:
            prev = page_units.get(tbl.pdf_page_index)
            if prev is not None and prev != det.unit:
                ambiguous_pages.add(tbl.pdf_page_index)
            else:
                page_units[tbl.pdf_page_index] = det.unit

    for amb_p in ambiguous_pages:
        page_units.pop(amb_p, None)

    inherited: dict[int, OriginalUnit] = {}
    for tbl in tables:
        p = tbl.pdf_page_index
        if p in page_units or p in ambiguous_pages:
            continue
        nearby_amb = any(abs(ap - p) <= 4 for ap in ambiguous_pages)
        if nearby_amb:
            continue
        nearby_units = {u for other_p, u in page_units.items() if 0 < abs(other_p - p) <= 4}
        if len(nearby_units) == 1:
            inherited[p] = next(iter(nearby_units))
    return inherited


def _apply_inherited_unit_to_headers(
    headers: FlattenedTableHeaders,
    inherited_unit: OriginalUnit,
) -> FlattenedTableHeaders:
    updated_cols = tuple(
        FlattenedColumnSpec(
            col_index=col.col_index,
            role=col.role,
            header_label=col.header_label,
            reporting_scope=col.reporting_scope,
            fiscal_year=col.fiscal_year,
            period_end_date=col.period_end_date,
            is_comparative_column=col.is_comparative_column,
            is_restated_column=col.is_restated_column,
            column_unit=col.column_unit if col.column_unit is not None else inherited_unit,
        )
        for col in headers.columns
    )
    return FlattenedTableHeaders(
        header_row_count=headers.header_row_count,
        columns=updated_cols,
        table_unit=inherited_unit,
        unit_status=UnitResolutionStatus.RESOLVED,
        is_quarterly_or_interim=headers.is_quarterly_or_interim,
        ambiguity_reasons=headers.ambiguity_reasons,
        context_scope=headers.context_scope,
    )


def _update_oci_and_attributable_state(
    norm_label: str,
    *,
    in_oci_section: bool,
    active_attributable_context: str,
) -> tuple[bool, str]:
    """Track Profit-or-Loss vs. Other-Comprehensive-Income sub-headings deterministically."""
    if not norm_label:
        return (in_oci_section, active_attributable_context)

    if (
        norm_label.startswith("other comprehensive income")
        or "items that will not be reclassified" in norm_label
        or "subsequently will not be re-classified" in norm_label
        or "subsequently will not be reclassified" in norm_label
        or norm_label.startswith("total comprehensive income")
    ):
        in_oci = True
        if "attributable to" in norm_label:
            return (in_oci, "TCI")
        return (in_oci, "NONE")

    if norm_label in {
        "equity attributable to",
        "total equity attributable to",
    }:
        return (in_oci_section, "EQUITY")

    if norm_label in {
        "profit attributable to",
        "profit/(loss) attributable to",
        "loss attributable to",
    } or (norm_label == "attributable to" and not in_oci_section):
        return (in_oci_section, "PROFIT")

    if norm_label in {
        "total comprehensive income attributable to",
    } or (norm_label == "attributable to" and in_oci_section):
        return (in_oci_section, "TCI")

    # Sub-items under "Attributable to:" keep the active context alive across Owners + NCI rows
    if norm_label in {
        "owners of the company",
        "owners of the parent",
        "equity holders of the parent",
        "equity holders of the company",
        "equity holders of the bank",
        "ordinary shareholders of the company",
        "shareholders of the company",
        "parent company shareholders",
        "non-controlling interests",
        "non-controlling interest",
        "non controlling interests",
        "non controlling interest",
        "minority interest",
        "minority interests",
    }:
        return (in_oci_section, active_attributable_context)

    # Moving onto EPS / DPS or any other row closes the "Attributable to:" block
    return (in_oci_section, "NONE")


def _scan_table_body_for_metric_rows(
    *,
    rows: Sequence[Sequence[str]],
    header_row_count: int,
    section: StatementSection,
    is_standalone_oci: bool,
    sector_schema: str,
    table_title: str | None,
    page_prose: str,
) -> list[tuple[int, Sequence[str], tuple[RowMetricMatch, ...]]]:
    """Scan body rows of one table and return all ``(row_idx, raw_row, matches)``."""
    matched_rows: list[tuple[int, Sequence[str], tuple[RowMetricMatch, ...]]] = []
    in_oci = is_standalone_oci
    attr_ctx = "NONE"

    for offset, row in enumerate(rows[header_row_count:]):
        row_idx = header_row_count + offset
        if not row:
            continue
        raw_label = row[0]
        norm_label = normalize_line_item_label(raw_label)
        in_oci, attr_ctx = _update_oci_and_attributable_state(
            norm_label,
            in_oci_section=in_oci,
            active_attributable_context=attr_ctx,
        )
        matches = match_row_to_metrics(
            raw_row_label=raw_label,
            section=section,
            sector_schema=sector_schema,
            in_oci_section=in_oci,
            active_attributable_context=attr_ctx,
            table_title=table_title,
            page_prose=page_prose,
        )
        if matches:
            matched_rows.append((row_idx, row, matches))
    return matched_rows


def _clean_page_label_or_none(
    raw_label: str | None,
    *,
    pdf_page_index: int | None,
    ambiguous_page_indices: set[int],
) -> str | None:
    """Return deterministic printed page label or ``None`` when ambiguous/unresolved."""
    if pdf_page_index is not None and pdf_page_index in ambiguous_page_indices:
        return None
    if raw_label is None:
        return None
    cleaned = raw_label.strip()
    if not cleaned or cleaned.lower() == "ambiguous":
        return None
    return cleaned[:64]


def _resolve_printed_page_label_or_none(
    tbl: ResolvedTableArtifact,
    ambiguous_page_indices: set[int],
) -> str | None:
    """Resolve non-null ``printed_page_label`` or return ``None`` when page label is ambiguous."""
    if tbl.pdf_page_index in ambiguous_page_indices or tbl.display_page_label == "Ambiguous":
        return None
    if tbl.printed_page_label is not None and tbl.printed_page_label.strip():
        return tbl.printed_page_label.strip()[:64]
    if tbl.display_page_label.startswith("Unnumbered"):
        return tbl.display_page_label[:64]
    return None


def _is_table_of_contents_page(page_prose: str) -> bool:
    """Return ``True`` when ``page_prose`` is a Table of Contents / index page."""
    if not page_prose:
        return False
    top_chunk = "\n".join(page_prose.splitlines()[:10])
    if _TOC_PAGE_HEADING_RE.search(top_chunk):
        return True
    leader_line_count = sum(1 for ln in page_prose.splitlines() if _TOC_LEADER_RE.search(ln))
    return leader_line_count >= 2


def _match_primary_statement_heading_text(
    raw_text: str,
) -> tuple[StatementSection, ReportingScope | None, bool, bool] | None:
    """Match one single-line or joined multi-line standalone primary-statement heading."""
    line = " ".join(raw_text.split()).strip()
    if (
        not line
        or len(line) > 160
        or line.endswith(";")
        or _TOC_LEADER_RE.search(line)
        or _INTERIM_HEADING_RE.search(line)
        or _EQUITY_CHANGES_TITLE_RE.search(line)
    ):
        return None
    if line.endswith(".") and not line.lower().endswith(("contd.", "ltd.")):
        return None
    m = _STANDALONE_PRIMARY_STATEMENT_HEADING_RE.match(line)
    if m is None:
        return None
    if m.group("bs"):
        matched_sec = StatementSection.BALANCE_SHEET
    elif m.group("is"):
        matched_sec = StatementSection.INCOME_STMT
    else:
        matched_sec = StatementSection.CASH_FLOW
    is_continuation = bool(_CONTINUATION_HEADING_RE.search(line))
    scopes = extract_scope_set(line)
    has_conflict = len(scopes) >= 2
    resolved_scope = next(iter(scopes)) if len(scopes) == 1 else None
    return (matched_sec, resolved_scope, is_continuation, has_conflict)


def _detect_standalone_primary_statement_headings(
    seg: ProseSegmentArtifact,
    *,
    page_prose: str,
) -> list[tuple[StatementSection, ReportingScope | None, bool, bool]]:
    """Detect standalone primary-statement headings (including plural & multi-line forms).

    Resolves heading scope in strict local-first order:
      1. Individual matched line / multi-line heading span.
      2. Explicit scope-banner lines within ``seg.text`` itself (for single-heading blocks).
      3. Unambiguous page-level heading/banner scope (applied by the caller when safe).
    """
    seg_type_upper = seg.segment_type.strip().upper()
    if seg_type_upper in _NON_HEADING_SEGMENT_TYPES:
        return []
    if _is_table_of_contents_page(page_prose):
        return []

    raw_lines = [" ".join(ln.split()).strip() for ln in seg.text.splitlines() if ln.strip()]
    if not raw_lines:
        return []

    if seg_type_upper == "OCR_TEXT":
        candidate_lines = raw_lines[:16]
        seg_scope_fallback: ReportingScope | None = None
    else:
        collapsed_seg = " ".join(raw_lines)
        if len(raw_lines) > 6 or len(collapsed_seg) > 220:
            return []
        candidate_lines = raw_lines
        seg_scope_fallback = extract_explicit_banner_scope_from_lines(candidate_lines)

    raw_matches: list[tuple[StatementSection, ReportingScope | None, bool, bool]] = []
    idx = 0
    total_lines = len(candidate_lines)
    while idx < total_lines:
        matched_window = False
        for span_len in (3, 2, 1):
            if idx + span_len > total_lines:
                continue
            joined_span = " ".join(candidate_lines[idx : idx + span_len])
            span_match = _match_primary_statement_heading_text(joined_span)
            if span_match is not None:
                raw_matches.append(span_match)
                idx += span_len
                matched_window = True
                break
        if not matched_window:
            idx += 1

    if (
        len(raw_matches) == 1
        and raw_matches[0][1] is None
        and not raw_matches[0][3]
        and seg_scope_fallback is not None
    ):
        return [(raw_matches[0][0], seg_scope_fallback, raw_matches[0][2], False)]
    return raw_matches


def normalize_extracted_report(
    session: Session,
    report_id: str,
    *,
    cache_root: Path = DEFAULT_PARSE_CACHE_ROOT,
    force_renormalize: bool = False,
) -> Stage5RunResult:
    """Run Stage 5 CSE normalization & non-destructive restatement resolution on one report."""
    started_at = time.monotonic()
    report = session.get(AnnualReport, report_id)
    if report is None:
        raise Stage5NormalizationError(f"AnnualReport '{report_id}' not found.")

    allowed_states = {ReportLifecycleState.PROCESSING.value}
    if force_renormalize:
        allowed_states.add(ReportLifecycleState.EXTRACTED.value)

    if report.lifecycle_state not in allowed_states:
        hint = (
            " (pass --force to re-normalize an EXTRACTED report)"
            if (
                report.lifecycle_state == ReportLifecycleState.EXTRACTED.value
                and not force_renormalize
            )
            else ""
        )
        raise InvalidLifecycleTransitionError(
            f"Report '{report_id}' is in lifecycle_state='{report.lifecycle_state}'; "
            f"Stage 5 normalization requires 'PROCESSING'{hint}."
        )

    if not report.file_sha256:
        raise Stage5NormalizationError(f"Report '{report_id}' is missing file_sha256.")

    company = session.get(Company, report.ticker)
    if company is None:
        raise Stage5NormalizationError(
            f"Company '{report.ticker}' not found for report '{report_id}'."
        )

    artifact = load_verified_cached_artifact(cache_root, report.file_sha256)

    try:
        return _execute_stage5_normalization_tx(
            session,
            report=report,
            company=company,
            artifact=artifact,
            force_renormalize=force_renormalize,
            started_at=started_at,
        )
    except BaseException:
        session.rollback()
        raise


def _execute_stage5_normalization_tx(
    session: Session,
    *,
    report: AnnualReport,
    company: Company,
    artifact: ParsedDocumentArtifact,
    force_renormalize: bool,
    started_at: float,
) -> Stage5RunResult:
    """Execute transactional Stage 5 persistence (rolled back automatically on any error)."""

    if force_renormalize:
        _reset_report_stage5_facts_for_force_rerun(session, report)

    prose_by_page: dict[int, str] = {}
    scope_prose_by_page: dict[int, str] = {}
    for seg in artifact.prose_segments:
        prev = prose_by_page.get(seg.pdf_page_index, "")
        prose_by_page[seg.pdf_page_index] = f"{prev}\n{seg.text}".strip() if prev else seg.text
        if seg.segment_type.strip().upper() not in _NON_HEADING_SEGMENT_TYPES:
            prev_sc = scope_prose_by_page.get(seg.pdf_page_index, "")
            scope_prose_by_page[seg.pdf_page_index] = (
                f"{prev_sc}\n{seg.text}".strip() if prev_sc else seg.text
            )

    ambiguous_page_indices: set[int] = {
        issue.pdf_page_index
        for issue in artifact.page_map.issues
        if issue.issue_type == PageMappingIssueType.AMBIGUOUS_PAGE_LABEL
    }

    # Collect existing pre-Stage-5 (Stage 3-4) page exceptions alongside their live OPEN status
    # so human-resolved Stage 4 exceptions are preserved rather than re-opened (DEFECT-PR1-04).
    stage4_page_exceptions: dict[int, tuple[str, bool]] = {}
    for exc in session.scalars(
        select(IngestionException).where(IngestionException.report_id == report.report_id)
    ).all():
        if (
            exc.pdf_page_index is not None
            and exc.exception_type
            in {
                ExceptionType.PARSER_ERROR.value,
                ExceptionType.UNIT_AMBIGUOUS.value,
            }
            and not any(exc.details.startswith(p) for p in _STAGE5_EXC_PREFIXES)
        ):
            exc_is_open = exc.resolution_status == ExceptionResolutionStatus.OPEN.value
            prev_s4 = stage4_page_exceptions.get(exc.pdf_page_index)
            if prev_s4 is None or (exc_is_open and not prev_s4[1]):
                stage4_page_exceptions[exc.pdf_page_index] = (exc.exception_id, exc_is_open)

    inherited_spread_units = _resolve_spread_primary_statement_units(
        artifact.tables,
        prose_by_page,
    )

    new_exception_ids: list[str] = []
    # Track metrics blocked by OPEN exceptions for exact (metric_code, scope, fy) slots and
    # scope-specific table-wide / M-01 failures (DEFECT-PR1-02: never leak across scopes/years).
    blocked_slot_exceptions: dict[tuple[str, ReportingScope, int], str] = {}
    blocked_metric_by_scope: dict[tuple[str, ReportingScope], str] = {}
    candidates_by_slot: dict[tuple[str, ReportingScope, int], list[ReportedFactCandidate]] = {}

    # Independent per-statement GROUP/COMPANY detection & exception-to-metric linkage
    stmt_ev: dict[StatementSection, _StatementEvidenceBuilder] = {
        sec: _StatementEvidenceBuilder() for sec in _PRIMARY_STATEMENT_SECTIONS
    }
    table_pages_by_section: dict[StatementSection, set[int]] = {
        sec: set() for sec in _PRIMARY_STATEMENT_SECTIONS
    }
    # FINAL-AUDIT-02: clean table scopes tracked per (section, physical PDF page) so a clean GROUP
    # table on one page can never mask a failed GROUP continuation table on another page.
    clean_table_scopes_by_section_page: dict[tuple[StatementSection, int], set[ReportingScope]] = {}
    table_scopes_by_section_page: dict[tuple[StatementSection, int], set[ReportingScope]] = {}
    table_count_by_section_page: dict[tuple[StatementSection, int], int] = {}
    primary_table_count_by_page: dict[int, int] = {}
    page_display_labels: dict[int, str] = {
        entry.pdf_page_index: entry.display_page_label for entry in artifact.page_map.entries
    }

    # Pre-scan standalone primary-statement prose headings per page before table header
    # flattening so multi-heading pages cannot assign ambiguous page-level scope to untitled
    # bare-year tables (AUDIT-PR1-A).
    raw_headings_by_page: dict[
        int,
        list[tuple[ProseSegmentArtifact, StatementSection, ReportingScope | None, bool, bool]],
    ] = {}
    for seg in artifact.prose_segments:
        seg_matches = _detect_standalone_primary_statement_headings(
            seg,
            page_prose=prose_by_page.get(seg.pdf_page_index, ""),
        )
        for prose_sec, local_scope, is_cont, has_conf in seg_matches:
            raw_headings_by_page.setdefault(seg.pdf_page_index, []).append(
                (seg, prose_sec, local_scope, is_cont, has_conf)
            )

    for tbl in artifact.tables:
        page_prose = prose_by_page.get(tbl.pdf_page_index, "")
        scope_page_prose = scope_prose_by_page.get(tbl.pdf_page_index, "")
        page_has_single_unambiguous_heading = (
            len(raw_headings_by_page.get(tbl.pdf_page_index, ())) <= 1
        )
        if not tbl.rows:
            empty_cls = classify_table_section(
                table_title=tbl.title,
                page_prose=page_prose,
                rows=(),
                header_row_count=0,
            )
            if empty_cls.section in stmt_ev and not _INTERIM_HEADING_RE.search(
                f"{tbl.title or ''} {page_prose[:240]}"
            ):
                sec_page_empty = (empty_cls.section, tbl.pdf_page_index)
                table_pages_by_section[empty_cls.section].add(tbl.pdf_page_index)
                table_count_by_section_page[sec_page_empty] = (
                    table_count_by_section_page.get(sec_page_empty, 0) + 1
                )
                primary_table_count_by_page[tbl.pdf_page_index] = (
                    primary_table_count_by_page.get(tbl.pdf_page_index, 0) + 1
                )
                empty_printed = _resolve_printed_page_label_or_none(tbl, ambiguous_page_indices)
                ev_empty = stmt_ev[empty_cls.section]
                ev_empty.record_provenance(
                    pdf_page_index=tbl.pdf_page_index,
                    printed_page_label=empty_printed,
                    table_id=tbl.table_id,
                )
                empty_title_scopes = extract_positive_title_or_banner_scopes(tbl.title or "")
                empty_scope = (
                    next(iter(empty_title_scopes)) if len(empty_title_scopes) == 1 else None
                )
                if (
                    empty_scope is None
                    and len(empty_title_scopes) == 0
                    and page_has_single_unambiguous_heading
                ):
                    empty_scope = extract_unambiguous_page_prose_scope(scope_page_prose)
                if empty_scope is not None:
                    table_scopes_by_section_page.setdefault(sec_page_empty, set()).add(empty_scope)
                if empty_scope == ReportingScope.GROUP:
                    ev_empty.has_group_signal = True
                    ev_empty.set_signal_source("TABLE_CONTEXT")
                    empty_scopes = [ReportingScope.GROUP.value]
                elif empty_scope == ReportingScope.COMPANY:
                    ev_empty.has_company_signal = True
                    ev_empty.has_indeterminate_signal = True
                    ev_empty.set_signal_source("TABLE_CONTEXT")
                    empty_scopes = [ReportingScope.COMPANY.value]
                else:
                    ev_empty.has_indeterminate_signal = True
                    ev_empty.set_signal_source("TABLE_CONTEXT")
                    empty_scopes = [ReportingScope.COMPANY.value, ReportingScope.GROUP.value]

                s4_empty = stage4_page_exceptions.get(tbl.pdf_page_index)
                if s4_empty is not None:
                    exc_id, is_open = s4_empty
                else:
                    exc_id, is_open = _upsert_stage5_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=tbl.pdf_page_index,
                        exception_type=ExceptionType.PARSER_ERROR,
                        anchor_key=f"STAGE4_AMB|{tbl.table_id}",
                        details=(
                            f"[STAGE4_AMBIGUOUS_TABLE] Refused to normalize empty/unreadable "
                            f"table '{tbl.table_id}' (confidence={tbl.confidence}, "
                            f"issues={list(tbl.issues)})."
                        ),
                        created_ids=new_exception_ids,
                    )
                expected_empty_codes = _expected_catalog_metrics_for_statement(
                    company.sector_schema,
                    empty_cls.section,
                )
                if is_open:
                    for m_code in expected_empty_codes:
                        for sc_val in empty_scopes:
                            blocked_metric_by_scope.setdefault(
                                (m_code, ReportingScope(sc_val)), exc_id
                            )
                    ev_empty.record_extraction_failure(
                        exception_id=exc_id,
                        failure_level="TABLE",
                        failure_code="STAGE4_AMBIGUOUS_TABLE",
                        reporting_scopes=empty_scopes,
                        table_id=tbl.table_id,
                        pdf_page_index=tbl.pdf_page_index,
                        printed_page_label=empty_printed,
                        affected_metric_codes=expected_empty_codes,
                    )
            continue

        hdr_cnt = detect_header_row_count(tbl.rows)
        cls_sec: ClassifiedTableSection = classify_table_section(
            table_title=tbl.title,
            page_prose=page_prose,
            rows=tbl.rows,
            header_row_count=hdr_cnt,
        )
        if cls_sec.section is None:
            continue

        section = cls_sec.section
        is_primary_face = section in stmt_ev

        headers = flatten_table_headers(
            tbl.rows,
            report_fiscal_year=report.fiscal_year,
            company_fye=company.fiscal_year_end_mmdd,
            table_title=tbl.title,
            page_prose=scope_page_prose,
            default_single_scope=None,
            allow_page_prose_scope=page_has_single_unambiguous_heading,
        )
        # Preserve unit detection from full page_prose if scope_page_prose omitted a caption unit
        if headers.unit_status == UnitResolutionStatus.NOT_FOUND and page_prose:
            top_unit_det = detect_monetary_or_metric_unit("\n".join(page_prose.splitlines()[:14]))
            if top_unit_det.status == UnitResolutionStatus.RESOLVED and top_unit_det.unit:
                headers = _apply_inherited_unit_to_headers(headers, top_unit_det.unit)

        # Apply unanimous adjacent primary-statement spread unit if primary face omitted banner
        if (
            is_primary_face
            and headers.unit_status == UnitResolutionStatus.NOT_FOUND
            and tbl.pdf_page_index in inherited_spread_units
        ):
            headers = _apply_inherited_unit_to_headers(
                headers,
                inherited_spread_units[tbl.pdf_page_index],
            )

        if headers.is_quarterly_or_interim:
            continue

        resolved_printed_page = _resolve_printed_page_label_or_none(tbl, ambiguous_page_indices)
        col_scopes = {
            dc.reporting_scope for dc in headers.data_columns if dc.reporting_scope is not None
        }
        effective_table_scopes: set[ReportingScope] = (
            set(col_scopes)
            if col_scopes
            else ({headers.context_scope} if headers.context_scope is not None else set())
        )
        table_scopes = (
            sorted(s.value for s in effective_table_scopes)
            if effective_table_scopes
            else [ReportingScope.COMPANY.value, ReportingScope.GROUP.value]
        )

        if is_primary_face:
            sec_page = (section, tbl.pdf_page_index)
            table_pages_by_section[section].add(tbl.pdf_page_index)
            table_count_by_section_page[sec_page] = table_count_by_section_page.get(sec_page, 0) + 1
            primary_table_count_by_page[tbl.pdf_page_index] = (
                primary_table_count_by_page.get(tbl.pdf_page_index, 0) + 1
            )
            table_scopes_by_section_page.setdefault(sec_page, set()).update(effective_table_scopes)
            ev = stmt_ev[section]
            ev.record_provenance(
                pdf_page_index=tbl.pdf_page_index,
                printed_page_label=resolved_printed_page,
                table_id=tbl.table_id,
            )
            if ReportingScope.GROUP in effective_table_scopes:
                ev.has_group_signal = True
                ev.set_signal_source(
                    "TABLE_HEADER" if ReportingScope.GROUP in col_scopes else "TABLE_CONTEXT"
                )

            if ReportingScope.COMPANY in effective_table_scopes:
                ev.has_company_signal = True
                ev.set_signal_source(
                    "TABLE_HEADER" if ReportingScope.COMPANY in col_scopes else "TABLE_CONTEXT"
                )

            has_group_on_table = ReportingScope.GROUP in effective_table_scopes
            is_clean_company_only_table = (
                effective_table_scopes == {ReportingScope.COMPANY}
                and not tbl.is_ambiguous
                and headers.is_valid_annual_grid
                and headers.unit_status != UnitResolutionStatus.AMBIGUOUS
                and resolved_printed_page is not None
            )
            if not has_group_on_table and not is_clean_company_only_table:
                ev.has_indeterminate_signal = True

        matched_rows = _scan_table_body_for_metric_rows(
            rows=tbl.rows,
            header_row_count=headers.header_row_count,
            section=section,
            is_standalone_oci=cls_sec.is_standalone_oci,
            sector_schema=company.sector_schema,
            table_title=tbl.title,
            page_prose=page_prose,
        )
        matched_table_codes = sorted(
            {mm.metric_code for _, _, m_tup in matched_rows for mm in m_tup}
        )

        # M-01 Mandatory Scan across ALL body rows of primary face statements (catches both
        # matched metric rows like "Total liabilities" AND adjacent statement rows like
        # "Total equity and liabilities" e.g. "7,633,711 43,653,798" on ACL p.126).
        note_col_indices = {c.col_index for c in headers.columns if c.role == ColumnRole.NOTE_REF}
        m01_quarantined_row_indices: set[int] = set()
        matched_row_map: dict[int, tuple[Sequence[str], tuple[RowMetricMatch, ...]]] = {
            r_idx: (r_seq, m_tup) for r_idx, r_seq, m_tup in matched_rows
        }

        if is_primary_face or matched_rows:
            for r_idx in range(headers.header_row_count, len(tbl.rows)):
                if not is_primary_face and r_idx not in matched_row_map:
                    continue
                row_cells = tbl.rows[r_idx]
                if not row_cells:
                    continue
                raw_row_lbl = row_cells[0]
                for c_idx in range(1, len(row_cells)):
                    if c_idx in note_col_indices:
                        continue
                    cell_txt = row_cells[c_idx]
                    if not has_multiple_numeric_values(cell_txt):
                        continue
                    m01_quarantined_row_indices.add(r_idx)
                    col_hdr = (
                        headers.columns[c_idx].header_label
                        if c_idx < len(headers.columns)
                        else f"col_{c_idx}"
                    )
                    cell_ref = build_table_cell_ref(
                        table_id=tbl.table_id,
                        table_title=tbl.title,
                        section=section,
                        raw_row_label=raw_row_lbl,
                        col_header=col_hdr,
                        row_index=r_idx,
                        col_index=c_idx,
                    )
                    excerpt = build_source_excerpt(
                        raw_row=row_cells,
                        col_header=col_hdr,
                        raw_cell=cell_txt,
                    )
                    exc_id, is_open = _upsert_stage5_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=tbl.pdf_page_index,
                        exception_type=ExceptionType.PARSER_ERROR,
                        anchor_key=f"M01|{tbl.table_id}|R{r_idx}|C{c_idx}",
                        details=(
                            "[M-01_MULTI_NUMBER_CELL] Refused to guess collapsed "
                            f"multi-number cell {' '.join(cell_txt.split())!r} at {cell_ref} "
                            f"(printed_page={tbl.display_page_label}). Raw excerpt: {excerpt}"
                        ),
                        created_ids=new_exception_ids,
                    )
                    m01_row_codes: list[str] = []
                    if r_idx in matched_row_map:
                        for mm in matched_row_map[r_idx][1]:
                            m01_row_codes.append(mm.metric_code)
                            if is_open:
                                for sc_val in table_scopes:
                                    blocked_metric_by_scope.setdefault(
                                        (mm.metric_code, ReportingScope(sc_val)), exc_id
                                    )
                                for dc in headers.data_columns:
                                    if (
                                        dc.reporting_scope is not None
                                        and dc.fiscal_year is not None
                                    ):
                                        blocked_slot_exceptions[
                                            (mm.metric_code, dc.reporting_scope, dc.fiscal_year)
                                        ] = exc_id
                    if is_primary_face and is_open:
                        stmt_ev[section].record_extraction_failure(
                            exception_id=exc_id,
                            failure_level="ROW",
                            failure_code="M-01_MULTI_NUMBER_CELL",
                            reporting_scopes=table_scopes,
                            table_id=tbl.table_id,
                            pdf_page_index=tbl.pdf_page_index,
                            printed_page_label=resolved_printed_page,
                            affected_metric_codes=m01_row_codes,
                        )

        # Conflicting monetary scales on table -> UNIT_AMBIGUOUS exception
        if headers.unit_status == UnitResolutionStatus.AMBIGUOUS and (
            matched_rows or tbl.is_financial_candidate or is_primary_face
        ):
            exc_id, is_open = _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=tbl.pdf_page_index,
                exception_type=ExceptionType.UNIT_AMBIGUOUS,
                anchor_key=f"UNIT_AMB_TBL|{tbl.table_id}",
                details=(
                    f"[TABLE_UNIT_AMBIGUOUS] Table '{tbl.table_id}' "
                    f"(printed_page={tbl.display_page_label}): "
                    f"{'; '.join(headers.ambiguity_reasons)}"
                ),
                created_ids=new_exception_ids,
            )
            tbl_affected = (
                matched_table_codes
                if matched_table_codes
                else (
                    _expected_catalog_metrics_for_statement(company.sector_schema, section)
                    if is_primary_face
                    else []
                )
            )
            if is_open:
                for m_code in tbl_affected:
                    for sc_val in table_scopes:
                        blocked_metric_by_scope.setdefault((m_code, ReportingScope(sc_val)), exc_id)
                if is_primary_face:
                    stmt_ev[section].record_extraction_failure(
                        exception_id=exc_id,
                        failure_level="TABLE",
                        failure_code="TABLE_UNIT_AMBIGUOUS",
                        reporting_scopes=table_scopes,
                        table_id=tbl.table_id,
                        pdf_page_index=tbl.pdf_page_index,
                        printed_page_label=resolved_printed_page,
                        affected_metric_codes=tbl_affected,
                    )
            continue

        # Stage 4 low-confidence / unreadable table gate (DI-008)
        if tbl.is_ambiguous and (matched_rows or is_primary_face):
            s4_amb = stage4_page_exceptions.get(tbl.pdf_page_index)
            if s4_amb is not None:
                exc_id, is_open = s4_amb
            else:
                exc_id, is_open = _upsert_stage5_exception(
                    session,
                    report_id=report.report_id,
                    pdf_page_index=tbl.pdf_page_index,
                    exception_type=ExceptionType.PARSER_ERROR,
                    anchor_key=f"STAGE4_AMB|{tbl.table_id}",
                    details=(
                        f"[STAGE4_AMBIGUOUS_TABLE] Refused to normalize low-confidence table "
                        f"'{tbl.table_id}' (confidence={tbl.confidence}, "
                        f"issues={list(tbl.issues)})."
                    ),
                    created_ids=new_exception_ids,
                )
            tbl_affected = (
                matched_table_codes
                if matched_table_codes
                else (
                    _expected_catalog_metrics_for_statement(company.sector_schema, section)
                    if is_primary_face
                    else []
                )
            )
            if is_open:
                for m_code in tbl_affected:
                    for sc_val in table_scopes:
                        blocked_metric_by_scope.setdefault((m_code, ReportingScope(sc_val)), exc_id)
                if is_primary_face:
                    stmt_ev[section].record_extraction_failure(
                        exception_id=exc_id,
                        failure_level="TABLE",
                        failure_code="STAGE4_AMBIGUOUS_TABLE",
                        reporting_scopes=table_scopes,
                        table_id=tbl.table_id,
                        pdf_page_index=tbl.pdf_page_index,
                        printed_page_label=resolved_printed_page,
                        affected_metric_codes=tbl_affected,
                    )
            continue

        # Ambiguous printed page label gate (DI-007)
        if resolved_printed_page is None and (matched_rows or is_primary_face):
            exc_id, is_open = _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=tbl.pdf_page_index,
                exception_type=ExceptionType.PARSER_ERROR,
                anchor_key=f"PAGE_AMB|{tbl.table_id}",
                details=(
                    f"[AMBIGUOUS_PAGE_PROVENANCE] Table '{tbl.table_id}' on PDF page "
                    f"{tbl.pdf_page_index} has ambiguous printed_page_label; refused to emit "
                    "REPORTED facts without deterministic citation provenance (DI-007)."
                ),
                created_ids=new_exception_ids,
            )
            tbl_affected = (
                matched_table_codes
                if matched_table_codes
                else (
                    _expected_catalog_metrics_for_statement(company.sector_schema, section)
                    if is_primary_face
                    else []
                )
            )
            if is_open:
                for m_code in tbl_affected:
                    for sc_val in table_scopes:
                        blocked_metric_by_scope.setdefault((m_code, ReportingScope(sc_val)), exc_id)
                if is_primary_face:
                    stmt_ev[section].record_extraction_failure(
                        exception_id=exc_id,
                        failure_level="TABLE",
                        failure_code="AMBIGUOUS_PAGE_PROVENANCE",
                        reporting_scopes=table_scopes,
                        table_id=tbl.table_id,
                        pdf_page_index=tbl.pdf_page_index,
                        printed_page_label=None,
                        affected_metric_codes=tbl_affected,
                    )
            continue

        # Header scope / duplicate column ambiguity gate (DI-001 / DI-006)
        if not headers.is_valid_annual_grid and (matched_rows or is_primary_face):
            if headers.ambiguity_reasons:
                exc_id, is_open = _upsert_stage5_exception(
                    session,
                    report_id=report.report_id,
                    pdf_page_index=tbl.pdf_page_index,
                    exception_type=ExceptionType.PARSER_ERROR,
                    anchor_key=f"HDR_AMB|{tbl.table_id}",
                    details=(
                        f"[AMBIGUOUS_TABLE_HEADERS] Table '{tbl.table_id}' "
                        f"(printed_page={resolved_printed_page}): "
                        f"{'; '.join(headers.ambiguity_reasons)}"
                    ),
                    created_ids=new_exception_ids,
                )
                tbl_affected = (
                    matched_table_codes
                    if matched_table_codes
                    else (
                        _expected_catalog_metrics_for_statement(company.sector_schema, section)
                        if is_primary_face
                        else []
                    )
                )
                if is_open:
                    for m_code in tbl_affected:
                        for sc_val in table_scopes:
                            blocked_metric_by_scope.setdefault(
                                (m_code, ReportingScope(sc_val)), exc_id
                            )
                    if is_primary_face:
                        stmt_ev[section].record_extraction_failure(
                            exception_id=exc_id,
                            failure_level="TABLE",
                            failure_code="AMBIGUOUS_TABLE_HEADERS",
                            reporting_scopes=table_scopes,
                            table_id=tbl.table_id,
                            pdf_page_index=tbl.pdf_page_index,
                            printed_page_label=resolved_printed_page,
                            affected_metric_codes=tbl_affected,
                        )
            continue

        if not matched_rows or resolved_printed_page is None:
            continue

        if is_primary_face:
            clean_table_scopes_by_section_page.setdefault(
                (section, tbl.pdf_page_index), set()
            ).update(effective_table_scopes)

        ext_method = ExtractionMethod(tbl.extraction_method)

        # Normalize each non-quarantined matched row across all DATA_VALUE columns
        for r_idx, matched_cells, row_matches in matched_rows:
            if r_idx in m01_quarantined_row_indices:
                continue

            raw_row_label = matched_cells[0]
            row_unit_override = detect_row_unit_override(raw_row_label)
            is_restated_row = bool(_RESTATED_ROW_RE.search(raw_row_label))

            for data_col in headers.data_columns:
                if (
                    data_col.reporting_scope is None
                    or data_col.fiscal_year is None
                    or data_col.period_end_date is None
                ):
                    continue

                raw_cell = (
                    matched_cells[data_col.col_index]
                    if data_col.col_index < len(matched_cells)
                    else ""
                )
                parsed = parse_accounting_cell(raw_cell)

                if parsed.status == CellParseStatus.EMPTY_OR_NA:
                    continue

                cell_ref = build_table_cell_ref(
                    table_id=tbl.table_id,
                    table_title=tbl.title,
                    section=section,
                    raw_row_label=raw_row_label,
                    col_header=data_col.header_label,
                    row_index=r_idx,
                    col_index=data_col.col_index,
                )
                excerpt = build_source_excerpt(
                    raw_row=matched_cells,
                    col_header=data_col.header_label,
                    raw_cell=raw_cell,
                )

                if parsed.status != CellParseStatus.PARSED:
                    err_msg = parsed.error_detail or parsed.status.value
                    exc_id, is_open = _upsert_stage5_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=tbl.pdf_page_index,
                        exception_type=ExceptionType.PARSER_ERROR,
                        anchor_key=f"CELL_ERR|{tbl.table_id}|R{r_idx}|C{data_col.col_index}",
                        details=(
                            f"[UNPARSEABLE_METRIC_CELL] {err_msg} "
                            f"at {cell_ref} (printed_page={resolved_printed_page}). "
                            f"Raw excerpt: {excerpt}"
                        ),
                        created_ids=new_exception_ids,
                    )
                    if is_open:
                        for mm in row_matches:
                            blocked_slot_exceptions[
                                (mm.metric_code, data_col.reporting_scope, data_col.fiscal_year)
                            ] = exc_id
                        if is_primary_face:
                            stmt_ev[section].record_extraction_failure(
                                exception_id=exc_id,
                                failure_level="CELL",
                                failure_code="UNPARSEABLE_METRIC_CELL",
                                reporting_scopes=[data_col.reporting_scope.value],
                                table_id=tbl.table_id,
                                pdf_page_index=tbl.pdf_page_index,
                                printed_page_label=resolved_printed_page,
                                affected_metric_codes=[mm.metric_code for mm in row_matches],
                            )
                    continue

                if parsed.original_value is None or parsed.sign_representation is None:
                    continue

                for mm in row_matches:
                    base_unit = (
                        row_unit_override if row_unit_override is not None else data_col.column_unit
                    )
                    try:
                        effective_orig_unit = resolve_effective_original_unit(
                            resolved_unit=base_unit,
                            inline_unit_hint=parsed.inline_unit_hint,
                            canonical_unit=mm.canonical_unit,
                        )
                        norm_val = scale_to_canonical_unit(
                            parsed.original_value,
                            effective_orig_unit,
                            mm.canonical_unit,
                        )
                    except UnitCompatibilityError as unit_err:
                        exc_id, is_open = _upsert_stage5_exception(
                            session,
                            report_id=report.report_id,
                            pdf_page_index=tbl.pdf_page_index,
                            exception_type=ExceptionType.UNIT_AMBIGUOUS,
                            anchor_key=(
                                f"UNIT_ERR|{tbl.table_id}|R{r_idx}|C{data_col.col_index}|{mm.metric_code}"
                            ),
                            details=(
                                f"[UNIT_RESOLUTION_FAILED] Metric '{mm.metric_code}': {unit_err} "
                                f"at {cell_ref} (printed_page={resolved_printed_page}). "
                                f"Raw excerpt: {excerpt}"
                            ),
                            created_ids=new_exception_ids,
                        )
                        if is_open:
                            blocked_slot_exceptions[
                                (mm.metric_code, data_col.reporting_scope, data_col.fiscal_year)
                            ] = exc_id
                            if is_primary_face:
                                stmt_ev[section].record_extraction_failure(
                                    exception_id=exc_id,
                                    failure_level="CELL",
                                    failure_code="UNIT_RESOLUTION_FAILED",
                                    reporting_scopes=[data_col.reporting_scope.value],
                                    table_id=tbl.table_id,
                                    pdf_page_index=tbl.pdf_page_index,
                                    printed_page_label=resolved_printed_page,
                                    affected_metric_codes=[mm.metric_code],
                                )
                        continue

                    cand = ReportedFactCandidate(
                        ticker=report.ticker,
                        source_report_id=report.report_id,
                        source_report_fiscal_year=report.fiscal_year,
                        source_report_version=report.report_version,
                        metric_code=mm.metric_code,
                        fiscal_year=data_col.fiscal_year,
                        period_end_date=data_col.period_end_date,
                        report_publication_date=report.report_publication_date,
                        reporting_scope=data_col.reporting_scope,
                        statement_section=section,
                        original_value=parsed.original_value,
                        original_unit=effective_orig_unit,
                        original_decimal_places=parsed.decimal_places,
                        normalized_value=norm_val,
                        normalized_unit=mm.canonical_unit,
                        sign_representation=parsed.sign_representation,
                        printed_page_label=resolved_printed_page,
                        pdf_page_index=tbl.pdf_page_index,
                        table_cell_ref=cell_ref,
                        extraction_method=ext_method,
                        extraction_confidence=tbl.confidence,
                        is_comparative_column=data_col.is_comparative_column,
                        is_explicitly_restated=(data_col.is_restated_column or is_restated_row),
                        definition_variance_note=mm.definition_variance_note,
                        source_excerpt=excerpt,
                        section_priority_rank=cls_sec.priority_rank,
                        match_specificity=mm.match_specificity,
                    )
                    slot_key = (mm.metric_code, data_col.reporting_scope, data_col.fiscal_year)
                    candidates_by_slot.setdefault(slot_key, []).append(cand)

    # Select winning candidate per (metric_code, reporting_scope, fiscal_year), quarantining
    # any same-priority conflicting values rather than guessing.
    winning_candidates: list[ReportedFactCandidate] = []
    for slot_key in sorted(
        candidates_by_slot.keys(),
        key=lambda k: (k[2], k[1].value, k[0]),
    ):
        slot_cands = candidates_by_slot[slot_key]
        best_rank = min((c.section_priority_rank, c.match_specificity) for c in slot_cands)
        top_cands = [
            c for c in slot_cands if (c.section_priority_rank, c.match_specificity) == best_rank
        ]
        # Prefer finest precision first when values agree within cross-unit display rounding
        top_cands.sort(
            key=lambda c: (
                display_scale_ulp_in_lkr_mn(c.original_unit, c.original_decimal_places),
                c.pdf_page_index,
                c.table_cell_ref,
            )
        )
        chosen = top_cands[0]
        conflict_cand: ReportedFactCandidate | None = None
        for other in top_cands[1:]:
            if not are_values_within_comparative_parity(
                candidate_normalized=other.normalized_value,
                candidate_original_unit=other.original_unit,
                candidate_decimal_places=other.original_decimal_places,
                prior_normalized=chosen.normalized_value,
                prior_original_unit=chosen.original_unit,
                prior_decimal_places=chosen.original_decimal_places,
                canonical_unit=chosen.normalized_unit,
                is_explicitly_restated=False,
            ):
                conflict_cand = other
                break

        if conflict_cand is not None:
            m_code, r_scope, f_yr = slot_key
            exc_id, is_open = _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=chosen.pdf_page_index,
                exception_type=ExceptionType.PARSER_ERROR,
                anchor_key=f"CONFLICT|{m_code}|{r_scope.value}|{f_yr}",
                details=(
                    f"[CONFLICTING_EXTRACTED_VALUES] Conflicting same-priority values for "
                    f"({m_code}, {r_scope.value}, FY{f_yr}): "
                    f"{chosen.normalized_value} {chosen.normalized_unit.value} "
                    f"at '{chosen.table_cell_ref}' vs "
                    f"{conflict_cand.normalized_value} {conflict_cand.normalized_unit.value} "
                    f"at '{conflict_cand.table_cell_ref}'; refused to guess."
                ),
                created_ids=new_exception_ids,
            )
            if is_open:
                blocked_slot_exceptions[slot_key] = exc_id
                if chosen.statement_section in stmt_ev:
                    stmt_ev[chosen.statement_section].record_extraction_failure(
                        exception_id=exc_id,
                        failure_level="CELL",
                        failure_code="CONFLICTING_EXTRACTED_VALUES",
                        reporting_scopes=[r_scope.value],
                        table_id=None,
                        pdf_page_index=chosen.pdf_page_index,
                        printed_page_label=chosen.printed_page_label,
                        affected_metric_codes=[m_code],
                    )
            continue

        # Also skip if a primary-statement (rank 1) exception blocked this exact slot so a
        # lower-priority summary table cannot silently mask a corrupted primary statement cell
        if slot_key in blocked_slot_exceptions and chosen.section_priority_rank > 1:
            continue

        winning_candidates.append(chosen)

    reported_inserted = 0
    comp_orig_inserted = 0
    restated_promoted = 0
    restated_deferred = 0
    parity_skipped = 0

    for cand in winning_candidates:
        res = resolve_and_persist_reported_candidate(session, cand)
        if res.action == ResolutionAction.INSERTED_ORIGINAL:
            reported_inserted += 1
        elif res.action == ResolutionAction.INSERTED_COMPARATIVE_ORIGINAL:
            reported_inserted += 1
            comp_orig_inserted += 1
        elif res.action == ResolutionAction.INSERTED_RESTATED_PROMOTED:
            reported_inserted += 1
            restated_promoted += 1
        elif res.action == ResolutionAction.INSERTED_RESTATED_DEFERRED:
            reported_inserted += 1
            restated_deferred += 1
        elif res.action == ResolutionAction.SKIPPED_COMPARATIVE_PARITY:
            parity_skipped += 1

    # Stage 4 table-exception & standalone prose-heading scans evaluated by (section, page, scope)
    # so neither a separate-page COMPANY table (DEFECT-PR1-01) nor a same-page COMPANY table
    # (DEFECT-PR1-06) can suppress evidence of a missing GROUP primary statement table.
    stage4_exc_scopes_by_section_page: dict[tuple[StatementSection, int], set[ReportingScope]] = {}
    stage4_exc_count_by_section_page: dict[tuple[StatementSection, int], int] = {}
    for exc_page_idx, raw_exc_details in artifact.table_exceptions:
        exc_text = " ".join(raw_exc_details.split())
        exc_page_prose = prose_by_page.get(exc_page_idx, "")
        if not exc_text or _INTERIM_HEADING_RE.search(f"{exc_text} {exc_page_prose[:240]}"):
            continue
        exc_cls = classify_table_section(
            table_title=exc_text,
            page_prose=exc_page_prose or exc_text,
            rows=(),
            header_row_count=0,
        )
        if exc_cls.section not in stmt_ev:
            continue
        ev_te = stmt_ev[exc_cls.section]
        if any(tid in exc_text for tid in ev_te.table_ids):
            continue
        te_scope = extract_scope_token(exc_text)
        if te_scope is None and len(raw_headings_by_page.get(exc_page_idx, ())) <= 1:
            te_scope = extract_unambiguous_page_prose_scope(
                scope_prose_by_page.get(exc_page_idx, "")
            )
        sec_page_te = (exc_cls.section, exc_page_idx)
        existing_tbl_scopes = table_scopes_by_section_page.get(sec_page_te, set())
        if exc_page_idx in table_pages_by_section[exc_cls.section] and not (
            te_scope == ReportingScope.GROUP and ReportingScope.GROUP not in existing_tbl_scopes
        ):
            continue

        stage4_exc_count_by_section_page[sec_page_te] = (
            stage4_exc_count_by_section_page.get(sec_page_te, 0) + 1
        )
        te_printed = _clean_page_label_or_none(
            page_display_labels.get(exc_page_idx),
            pdf_page_index=exc_page_idx,
            ambiguous_page_indices=ambiguous_page_indices,
        )
        ev_te.record_provenance(
            pdf_page_index=exc_page_idx,
            printed_page_label=te_printed,
        )
        if te_scope == ReportingScope.GROUP:
            ev_te.has_group_signal = True
            ev_te.set_signal_source("STAGE4_EXCEPTION")
            te_scopes = [ReportingScope.GROUP.value]
            stage4_exc_scopes_by_section_page.setdefault(sec_page_te, set()).add(
                ReportingScope.GROUP
            )
        elif te_scope == ReportingScope.COMPANY:
            ev_te.has_company_signal = True
            ev_te.has_indeterminate_signal = True
            ev_te.set_signal_source("STAGE4_EXCEPTION")
            te_scopes = [ReportingScope.COMPANY.value]
            stage4_exc_scopes_by_section_page.setdefault(sec_page_te, set()).add(
                ReportingScope.COMPANY
            )
        else:
            ev_te.has_indeterminate_signal = True
            ev_te.set_signal_source("STAGE4_EXCEPTION")
            te_scopes = [ReportingScope.COMPANY.value, ReportingScope.GROUP.value]
            stage4_exc_scopes_by_section_page.setdefault(sec_page_te, set()).update(
                {ReportingScope.COMPANY, ReportingScope.GROUP}
            )

        s4_te = stage4_page_exceptions.get(exc_page_idx)
        if s4_te is not None:
            linked_exc_id, te_is_open = s4_te
        else:
            linked_exc_id, te_is_open = _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=exc_page_idx,
                exception_type=ExceptionType.PARSER_ERROR,
                anchor_key=f"STAGE4_EXC|{exc_cls.section.value}|P{exc_page_idx}",
                details=(
                    f"[STAGE4_AMBIGUOUS_TABLE] Stage 4 table exception on "
                    f"{exc_cls.section.value} (PDF page {exc_page_idx}): {exc_text}"
                ),
                created_ids=new_exception_ids,
            )
        te_expected = _expected_catalog_metrics_for_statement(
            company.sector_schema,
            exc_cls.section,
        )
        if te_is_open:
            for m_code in te_expected:
                for sc_val in te_scopes:
                    blocked_metric_by_scope.setdefault(
                        (m_code, ReportingScope(sc_val)), linked_exc_id
                    )
            ev_te.record_extraction_failure(
                exception_id=linked_exc_id,
                failure_level="TABLE",
                failure_code="STAGE4_AMBIGUOUS_TABLE",
                reporting_scopes=te_scopes,
                table_id=None,
                pdf_page_index=exc_page_idx,
                printed_page_label=te_printed,
                affected_metric_codes=te_expected,
            )

    # Resolve Step 3 page-level short-header scope fallback strictly when demonstrably
    # unambiguous: exactly one standalone heading on the page and zero extracted primary tables
    # on that page (AUDIT-PR1-B: never bleed GROUP scope onto a second unqualified heading).
    headings_by_sec_page: dict[
        tuple[StatementSection, int],
        list[tuple[ProseSegmentArtifact, ReportingScope | None, bool]],
    ] = {}
    for p_idx, page_items in raw_headings_by_page.items():
        allow_page_fallback = (
            len(page_items) == 1 and primary_table_count_by_page.get(p_idx, 0) == 0
        )
        page_fallback_scope = (
            extract_unambiguous_page_prose_scope(scope_prose_by_page.get(p_idx, ""))
            if allow_page_fallback
            else None
        )
        for seg, prose_sec, local_scope, is_cont, has_conf in page_items:
            resolved_h_scope = (
                local_scope
                if local_scope is not None
                else (page_fallback_scope if (allow_page_fallback and not has_conf) else None)
            )
            headings_by_sec_page.setdefault((prose_sec, p_idx), []).append(
                (seg, resolved_h_scope, is_cont)
            )

    for (prose_sec, p_idx), page_headings in headings_by_sec_page.items():
        sec_page_key = (prose_sec, p_idx)
        covered_scopes = table_scopes_by_section_page.get(
            sec_page_key, set()
        ) | stage4_exc_scopes_by_section_page.get(sec_page_key, set())
        accounted_count = table_count_by_section_page.get(
            sec_page_key, 0
        ) + stage4_exc_count_by_section_page.get(sec_page_key, 0)

        missing_prose_entries: list[tuple[ProseSegmentArtifact, ReportingScope | None, bool]] = []
        if accounted_count == 0:
            grp_heading = next(
                ((s, sc, ic) for s, sc, ic in page_headings if sc == ReportingScope.GROUP),
                None,
            )
            if grp_heading is not None:
                missing_prose_entries.append(grp_heading)
            elif len(page_headings) == 1 and page_headings[0][1] == ReportingScope.COMPANY:
                missing_prose_entries.append(page_headings[0])
            else:
                missing_prose_entries.append((page_headings[0][0], None, page_headings[0][2]))
        else:
            remaining_pool = list(page_headings)
            if ReportingScope.GROUP not in covered_scopes:
                grp_idx = next(
                    (
                        i
                        for i, (_, sc, _) in enumerate(remaining_pool)
                        if sc == ReportingScope.GROUP
                    ),
                    None,
                )
                if grp_idx is not None:
                    grp_seg, _, grp_ic = remaining_pool[grp_idx]
                    missing_prose_entries.append((grp_seg, ReportingScope.GROUP, grp_ic))
                    remaining_pool = [
                        item for item in remaining_pool if item[1] != ReportingScope.GROUP
                    ]

            if len(page_headings) > accounted_count + len(missing_prose_entries):
                # Consume up to `accounted_count` headings matching already-extracted tables
                unconsumed = list(remaining_pool)
                slots_to_consume = accounted_count
                for match_covered in (True, False):
                    if slots_to_consume <= 0:
                        break
                    kept: list[tuple[ProseSegmentArtifact, ReportingScope | None, bool]] = []
                    for item in unconsumed:
                        _, h_sc, _ = item
                        can_consume = (h_sc in covered_scopes) if match_covered else (h_sc is None)
                        if slots_to_consume > 0 and can_consume:
                            slots_to_consume -= 1
                        else:
                            kept.append(item)
                    unconsumed = kept

                if unconsumed:
                    extra_grp = next(
                        ((s, sc, ic) for s, sc, ic in unconsumed if sc == ReportingScope.GROUP),
                        None,
                    )
                    if extra_grp is not None:
                        missing_prose_entries.append(extra_grp)
                    else:
                        # Fail closed: an extra unaccounted statement heading on the page means
                        # extraction missed a table whose scope could be GROUP -> INDETERMINATE.
                        missing_prose_entries.append((unconsumed[0][0], None, unconsumed[0][2]))

        ev_p = stmt_ev[prose_sec]
        prose_expected = _expected_catalog_metrics_for_statement(
            company.sector_schema,
            prose_sec,
        )
        for miss_idx, (miss_seg, prose_scope, is_cont_heading) in enumerate(missing_prose_entries):
            seg_printed = _clean_page_label_or_none(
                miss_seg.printed_page_label
                or miss_seg.display_page_label
                or page_display_labels.get(p_idx),
                pdf_page_index=p_idx,
                ambiguous_page_indices=ambiguous_page_indices,
            )
            ev_p.record_provenance(
                pdf_page_index=p_idx,
                printed_page_label=seg_printed,
            )
            if prose_scope == ReportingScope.GROUP:
                ev_p.has_group_signal = True
                ev_p.set_signal_source("PROSE_HEADING")
                prose_scopes = [ReportingScope.GROUP.value]
            elif prose_scope == ReportingScope.COMPANY:
                ev_p.has_company_signal = True
                ev_p.has_indeterminate_signal = True
                ev_p.set_signal_source("PROSE_HEADING")
                prose_scopes = [ReportingScope.COMPANY.value]
            elif (
                not is_cont_heading
                and accounted_count >= 1
                and ReportingScope.GROUP
                in clean_table_scopes_by_section_page.get((prose_sec, p_idx), set())
            ):
                # AUDIT-PR1-B + FINAL-AUDIT-02 + NEW-DEFECT-04: a clean GROUP table for this
                # statement succeeded on this SAME page and the second heading is NOT an explicit
                # "(Continued)"/"(Contd.)" sub-table heading; keep the unqualified second heading's
                # scope unresolved (empty list) without a false GROUP failure or guessing COMPANY.
                ev_p.set_signal_source("PROSE_HEADING")
                prose_scopes = []
            else:
                ev_p.has_indeterminate_signal = True
                ev_p.set_signal_source("PROSE_HEADING")
                prose_scopes = [ReportingScope.COMPANY.value, ReportingScope.GROUP.value]

            anchor = (
                f"PROSE_MISS|{prose_sec.value}|P{p_idx}"
                if miss_idx == 0
                else f"PROSE_MISS|{prose_sec.value}|P{p_idx}|#{miss_idx}"
            )
            exc_id, prose_is_open = _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=p_idx,
                exception_type=ExceptionType.PARSER_ERROR,
                anchor_key=anchor,
                details=(
                    f"[PROSE_ONLY_MISSING_TABLE] Detected {prose_sec.value} heading "
                    f"in prose on PDF page {p_idx} (printed_page={seg_printed}) "
                    "without a matching extracted table; refused to assume statement absent."
                ),
                created_ids=new_exception_ids,
            )
            if prose_is_open:
                for m_code in prose_expected:
                    for sc_val in prose_scopes:
                        blocked_metric_by_scope.setdefault((m_code, ReportingScope(sc_val)), exc_id)
                ev_p.record_extraction_failure(
                    exception_id=exc_id,
                    failure_level="TABLE",
                    failure_code="PROSE_ONLY_MISSING_TABLE",
                    reporting_scopes=prose_scopes,
                    table_id=None,
                    pdf_page_index=p_idx,
                    printed_page_label=seg_printed,
                    affected_metric_codes=prose_expected,
                )

    stmt_states: dict[StatementSection, StatementGroupDetectionState] = {
        sec: ev.resolve_state() for sec, ev in stmt_ev.items()
    }
    group_availability = _rollup_group_statement_availability(stmt_states)
    evidence_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "statements": {sec.value: stmt_ev[sec].to_payload() for sec in _PRIMARY_STATEMENT_SECTIONS},
    }
    placeholder_scope = (
        ReportingScope.COMPANY
        if group_availability == GroupStatementAvailability.NOT_DETECTED
        else ReportingScope.GROUP
    )

    # Record explicit UNAVAILABLE facts strictly for the resolved primary reporting scope
    unavailable_inserted = 0
    default_ext_method = ExtractionMethod.DOCLING
    for spec in applicable_reported_metrics_for_sector(company.sector_schema):
        slot_key = (spec.metric_code, placeholder_scope, report.fiscal_year)
        # Check if any REPORTED or authoritative row already exists for primary scope
        existing_for_slot = session.scalar(
            select(FinancialFact.fact_id).where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.fiscal_year == report.fiscal_year,
                FinancialFact.metric_code == spec.metric_code,
                FinancialFact.reporting_scope == placeholder_scope.value,
                (FinancialFact.is_authoritative.is_(True))
                | (
                    (FinancialFact.source_report_id == report.report_id)
                    & (FinancialFact.value_status == ValueStatus.REPORTED.value)
                ),
            )
        )
        if existing_for_slot is not None:
            continue

        blocking_exc = blocked_slot_exceptions.get(slot_key) or blocked_metric_by_scope.get(
            (spec.metric_code, placeholder_scope)
        )
        if blocking_exc is not None:
            reason = (
                f"Extraction blocked by OPEN ingestion exception ({blocking_exc}); "
                "human review required."
            )
        elif spec.metric_code in {"CORP_TOTAL_DEBT", "BANK_CASA_DEPOSITS", "CORP_CAPEX"}:
            reason = (
                "Single disclosed total line item not present in extracted tables; "
                "component rows are not summed automatically (DEC-011 / G.3)."
            )
        else:
            reason = (
                "Line item not disclosed as a reported figure in extracted annual report tables."
            )

        default_section = _default_section_for_metric(spec.metric_code)
        unavail_res = persist_unavailable_fact_if_missing(
            session,
            ticker=report.ticker,
            source_report_id=report.report_id,
            metric_code=spec.metric_code,
            fiscal_year=report.fiscal_year,
            period_end_date=report.period_end_date,
            report_publication_date=report.report_publication_date,
            reporting_scope=placeholder_scope,
            statement_section=default_section,
            canonical_unit=spec.canonical_unit,
            extraction_method=default_ext_method,
            unavailable_reason=reason,
        )
        if unavail_res.action == ResolutionAction.INSERTED_UNAVAILABLE:
            unavailable_inserted += 1

    report.group_statement_availability = group_availability.value
    report.group_statement_evidence_json = json.dumps(evidence_payload, sort_keys=True)
    report.lifecycle_state = ReportLifecycleState.EXTRACTED.value
    session.commit()

    elapsed = Decimal(str(time.monotonic() - started_at)).quantize(
        _ELAPSED_QUANT,
        rounding=ROUND_HALF_UP,
    )
    return Stage5RunResult(
        outcome=Stage5Outcome.NORMALIZED,
        report_id=report.report_id,
        ticker=report.ticker,
        fiscal_year=report.fiscal_year,
        lifecycle_state=report.lifecycle_state,
        reported_facts_inserted=reported_inserted,
        comparative_originals_inserted=comp_orig_inserted,
        restated_facts_promoted=restated_promoted,
        restated_facts_deferred=restated_deferred,
        comparative_parity_skipped=parity_skipped,
        unavailable_facts_inserted=unavailable_inserted,
        new_exception_ids=tuple(new_exception_ids),
        elapsed_seconds=elapsed,
        group_statement_availability=group_availability.value,
        statement_group_detection={sec.value: st.value for sec, st in stmt_states.items()},
    )


def _default_section_for_metric(metric_code: str) -> StatementSection:
    if metric_code in {
        "CORP_REVENUE",
        "CORP_EBIT",
        "CORP_FINANCE_COSTS",
        "BANK_NII",
        "BANK_TOTAL_OP_INCOME",
        "BANK_OPERATING_EXPENSES",
        "COMMON_PBT",
        "COMMON_INCOME_TAX",
        "COMMON_PAT_TOTAL",
        "COMMON_PAT_ATTRIBUTABLE",
        "BASIC_EPS",
        "DILUTED_EPS",
    }:
        return StatementSection.INCOME_STMT
    if metric_code in {
        "COMMON_TOTAL_ASSETS",
        "COMMON_TOTAL_LIABILITIES",
        "COMMON_TOTAL_EQUITY",
        "COMMON_EQUITY_ATTRIBUTABLE",
        "CORP_TOTAL_DEBT",
        "BANK_TOTAL_DEPOSITS",
        "BANK_CASA_DEPOSITS",
        "BANK_INTEREST_EARNING_ASSETS",
    }:
        return StatementSection.BALANCE_SHEET
    if metric_code in {"CORP_OCF", "CORP_CAPEX"}:
        return StatementSection.CASH_FLOW
    if metric_code in {"COMMON_DPS", "NAV_PER_SHARE"}:
        return StatementSection.SHARE_INFO
    return StatementSection.RATIOS


def normalize_pending_reports_sequentially(
    session: Session,
    *,
    ticker: str | None = None,
    limit: int | None = None,
    cache_root: Path = DEFAULT_PARSE_CACHE_ROOT,
    force_renormalize: bool = False,
) -> list[Stage5RunResult]:
    """Normalize eligible reports sequentially in ``(ticker, fiscal_year, version)`` order."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1 when provided.")

    target_states = [ReportLifecycleState.PROCESSING.value]
    if force_renormalize:
        target_states.append(ReportLifecycleState.EXTRACTED.value)

    stmt = (
        select(AnnualReport.report_id)
        .where(
            AnnualReport.lifecycle_state.in_(target_states),
            AnnualReport.is_missing_year.is_(False),
        )
        .order_by(
            AnnualReport.ticker.asc(),
            AnnualReport.fiscal_year.asc(),
            AnnualReport.report_version.asc(),
        )
    )
    if ticker is not None and ticker.strip():
        stmt = stmt.where(AnnualReport.ticker == ticker.strip().upper())
    if limit is not None:
        stmt = stmt.limit(limit)

    report_ids = list(session.scalars(stmt).all())
    results: list[Stage5RunResult] = []
    for rep_id in report_ids:
        results.append(
            normalize_extracted_report(
                session,
                rep_id,
                cache_root=cache_root,
                force_renormalize=force_renormalize,
            )
        )
    return results
