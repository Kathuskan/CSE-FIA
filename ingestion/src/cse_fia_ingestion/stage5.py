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
from dataclasses import asdict, dataclass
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
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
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
)
from cse_fia_ingestion.header_and_unit_parser import (
    ColumnRole,
    FlattenedColumnSpec,
    FlattenedTableHeaders,
    UnitResolutionStatus,
    detect_header_row_count,
    detect_monetary_or_metric_unit,
    detect_row_unit_override,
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
    r"\bstatement\s+of\s+changes\s+in\s+equity\b",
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

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["new_exception_ids"] = list(self.new_exception_ids)
        payload["elapsed_seconds"] = str(self.elapsed_seconds)
        return payload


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
) -> str:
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
    elif existing.details != details:
        existing.details = details
        session.flush()
    return exc_id


def _reset_report_stage5_facts_for_force_rerun(session: Session, report_id: str) -> None:
    """Safely unwind unpublished Stage 5 facts previously emitted by ``report_id``."""
    own_facts = list(
        session.scalars(
            select(FinancialFact).where(FinancialFact.source_report_id == report_id)
        ).all()
    )
    if not own_facts:
        return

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

    if force_renormalize:
        _reset_report_stage5_facts_for_force_rerun(session, report.report_id)

    prose_by_page: dict[int, str] = {}
    for seg in artifact.prose_segments:
        prev = prose_by_page.get(seg.pdf_page_index, "")
        prose_by_page[seg.pdf_page_index] = f"{prev}\n{seg.text}".strip() if prev else seg.text

    ambiguous_page_indices: set[int] = {
        issue.pdf_page_index
        for issue in artifact.page_map.issues
        if issue.issue_type == PageMappingIssueType.AMBIGUOUS_PAGE_LABEL
    }

    # Collect existing Stage 4 table exceptions per page so UNAVAILABLE reasons can cite them
    stage4_page_exceptions: dict[int, str] = {}
    for exc in session.scalars(
        select(IngestionException).where(
            IngestionException.report_id == report.report_id,
            IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
        )
    ).all():
        if exc.pdf_page_index is not None and exc.exception_type in {
            ExceptionType.PARSER_ERROR.value,
            ExceptionType.UNIT_AMBIGUOUS.value,
        }:
            stage4_page_exceptions.setdefault(exc.pdf_page_index, exc.exception_id)

    inherited_spread_units = _resolve_spread_primary_statement_units(
        artifact.tables,
        prose_by_page,
    )

    new_exception_ids: list[str] = []
    # Track metrics blocked by OPEN exceptions for (metric_code, scope, fy) -> exception_id
    blocked_slot_exceptions: dict[tuple[str, ReportingScope, int], str] = {}
    blocked_metric_any_scope: dict[str, str] = {}
    candidates_by_slot: dict[tuple[str, ReportingScope, int], list[ReportedFactCandidate]] = {}

    for tbl in artifact.tables:
        if not tbl.rows:
            continue
        page_prose = prose_by_page.get(tbl.pdf_page_index, "")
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
        is_primary_face = section in {
            StatementSection.INCOME_STMT,
            StatementSection.BALANCE_SHEET,
            StatementSection.CASH_FLOW,
        }

        headers = flatten_table_headers(
            tbl.rows,
            report_fiscal_year=report.fiscal_year,
            company_fye=company.fiscal_year_end_mmdd,
            table_title=tbl.title,
            page_prose=page_prose,
            default_single_scope=None,
        )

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

        matched_rows = _scan_table_body_for_metric_rows(
            rows=tbl.rows,
            header_row_count=headers.header_row_count,
            section=section,
            is_standalone_oci=cls_sec.is_standalone_oci,
            sector_schema=company.sector_schema,
            table_title=tbl.title,
            page_prose=page_prose,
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
                    exc_id = _upsert_stage5_exception(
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
                    if r_idx in matched_row_map:
                        for mm in matched_row_map[r_idx][1]:
                            blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
                            for dc in headers.data_columns:
                                if dc.reporting_scope is not None and dc.fiscal_year is not None:
                                    blocked_slot_exceptions[
                                        (mm.metric_code, dc.reporting_scope, dc.fiscal_year)
                                    ] = exc_id

        # Conflicting monetary scales on table -> UNIT_AMBIGUOUS exception
        if headers.unit_status == UnitResolutionStatus.AMBIGUOUS and (
            matched_rows or tbl.is_financial_candidate
        ):
            exc_id = _upsert_stage5_exception(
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
            for _r_idx, _r_seq, m_tup in matched_rows:
                for mm in m_tup:
                    blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
            continue

        if not matched_rows:
            continue

        # Stage 4 low-confidence / unreadable table gate (DI-008)
        if tbl.is_ambiguous:
            exc_id = stage4_page_exceptions.get(tbl.pdf_page_index) or _upsert_stage5_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=tbl.pdf_page_index,
                exception_type=ExceptionType.PARSER_ERROR,
                anchor_key=f"STAGE4_AMB|{tbl.table_id}",
                details=(
                    f"[STAGE4_AMBIGUOUS_TABLE] Refused to normalize low-confidence table "
                    f"'{tbl.table_id}' (confidence={tbl.confidence}, issues={list(tbl.issues)})."
                ),
                created_ids=new_exception_ids,
            )
            for _r_idx, _r_seq, m_tup in matched_rows:
                for mm in m_tup:
                    blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
            continue

        # Ambiguous printed page label gate (DI-007)
        resolved_printed_page = _resolve_printed_page_label_or_none(tbl, ambiguous_page_indices)
        if resolved_printed_page is None:
            exc_id = _upsert_stage5_exception(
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
            for _r_idx, _r_seq, m_tup in matched_rows:
                for mm in m_tup:
                    blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
            continue

        # Header scope / duplicate column ambiguity gate (DI-001 / DI-006)
        if not headers.is_valid_annual_grid:
            if headers.ambiguity_reasons:
                exc_id = _upsert_stage5_exception(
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
                for _r_idx, _r_seq, m_tup in matched_rows:
                    for mm in m_tup:
                        blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
            continue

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
                    exc_id = _upsert_stage5_exception(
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
                    for mm in row_matches:
                        blocked_slot_exceptions[
                            (mm.metric_code, data_col.reporting_scope, data_col.fiscal_year)
                        ] = exc_id
                        blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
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
                        exc_id = _upsert_stage5_exception(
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
                        blocked_slot_exceptions[
                            (mm.metric_code, data_col.reporting_scope, data_col.fiscal_year)
                        ] = exc_id
                        blocked_metric_any_scope.setdefault(mm.metric_code, exc_id)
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
            exc_id = _upsert_stage5_exception(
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
            blocked_slot_exceptions[slot_key] = exc_id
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

    # Record explicit UNAVAILABLE facts for current-year GROUP reported metrics not extracted
    unavailable_inserted = 0
    default_ext_method = ExtractionMethod.DOCLING
    for spec in applicable_reported_metrics_for_sector(company.sector_schema):
        slot_key = (spec.metric_code, ReportingScope.GROUP, report.fiscal_year)
        # Check if any REPORTED or authoritative row already exists for (ticker, fy, metric, GROUP)
        existing_for_slot = session.scalar(
            select(FinancialFact.fact_id).where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.fiscal_year == report.fiscal_year,
                FinancialFact.metric_code == spec.metric_code,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                (FinancialFact.is_authoritative.is_(True))
                | (
                    (FinancialFact.source_report_id == report.report_id)
                    & (FinancialFact.value_status == ValueStatus.REPORTED.value)
                ),
            )
        )
        if existing_for_slot is not None:
            continue

        blocking_exc = blocked_slot_exceptions.get(slot_key) or blocked_metric_any_scope.get(
            spec.metric_code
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
            reporting_scope=ReportingScope.GROUP,
            statement_section=default_section,
            canonical_unit=spec.canonical_unit,
            extraction_method=default_ext_method,
            unavailable_reason=reason,
        )
        if unavail_res.action == ResolutionAction.INSERTED_UNAVAILABLE:
            unavailable_inserted += 1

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
