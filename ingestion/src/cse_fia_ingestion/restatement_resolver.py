"""Non-destructive comparative restatement resolver & two-mode authority promoter (T-007).

Implements:
  * **DI-004 (Immutable Restatement Lineage):** Comparative restatements NEVER overwrite
    or delete prior ``FINANCIAL_FACT`` rows. New rows are inserted with
    ``restatement_status = 'RESTATED'``, ``is_comparative_column = True``, and
    ``supersedes_fact_id`` pointing to the prior ``REPORTED`` fact.
  * **G.1 (DEC-009 — Two-Mode Authority Promotion):**
    - When the currently authoritative superseded report is **not** ``PUBLISHED``,
      Stage 5 promotes ``is_authoritative = True`` immediately (setting the superseded
      fact's ``is_authoritative = False`` and flushing first to satisfy
      ``uq_financial_fact_single_authoritative``).
    - When the currently authoritative superseded report **is** already ``PUBLISHED``,
      Stage 5 leaves the published fact authoritative (``is_authoritative = True``) and
      inserts the new ``RESTATED`` fact with ``is_authoritative = False`` so authority
      promotion is deferred until the Stage 9 atomic release commit.
  * **G.4 (DEC-012 — 0.5 LKR_MN Comparative Display-Rounding Tolerance):**
    - Same printed unit scale: requires exact ``Decimal`` equality.
    - Different printed monetary scales (e.g., ``LKR_000`` vs. ``LKR_MN``): treats
      differences ``<= 0.5`` ULP of the coarser printed scale (e.g., ``0.5 LKR_MN`` for
      integer ``LKR_MN``) as display-rounding parity unless the column or row is
      explicitly marked ``Restated`` / ``Reclassified`` / ``Adjusted``.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from cse_fia.db.enums import (
    ExtractionMethod,
    NormalizedUnit,
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SignRepresentation,
    StatementSection,
    ValueStatus,
)
from cse_fia.db.models import AnnualReport, FinancialFact
from cse_fia_ingestion.cell_normalizer import display_scale_ulp_in_lkr_mn

_EXCERPT_CELL_TOKEN_RE = re.compile(r"\[[^:\]]+:\s*([^\]]+)\]")
_HALF = Decimal("0.5")


class ResolutionAction(StrEnum):
    """Outcome action returned when resolving one candidate ``FinancialFact``."""

    INSERTED_ORIGINAL = "INSERTED_ORIGINAL"
    INSERTED_COMPARATIVE_ORIGINAL = "INSERTED_COMPARATIVE_ORIGINAL"
    INSERTED_RESTATED_PROMOTED = "INSERTED_RESTATED_PROMOTED"
    INSERTED_RESTATED_DEFERRED = "INSERTED_RESTATED_DEFERRED"
    SKIPPED_COMPARATIVE_PARITY = "SKIPPED_COMPARATIVE_PARITY"
    INSERTED_UNAVAILABLE = "INSERTED_UNAVAILABLE"
    SKIPPED_UNAVAILABLE_EXISTING_AUTH = "SKIPPED_UNAVAILABLE_EXISTING_AUTH"


@dataclass(frozen=True, slots=True)
class ReportedFactCandidate:
    """Normalized ``REPORTED`` financial figure ready for persistence and restatement resolution."""

    ticker: str
    source_report_id: str
    source_report_fiscal_year: int
    source_report_version: int
    metric_code: str
    fiscal_year: int
    period_end_date: date
    report_publication_date: date | None
    reporting_scope: ReportingScope
    statement_section: StatementSection
    original_value: Decimal
    original_unit: OriginalUnit
    original_decimal_places: int
    normalized_value: Decimal
    normalized_unit: NormalizedUnit
    sign_representation: SignRepresentation
    printed_page_label: str
    pdf_page_index: int
    table_cell_ref: str
    extraction_method: ExtractionMethod
    extraction_confidence: Decimal
    is_comparative_column: bool
    is_explicitly_restated: bool
    definition_variance_note: str | None
    source_excerpt: str
    section_priority_rank: int = 1
    match_specificity: int = 1


@dataclass(frozen=True, slots=True)
class FactResolutionOutcome:
    """Audit result of resolving a ``ReportedFactCandidate`` against existing DB facts."""

    action: ResolutionAction
    fact: FinancialFact | None
    superseded_fact_id: str | None = None
    parity_matched_fact_id: str | None = None


def build_deterministic_fact_id(
    *,
    ticker: str,
    fiscal_year: int,
    metric_code: str,
    reporting_scope: ReportingScope,
    source_report_id: str,
    value_status: ValueStatus,
) -> str:
    """Generate a deterministic ``fact_id`` guaranteed ``<= 96`` chars (``String(96)`` PK)."""
    scope_tag = "GRP" if reporting_scope == ReportingScope.GROUP else "CMP"
    status_tag = "REP" if value_status == ValueStatus.REPORTED else "UNAV"
    canonical_seed = (
        f"{source_report_id}|{ticker.upper()}|{fiscal_year}|"
        f"{metric_code}|{reporting_scope.value}|{value_status.value}"
    )
    digest10 = hashlib.sha256(canonical_seed.encode("utf-8")).hexdigest()[:10]
    fact_id = f"FF_{ticker.upper()}_{fiscal_year}_{metric_code}_{scope_tag}_{status_tag}_{digest10}"
    if len(fact_id) <= 96:
        return fact_id
    # Defensive truncation guard if custom metric codes ever exceed current 28-char max
    trimmed_metric = metric_code[: 96 - (len(fact_id) - len(metric_code))]
    return f"FF_{ticker.upper()}_{fiscal_year}_{trimmed_metric}_{scope_tag}_{status_tag}_{digest10}"


def _infer_prior_printed_decimal_places(prior_fact: FinancialFact) -> int:
    """Recover the as-printed decimal precision of ``prior_fact`` for ``G.4`` ULP math."""
    if prior_fact.source_excerpt:
        m = _EXCERPT_CELL_TOKEN_RE.search(prior_fact.source_excerpt)
        if m is not None:
            token = m.group(1).strip().strip("()%xX")
            if "." in token:
                frac = token.rsplit(".", 1)[1]
                digits = "".join(ch for ch in frac if ch.isdigit())
                return len(digits)
            if any(ch.isdigit() for ch in token):
                return 0
    if prior_fact.original_value is None:
        return 0
    exp = prior_fact.original_value.normalize().as_tuple().exponent
    return max(0, -int(exp))


def are_values_within_comparative_parity(
    *,
    candidate_normalized: Decimal,
    candidate_original_unit: OriginalUnit,
    candidate_decimal_places: int,
    prior_normalized: Decimal,
    prior_original_unit: OriginalUnit,
    prior_decimal_places: int,
    canonical_unit: NormalizedUnit,
    is_explicitly_restated: bool,
) -> bool:
    """Evaluate comparative parity between ``candidate`` and ``prior`` under ``G.4`` (``DEC-012``).

    Rules:
      1. Exact ``Decimal`` equality (``diff == 0``) is always parity — an unchanged figure
         was not restated even if another line in the same column was restated.
      2. If ``is_explicitly_restated`` is ``True`` (column/row marked ``Restated`` /
         ``Reclassified`` / ``Adjusted``) and ``diff != 0``, tolerance is disabled ->
         returns ``False`` (true restatement).
      3. If printed in the **same** ``OriginalUnit`` and ``diff != 0``, returns ``False``.
      4. If printed in **different** monetary ``OriginalUnit`` scales on an ``LKR_MN``
         metric (e.g., ``LKR_000`` in Year ``T-1`` vs. ``LKR_MN`` in Year ``T``), returns
         ``True`` iff ``abs(candidate_normalized - prior_normalized) <= 0.5 * max_ulp_lkr_mn``.
    """
    diff = abs(candidate_normalized - prior_normalized)
    if diff.is_zero():
        return True

    if is_explicitly_restated:
        return False

    if candidate_original_unit == prior_original_unit:
        return False

    if canonical_unit != NormalizedUnit.LKR_MN:
        return False

    monetary_units = {OriginalUnit.LKR, OriginalUnit.LKR_000, OriginalUnit.LKR_MN}
    if candidate_original_unit not in monetary_units or prior_original_unit not in monetary_units:
        return False

    cand_ulp = display_scale_ulp_in_lkr_mn(candidate_original_unit, candidate_decimal_places)
    prior_ulp = display_scale_ulp_in_lkr_mn(prior_original_unit, prior_decimal_places)
    max_ulp = cand_ulp if cand_ulp >= prior_ulp else prior_ulp
    tolerance = _HALF * max_ulp
    return diff <= tolerance


def _load_existing_facts_for_slot(
    session: Session,
    *,
    ticker: str,
    fiscal_year: int,
    metric_code: str,
    reporting_scope: ReportingScope,
) -> list[tuple[FinancialFact, AnnualReport]]:
    """Fetch existing facts and source reports for ``(ticker, fy, metric, scope)``."""
    stmt = (
        select(FinancialFact, AnnualReport)
        .join(AnnualReport, FinancialFact.source_report_id == AnnualReport.report_id)
        .where(
            FinancialFact.ticker == ticker,
            FinancialFact.fiscal_year == fiscal_year,
            FinancialFact.metric_code == metric_code,
            FinancialFact.reporting_scope == reporting_scope.value,
        )
        .order_by(
            AnnualReport.fiscal_year.asc(),
            AnnualReport.report_version.asc(),
            FinancialFact.fact_id.asc(),
        )
    )
    return list(session.execute(stmt).all())


def _build_reported_fact_row(
    cand: ReportedFactCandidate,
    *,
    restatement_status: RestatementStatus,
    supersedes_fact_id: str | None,
    is_authoritative: bool,
) -> FinancialFact:
    fact_id = build_deterministic_fact_id(
        ticker=cand.ticker,
        fiscal_year=cand.fiscal_year,
        metric_code=cand.metric_code,
        reporting_scope=cand.reporting_scope,
        source_report_id=cand.source_report_id,
        value_status=ValueStatus.REPORTED,
    )
    return FinancialFact(
        fact_id=fact_id,
        ticker=cand.ticker,
        source_report_id=cand.source_report_id,
        metric_code=cand.metric_code,
        fiscal_year=cand.fiscal_year,
        period_end_date=cand.period_end_date,
        report_publication_date=cand.report_publication_date,
        reporting_scope=cand.reporting_scope.value,
        statement_section=cand.statement_section.value,
        original_value=cand.original_value,
        original_unit=cand.original_unit.value,
        original_currency="LKR",
        normalized_value=cand.normalized_value,
        normalized_unit=cand.normalized_unit.value,
        sign_representation=cand.sign_representation.value,
        value_status=ValueStatus.REPORTED.value,
        unavailable_reason=None,
        printed_page_label=cand.printed_page_label,
        pdf_page_index=cand.pdf_page_index,
        table_cell_ref=cand.table_cell_ref,
        extraction_method=cand.extraction_method.value,
        extraction_confidence=cand.extraction_confidence,
        is_comparative_column=cand.is_comparative_column,
        restatement_status=restatement_status.value,
        supersedes_fact_id=supersedes_fact_id,
        is_authoritative=is_authoritative,
        formula_version=None,
        definition_variance_note=cand.definition_variance_note,
        source_excerpt=cand.source_excerpt,
    )


def resolve_and_persist_reported_candidate(
    session: Session,
    cand: ReportedFactCandidate,
) -> FactResolutionOutcome:
    """Persist ``cand`` applying non-destructive ``DI-004``, ``G.1``, and ``G.4`` rules."""
    existing_pairs = [
        (fact, rep)
        for fact, rep in _load_existing_facts_for_slot(
            session,
            ticker=cand.ticker,
            fiscal_year=cand.fiscal_year,
            metric_code=cand.metric_code,
            reporting_scope=cand.reporting_scope,
        )
        if fact.source_report_id != cand.source_report_id
    ]

    auth_pair = next(((f, r) for f, r in existing_pairs if f.is_authoritative), None)
    auth_is_published = (
        auth_pair is not None
        and auth_pair[1].lifecycle_state == ReportLifecycleState.PUBLISHED.value
    )
    cand_order = (cand.source_report_fiscal_year, cand.source_report_version)
    earlier_auth_is_published = (
        auth_is_published
        and auth_pair is not None
        and (auth_pair[1].fiscal_year, auth_pair[1].report_version) <= cand_order
    )

    # Partition existing REPORTED facts into earlier/same-year reports vs later reports
    earlier_reported: list[tuple[FinancialFact, AnnualReport]] = []
    later_reported: list[tuple[FinancialFact, AnnualReport]] = []
    for fact, rep in existing_pairs:
        if fact.value_status != ValueStatus.REPORTED.value:
            continue
        rep_order = (rep.fiscal_year, rep.report_version)
        if rep_order <= cand_order:
            earlier_reported.append((fact, rep))
        else:
            later_reported.append((fact, rep))

    # -------------------------------------------------------------------------
    # Branch A: Comparative-Year Column (target_fy < source_report.fiscal_year)
    # -------------------------------------------------------------------------
    if cand.is_comparative_column:
        if earlier_reported:
            latest_prior_fact, _latest_prior_rep = earlier_reported[-1]
            parity_ref_fact = (
                auth_pair[0]
                if (
                    earlier_auth_is_published
                    and auth_pair is not None
                    and auth_pair[0].value_status == ValueStatus.REPORTED.value
                )
                else latest_prior_fact
            )
            if parity_ref_fact.normalized_value is None or parity_ref_fact.original_unit is None:
                raise ValueError(
                    f"Existing REPORTED fact '{parity_ref_fact.fact_id}' lacks "
                    "normalized_value/original_unit."
                )
            prior_dec_places = _infer_prior_printed_decimal_places(parity_ref_fact)

            if are_values_within_comparative_parity(
                candidate_normalized=cand.normalized_value,
                candidate_original_unit=cand.original_unit,
                candidate_decimal_places=cand.original_decimal_places,
                prior_normalized=parity_ref_fact.normalized_value,
                prior_original_unit=OriginalUnit(parity_ref_fact.original_unit),
                prior_decimal_places=prior_dec_places,
                canonical_unit=cand.normalized_unit,
                is_explicitly_restated=cand.is_explicitly_restated,
            ):
                # G.4 Parity: keep prior authoritative/latest fact untouched; insert nothing
                return FactResolutionOutcome(
                    action=ResolutionAction.SKIPPED_COMPARATIVE_PARITY,
                    fact=None,
                    parity_matched_fact_id=parity_ref_fact.fact_id,
                )

            # True comparative restatement (DI-004 + G.1 two-mode authority promotion)
            if earlier_auth_is_published and auth_pair is not None:
                # G.1 Mode 2 + PO-DEC-13: Superseded report is PUBLISHED -> defer authority
                # promotion to Stage 9 and link directly to the authoritative PUBLISHED fact
                # (including out-of-order ingestion: never rewrite a newer deferred restatement
                # away from the PUBLISHED authoritative fact).
                published_auth_fact = auth_pair[0]
                new_fact = _build_reported_fact_row(
                    cand,
                    restatement_status=RestatementStatus.RESTATED,
                    supersedes_fact_id=published_auth_fact.fact_id,
                    is_authoritative=False,
                )
                session.add(new_fact)
                session.flush()
                return FactResolutionOutcome(
                    action=ResolutionAction.INSERTED_RESTATED_DEFERRED,
                    fact=new_fact,
                    superseded_fact_id=published_auth_fact.fact_id,
                )

            if later_reported:
                # A still-newer report was already ingested out-of-order; insert non-authoritative
                new_fact = _build_reported_fact_row(
                    cand,
                    restatement_status=RestatementStatus.RESTATED,
                    supersedes_fact_id=latest_prior_fact.fact_id,
                    is_authoritative=False,
                )
                session.add(new_fact)
                session.flush()
                earliest_later_fact, earliest_later_rep = later_reported[0]
                if (
                    earliest_later_rep.lifecycle_state != ReportLifecycleState.PUBLISHED.value
                    and earliest_later_fact.supersedes_fact_id == latest_prior_fact.fact_id
                ):
                    earliest_later_fact.supersedes_fact_id = new_fact.fact_id
                    session.flush()
                return FactResolutionOutcome(
                    action=ResolutionAction.INSERTED_RESTATED_DEFERRED,
                    fact=new_fact,
                    superseded_fact_id=latest_prior_fact.fact_id,
                )

            # G.1 Mode 1: Superseded report is NOT PUBLISHED -> promote immediately
            if auth_pair is not None:
                auth_pair[0].is_authoritative = False
                session.flush()

            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.RESTATED,
                supersedes_fact_id=latest_prior_fact.fact_id,
                is_authoritative=True,
            )
            session.add(new_fact)
            session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_RESTATED_PROMOTED,
                fact=new_fact,
                superseded_fact_id=latest_prior_fact.fact_id,
            )

        # No earlier report exists for target_fy (earliest loaded year's comparative column)
        if later_reported:
            # A newer report already reported a comparative column for this year
            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.ORIGINAL,
                supersedes_fact_id=None,
                is_authoritative=False,
            )
            session.add(new_fact)
            session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_COMPARATIVE_ORIGINAL,
                fact=new_fact,
            )

        if auth_is_published:
            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.ORIGINAL,
                supersedes_fact_id=None,
                is_authoritative=False,
            )
            session.add(new_fact)
            session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_COMPARATIVE_ORIGINAL,
                fact=new_fact,
            )

        if auth_pair is not None:
            # Vacate any unpublished UNAVAILABLE placeholder without deleting it
            auth_pair[0].is_authoritative = False
            session.flush()

        new_fact = _build_reported_fact_row(
            cand,
            restatement_status=RestatementStatus.ORIGINAL,
            supersedes_fact_id=None,
            is_authoritative=True,
        )
        session.add(new_fact)
        session.flush()
        return FactResolutionOutcome(
            action=ResolutionAction.INSERTED_COMPARATIVE_ORIGINAL,
            fact=new_fact,
        )

    # -------------------------------------------------------------------------
    # Branch B: Current-Year Column (target_fy == source_report.fiscal_year)
    # -------------------------------------------------------------------------
    if earlier_reported:
        # Amended / v2 filing of the same fiscal year superseding v1
        prior_same_yr_fact, _ = earlier_reported[-1]
        same_yr_parity_ref = (
            auth_pair[0]
            if (
                earlier_auth_is_published
                and auth_pair is not None
                and auth_pair[0].value_status == ValueStatus.REPORTED.value
            )
            else prior_same_yr_fact
        )
        if same_yr_parity_ref.normalized_value is None or same_yr_parity_ref.original_unit is None:
            raise ValueError(
                f"Existing REPORTED fact '{same_yr_parity_ref.fact_id}' lacks "
                "normalized_value/original_unit."
            )
        if are_values_within_comparative_parity(
            candidate_normalized=cand.normalized_value,
            candidate_original_unit=cand.original_unit,
            candidate_decimal_places=cand.original_decimal_places,
            prior_normalized=same_yr_parity_ref.normalized_value,
            prior_original_unit=OriginalUnit(same_yr_parity_ref.original_unit),
            prior_decimal_places=_infer_prior_printed_decimal_places(same_yr_parity_ref),
            canonical_unit=cand.normalized_unit,
            is_explicitly_restated=cand.is_explicitly_restated,
        ):
            return FactResolutionOutcome(
                action=ResolutionAction.SKIPPED_COMPARATIVE_PARITY,
                fact=None,
                parity_matched_fact_id=same_yr_parity_ref.fact_id,
            )

        if earlier_auth_is_published and auth_pair is not None:
            # G.1 Mode 2 + PO-DEC-13: Link deferred RESTATED fact directly to PUBLISHED auth fact.
            published_auth_fact = auth_pair[0]
            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.RESTATED,
                supersedes_fact_id=published_auth_fact.fact_id,
                is_authoritative=False,
            )
            session.add(new_fact)
            session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_RESTATED_DEFERRED,
                fact=new_fact,
                superseded_fact_id=published_auth_fact.fact_id,
            )

        if later_reported:
            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.RESTATED,
                supersedes_fact_id=prior_same_yr_fact.fact_id,
                is_authoritative=False,
            )
            session.add(new_fact)
            session.flush()
            earliest_later_fact, earliest_later_rep = later_reported[0]
            if (
                earliest_later_rep.lifecycle_state != ReportLifecycleState.PUBLISHED.value
                and earliest_later_fact.supersedes_fact_id == prior_same_yr_fact.fact_id
            ):
                earliest_later_fact.supersedes_fact_id = new_fact.fact_id
                session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_RESTATED_DEFERRED,
                fact=new_fact,
                superseded_fact_id=prior_same_yr_fact.fact_id,
            )

        if auth_pair is not None:
            auth_pair[0].is_authoritative = False
            session.flush()
        new_fact = _build_reported_fact_row(
            cand,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=prior_same_yr_fact.fact_id,
            is_authoritative=True,
        )
        session.add(new_fact)
        session.flush()
        return FactResolutionOutcome(
            action=ResolutionAction.INSERTED_RESTATED_PROMOTED,
            fact=new_fact,
            superseded_fact_id=prior_same_yr_fact.fact_id,
        )

    if later_reported:
        # Out-of-order ingestion: a later report (e.g. FY2024) was already loaded before FY2023
        earliest_later_fact, earliest_later_rep = later_reported[0]
        if (
            earliest_later_fact.normalized_value is None
            or earliest_later_fact.original_unit is None
        ):
            raise ValueError(
                f"Existing REPORTED fact '{earliest_later_fact.fact_id}' lacks "
                "normalized_value/original_unit."
            )

        within_parity = are_values_within_comparative_parity(
            candidate_normalized=cand.normalized_value,
            candidate_original_unit=cand.original_unit,
            candidate_decimal_places=cand.original_decimal_places,
            prior_normalized=earliest_later_fact.normalized_value,
            prior_original_unit=OriginalUnit(earliest_later_fact.original_unit),
            prior_decimal_places=_infer_prior_printed_decimal_places(earliest_later_fact),
            canonical_unit=cand.normalized_unit,
            is_explicitly_restated=False,
        )
        if within_parity:
            # Later report did NOT restate this year -> current-year ORIGINAL becomes authoritative
            # unless the later report is already PUBLISHED
            if auth_is_published:
                new_fact = _build_reported_fact_row(
                    cand,
                    restatement_status=RestatementStatus.ORIGINAL,
                    supersedes_fact_id=None,
                    is_authoritative=False,
                )
                session.add(new_fact)
                session.flush()
                return FactResolutionOutcome(
                    action=ResolutionAction.INSERTED_ORIGINAL,
                    fact=new_fact,
                )

            if auth_pair is not None:
                auth_pair[0].is_authoritative = False
                session.flush()
            new_fact = _build_reported_fact_row(
                cand,
                restatement_status=RestatementStatus.ORIGINAL,
                supersedes_fact_id=None,
                is_authoritative=True,
            )
            session.add(new_fact)
            session.flush()
            return FactResolutionOutcome(
                action=ResolutionAction.INSERTED_ORIGINAL,
                fact=new_fact,
            )

        # Later report DID restate this year -> insert ORIGINAL as non-authoritative and link chain
        new_fact = _build_reported_fact_row(
            cand,
            restatement_status=RestatementStatus.ORIGINAL,
            supersedes_fact_id=None,
            is_authoritative=False,
        )
        session.add(new_fact)
        session.flush()
        if (
            earliest_later_rep.lifecycle_state != ReportLifecycleState.PUBLISHED.value
            and earliest_later_fact.supersedes_fact_id is None
        ):
            earliest_later_fact.restatement_status = RestatementStatus.RESTATED.value
            earliest_later_fact.supersedes_fact_id = new_fact.fact_id
            session.flush()
        return FactResolutionOutcome(
            action=ResolutionAction.INSERTED_ORIGINAL,
            fact=new_fact,
        )

    # Standard first-time current-year ORIGINAL insertion
    if auth_is_published:
        new_fact = _build_reported_fact_row(
            cand,
            restatement_status=RestatementStatus.ORIGINAL,
            supersedes_fact_id=None,
            is_authoritative=False,
        )
        session.add(new_fact)
        session.flush()
        return FactResolutionOutcome(
            action=ResolutionAction.INSERTED_ORIGINAL,
            fact=new_fact,
        )

    if auth_pair is not None:
        # Demote any unpublished UNAVAILABLE placeholder without deleting it
        auth_pair[0].is_authoritative = False
        session.flush()

    new_fact = _build_reported_fact_row(
        cand,
        restatement_status=RestatementStatus.ORIGINAL,
        supersedes_fact_id=None,
        is_authoritative=True,
    )
    session.add(new_fact)
    session.flush()
    return FactResolutionOutcome(
        action=ResolutionAction.INSERTED_ORIGINAL,
        fact=new_fact,
    )


def persist_unavailable_fact_if_missing(
    session: Session,
    *,
    ticker: str,
    source_report_id: str,
    metric_code: str,
    fiscal_year: int,
    period_end_date: date,
    report_publication_date: date | None,
    reporting_scope: ReportingScope,
    statement_section: StatementSection,
    canonical_unit: NormalizedUnit,
    extraction_method: ExtractionMethod,
    unavailable_reason: str,
    printed_page_label: str | None = None,
    pdf_page_index: int | None = None,
    table_cell_ref: str | None = None,
    source_excerpt: str | None = None,
) -> FactResolutionOutcome:
    """Record an explicit ``UNAVAILABLE`` fact for ``(ticker, fy, metric, scope)`` when absent."""
    existing_pairs = _load_existing_facts_for_slot(
        session,
        ticker=ticker,
        fiscal_year=fiscal_year,
        metric_code=metric_code,
        reporting_scope=reporting_scope,
    )
    if any(f.is_authoritative for f, _ in existing_pairs):
        return FactResolutionOutcome(
            action=ResolutionAction.SKIPPED_UNAVAILABLE_EXISTING_AUTH,
            fact=None,
        )

    fact_id = build_deterministic_fact_id(
        ticker=ticker,
        fiscal_year=fiscal_year,
        metric_code=metric_code,
        reporting_scope=reporting_scope,
        source_report_id=source_report_id,
        value_status=ValueStatus.UNAVAILABLE,
    )
    unavail = FinancialFact(
        fact_id=fact_id,
        ticker=ticker,
        source_report_id=source_report_id,
        metric_code=metric_code,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        report_publication_date=report_publication_date,
        reporting_scope=reporting_scope.value,
        statement_section=statement_section.value,
        original_value=None,
        original_unit=None,
        original_currency="LKR",
        normalized_value=None,
        normalized_unit=canonical_unit.value,
        sign_representation=None,
        value_status=ValueStatus.UNAVAILABLE.value,
        unavailable_reason=unavailable_reason,
        printed_page_label=printed_page_label,
        pdf_page_index=pdf_page_index,
        table_cell_ref=table_cell_ref,
        extraction_method=extraction_method.value,
        extraction_confidence=None,
        is_comparative_column=False,
        restatement_status=RestatementStatus.NOT_APPLICABLE.value,
        supersedes_fact_id=None,
        is_authoritative=True,
        formula_version=None,
        definition_variance_note=None,
        source_excerpt=source_excerpt,
    )
    session.add(unavail)
    session.flush()
    return FactResolutionOutcome(
        action=ResolutionAction.INSERTED_UNAVAILABLE,
        fact=unavail,
    )
