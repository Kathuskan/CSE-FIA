"""Deterministic unit, boundary, provenance, and CLI tests for T-008 Stage 6 accounting validation.

Covers all required T-008 verification dimensions:
  1. Balance-sheet equation (`Assets == Liabilities + Equity`), exact `0.1%`
     (`Decimal("0.001")`) tolerance boundaries, non-positive Assets rejection,
     and strict `float` rejection.
  2. Income-statement consistency (`PBT - Income Tax ≈ Total PAT`) across parenthesized
     tax deductions, positive `Less: Income tax expense` rows, tax credits/reversals,
     and exact `0.1%` tolerance boundaries (`DEC-010`).
  3. Approved ratio & domain bounds (`Total CAR >= Tier 1 CAR`, `Tier 1 CAR` `0%-50%`,
     `CASA` `0%-100%`, `NIM` `0%-25%`, `Cost-to-Income` `0%-150%`, `Stage 3` `0%-100%`,
     `CASA Deposits <= Total Deposits`, `Revenue >= 0`, `DPS >= 0`).
  4. Missing / `UNAVAILABLE` equation inputs and upstream `T-007` `M-01` quarantined
     multi-number exceptions never convert into assumed passes.
  5. Strict `GROUP` vs. `COMPANY` and current-year vs. comparative-year isolation.
  6. Sign-representation, unit-scaling, fiscal period-end (`12-31` vs. `03-31`),
     restatement lineage, `DERIVED`-metric boundary, and `100%` provenance checks.
  7. `EXTRACTED -> VERIFICATION_REQUIRED` transitions, lifecycle state guards,
     zero mutation of `REPORTED` facts, CLI `validate` / `validate-pending`, and
     idempotent `--force` reruns preserving upstream Stage 2-5 exceptions.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from cse_fia.db import (
    AnnualReport,
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    FinancialFact,
    GroupStatementAvailability,
    IngestionException,
    NormalizedUnit,
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SignRepresentation,
    StatementGroupDetectionState,
    StatementSection,
    ValueStatus,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia.seeds import seed_reference_data
from cse_fia_ingestion import (
    ACCOUNTING_EQUATION_TOLERANCE_RATIO,
    CheckStatus,
    DocumentPageMap,
    ExtractionConfigSpec,
    InvalidLifecycleTransitionError,
    PageLabelEntry,
    PageLabelKind,
    PageLabelSource,
    ParsedDocumentArtifact,
    ParsedDocumentCache,
    ParsedPageSummary,
    ProseSegmentArtifact,
    ResolvedTableArtifact,
    Stage6Outcome,
    ValidationCheckCategory,
    applicable_reported_metrics_for_sector,
    build_runtime_cache_metadata,
    evaluate_balance_sheet_identity,
    evaluate_income_statement_identity,
    evaluate_metric_domain_bound,
    normalize_extracted_report,
    validate_extracted_report,
    validate_extracted_reports_sequentially,
)
from cse_fia_ingestion.cli import EXIT_ERROR, EXIT_OK
from cse_fia_ingestion.cli import main as cli_main


@pytest.fixture()
def seeded_db(tmp_path: Path) -> tuple[str, sessionmaker[Session]]:
    db_path = tmp_path / "t008_test.db"
    db_url = f"sqlite:///{db_path}"
    engine = create_write_engine(db_url)
    init_db(engine)
    factory = create_write_session_factory(engine)
    with factory() as session:
        seed_reference_data(session)
        session.commit()
    return (db_url, factory)


def _build_synthetic_statement_evidence_json(
    availability: GroupStatementAvailability,
) -> str:
    if availability == GroupStatementAvailability.NOT_DETECTED:
        st_val = StatementGroupDetectionState.COMPANY_ONLY.value
    elif availability == GroupStatementAvailability.DETECTED:
        st_val = StatementGroupDetectionState.GROUP_DETECTED.value
    else:
        st_val = StatementGroupDetectionState.INDETERMINATE.value
    payload = {
        "schema_version": "1.0",
        "statements": {
            sec.value: {
                "state": st_val,
                "signal_source": "TABLE_HEADER",
                "pdf_page_indices": [110 + idx * 2],
                "printed_page_labels": [str(108 + idx * 2)],
                "table_ids": [f"TBL_{sec.value}"],
                "extraction_failures": [],
            }
            for idx, sec in enumerate(
                (
                    StatementSection.BALANCE_SHEET,
                    StatementSection.INCOME_STMT,
                    StatementSection.CASH_FLOW,
                )
            )
        },
    }
    return json.dumps(payload, sort_keys=True)


def _create_report(
    session: Session,
    *,
    report_id: str,
    ticker: str,
    fiscal_year: int,
    period_end_date: date,
    lifecycle_state: ReportLifecycleState = ReportLifecycleState.EXTRACTED,
    group_statement_availability: GroupStatementAvailability | str | None = None,
    group_statement_evidence_json: str | None = None,
    explicit_null_availability: bool = False,
) -> AnnualReport:
    sha = hashlib.sha256(report_id.encode("utf-8")).hexdigest()
    eff_avail: str | None
    eff_evidence: str | None
    if explicit_null_availability or lifecycle_state == ReportLifecycleState.PROCESSING:
        eff_avail = (
            group_statement_availability.value
            if isinstance(group_statement_availability, GroupStatementAvailability)
            else group_statement_availability
        )
        eff_evidence = group_statement_evidence_json
    else:
        resolved_enum = (
            group_statement_availability
            if isinstance(group_statement_availability, GroupStatementAvailability)
            else (
                GroupStatementAvailability(group_statement_availability)
                if isinstance(group_statement_availability, str)
                and group_statement_availability in {g.value for g in GroupStatementAvailability}
                else None
            )
        )
        if group_statement_availability is None:
            resolved_enum = GroupStatementAvailability.DETECTED
            eff_avail = resolved_enum.value
        elif isinstance(group_statement_availability, GroupStatementAvailability):
            eff_avail = group_statement_availability.value
        else:
            eff_avail = group_statement_availability
        eff_evidence = (
            group_statement_evidence_json
            if group_statement_evidence_json is not None
            else (
                _build_synthetic_statement_evidence_json(resolved_enum)
                if resolved_enum is not None
                else None
            )
        )

    report = AnnualReport(
        report_id=report_id,
        ticker=ticker,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        report_publication_date=date(fiscal_year, 6, 15),
        report_title=f"{ticker} Annual Report {fiscal_year}",
        report_version=1,
        internal_pdf_path=f"data/raw/{report_id}.pdf",
        official_source_url=f"https://cdn.cse.lk/{report_id}.pdf",
        file_sha256=sha,
        lifecycle_state=lifecycle_state.value,
        is_missing_year=False,
        group_statement_availability=eff_avail,
        group_statement_evidence_json=eff_evidence,
    )
    session.add(report)
    session.flush()
    return report


def _add_reported_fact(
    session: Session,
    *,
    fact_id: str,
    report: AnnualReport,
    metric_code: str,
    normalized_value: Decimal,
    normalized_unit: NormalizedUnit = NormalizedUnit.LKR_MN,
    original_value: Decimal | None = None,
    original_unit: OriginalUnit | None = None,
    sign_representation: SignRepresentation | None = None,
    reporting_scope: ReportingScope = ReportingScope.GROUP,
    fiscal_year: int | None = None,
    period_end_date: date | None = None,
    statement_section: StatementSection = StatementSection.INCOME_STMT,
    printed_page_label: str | None = "120",
    pdf_page_index: int | None = 122,
    table_cell_ref: str | None = "TBL_1 [1,1] | Statement | Row | Col",
    source_excerpt: str | None = "Row [Col: val] :: Row | val",
    is_comparative_column: bool = False,
    restatement_status: RestatementStatus = RestatementStatus.ORIGINAL,
    supersedes_fact_id: str | None = None,
    is_authoritative: bool = True,
    extraction_method: ExtractionMethod = ExtractionMethod.DOCLING,
    extraction_confidence: Decimal | None = Decimal("0.9500"),
) -> FinancialFact:
    eff_fy = fiscal_year if fiscal_year is not None else report.fiscal_year
    eff_ped = period_end_date if period_end_date is not None else report.period_end_date
    if original_unit is None:
        if normalized_unit == NormalizedUnit.LKR_MN:
            eff_orig_unit = OriginalUnit.LKR_MN
        elif normalized_unit == NormalizedUnit.PERCENT:
            eff_orig_unit = OriginalUnit.PERCENT
        elif normalized_unit == NormalizedUnit.LKR_PER_SHARE:
            eff_orig_unit = OriginalUnit.LKR_PER_SHARE
        else:
            eff_orig_unit = OriginalUnit.RATIO
    else:
        eff_orig_unit = original_unit

    eff_orig_val = original_value if original_value is not None else normalized_value
    if sign_representation is None:
        if eff_orig_val.is_zero():
            eff_sign = SignRepresentation.ZERO
        elif eff_orig_val < Decimal("0"):
            eff_sign = SignRepresentation.NEGATIVE_PARENTHESES
        else:
            eff_sign = SignRepresentation.POSITIVE
    else:
        eff_sign = sign_representation

    fact = FinancialFact(
        fact_id=fact_id,
        ticker=report.ticker,
        source_report_id=report.report_id,
        metric_code=metric_code,
        fiscal_year=eff_fy,
        period_end_date=eff_ped,
        report_publication_date=report.report_publication_date,
        reporting_scope=reporting_scope.value,
        statement_section=statement_section.value,
        original_value=eff_orig_val,
        original_unit=eff_orig_unit.value,
        original_currency="LKR",
        normalized_value=normalized_value,
        normalized_unit=normalized_unit.value,
        sign_representation=eff_sign.value,
        value_status=ValueStatus.REPORTED.value,
        unavailable_reason=None,
        printed_page_label=printed_page_label,
        pdf_page_index=pdf_page_index,
        table_cell_ref=table_cell_ref,
        extraction_method=extraction_method.value,
        extraction_confidence=extraction_confidence,
        is_comparative_column=is_comparative_column,
        restatement_status=restatement_status.value,
        supersedes_fact_id=supersedes_fact_id,
        is_authoritative=is_authoritative,
        formula_version=None,
        definition_variance_note=None,
        source_excerpt=source_excerpt,
    )
    session.add(fact)
    session.flush()
    return fact


def _fill_remaining_sector_unavailable(
    session: Session,
    report: AnnualReport,
    sector_schema: str,
    *,
    reporting_scope: ReportingScope = ReportingScope.GROUP,
) -> None:
    existing_codes = set(
        session.scalars(
            select(FinancialFact.metric_code).where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.fiscal_year == report.fiscal_year,
                FinancialFact.reporting_scope == reporting_scope.value,
            )
        ).all()
    )
    for spec in applicable_reported_metrics_for_sector(sector_schema):
        if spec.metric_code in existing_codes:
            continue
        session.add(
            FinancialFact(
                fact_id=f"FF_{report.report_id}_{reporting_scope.value}_{spec.metric_code}_UNAV",
                ticker=report.ticker,
                source_report_id=report.report_id,
                metric_code=spec.metric_code,
                fiscal_year=report.fiscal_year,
                period_end_date=report.period_end_date,
                report_publication_date=report.report_publication_date,
                reporting_scope=reporting_scope.value,
                statement_section=StatementSection.RATIOS.value,
                original_value=None,
                original_unit=None,
                original_currency="LKR",
                normalized_value=None,
                normalized_unit=spec.canonical_unit.value,
                sign_representation=None,
                value_status=ValueStatus.UNAVAILABLE.value,
                unavailable_reason="Not disclosed in test fixture.",
                printed_page_label=None,
                pdf_page_index=None,
                table_cell_ref=None,
                extraction_method=ExtractionMethod.DOCLING.value,
                extraction_confidence=None,
                is_comparative_column=False,
                restatement_status=RestatementStatus.NOT_APPLICABLE.value,
                supersedes_fact_id=None,
                is_authoritative=True,
                formula_version=None,
                definition_variance_note=None,
                source_excerpt=None,
            )
        )
    session.flush()


# =============================================================================
# 1. Pure Unit Tests: Accounting Equations, 0.1% Boundaries & Ratio Bounds
# =============================================================================


def test_balance_sheet_identity_exact_0_1_percent_tolerance_boundaries_and_float_rejection() -> (
    None
):
    expected_tol = Decimal("0.001")
    assert expected_tol == ACCOUNTING_EQUATION_TOLERANCE_RATIO

    # Exact match
    exact = evaluate_balance_sheet_identity(
        total_assets=Decimal("43653.798000"),
        total_liabilities=Decimal("7633.711000"),
        total_equity=Decimal("36020.087000"),
    )
    assert exact.passed is True
    assert exact.absolute_diff == Decimal("0.000000")

    # Exact upper boundary of 0.1% (diff = 10.000000 on Assets = 10,000.000000) -> PASS
    at_boundary = evaluate_balance_sheet_identity(
        total_assets=Decimal("10000.000000"),
        total_liabilities=Decimal("3990.000000"),
        total_equity=Decimal("6000.000000"),
    )
    assert at_boundary.passed is True
    assert at_boundary.absolute_diff == Decimal("10.000000")
    assert at_boundary.max_allowed_diff == Decimal("10.000000")

    # 0.000001 beyond 0.1% boundary (diff = 10.000001 > 10.000000) -> FAIL
    over_boundary = evaluate_balance_sheet_identity(
        total_assets=Decimal("10000.000000"),
        total_liabilities=Decimal("3989.999999"),
        total_equity=Decimal("6000.000000"),
    )
    assert over_boundary.passed is False
    assert over_boundary.absolute_diff == Decimal("10.000001")

    # Negative equity (distressed company) still balances if Assets == Liabilities + (-Equity)
    neg_eq = evaluate_balance_sheet_identity(
        total_assets=Decimal("5000.000000"),
        total_liabilities=Decimal("6200.000000"),
        total_equity=Decimal("-1200.000000"),
    )
    assert neg_eq.passed is True

    # Non-positive Assets (<= 0) must fail closed
    zero_assets = evaluate_balance_sheet_identity(
        total_assets=Decimal("0"),
        total_liabilities=Decimal("0"),
        total_equity=Decimal("0"),
    )
    assert zero_assets.passed is False

    with pytest.raises(TypeError, match="Decimal"):
        evaluate_balance_sheet_identity(
            total_assets=100.0,  # type: ignore[arg-type]
            total_liabilities=Decimal("40"),
            total_equity=Decimal("60"),
        )


def test_income_statement_pbt_tax_pat_styles_and_tolerance_boundaries() -> None:
    # Style A: Parenthesized tax expense (ACL p.124: 7,979.938 + (-2,560.401) == 5,419.537)
    acl_eval = evaluate_income_statement_identity(
        pbt=Decimal("7979.938000"),
        income_tax=Decimal("-2560.401000"),
        pat_total=Decimal("5419.537000"),
        tax_sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
        tax_row_context="Income tax expense",
    )
    assert acl_eval.passed is True
    assert acl_eval.absolute_diff == Decimal("0.000000")

    # Style B: Unsigned positive "Less: Income tax expense" (HNB p.290: 84,099.442 - 39,259.810)
    hnb_eval = evaluate_income_statement_identity(
        pbt=Decimal("84099.442000"),
        income_tax=Decimal("39259.810000"),
        pat_total=Decimal("44839.632000"),
        tax_sign_representation=SignRepresentation.POSITIVE,
        tax_row_context="Less: Income tax expense",
    )
    assert hnb_eval.passed is True
    assert hnb_eval.absolute_diff == Decimal("0.000000")

    # Tax credit/reversal: "Income tax (expense)/reversal" positive credit adds to PBT
    credit_eval = evaluate_income_statement_identity(
        pbt=Decimal("1000.000000"),
        income_tax=Decimal("200.000000"),
        pat_total=Decimal("1200.000000"),
        tax_sign_representation=SignRepresentation.POSITIVE,
        tax_row_context="Income tax (expense)/reversal",
    )
    assert credit_eval.passed is True

    # "Less: Income tax expense/(reversal)" with parenthesized reversal (-200) adds to PBT
    less_rev_eval = evaluate_income_statement_identity(
        pbt=Decimal("1000.000000"),
        income_tax=Decimal("-200.000000"),
        pat_total=Decimal("1200.000000"),
        tax_sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
        tax_row_context="Less: Income tax expense/(reversal)",
    )
    assert less_rev_eval.passed is True

    # Stripped-parentheses corruption on standard "Income tax expense":
    # PBT=1000, Tax=+200 (POSITIVE), PAT=1200 -> expected 1000 - 200 = 800 != 1200 -> FAIL!
    corrupted_sign = evaluate_income_statement_identity(
        pbt=Decimal("1000.000000"),
        income_tax=Decimal("200.000000"),
        pat_total=Decimal("1200.000000"),
        tax_sign_representation=SignRepresentation.POSITIVE,
        tax_row_context="Income tax expense",
    )
    assert corrupted_sign.passed is False

    # Exact 0.1% boundary on PBT=1000 -> max_tol=1.000000
    at_tol = evaluate_income_statement_identity(
        pbt=Decimal("1000.000000"),
        income_tax=Decimal("-200.000000"),
        pat_total=Decimal("801.000000"),
        tax_sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
        tax_row_context="Income tax expense",
    )
    assert at_tol.passed is True

    over_tol = evaluate_income_statement_identity(
        pbt=Decimal("1000.000000"),
        income_tax=Decimal("-200.000000"),
        pat_total=Decimal("801.000001"),
        tax_sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
        tax_row_context="Income tax expense",
    )
    assert over_tol.passed is False


def test_approved_ratio_and_domain_boundary_values() -> None:
    # Exact boundary passes (including PO-DEC-01 Total CAR, PO-DEC-02 Stage 3 Ratio,
    # and PO-DEC-03 negative DPS where undocumented hard bounds were removed)
    for code, valid_val in (
        ("BANK_NIM", Decimal("0")),
        ("BANK_NIM", Decimal("25")),
        ("BANK_COST_TO_INCOME", Decimal("0")),
        ("BANK_COST_TO_INCOME", Decimal("150")),
        ("BANK_TIER1_CAR", Decimal("0")),
        ("BANK_TIER1_CAR", Decimal("50")),
        ("BANK_TOTAL_CAR", Decimal("-5.25")),
        ("BANK_TOTAL_CAR", Decimal("0")),
        ("BANK_TOTAL_CAR", Decimal("125.50")),
        ("BANK_CASA_RATIO", Decimal("0")),
        ("BANK_CASA_RATIO", Decimal("100")),
        ("BANK_STAGE3_RATIO", Decimal("-1.50")),
        ("BANK_STAGE3_RATIO", Decimal("0")),
        ("BANK_STAGE3_RATIO", Decimal("135.75")),
        ("CORP_REVENUE", Decimal("0")),
        ("COMMON_DPS", Decimal("-3.50")),
        ("COMMON_DPS", Decimal("0")),
        ("COMMON_DPS", Decimal("12.00")),
        ("COMMON_TOTAL_ASSETS", Decimal("0.000001")),
        ("BANK_TOTAL_DEPOSITS", Decimal("0")),
        ("BANK_CASA_DEPOSITS", Decimal("0")),
        ("BANK_INTEREST_EARNING_ASSETS", Decimal("0")),
        ("CORP_TOTAL_DEBT", Decimal("0")),
    ):
        ok, err = evaluate_metric_domain_bound(code, valid_val)
        assert ok is True, f"Expected {code}={valid_val} to pass, got {err}"

    # Out-of-bounds failures (including PO-DEC-07..12 non-negative / positive stock bounds)
    for code, invalid_val in (
        ("BANK_NIM", Decimal("-0.01")),
        ("BANK_NIM", Decimal("25.01")),
        ("BANK_COST_TO_INCOME", Decimal("-0.01")),
        ("BANK_COST_TO_INCOME", Decimal("150.01")),
        ("BANK_TIER1_CAR", Decimal("-0.01")),
        ("BANK_TIER1_CAR", Decimal("50.01")),
        ("BANK_CASA_RATIO", Decimal("-0.01")),
        ("BANK_CASA_RATIO", Decimal("100.01")),
        ("CORP_REVENUE", Decimal("-1")),
        ("COMMON_TOTAL_ASSETS", Decimal("0")),
        ("COMMON_TOTAL_ASSETS", Decimal("-100")),
        ("BANK_TOTAL_DEPOSITS", Decimal("-0.01")),
        ("BANK_CASA_DEPOSITS", Decimal("-0.01")),
        ("BANK_INTEREST_EARNING_ASSETS", Decimal("-0.01")),
        ("CORP_TOTAL_DEBT", Decimal("-0.01")),
    ):
        ok, err = evaluate_metric_domain_bound(code, invalid_val)
        assert ok is False
        assert err is not None


# =============================================================================
# 2. DB Integration Tests: Clean Pass, Scope Isolation, CAR/CASA, Provenance & M-01
# =============================================================================


def test_clean_bank_report_passes_stage6_and_transitions_to_verification_required(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        rep = _create_report(
            session,
            report_id="COMB_AR_2024_V1",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_ASSETS",
            report=rep,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("2800000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_LIAB",
            report=rep,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("2550000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_EQ",
            report=rep,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("250000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_PBT",
            report=rep,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("90000.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_TAX",
            report=rep,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-35000.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_PAT",
            report=rep,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("55000.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_T1",
            report=rep,
            metric_code="BANK_TIER1_CAR",
            normalized_value=Decimal("14.200000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_TCAR",
            report=rep,
            metric_code="BANK_TOTAL_CAR",
            normalized_value=Decimal("17.850000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_24_CASA",
            report=rep,
            metric_code="BANK_CASA_RATIO",
            normalized_value=Decimal("39.400000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        _fill_remaining_sector_unavailable(session, rep, "BANK")
        session.commit()

        res = validate_extracted_report(session, "COMB_AR_2024_V1")
        assert res.outcome == Stage6Outcome.PASSED_CLEAN
        assert res.lifecycle_state == ReportLifecycleState.VERIFICATION_REQUIRED.value
        assert res.failed_check_count == 0
        assert res.incomplete_check_count == 0
        assert res.new_exception_ids == ()
        assert res.total_open_exception_count == 0


def test_group_vs_company_scope_isolation_and_zero_fact_mutation_on_failures(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        rep = _create_report(
            session,
            report_id="JKH_AR_2025_V1",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        # GROUP FY2025 balances cleanly: 1000 == 400 + 600, PBT 200 - Tax 50 == PAT 150
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_A",
            report=rep,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_L",
            report=rep,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_E",
            report=rep,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_PBT",
            report=rep,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("200.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_TAX",
            report=rep,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-50.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_GRP_PAT",
            report=rep,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("150.000000"),
        )

        # COMPANY FY2025 Balance Sheet is deliberately out of balance: 500 != 200 + 250
        _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_A",
            report=rep,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("500.000000"),
            reporting_scope=ReportingScope.COMPANY,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        cmp_liab = _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_L",
            report=rep,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("200.000000"),
            reporting_scope=ReportingScope.COMPANY,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_E",
            report=rep,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("250.000000"),
            reporting_scope=ReportingScope.COMPANY,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_PBT",
            report=rep,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("100.000000"),
            reporting_scope=ReportingScope.COMPANY,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_TAX",
            report=rep,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-20.000000"),
            reporting_scope=ReportingScope.COMPANY,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_CMP_PAT",
            report=rep,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("80.000000"),
            reporting_scope=ReportingScope.COMPANY,
        )
        _fill_remaining_sector_unavailable(session, rep, "CORPORATE")
        session.commit()

        res = validate_extracted_report(session, "JKH_AR_2025_V1")
        assert res.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert res.lifecycle_state == ReportLifecycleState.VERIFICATION_REQUIRED.value
        assert res.failed_check_count == 1
        assert len(res.new_exception_ids) == 1

        # Confirm GROUP BS passed while COMPANY BS failed independently
        bs_findings = [
            f for f in res.findings if f.category == ValidationCheckCategory.BALANCE_SHEET_EQUATION
        ]
        assert {(f.reporting_scope, f.status) for f in bs_findings} == {
            ("GROUP", CheckStatus.PASSED),
            ("COMPANY", CheckStatus.FAILED),
        }

        # Confirm zero REPORTED facts were overwritten or deleted
        session.refresh(cmp_liab)
        assert cmp_liab.normalized_value == Decimal("200.000000")


def test_car_hierarchy_casa_subset_period_sign_unit_and_provenance_failures(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        # Misconfigured report period_end_date (2024-03-31 on 12-31 bank SAMP!)
        rep = _create_report(
            session,
            report_id="SAMP_AR_2024_BAD",
            ticker="SAMP",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
        )
        # 1. Total CAR (12.0%) < Tier 1 CAR (14.5%) -> BANK_CAR_HIERARCHY_FAIL
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_T1",
            report=rep,
            metric_code="BANK_TIER1_CAR",
            normalized_value=Decimal("14.500000"),
            normalized_unit=NormalizedUnit.PERCENT,
            period_end_date=date(2024, 12, 31),
            statement_section=StatementSection.RATIOS,
        )
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_TCAR",
            report=rep,
            metric_code="BANK_TOTAL_CAR",
            normalized_value=Decimal("12.000000"),
            normalized_unit=NormalizedUnit.PERCENT,
            period_end_date=date(2024, 12, 31),
            statement_section=StatementSection.RATIOS,
        )
        # 2. CASA Deposits (900,000) > Total Deposits (800,000) -> BANK_CASA_SUBSET_FAIL
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_CASA_DEP",
            report=rep,
            metric_code="BANK_CASA_DEPOSITS",
            normalized_value=Decimal("900000.000000"),
            period_end_date=date(2024, 12, 31),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_TOT_DEP",
            report=rep,
            metric_code="BANK_TOTAL_DEPOSITS",
            normalized_value=Decimal("800000.000000"),
            period_end_date=date(2024, 12, 31),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        # 3. Unit scaling mismatch: 50,000,000 LKR_000 stored as 50,000,000.000000 LKR_MN
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_NII_BAD_UNIT",
            report=rep,
            metric_code="BANK_NII",
            original_value=Decimal("50000000.000000"),
            original_unit=OriginalUnit.LKR_000,
            normalized_value=Decimal("50000000.000000"),
            period_end_date=date(2024, 12, 31),
        )
        # 4. Sign representation mismatch: NEGATIVE_PARENTHESES with positive +10,000
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_OPEX_BAD_SIGN",
            report=rep,
            metric_code="BANK_OPERATING_EXPENSES",
            original_value=Decimal("10000.000000"),
            normalized_value=Decimal("10000.000000"),
            sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
            period_end_date=date(2024, 12, 31),
        )
        # 5. Provenance failure: whitespace-only printed_page_label & empty source_excerpt
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_EPS_BAD_PROV",
            report=rep,
            metric_code="BASIC_EPS",
            normalized_value=Decimal("25.400000"),
            normalized_unit=NormalizedUnit.LKR_PER_SHARE,
            period_end_date=date(2024, 12, 31),
            printed_page_label="   ",
            source_excerpt="",
        )
        session.commit()

        res = validate_extracted_report(session, "SAMP_AR_2024_BAD")
        assert res.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        codes = {f.check_code for f in res.findings if f.status != CheckStatus.PASSED}
        assert "REPORT_PERIOD_END_DATE_MISMATCH" in codes
        assert "BANK_CAR_HIERARCHY_FAIL" in codes
        assert "BANK_CASA_SUBSET_FAIL" in codes
        assert "UNIT_SCALING_MISMATCH" in codes
        assert "SIGN_CONSISTENCY_FAIL" in codes
        assert "REPORTED_PROVENANCE_INCOMPLETE" in codes
        assert "MISSING_SECTOR_METRIC_COVERAGE" in codes
        assert "BALANCE_SHEET_EQUATION_INCOMPLETE" in codes
        assert "INCOME_STATEMENT_EQUATION_INCOMPLETE" in codes


def test_stage5_to_stage6_m01_quarantined_liabilities_never_assumed_pass_and_idempotent_rerun(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_url, factory = seeded_db
    cache_root = tmp_path / "cache"
    report_id = "ACL_AR_2025_M01_S6"
    file_sha = hashlib.sha256(report_id.encode("utf-8")).hexdigest()

    # Build cached parsed document mirroring ACL FY2024/25 p.124 + p.126 M-01 cell
    t_pl = ResolvedTableArtifact(
        table_id="T_PL",
        pdf_page_index=124,
        printed_page_label="122",
        display_page_label="122",
        table_index_on_page=0,
        title="STATEMENT OF PROFIT OR LOSS",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=5,
        num_cols=3,
        rows=(
            ("For the year ended 31 March", "Note", "Group 2025"),
            ("Revenue from contracts with customers", "4", "37,486,900"),
            ("Profit before income tax", "", "7,979,938"),
            ("Income tax expense", "9", "(2,560,401)"),
            ("Profit for the year", "", "5,419,537"),
        ),
    )
    t_bs = ResolvedTableArtifact(
        table_id="T_BS",
        pdf_page_index=126,
        printed_page_label="124",
        display_page_label="124",
        table_index_on_page=0,
        title="STATEMENT OF FINANCIAL POSITION",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.5500"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=4,
        num_cols=4,
        rows=(
            ("As at 31 March", "Note", "Group 2025", "Group 2024"),
            ("Total assets", "", "43,653,798", "38,268,232"),
            ("Total equity", "", "36,020,087", "31,006,504"),
            # M-01 multi-number cell quarantining Total liabilities!
            ("Total liabilities", "", "5,394,658 7,261,728", "5,187,741"),
        ),
    )

    entries = tuple(
        PageLabelEntry(
            pdf_page_index=idx,
            printed_page_label=str(idx - 2) if idx >= 3 else str(idx),
            display_page_label=str(idx - 2) if idx >= 3 else str(idx),
            label_kind=PageLabelKind.ARABIC,
            label_source=PageLabelSource.HEADER_FOOTER,
            numeric_value=idx,
        )
        for idx in range(1, 127)
    )
    summaries = tuple(
        ParsedPageSummary(
            pdf_page_index=e.pdf_page_index,
            printed_page_label=e.printed_page_label,
            display_page_label=e.display_page_label,
            label_kind=e.label_kind.value,
            prose_char_count=60,
            table_count=1 if e.pdf_page_index in {124, 126} else 0,
            was_ocr_targeted=False,
            ocr_engine_used=None,
        )
        for e in entries
    )
    prose = (
        ProseSegmentArtifact(
            segment_id="SEG_124",
            pdf_page_index=124,
            printed_page_label="122",
            display_page_label="122",
            segment_type="section_header",
            text="STATEMENT OF PROFIT OR LOSS\n(all amounts in Sri Lanka Rupees thousands)",
            source_engine="docling",
        ),
        ProseSegmentArtifact(
            segment_id="SEG_126",
            pdf_page_index=126,
            printed_page_label="124",
            display_page_label="124",
            segment_type="section_header",
            text="STATEMENT OF FINANCIAL POSITION\n(all amounts in Sri Lanka Rupees thousands)",
            source_engine="docling",
        ),
    )
    artifact = ParsedDocumentArtifact(
        report_id=report_id,
        ticker="ACL",
        fiscal_year=2025,
        file_sha256=file_sha,
        page_count=126,
        extracted_page_range=(1, 126),
        page_map=DocumentPageMap(page_count=126, entries=entries, issues=()),
        pages=summaries,
        prose_segments=prose,
        tables=(t_pl, t_bs),
        ocr_results=(),
        table_exceptions=(),
    )
    cfg = ExtractionConfigSpec(
        timeout_seconds=900,
        ocr_primary_engine="ocrmac",
        ocr_fallback_engine="rapidocr_onnx",
        ocr_render_scale="2.0",
        scanned_page_indices=(),
        table_fallback_threshold=Decimal("0.7500"),
        min_acceptable_table_confidence=Decimal("0.5500"),
    )
    ParsedDocumentCache(cache_root=cache_root).store(artifact, build_runtime_cache_metadata(cfg))

    with factory() as session:
        _create_report(
            session,
            report_id=report_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        # Cannot run Stage 6 before Stage 5 (lifecycle_state='PROCESSING' != 'EXTRACTED')
        with pytest.raises(InvalidLifecycleTransitionError):
            validate_extracted_report(session, report_id)

        normalize_extracted_report(session, report_id, cache_root=cache_root)

    # Run Stage 6 via CLI `validate`
    rc1 = cli_main(
        [
            "validate",
            "--report-id",
            report_id,
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc1 == EXIT_OK
    out1 = json.loads(capsys.readouterr().out)
    assert out1["outcome"] == Stage6Outcome.HALTED_WITH_EXCEPTIONS.value
    assert out1["lifecycle_state"] == ReportLifecycleState.VERIFICATION_REQUIRED.value
    # P&L passed (7,979.938 - 2,560.401 == 5,419.537), while BS FY2025 & FY2024 are INCOMPLETE
    assert out1["incomplete_check_count"] == 2
    assert len(out1["preexisting_open_exception_ids"]) == 1  # Stage 5 M-01 exception preserved!
    assert out1["total_open_exception_count"] == 3  # 1 Stage 5 M-01 + 2 Stage 6 BS_INCOMPLETE

    # Re-running CLI `validate` without --force on VERIFICATION_REQUIRED fails closed (exit 1)
    rc_no_force = cli_main(
        [
            "validate",
            "--report-id",
            report_id,
            "--database-url",
            db_url,
        ]
    )
    assert rc_no_force == EXIT_ERROR
    _ = capsys.readouterr()

    # Re-running via `validate-pending --force` is 100% idempotent (zero duplicate exceptions!)
    rc_force = cli_main(
        [
            "validate-pending",
            "--ticker",
            "ACL",
            "--force",
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_force == EXIT_OK
    out2 = json.loads(capsys.readouterr().out)
    assert out2["total"] == 1
    assert out2["results"][0]["total_open_exception_count"] == 3

    with factory() as session:
        total_open = session.scalar(
            select(func.count())
            .select_from(IngestionException)
            .where(
                IngestionException.report_id == report_id,
                IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
            )
        )
        assert total_open == 3
        all_excs = list(
            session.scalars(
                select(IngestionException).where(IngestionException.report_id == report_id)
            ).all()
        )
        assert any("[M-01_MULTI_NUMBER_CELL]" in e.details for e in all_excs)
        assert (
            sum(
                1
                for e in all_excs
                if e.exception_type == ExceptionType.EQUATION_FAIL.value
                and "BALANCE_SHEET_EQUATION_INCOMPLETE" in e.details
            )
            == 2
        )


def test_derived_guard_sector_mismatch_restated_lineage_and_force_rerun_prunes_stale_stage6_only(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        rep_24 = _create_report(
            session,
            report_id="DIAL_AR_2024_V1",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        prior_rev = _add_reported_fact(
            session,
            fact_id="FF_DIAL_24_REV",
            report=rep_24,
            metric_code="CORP_REVENUE",
            normalized_value=Decimal("180000.000000"),
            is_authoritative=False,
        )

        rep_25 = _create_report(
            session,
            report_id="DIAL_AR_2025_V1",
            ticker="DIAL",
            fiscal_year=2025,
            period_end_date=date(2025, 12, 31),
        )
        # Pre-existing Stage 2 SCANNED_PAGE exception (must NEVER be pruned by Stage 6 --force!)
        session.add(
            IngestionException(
                exception_id="EXC_DIAL_AR_2025_V1_SCANNED_PAGE_P0002",
                report_id="DIAL_AR_2025_V1",
                pdf_page_index=2,
                exception_type=ExceptionType.SCANNED_PAGE.value,
                details="Page 2 had 12 extractable chars (< 50 threshold).",
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )

        # Valid complete BS & P&L for DIAL FY2025
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_A",
            report=rep_25,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("600000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_L",
            report=rep_25,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("420000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_E",
            report=rep_25,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("180000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_PBT",
            report=rep_25,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("30000.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_TAX",
            report=rep_25,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-8000.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_PAT",
            report=rep_25,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("22000.000000"),
        )

        # Inject 3 Stage 6 structural violations:
        # 1. BANK_NIM attached to CORPORATE ticker DIAL -> SECTOR_SCHEMA_MISMATCH
        bad_sector = _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_BAD_BANK_NIM",
            report=rep_25,
            metric_code="BANK_NIM",
            normalized_value=Decimal("4.500000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        # 2. Premature DERIVED fact in Stage 6 -> UNEXPECTED_DERIVED_FACT_IN_STAGE6
        bad_derived = FinancialFact(
            fact_id="FF_DIAL_25_BAD_DERIVED",
            ticker="DIAL",
            source_report_id=rep_25.report_id,
            metric_code="CORP_OPERATING_MARGIN",
            fiscal_year=2025,
            period_end_date=date(2025, 12, 31),
            report_publication_date=rep_25.report_publication_date,
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.RATIOS.value,
            original_value=None,
            original_unit=None,
            original_currency="LKR",
            normalized_value=Decimal("15.000000"),
            normalized_unit=NormalizedUnit.PERCENT.value,
            sign_representation=None,
            value_status=ValueStatus.DERIVED.value,
            unavailable_reason=None,
            printed_page_label=None,
            pdf_page_index=None,
            table_cell_ref=None,
            extraction_method=ExtractionMethod.PYTHON_CALC.value,
            extraction_confidence=None,
            is_comparative_column=False,
            restatement_status=RestatementStatus.NOT_APPLICABLE.value,
            supersedes_fact_id=None,
            is_authoritative=True,
            formula_version="corp_opm_v1.0",
            definition_variance_note=None,
            source_excerpt=None,
        )
        session.add(bad_derived)
        # 3. RESTATED OCF pointing to a CORP_REVENUE fact -> RESTATED_SLOT_MISMATCH
        bad_restated = _add_reported_fact(
            session,
            fact_id="FF_DIAL_24_BAD_RESTATED_OCF",
            report=rep_25,
            metric_code="CORP_OCF",
            normalized_value=Decimal("45000.000000"),
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            statement_section=StatementSection.CASH_FLOW,
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=prior_rev.fact_id,
        )
        _fill_remaining_sector_unavailable(session, rep_25, "CORPORATE")
        session.commit()

        res1 = validate_extracted_report(session, "DIAL_AR_2025_V1")
        assert res1.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        fail_codes = {f.check_code for f in res1.findings if f.status == CheckStatus.FAILED}
        assert {
            "SECTOR_SCHEMA_MISMATCH",
            "UNEXPECTED_DERIVED_FACT_IN_STAGE6",
            "RESTATED_SLOT_MISMATCH",
        }.issubset(fail_codes)

        # Remove the 3 injected test-fixture bad rows and re-run with force_revalidate=True:
        # stale Stage 6 exceptions are pruned while Stage 2 SCANNED_PAGE remains intact!
        session.delete(bad_sector)
        session.delete(bad_derived)
        session.delete(bad_restated)
        session.commit()

        res2 = validate_extracted_reports_sequentially(
            session,
            ticker="DIAL",
            limit=2,
            force_revalidate=True,
        )
        res_25_clean = next(r for r in res2 if r.report_id == "DIAL_AR_2025_V1")
        assert res_25_clean.failed_check_count == 0
        assert res_25_clean.incomplete_check_count == 0
        assert res_25_clean.preexisting_open_exception_ids == (
            "EXC_DIAL_AR_2025_V1_SCANNED_PAGE_P0002",
        )
        assert res_25_clean.total_open_exception_count == 1
        assert res_25_clean.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS


# =============================================================================
# 3. T-008 PO Correction Regression Suite (PO-DEC-01..12, DEFECT-01..02, DEC-009)
# =============================================================================


def _add_clean_primary_equations(
    session: Session,
    report: AnnualReport,
    *,
    prefix: str,
    reporting_scope: ReportingScope = ReportingScope.GROUP,
    fiscal_year: int | None = None,
    period_end_date: date | None = None,
    is_comparative_column: bool = False,
) -> None:
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_A",
        report=report,
        metric_code="COMMON_TOTAL_ASSETS",
        normalized_value=Decimal("1000.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        statement_section=StatementSection.BALANCE_SHEET,
        printed_page_label="110",
        pdf_page_index=112,
    )
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_L",
        report=report,
        metric_code="COMMON_TOTAL_LIABILITIES",
        normalized_value=Decimal("400.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        statement_section=StatementSection.BALANCE_SHEET,
        printed_page_label="110",
        pdf_page_index=112,
    )
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_E",
        report=report,
        metric_code="COMMON_TOTAL_EQUITY",
        normalized_value=Decimal("600.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        statement_section=StatementSection.BALANCE_SHEET,
        printed_page_label="110",
        pdf_page_index=112,
    )
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_PBT",
        report=report,
        metric_code="COMMON_PBT",
        normalized_value=Decimal("200.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        printed_page_label="108",
        pdf_page_index=110,
    )
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_TAX",
        report=report,
        metric_code="COMMON_INCOME_TAX",
        normalized_value=Decimal("-50.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        table_cell_ref="TBL_PL [4,2] | Statement of Profit or Loss | Income tax expense | 2025",
        source_excerpt="Income tax expense [2025: (50)] :: Income tax expense | (50)",
        printed_page_label="108",
        pdf_page_index=110,
    )
    _add_reported_fact(
        session,
        fact_id=f"{prefix}_PAT",
        report=report,
        metric_code="COMMON_PAT_TOTAL",
        normalized_value=Decimal("150.000000"),
        reporting_scope=reporting_scope,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        is_comparative_column=is_comparative_column,
        printed_page_label="108",
        pdf_page_index=110,
    )


def _store_synthetic_cached_doc(
    cache_root: Path,
    *,
    report_id: str,
    ticker: str,
    fiscal_year: int,
    tables: tuple[ResolvedTableArtifact, ...],
    prose_segments: tuple[ProseSegmentArtifact, ...],
    max_page: int = 130,
) -> None:
    file_sha = hashlib.sha256(report_id.encode("utf-8")).hexdigest()
    table_pages = {t.pdf_page_index for t in tables}
    entries = tuple(
        PageLabelEntry(
            pdf_page_index=idx,
            printed_page_label=str(idx),
            display_page_label=str(idx),
            label_kind=PageLabelKind.ARABIC,
            label_source=PageLabelSource.HEADER_FOOTER,
            numeric_value=idx,
        )
        for idx in range(1, max_page + 1)
    )
    summaries = tuple(
        ParsedPageSummary(
            pdf_page_index=e.pdf_page_index,
            printed_page_label=e.printed_page_label,
            display_page_label=e.display_page_label,
            label_kind=e.label_kind.value,
            prose_char_count=80,
            table_count=1 if e.pdf_page_index in table_pages else 0,
            was_ocr_targeted=False,
            ocr_engine_used=None,
        )
        for e in entries
    )
    artifact = ParsedDocumentArtifact(
        report_id=report_id,
        ticker=ticker,
        fiscal_year=fiscal_year,
        file_sha256=file_sha,
        page_count=max_page,
        extracted_page_range=(1, max_page),
        page_map=DocumentPageMap(page_count=max_page, entries=entries, issues=()),
        pages=summaries,
        prose_segments=prose_segments,
        tables=tables,
        ocr_results=(),
        table_exceptions=(),
    )
    cfg = ExtractionConfigSpec(
        timeout_seconds=900,
        ocr_primary_engine="ocrmac",
        ocr_fallback_engine="rapidocr_onnx",
        ocr_render_scale="2.0",
        scanned_page_indices=(),
        table_fallback_threshold=Decimal("0.7500"),
        min_acceptable_table_confidence=Decimal("0.5500"),
    )
    ParsedDocumentCache(cache_root=cache_root).store(artifact, build_runtime_cache_metadata(cfg))


def test_po_dec_01_02_03_07_to_12_db_validation_and_reported_value_preservation(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        # 1. Clean BANK report with Total CAR > 100% (PO-DEC-01), Stage 3 Ratio > 100% (PO-DEC-02),
        #    and negative DPS (PO-DEC-03): all accepted cleanly & values preserved verbatim.
        bank_ok = _create_report(
            session,
            report_id="HNB_AR_2024_PO_OK",
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_clean_primary_equations(session, bank_ok, prefix="FF_HNB_OK")
        f_t1 = _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_T1",
            report=bank_ok,
            metric_code="BANK_TIER1_CAR",
            normalized_value=Decimal("18.500000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        f_tcar = _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_TCAR",
            report=bank_ok,
            metric_code="BANK_TOTAL_CAR",
            normalized_value=Decimal("112.400000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        f_s3 = _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_S3",
            report=bank_ok,
            metric_code="BANK_STAGE3_RATIO",
            normalized_value=Decimal("108.250000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        f_dps = _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_DPS",
            report=bank_ok,
            metric_code="COMMON_DPS",
            normalized_value=Decimal("-1.750000"),
            normalized_unit=NormalizedUnit.LKR_PER_SHARE,
            statement_section=StatementSection.RATIOS,
        )
        _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_CASA_DEP",
            report=bank_ok,
            metric_code="BANK_CASA_DEPOSITS",
            normalized_value=Decimal("500.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_HNB_OK_TOT_DEP",
            report=bank_ok,
            metric_code="BANK_TOTAL_DEPOSITS",
            normalized_value=Decimal("500.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, bank_ok, "BANK")
        session.commit()

        res_ok = validate_extracted_report(session, "HNB_AR_2024_PO_OK")
        assert res_ok.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_ok.failed_check_count == 0
        assert res_ok.incomplete_check_count == 0
        session.refresh(f_t1)
        session.refresh(f_tcar)
        session.refresh(f_s3)
        session.refresh(f_dps)
        assert f_tcar.normalized_value == Decimal("112.400000")
        assert f_s3.normalized_value == Decimal("108.250000")
        assert f_dps.normalized_value == Decimal("-1.750000")

        # 2. Violations for PO-DEC-07 (Assets <= 0), PO-DEC-08 (Total Deposits < 0),
        #    PO-DEC-09 (CASA Deposits < 0), PO-DEC-10 (CASA > Total Deposits),
        #    PO-DEC-11 (Interest-Earning Assets < 0), and PO-DEC-01 (Total CAR < Tier 1 CAR)
        bank_bad = _create_report(
            session,
            report_id="COMB_AR_2024_PO_BAD",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        bad_assets = _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_A",
            report=bank_bad,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("-10.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_L",
            report=bank_bad,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("-5.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_E",
            report=bank_bad,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("-5.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_PBT",
            report=bank_bad,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("100.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_TAX",
            report=bank_bad,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-20.000000"),
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_PAT",
            report=bank_bad,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("80.000000"),
        )
        bad_tot_dep = _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_TOT_DEP",
            report=bank_bad,
            metric_code="BANK_TOTAL_DEPOSITS",
            normalized_value=Decimal("-200.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        bad_casa_dep = _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_CASA_DEP",
            report=bank_bad,
            metric_code="BANK_CASA_DEPOSITS",
            normalized_value=Decimal("-100.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        bad_iea = _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_IEA",
            report=bank_bad,
            metric_code="BANK_INTEREST_EARNING_ASSETS",
            normalized_value=Decimal("-50.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_T1",
            report=bank_bad,
            metric_code="BANK_TIER1_CAR",
            normalized_value=Decimal("15.000000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        bad_tcar = _add_reported_fact(
            session,
            fact_id="FF_COMB_BAD_TCAR",
            report=bank_bad,
            metric_code="BANK_TOTAL_CAR",
            normalized_value=Decimal("-2.000000"),
            normalized_unit=NormalizedUnit.PERCENT,
            statement_section=StatementSection.RATIOS,
        )
        _fill_remaining_sector_unavailable(session, bank_bad, "BANK")

        # 3. PO-DEC-12 (CORP_TOTAL_DEBT < 0)
        corp_bad = _create_report(
            session,
            report_id="ACL_AR_2025_PO_DEBT_BAD",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        _add_clean_primary_equations(session, corp_bad, prefix="FF_ACL_DBAD")
        bad_debt = _add_reported_fact(
            session,
            fact_id="FF_ACL_BAD_DEBT",
            report=corp_bad,
            metric_code="CORP_TOTAL_DEBT",
            normalized_value=Decimal("-75.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, corp_bad, "CORPORATE")
        session.commit()

        res_bank_bad = validate_extracted_report(session, "COMB_AR_2024_PO_BAD")
        assert res_bank_bad.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        bank_fail_codes = {
            f.check_code for f in res_bank_bad.findings if f.status == CheckStatus.FAILED
        }
        # Notice: no BOUND_FAIL_BANK_TOTAL_CAR (PO-DEC-01), only BANK_CAR_HIERARCHY_FAIL!
        assert "BOUND_FAIL_BANK_TOTAL_CAR" not in bank_fail_codes
        assert {
            "BOUND_FAIL_COMMON_TOTAL_ASSETS",
            "BALANCE_SHEET_EQUATION_FAIL",
            "BOUND_FAIL_BANK_TOTAL_DEPOSITS",
            "BOUND_FAIL_BANK_CASA_DEPOSITS",
            "BANK_CASA_SUBSET_FAIL",  # -100 > -200 violates CASA <= Total
            "BOUND_FAIL_BANK_INTEREST_EARNING_ASSETS",
            "BANK_CAR_HIERARCHY_FAIL",
        }.issubset(bank_fail_codes)

        res_corp_bad = validate_extracted_report(session, "ACL_AR_2025_PO_DEBT_BAD")
        assert res_corp_bad.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        corp_fail_codes = {
            f.check_code for f in res_corp_bad.findings if f.status == CheckStatus.FAILED
        }
        assert "BOUND_FAIL_CORP_TOTAL_DEBT" in corp_fail_codes

        # Verify zero silent mutation of any reported values
        for fact_obj, expected_val in (
            (bad_assets, Decimal("-10.000000")),
            (bad_tot_dep, Decimal("-200.000000")),
            (bad_casa_dep, Decimal("-100.000000")),
            (bad_iea, Decimal("-50.000000")),
            (bad_tcar, Decimal("-2.000000")),
            (bad_debt, Decimal("-75.000000")),
        ):
            session.refresh(fact_obj)
            assert fact_obj.normalized_value == expected_val
            assert fact_obj.original_value == expected_val


def test_po_dec_04_income_statement_tolerance_denominator_and_zero_reference_fallback() -> None:
    # 1. Denominator max(abs(PBT), abs(PAT)) selects abs(PAT) when abs(PAT) > abs(PBT)
    #    (e.g., tax credit: PBT=500, Tax=+500 credit => expected_PAT=1000)
    #    With reported_PAT=1001.001000, ref_base = max(500, 1001.001000) = 1001.001000,
    #    max_allowed = 1.001001000 >= diff 1.001000 -> PASS
    pat_larger_pass = evaluate_income_statement_identity(
        pbt=Decimal("500.000000"),
        income_tax=Decimal("500.000000"),
        pat_total=Decimal("1001.001000"),
        tax_sign_representation=SignRepresentation.POSITIVE,
        tax_row_context="Income tax credit",
    )
    assert pat_larger_pass.passed is True
    assert pat_larger_pass.max_allowed_diff == Decimal("1001.001000") * Decimal("0.001")

    #    Just over 0.1% of max(500, 1001.002000): diff=1.002000 > max_tol=1.001002000 -> FAIL
    pat_larger_fail = evaluate_income_statement_identity(
        pbt=Decimal("500.000000"),
        income_tax=Decimal("500.000000"),
        pat_total=Decimal("1001.002000"),
        tax_sign_representation=SignRepresentation.POSITIVE,
        tax_row_context="Income tax credit",
    )
    assert pat_larger_fail.passed is False

    # 2. Zero-reference fallback: PBT=0 and PAT=0 with Tax=0 -> ref_base=0, diff=0 -> PASS
    all_zero = evaluate_income_statement_identity(
        pbt=Decimal("0"),
        income_tax=Decimal("0"),
        pat_total=Decimal("0"),
        tax_sign_representation=SignRepresentation.ZERO,
        tax_row_context="Income tax expense",
    )
    assert all_zero.passed is True
    assert all_zero.absolute_diff == Decimal("0")
    assert all_zero.max_allowed_diff == Decimal("0")
    assert all_zero.relative_diff_ratio == Decimal("0")

    # 3. Zero-reference fallback: PBT=0 and PAT=0 with non-zero Tax=-50 -> ref_base=abs(-50)=50,
    #    max_allowed=0.05, diff=50 > 0.05 -> FAIL (never divides by zero or passes falsely!)
    zero_pbt_pat_nonzero_tax = evaluate_income_statement_identity(
        pbt=Decimal("0"),
        income_tax=Decimal("-50.000000"),
        pat_total=Decimal("0"),
        tax_sign_representation=SignRepresentation.NEGATIVE_PARENTHESES,
        tax_row_context="Income tax expense",
    )
    assert zero_pbt_pat_nonzero_tax.passed is False
    assert zero_pbt_pat_nonzero_tax.max_allowed_diff == Decimal("0.050000000")


def test_po_dec_05_ambiguous_income_tax_descriptions_fail_safely_and_preserve_values(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    # 1. Pure unit checks across ambiguous / conflicting tax descriptions
    ambiguous_cases = (
        # Dual expense/(reversal) WITHOUT 'Less:' prefix -> ambiguous sign convention
        ("Income tax expense/(reversal)", Decimal("200"), SignRepresentation.POSITIVE),
        ("Taxation charge/(credit)", Decimal("-200"), SignRepresentation.NEGATIVE_PARENTHESES),
        # Unbracketed slash dual description
        ("Income tax expense / credit", Decimal("200"), SignRepresentation.POSITIVE),
        (
            "Income tax (expense)/(reversal)",
            Decimal("-200"),
            SignRepresentation.NEGATIVE_PARENTHESES,
        ),
        # Conflicting prefixes
        ("Less: Income tax credit", Decimal("200"), SignRepresentation.POSITIVE),
        (
            "Less: Income tax (expense)/reversal",
            Decimal("-200"),
            SignRepresentation.NEGATIVE_PARENTHESES,
        ),
        ("Add: Income tax expense", Decimal("200"), SignRepresentation.POSITIVE),
        # Negative value on pure 'Less: Income tax expense' or pure 'Income tax credit'
        ("Less: Income tax expense", Decimal("-200"), SignRepresentation.NEGATIVE_PARENTHESES),
        ("Income tax credit", Decimal("-200"), SignRepresentation.NEGATIVE_PARENTHESES),
        # Unusual / non-directional descriptions
        ("Income tax adjustment", Decimal("200"), SignRepresentation.POSITIVE),
        ("Over/(under) provision for income tax", Decimal("50"), SignRepresentation.POSITIVE),
    )
    for row_label, tax_amt, sign_rep in ambiguous_cases:
        res_sub = evaluate_income_statement_identity(
            pbt=Decimal("1000"),
            income_tax=tax_amt,
            pat_total=Decimal("800"),
            tax_sign_representation=sign_rep,
            tax_row_context=row_label,
        )
        res_add = evaluate_income_statement_identity(
            pbt=Decimal("1000"),
            income_tax=tax_amt,
            pat_total=Decimal("1200"),
            tax_sign_representation=sign_rep,
            tax_row_context=row_label,
        )
        assert res_sub.passed is False, f"Expected {row_label!r} (PAT=800) to fail safely"
        assert res_sub.is_ambiguous_tax is True
        assert res_add.passed is False, f"Expected {row_label!r} (PAT=1200) to fail safely"
        assert res_add.is_ambiguous_tax is True

    # 2. DB integration check: logs OPEN exception & preserves original reported tax fact
    _db_url, factory = seeded_db
    with factory() as session:
        rep = _create_report(
            session,
            report_id="JKH_AR_2025_AMB_TAX",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_A",
            report=rep,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_L",
            report=rep,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_E",
            report=rep,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_PBT",
            report=rep,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("1000.000000"),
        )
        amb_tax_fact = _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_TAX",
            report=rep,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("200.000000"),
            sign_representation=SignRepresentation.POSITIVE,
            table_cell_ref=(
                "TBL_PL [5,2] | Statement of Profit or Loss | "
                "Income tax expense/(reversal) | Group 2025"
            ),
            source_excerpt=(
                "Income tax expense/(reversal) [Group 2025: 200] :: "
                "Income tax expense/(reversal) | 200"
            ),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_AT_PAT",
            report=rep,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("800.000000"),
        )
        _fill_remaining_sector_unavailable(session, rep, "CORPORATE")
        session.commit()

        res = validate_extracted_report(session, "JKH_AR_2025_AMB_TAX")
        assert res.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert res.failed_check_count == 1
        amb_findings = [
            f for f in res.findings if f.check_code == "AMBIGUOUS_INCOME_TAX_DESCRIPTION"
        ]
        assert len(amb_findings) == 1
        assert amb_findings[0].fact_ids == ("FF_JKH_AT_PBT", "FF_JKH_AT_TAX", "FF_JKH_AT_PAT")

        # Confirm reported tax value and sign_representation are preserved verbatim
        session.refresh(amb_tax_fact)
        assert amb_tax_fact.original_value == Decimal("200.000000")
        assert amb_tax_fact.normalized_value == Decimal("200.000000")
        assert amb_tax_fact.sign_representation == SignRepresentation.POSITIVE.value


def test_po_dec_06_standalone_company_fallback_vs_group_priority_and_no_scope_mixing(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        # Case A: Standalone COMPANY-only report (zero GROUP statements) -> COMPANY becomes
        # primary scope; passes cleanly without requiring GROUP metrics!
        standalone_ok = _create_report(
            session,
            report_id="ACL_AR_2025_COMPANY_ONLY_OK",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            group_statement_availability=GroupStatementAvailability.NOT_DETECTED,
        )
        _add_clean_primary_equations(
            session,
            standalone_ok,
            prefix="FF_ACL_CO",
            reporting_scope=ReportingScope.COMPANY,
        )
        _fill_remaining_sector_unavailable(
            session,
            standalone_ok,
            "CORPORATE",
            reporting_scope=ReportingScope.COMPANY,
        )
        session.commit()

        res_co_ok = validate_extracted_report(session, "ACL_AR_2025_COMPANY_ONLY_OK")
        assert res_co_ok.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_co_ok.failed_check_count == 0
        assert res_co_ok.incomplete_check_count == 0
        cov_ok = next(f for f in res_co_ok.findings if f.check_code == "SECTOR_METRIC_COVERAGE_OK")
        assert cov_ok.reporting_scope == ReportingScope.COMPANY.value

        # Case B: Standalone COMPANY-only report missing COMPANY catalog metrics -> flags
        # MISSING_SECTOR_METRIC_COVERAGE on COMPANY (not GROUP!)
        standalone_inc = _create_report(
            session,
            report_id="DIAL_AR_2024_COMPANY_MISSING_COV",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            group_statement_availability=GroupStatementAvailability.NOT_DETECTED,
        )
        _add_clean_primary_equations(
            session,
            standalone_inc,
            prefix="FF_DIAL_CO",
            reporting_scope=ReportingScope.COMPANY,
        )
        session.commit()

        res_co_inc = validate_extracted_report(session, "DIAL_AR_2024_COMPANY_MISSING_COV")
        assert res_co_inc.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        cov_fail = next(
            f for f in res_co_inc.findings if f.check_code == "MISSING_SECTOR_METRIC_COVERAGE"
        )
        assert cov_fail.reporting_scope == ReportingScope.COMPANY.value
        assert "Missing required COMPANY FY2024" in cov_fail.message

        # Case C: Both GROUP and COMPANY available -> GROUP retains priority, and COMPANY
        # Liabilities is NEVER mixed into GROUP's incomplete Balance Sheet equation!
        both_rep = _create_report(
            session,
            report_id="JKH_AR_2025_BOTH_NO_MIX",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        # GROUP has Assets & Equity + clean P&L, but lacks GROUP Total Liabilities
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NM_GA",
            report=both_rep,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            reporting_scope=ReportingScope.GROUP,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NM_GE",
            report=both_rep,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            reporting_scope=ReportingScope.GROUP,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NM_GPBT",
            report=both_rep,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("200.000000"),
            reporting_scope=ReportingScope.GROUP,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NM_GTAX",
            report=both_rep,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-50.000000"),
            reporting_scope=ReportingScope.GROUP,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NM_GPAT",
            report=both_rep,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("150.000000"),
            reporting_scope=ReportingScope.GROUP,
        )
        # COMPANY has full balanced BS (including Total Liabilities = 400 that would balance GROUP
        # if scopes were illegally mixed!)
        _add_clean_primary_equations(
            session,
            both_rep,
            prefix="FF_JKH_NM_C",
            reporting_scope=ReportingScope.COMPANY,
        )
        _fill_remaining_sector_unavailable(
            session,
            both_rep,
            "CORPORATE",
            reporting_scope=ReportingScope.GROUP,
        )
        session.commit()

        res_both = validate_extracted_report(session, "JKH_AR_2025_BOTH_NO_MIX")
        assert res_both.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        cov_both = next(f for f in res_both.findings if f.check_code == "SECTOR_METRIC_COVERAGE_OK")
        assert cov_both.reporting_scope == ReportingScope.GROUP.value
        bs_map = {
            f.reporting_scope: f.check_code
            for f in res_both.findings
            if f.category == ValidationCheckCategory.BALANCE_SHEET_EQUATION
        }
        assert bs_map == {
            "GROUP": "BALANCE_SHEET_EQUATION_INCOMPLETE",
            "COMPANY": "BALANCE_SHEET_IDENTITY_OK",
        }


def test_defect_01_comparative_lineage_unchanged_mixed_restated_and_parity(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect01"

    # End-to-end Stage 5 -> Stage 6 across two consecutive reports:
    #   - Report 1 (ACL FY2024, printed in LKR_000):
    #       Assets = 10,000,400 (10,000.400 LKR_MN)
    #       Liabilities = 4,000,200 (4,000.200 LKR_MN)
    #       Equity = 6,000,200 (6,000.200 LKR_MN)
    #       PBT = 2,000,000 (2,000.000), Tax = (500,000) (-500.000), PAT = 1,500,000 (1,500.000)
    #   - Report 2 (ACL FY2025, printed in integer LKR_MN):
    #       * P&L comparative 2024 has ONLY unchanged figures (2,000 / (500) / 1,500 ->
    #         all 3 skipped via SKIPPED_COMPARATIVE_PARITY!).
    #       * BS comparative 2024 keeps Assets = 10,000 (within DEC-012 0.5 LKR_MN parity of
    #         10,000.400 -> skipped via SKIPPED_COMPARATIVE_PARITY!) while restating
    #         Liabilities = 4,500 and Equity = 5,500 (INSERTED_RESTATED_PROMOTED replacing
    #         prior 4,000.200 and 6,000.200!).
    rep_24_id = "ACL_AR_2024_LIN_V1"
    rep_25_id = "ACL_AR_2025_LIN_V1"

    t_pl_24 = ResolvedTableArtifact(
        table_id="T_PL_24",
        pdf_page_index=110,
        printed_page_label="110",
        display_page_label="110",
        table_index_on_page=0,
        title="STATEMENT OF PROFIT OR LOSS",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=4,
        num_cols=2,
        rows=(
            ("For the year ended 31 March (Rs. '000)", "Group 2024"),
            ("Profit before tax", "2,000,000"),
            ("Income tax expense", "(500,000)"),
            ("Profit for the year", "1,500,000"),
        ),
    )
    t_bs_24 = ResolvedTableArtifact(
        table_id="T_BS_24",
        pdf_page_index=112,
        printed_page_label="112",
        display_page_label="112",
        table_index_on_page=0,
        title="STATEMENT OF FINANCIAL POSITION",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=4,
        num_cols=2,
        rows=(
            ("As at 31 March (Rs. '000)", "Group 2024"),
            ("Total assets", "10,000,400"),
            ("Total liabilities", "4,000,200"),
            ("Total equity", "6,000,200"),
        ),
    )
    _store_synthetic_cached_doc(
        cache_root,
        report_id=rep_24_id,
        ticker="ACL",
        fiscal_year=2024,
        tables=(t_pl_24, t_bs_24),
        prose_segments=(),
    )

    t_pl_25 = ResolvedTableArtifact(
        table_id="T_PL_25",
        pdf_page_index=110,
        printed_page_label="110",
        display_page_label="110",
        table_index_on_page=0,
        title="STATEMENT OF PROFIT OR LOSS",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=4,
        num_cols=3,
        rows=(
            ("For the year ended 31 March (Rs. Mn)", "Group 2025", "Group 2024"),
            ("Profit before tax", "2,400", "2,000"),
            ("Income tax expense", "(600)", "(500)"),
            ("Profit for the year", "1,800", "1,500"),
        ),
    )
    t_bs_25 = ResolvedTableArtifact(
        table_id="T_BS_25",
        pdf_page_index=112,
        printed_page_label="112",
        display_page_label="112",
        table_index_on_page=0,
        title="STATEMENT OF FINANCIAL POSITION",
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=4,
        num_cols=3,
        rows=(
            ("As at 31 March (Rs. Mn)", "Group 2025", "Group 2024"),
            ("Total assets", "12,000", "10,000"),
            ("Total liabilities", "5,000", "4,500"),
            ("Total equity", "7,000", "5,500"),
        ),
    )
    _store_synthetic_cached_doc(
        cache_root,
        report_id=rep_25_id,
        ticker="ACL",
        fiscal_year=2025,
        tables=(t_pl_25, t_bs_25),
        prose_segments=(),
    )

    with factory() as session:
        _create_report(
            session,
            report_id=rep_24_id,
            ticker="ACL",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        _create_report(
            session,
            report_id=rep_25_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        s5_24 = normalize_extracted_report(session, rep_24_id, cache_root=cache_root)
        assert s5_24.reported_facts_inserted == 6
        s6_24 = validate_extracted_report(session, rep_24_id)
        assert s6_24.outcome == Stage6Outcome.PASSED_CLEAN

        s5_25 = normalize_extracted_report(session, rep_25_id, cache_root=cache_root)
        # 4 comparative figures skipped via parity (P&L 3 + BS Assets 1 via DEC-012 0.5 LKR_MN)
        # and 2 comparative figures restated (BS Liabilities & Equity)!
        assert s5_25.comparative_parity_skipped == 4
        assert s5_25.restated_facts_promoted == 2

        s6_25 = validate_extracted_report(session, rep_25_id)
        assert s6_25.outcome == Stage6Outcome.PASSED_CLEAN
        assert s6_25.failed_check_count == 0
        assert s6_25.incomplete_check_count == 0

        # Confirm BOTH FY2025 and comparative FY2024 BS and P&L equations were evaluated & PASSED!
        passed_eqs = {
            (f.check_code, f.reporting_scope, f.fiscal_year): f.fact_ids
            for f in s6_25.findings
            if f.check_code in {"BALANCE_SHEET_IDENTITY_OK", "INCOME_STATEMENT_IDENTITY_OK"}
        }
        assert ("BALANCE_SHEET_IDENTITY_OK", "GROUP", 2025) in passed_eqs
        assert ("INCOME_STATEMENT_IDENTITY_OK", "GROUP", 2025) in passed_eqs
        assert ("BALANCE_SHEET_IDENTITY_OK", "GROUP", 2024) in passed_eqs
        assert ("INCOME_STATEMENT_IDENTITY_OK", "GROUP", 2024) in passed_eqs

        # Comparative FY2024 BS combined retained Report 24 Assets + Report 25 restated Liab & Eq
        comp_bs_ids = passed_eqs[("BALANCE_SHEET_IDENTITY_OK", "GROUP", 2024)]
        comp_bs_facts = [
            f for fid in comp_bs_ids if (f := session.get(FinancialFact, fid)) is not None
        ]
        assert len(comp_bs_facts) == 3
        comp_bs_sources = {f.metric_code: f.source_report_id for f in comp_bs_facts}
        assert comp_bs_sources == {
            "COMMON_TOTAL_ASSETS": rep_24_id,
            "COMMON_TOTAL_LIABILITIES": rep_25_id,
            "COMMON_TOTAL_EQUITY": rep_25_id,
        }

        # Comparative FY2024 P&L used ONLY unchanged facts retained from Report 24
        comp_pl_ids = passed_eqs[("INCOME_STATEMENT_IDENTITY_OK", "GROUP", 2024)]
        comp_pl_facts = [
            f for fid in comp_pl_ids if (f := session.get(FinancialFact, fid)) is not None
        ]
        assert len(comp_pl_facts) == 3
        assert all(f.source_report_id == rep_24_id for f in comp_pl_facts)


def test_defect_01_comparative_rejects_scope_mismatch_period_mismatch_and_non_authoritative(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        # 1. Scope mismatch rejected: prior report has COMPANY FY2024 Liabilities (authoritative),
        #    current report has GROUP FY2024 Assets & Equity -> GROUP FY2024 BS must be INCOMPLETE!
        r24_scope = _create_report(
            session,
            report_id="JKH_AR_2024_SCOPE_PRIOR",
            ticker="JKH",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_24_CMP_ONLY_L",
            report=r24_scope,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            reporting_scope=ReportingScope.COMPANY,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        r25_scope = _create_report(
            session,
            report_id="JKH_AR_2025_SCOPE_CURR",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        _add_clean_primary_equations(session, r25_scope, prefix="FF_JKH_25_SC")
        _add_reported_fact(
            session,
            fact_id="FF_JKH_25_COMP24_A",
            report=r25_scope,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_25_COMP24_E",
            report=r25_scope,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, r25_scope, "CORPORATE")
        session.commit()

        res_scope = validate_extracted_report(session, "JKH_AR_2025_SCOPE_CURR")
        assert res_scope.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE"
            and f.reporting_scope == "GROUP"
            and f.fiscal_year == 2024
            for f in res_scope.findings
        )

        # 2. Period mismatch rejected: prior report has GROUP FY2024 Liabilities with bad
        #    period_end_date (2024-03-31 on 12-31 issuer DIAL) -> never accepted into FY2024 BS!
        r24_ped = _create_report(
            session,
            report_id="DIAL_AR_2024_BAD_PED_PRIOR",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_24_BAD_PED_L",
            report=r24_ped,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            period_end_date=date(2024, 3, 31),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        r25_ped = _create_report(
            session,
            report_id="DIAL_AR_2025_PED_CURR",
            ticker="DIAL",
            fiscal_year=2025,
            period_end_date=date(2025, 12, 31),
        )
        _add_clean_primary_equations(session, r25_ped, prefix="FF_DIAL_25_PC")
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_COMP24_A",
            report=r25_ped,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_25_COMP24_E",
            report=r25_ped,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, r25_ped, "CORPORATE")
        session.commit()

        res_ped = validate_extracted_report(session, "DIAL_AR_2025_PED_CURR")
        assert res_ped.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE"
            and f.reporting_scope == "GROUP"
            and f.fiscal_year == 2024
            for f in res_ped.findings
        )

        # 3. Superseded / non-authoritative facts rejected (both prior-report non-authoritative
        #    and current-report non-authoritative without DEC-009 PUBLISHED prior report)
        r24_nonauth = _create_report(
            session,
            report_id="SAMP_AR_2023_NONAUTH_PRIOR",
            ticker="SAMP",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.VERIFICATION_REQUIRED,
        )
        prior_nonauth_liab = _add_reported_fact(
            session,
            fact_id="FF_SAMP_23_NONAUTH_PRIOR_L",
            report=r24_nonauth,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        prior_nonauth_tax = _add_reported_fact(
            session,
            fact_id="FF_SAMP_23_NONAUTH_PRIOR_TAX",
            report=r24_nonauth,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-50.000000"),
            is_authoritative=False,
        )

        r25_nonauth = _create_report(
            session,
            report_id="SAMP_AR_2024_NONAUTH_CURR",
            ticker="SAMP",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_clean_primary_equations(session, r25_nonauth, prefix="FF_SAMP_24_NA")
        # Comparative FY2023 BS: Assets & Equity authoritative on Report 2024, Liabilities missing
        # on Report 2024 (only non-authoritative prior_nonauth_liab exists on Report 2023!)
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_24_COMP23_A",
            report=r25_nonauth,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_24_COMP23_E",
            report=r25_nonauth,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        # Comparative FY2023 P&L: PBT & PAT authoritative on Report 2024, plus a stray
        # is_authoritative=False Tax fact on Report 2024 itself WITHOUT any PUBLISHED prior report!
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_24_COMP23_PBT",
            report=r25_nonauth,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("200.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
        )
        curr_stray_nonauth_tax = _add_reported_fact(
            session,
            fact_id="FF_SAMP_24_COMP23_NONAUTH_TAX",
            report=r25_nonauth,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-50.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
            is_authoritative=False,
        )
        _add_reported_fact(
            session,
            fact_id="FF_SAMP_24_COMP23_PAT",
            report=r25_nonauth,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("150.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
        )
        _fill_remaining_sector_unavailable(session, r25_nonauth, "BANK")
        session.commit()

        res_na = validate_extracted_report(session, "SAMP_AR_2024_NONAUTH_CURR")
        assert res_na.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        comp23_codes = {
            f.check_code
            for f in res_na.findings
            if f.reporting_scope == "GROUP" and f.fiscal_year == 2023
        }
        assert comp23_codes == {
            "BALANCE_SHEET_EQUATION_INCOMPLETE",
            "INCOME_STATEMENT_EQUATION_INCOMPLETE",
        }
        # Confirm non-authoritative flags were never promoted to True
        session.refresh(prior_nonauth_liab)
        session.refresh(prior_nonauth_tax)
        session.refresh(curr_stray_nonauth_tax)
        assert prior_nonauth_liab.is_authoritative is False
        assert prior_nonauth_tax.is_authoritative is False
        assert curr_stray_nonauth_tax.is_authoritative is False


def test_dec_009_unpublished_immediate_vs_published_deferred_restatement_authority_in_stage6(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_dec009"

    def _build_bs_pl_tables(
        *,
        curr_fy: int,
        comp_fy: int | None,
        curr_liab_eq: tuple[str, str],
        comp_liab_eq: tuple[str, str] | None = None,
    ) -> tuple[ResolvedTableArtifact, ResolvedTableArtifact]:
        if comp_fy is None or comp_liab_eq is None:
            pl_rows: tuple[tuple[str, ...], ...] = (
                ("For the year ended 31 December (Rs. Mn)", f"Group {curr_fy}"),
                ("Profit before tax", "200"),
                ("Income tax expense", "(50)"),
                ("Profit for the year", "150"),
            )
            bs_rows: tuple[tuple[str, ...], ...] = (
                ("As at 31 December (Rs. Mn)", f"Group {curr_fy}"),
                ("Total assets", "1,000"),
                ("Total liabilities", curr_liab_eq[0]),
                ("Total equity", curr_liab_eq[1]),
            )
        else:
            pl_rows = (
                (
                    "For the year ended 31 December (Rs. Mn)",
                    f"Group {curr_fy}",
                    f"Group {comp_fy}",
                ),
                ("Profit before tax", "240", "200"),
                ("Income tax expense", "(60)", "(50)"),
                ("Profit for the year", "180", "150"),
            )
            bs_rows = (
                ("As at 31 December (Rs. Mn)", f"Group {curr_fy}", f"Group {comp_fy} Restated"),
                ("Total assets", "1,200", "1,000"),
                ("Total liabilities", curr_liab_eq[0], comp_liab_eq[0]),
                ("Total equity", curr_liab_eq[1], comp_liab_eq[1]),
            )

        ncols = len(pl_rows[0])
        return (
            ResolvedTableArtifact(
                table_id=f"T_PL_{curr_fy}",
                pdf_page_index=105,
                printed_page_label="105",
                display_page_label="105",
                table_index_on_page=0,
                title="INCOME STATEMENT",
                extraction_method=ExtractionMethod.DOCLING.value,
                confidence=Decimal("0.9800"),
                is_financial_candidate=True,
                fallback_triggered=False,
                fallback_reason=None,
                is_ambiguous=False,
                issues=(),
                num_rows=4,
                num_cols=ncols,
                rows=pl_rows,
            ),
            ResolvedTableArtifact(
                table_id=f"T_BS_{curr_fy}",
                pdf_page_index=107,
                printed_page_label="107",
                display_page_label="107",
                table_index_on_page=0,
                title="STATEMENT OF FINANCIAL POSITION",
                extraction_method=ExtractionMethod.DOCLING.value,
                confidence=Decimal("0.9800"),
                is_financial_candidate=True,
                fallback_triggered=False,
                fallback_reason=None,
                is_ambiguous=False,
                issues=(),
                num_rows=4,
                num_cols=ncols,
                rows=bs_rows,
            ),
        )

    # Mode 1 (DIAL — unpublished superseded report): authority promotes immediately in T-007
    _store_synthetic_cached_doc(
        cache_root,
        report_id="DIAL_2023_UNPUB",
        ticker="DIAL",
        fiscal_year=2023,
        tables=_build_bs_pl_tables(curr_fy=2023, comp_fy=None, curr_liab_eq=("400", "600")),
        prose_segments=(),
    )
    _store_synthetic_cached_doc(
        cache_root,
        report_id="DIAL_2024_RESTATES_UNPUB",
        ticker="DIAL",
        fiscal_year=2024,
        tables=_build_bs_pl_tables(
            curr_fy=2024,
            comp_fy=2023,
            curr_liab_eq=("500", "700"),
            comp_liab_eq=("450", "550"),
        ),
        prose_segments=(),
    )

    # Mode 2 (COMB — PUBLISHED superseded report): authority promotion deferred until Stage 9!
    _store_synthetic_cached_doc(
        cache_root,
        report_id="COMB_2023_PUB",
        ticker="COMB",
        fiscal_year=2023,
        tables=_build_bs_pl_tables(curr_fy=2023, comp_fy=None, curr_liab_eq=("400", "600")),
        prose_segments=(),
    )
    _store_synthetic_cached_doc(
        cache_root,
        report_id="COMB_2024_RESTATES_PUB",
        ticker="COMB",
        fiscal_year=2024,
        tables=_build_bs_pl_tables(
            curr_fy=2024,
            comp_fy=2023,
            curr_liab_eq=("500", "700"),
            comp_liab_eq=("450", "550"),
        ),
        prose_segments=(),
    )

    with factory() as session:
        # Execute Mode 1 (Unpublished prior report in VERIFICATION_REQUIRED)
        _create_report(
            session,
            report_id="DIAL_2023_UNPUB",
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        _create_report(
            session,
            report_id="DIAL_2024_RESTATES_UNPUB",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        normalize_extracted_report(session, "DIAL_2023_UNPUB", cache_root=cache_root)
        validate_extracted_report(session, "DIAL_2023_UNPUB")  # -> VERIFICATION_REQUIRED

        s5_unpub = normalize_extracted_report(
            session, "DIAL_2024_RESTATES_UNPUB", cache_root=cache_root
        )
        assert s5_unpub.restated_facts_promoted == 2
        assert s5_unpub.restated_facts_deferred == 0

        s6_unpub = validate_extracted_report(session, "DIAL_2024_RESTATES_UNPUB")
        assert s6_unpub.outcome == Stage6Outcome.PASSED_CLEAN

        dial_liab_rows = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "DIAL",
                    FinancialFact.fiscal_year == 2023,
                    FinancialFact.metric_code == "COMMON_TOTAL_LIABILITIES",
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert [
            (r.source_report_id, r.restatement_status, r.is_authoritative) for r in dial_liab_rows
        ] == [
            ("DIAL_2023_UNPUB", RestatementStatus.ORIGINAL.value, False),
            ("DIAL_2024_RESTATES_UNPUB", RestatementStatus.RESTATED.value, True),
        ]

        # Execute Mode 2 (PUBLISHED prior report -> deferred authority promotion!)
        rep_comb_23 = _create_report(
            session,
            report_id="COMB_2023_PUB",
            ticker="COMB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        _create_report(
            session,
            report_id="COMB_2024_RESTATES_PUB",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        normalize_extracted_report(session, "COMB_2023_PUB", cache_root=cache_root)
        rep_comb_23.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        s5_pub = normalize_extracted_report(
            session, "COMB_2024_RESTATES_PUB", cache_root=cache_root
        )
        assert s5_pub.restated_facts_promoted == 0
        assert s5_pub.restated_facts_deferred == 2
        assert s5_pub.comparative_parity_skipped == 4

        s6_pub = validate_extracted_report(session, "COMB_2024_RESTATES_PUB")
        assert s6_pub.outcome == Stage6Outcome.PASSED_CLEAN
        assert s6_pub.failed_check_count == 0
        assert s6_pub.incomplete_check_count == 0

        # Confirm Stage 6 validated comparative FY2023 BS using unchanged Assets (1000) +
        # deferred RESTATED Liabilities (450) + deferred RESTATED Equity (550), AND left
        # PUBLISHED authority untouched for Stage 9 atomic promotion!
        comb_liab_rows = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "COMB",
                    FinancialFact.fiscal_year == 2023,
                    FinancialFact.metric_code == "COMMON_TOTAL_LIABILITIES",
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert [
            (r.source_report_id, r.restatement_status, r.is_authoritative) for r in comb_liab_rows
        ] == [
            ("COMB_2023_PUB", RestatementStatus.ORIGINAL.value, True),
            ("COMB_2024_RESTATES_PUB", RestatementStatus.RESTATED.value, False),
        ]
        assert comb_liab_rows[1].supersedes_fact_id == comb_liab_rows[0].fact_id


def test_defect_02_incomplete_equation_provenance_and_existing_failure_compatibility(
    seeded_db: tuple[str, sessionmaker[Session]],
) -> None:
    _db_url, factory = seeded_db
    with factory() as session:
        # 1. Incomplete BS (1 missing input, 2 present with fact IDs & printed pages) +
        #    Incomplete P&L (multiple missing inputs: Tax and PAT missing, PBT present)
        rep_partial = _create_report(
            session,
            report_id="ACL_AR_2025_PROV_PARTIAL",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_ACL_PP_ASSETS",
            report=rep_partial,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("43653.798000"),
            statement_section=StatementSection.BALANCE_SHEET,
            printed_page_label="124",
            pdf_page_index=126,
        )
        _add_reported_fact(
            session,
            fact_id="FF_ACL_PP_EQUITY",
            report=rep_partial,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("36020.087000"),
            statement_section=StatementSection.BALANCE_SHEET,
            printed_page_label="124",
            pdf_page_index=126,
        )
        _add_reported_fact(
            session,
            fact_id="FF_ACL_PP_PBT",
            report=rep_partial,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("7979.938000"),
            printed_page_label="122",
            pdf_page_index=124,
        )
        _fill_remaining_sector_unavailable(session, rep_partial, "CORPORATE")
        session.commit()

        res_partial = validate_extracted_report(session, "ACL_AR_2025_PROV_PARTIAL")
        assert res_partial.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert res_partial.incomplete_check_count == 2

        bs_inc = next(
            f for f in res_partial.findings if f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE"
        )
        assert bs_inc.fact_ids == ("FF_ACL_PP_ASSETS", "FF_ACL_PP_EQUITY")
        assert "(GROUP, FY2025, period_end=2025-03-31)" in bs_inc.message
        assert "fact_id=FF_ACL_PP_ASSETS" in bs_inc.message
        assert "fact_id=FF_ACL_PP_EQUITY" in bs_inc.message
        assert "printed_page='124'" in bs_inc.message
        assert "pdf_page=126" in bs_inc.message
        assert "COMMON_TOTAL_LIABILITIES" in bs_inc.message
        assert (
            "fact_id=FF_ACL_AR_2025_PROV_PARTIAL_GROUP_COMMON_TOTAL_LIABILITIES_UNAV"
            in bs_inc.message
        )
        assert "Source facts: ['FF_ACL_PP_ASSETS', 'FF_ACL_PP_EQUITY']" in bs_inc.message

        pl_inc = next(
            f
            for f in res_partial.findings
            if f.check_code == "INCOME_STATEMENT_EQUATION_INCOMPLETE"
        )
        assert pl_inc.fact_ids == ("FF_ACL_PP_PBT",)
        assert "['COMMON_INCOME_TAX', 'COMMON_PAT_TOTAL']" in pl_inc.message
        assert "fact_id=FF_ACL_PP_PBT" in pl_inc.message
        assert "printed_page='122'" in pl_inc.message

        # Verify persisted IngestionException.details carries identical provenance
        bs_exc = session.get(IngestionException, bs_inc.exception_id)
        assert bs_exc is not None
        assert "fact_id=FF_ACL_PP_ASSETS" in bs_exc.details
        assert "printed_page='124'" in bs_exc.details

        # 2. Genuinely unavailable provenance (zero equation facts & zero UNAVAILABLE placeholders)
        #    -> represented transparently without fabricating IDs or page numbers
        rep_empty_eq = _create_report(
            session,
            report_id="JKH_AR_2025_NO_PROV",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_JKH_NP_REV",
            report=rep_empty_eq,
            metric_code="CORP_REVENUE",
            normalized_value=Decimal("50000.000000"),
            printed_page_label="99",
            pdf_page_index=101,
        )
        session.commit()

        res_empty = validate_extracted_report(session, "JKH_AR_2025_NO_PROV")
        bs_empty = next(
            f for f in res_empty.findings if f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE"
        )
        assert bs_empty.fact_ids == ()
        assert bs_empty.pdf_page_index is None
        assert (
            "available REPORTED facts=none (fact_ids=unavailable, printed_pages=unavailable)"
            in (bs_empty.message)
        )
        assert "[fact_id=unavailable, printed_page=unavailable, pdf_page=unavailable]" in (
            bs_empty.message
        )
        assert "Source facts: []" in bs_empty.message

        # 3. Existing equation-failure exception details remain compatible
        rep_fail_eq = _create_report(
            session,
            report_id="DIAL_AR_2024_FAIL_COMPAT",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_A",
            report=rep_fail_eq,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
            printed_page_label="140",
            pdf_page_index=142,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_L",
            report=rep_fail_eq,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
            printed_page_label="140",
            pdf_page_index=142,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_E",
            report=rep_fail_eq,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("500.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
            printed_page_label="140",
            pdf_page_index=142,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_PBT",
            report=rep_fail_eq,
            metric_code="COMMON_PBT",
            normalized_value=Decimal("200.000000"),
            printed_page_label="138",
            pdf_page_index=140,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_TAX",
            report=rep_fail_eq,
            metric_code="COMMON_INCOME_TAX",
            normalized_value=Decimal("-50.000000"),
            printed_page_label="138",
            pdf_page_index=140,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_FC_PAT",
            report=rep_fail_eq,
            metric_code="COMMON_PAT_TOTAL",
            normalized_value=Decimal("120.000000"),
            printed_page_label="138",
            pdf_page_index=140,
        )
        _fill_remaining_sector_unavailable(session, rep_fail_eq, "CORPORATE")
        session.commit()

        res_fc = validate_extracted_report(session, "DIAL_AR_2024_FAIL_COMPAT")
        bs_fail = next(f for f in res_fc.findings if f.check_code == "BALANCE_SHEET_EQUATION_FAIL")
        pl_fail = next(
            f for f in res_fc.findings if f.check_code == "INCOME_STATEMENT_EQUATION_FAIL"
        )
        assert bs_fail.exception_type == ExceptionType.EQUATION_FAIL
        assert "Source facts: ['FF_DIAL_FC_A', 'FF_DIAL_FC_L', 'FF_DIAL_FC_E']" in bs_fail.message
        assert "Printed pages: [COMMON_TOTAL_ASSETS='140'" in bs_fail.message
        assert pl_fail.exception_type == ExceptionType.EQUATION_FAIL
        assert (
            "Source facts: ['FF_DIAL_FC_PBT', 'FF_DIAL_FC_TAX', 'FF_DIAL_FC_PAT']"
            in pl_fail.message
        )
        assert "Printed pages: [COMMON_PBT='138'" in pl_fail.message


# =============================================================================
# 4. T-008 PR 2 Regression & Stage 5 -> Stage 6 Integration Suite (PO-DEC-13..16)
# =============================================================================


def _make_primary_table(
    *,
    table_id: str,
    pdf_page_index: int,
    printed_page_label: str,
    title: str,
    rows: tuple[tuple[str, ...], ...],
) -> ResolvedTableArtifact:
    return ResolvedTableArtifact(
        table_id=table_id,
        pdf_page_index=pdf_page_index,
        printed_page_label=printed_page_label,
        display_page_label=printed_page_label,
        table_index_on_page=0,
        title=title,
        extraction_method=ExtractionMethod.DOCLING.value,
        confidence=Decimal("0.9800"),
        is_financial_candidate=True,
        fallback_triggered=False,
        fallback_reason=None,
        is_ambiguous=False,
        issues=(),
        num_rows=len(rows),
        num_cols=max((len(r) for r in rows), default=0),
        rows=rows,
    )


def test_pr2_01_02_03_po_dec_13_restatement_identity_three_way_period_end_and_direct_authority(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db

    # --- Scenario 1: Incorrect supersedes_fact_id on deferred RESTATED fact ---
    with factory() as session:
        rep_22_pub = _create_report(
            session,
            report_id="COMB_2022_PUB_P13",
            ticker="COMB",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            lifecycle_state=ReportLifecycleState.PUBLISHED,
        )
        auth_assets = _add_reported_fact(
            session,
            fact_id="FF_P13_22_AUTH_A",
            report=rep_22_pub,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        auth_liab = _add_reported_fact(
            session,
            fact_id="FF_P13_22_AUTH_L",
            report=rep_22_pub,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        auth_eq = _add_reported_fact(
            session,
            fact_id="FF_P13_22_AUTH_E",
            report=rep_22_pub,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("600.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )

        # Intermediate unpublished report (FY2023) holds a deferred RESTATED FY2022 Liabilities row
        rep_23_mid = _create_report(
            session,
            report_id="COMB_2023_MID_P13",
            ticker="COMB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.VERIFICATION_REQUIRED,
        )
        mid_liab = _add_reported_fact(
            session,
            fact_id="FF_P13_23_MID_COMP22_L",
            report=rep_23_mid,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("430.000000"),
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=auth_liab.fact_id,
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )

        # FY2024 report has clean FY2024 equations, valid deferred RESTATED FY2022 Equity (550
        # pointing directly to auth_eq), and an INVALID deferred RESTATED FY2022 Liabilities (450
        # pointing to intermediate mid_liab instead of PUBLISHED auth_liab!)
        rep_24_bad_id = _create_report(
            session,
            report_id="COMB_2024_BAD_ID_P13",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_clean_primary_equations(session, rep_24_bad_id, prefix="FF_P13_24_CURR")
        bad_id_liab = _add_reported_fact(
            session,
            fact_id="FF_P13_24_BAD_COMP22_L",
            report=rep_24_bad_id,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("450.000000"),
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=mid_liab.fact_id,  # WRONG: points to non-authoritative mid_liab!
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        good_id_eq = _add_reported_fact(
            session,
            fact_id="FF_P13_24_GOOD_COMP22_E",
            report=rep_24_bad_id,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("550.000000"),
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=auth_eq.fact_id,  # Direct link to PUBLISHED auth_eq
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, rep_24_bad_id, "BANK")
        session.commit()

        res_bad_id = validate_extracted_report(session, "COMB_2024_BAD_ID_P13")
        assert res_bad_id.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        id_fail = next(
            f for f in res_bad_id.findings if f.check_code == "RESTATED_AUTHORITATIVE_ID_MISMATCH"
        )
        assert id_fail.status == CheckStatus.FAILED
        assert id_fail.fact_ids == ("FF_P13_24_BAD_COMP22_L",)
        assert id_fail.exception_id is not None
        persisted_exc = session.get(IngestionException, id_fail.exception_id)
        assert persisted_exc is not None
        assert persisted_exc.resolution_status == ExceptionResolutionStatus.OPEN.value
        assert "FF_P13_22_AUTH_L" in persisted_exc.details
        assert "FF_P13_23_MID_COMP22_L" in persisted_exc.details

        # Must also reject FF_P13_24_BAD_COMP22_L from equation eligibility so comparative FY2022
        # BS is INCOMPLETE (even though 450 + 550 == 1000 would have balanced arithmetically!)
        comp22_bs = next(
            f
            for f in res_bad_id.findings
            if f.category == ValidationCheckCategory.BALANCE_SHEET_EQUATION
            and f.fiscal_year == 2022
        )
        assert comp22_bs.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE"
        assert comp22_bs.fact_ids == (auth_assets.fact_id, good_id_eq.fact_id)

        # Confirm zero mutation of reported values or authority flags
        for row_obj, exp_val, exp_auth in (
            (auth_liab, Decimal("400.000000"), True),
            (mid_liab, Decimal("430.000000"), False),
            (bad_id_liab, Decimal("450.000000"), False),
        ):
            session.refresh(row_obj)
            assert row_obj.normalized_value == exp_val
            assert row_obj.is_authoritative is exp_auth

    # --- Scenario 2: Three-way period_end_date mismatch (superseded, authoritative, current) ---
    with factory() as session:
        # 2A: Promoted restatement where current & authoritative are 2023-12-31, but superseded
        #     carries mismatched 2023-03-31 -> RESTATED_PERIOD_END_DATE_MISMATCH + equation reject!
        rep_23_bad_sup_ped = _create_report(
            session,
            report_id="DIAL_2023_BAD_SUP_PED",
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.VERIFICATION_REQUIRED,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_23_OK_A",
            report=rep_23_bad_sup_ped,
            metric_code="COMMON_TOTAL_ASSETS",
            normalized_value=Decimal("1000.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        sup_wrong_ped_liab = _add_reported_fact(
            session,
            fact_id="FF_DIAL_23_WRONG_PED_L",
            report=rep_23_bad_sup_ped,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            period_end_date=date(2023, 3, 31),  # Mismatched period_end_date on superseded row!
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_23_OK_E",
            report=rep_23_bad_sup_ped,
            metric_code="COMMON_TOTAL_EQUITY",
            normalized_value=Decimal("550.000000"),
            statement_section=StatementSection.BALANCE_SHEET,
        )

        rep_24_prom_ped = _create_report(
            session,
            report_id="DIAL_2024_PROM_PED_FAIL",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_clean_primary_equations(session, rep_24_prom_ped, prefix="FF_DIAL_24_CURR_P")
        _add_reported_fact(
            session,
            fact_id="FF_DIAL_24_PROM_COMP23_L",
            report=rep_24_prom_ped,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("450.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=sup_wrong_ped_liab.fact_id,
            is_authoritative=True,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, rep_24_prom_ped, "CORPORATE")
        session.commit()

        res_sup_ped = validate_extracted_report(session, "DIAL_2024_PROM_PED_FAIL")
        assert res_sup_ped.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        ped_fail_a = next(
            f for f in res_sup_ped.findings if f.check_code == "RESTATED_PERIOD_END_DATE_MISMATCH"
        )
        assert ped_fail_a.fact_ids == ("FF_DIAL_24_PROM_COMP23_L",)
        assert "superseded=2023-03-31" in ped_fail_a.message
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE" and f.fiscal_year == 2023
            for f in res_sup_ped.findings
        )

        # 2B: Deferred restatement where PUBLISHED authoritative row has mismatched period_end_date
        rep_23_pub_bad_ped = _create_report(
            session,
            report_id="HNB_2023_PUB_BAD_AUTH_PED",
            ticker="HNB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.PUBLISHED,
        )
        auth_bad_ped = _add_reported_fact(
            session,
            fact_id="FF_HNB_23_AUTH_BAD_PED_L",
            report=rep_23_pub_bad_ped,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("400.000000"),
            period_end_date=date(2023, 3, 31),
            statement_section=StatementSection.BALANCE_SHEET,
        )
        rep_24_def_ped = _create_report(
            session,
            report_id="HNB_2024_DEF_PED_FAIL",
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
        )
        _add_clean_primary_equations(session, rep_24_def_ped, prefix="FF_HNB_24_CURR_P")
        _add_reported_fact(
            session,
            fact_id="FF_HNB_24_DEF_COMP23_L",
            report=rep_24_def_ped,
            metric_code="COMMON_TOTAL_LIABILITIES",
            normalized_value=Decimal("450.000000"),
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED,
            supersedes_fact_id=auth_bad_ped.fact_id,
            is_authoritative=False,
            statement_section=StatementSection.BALANCE_SHEET,
        )
        _fill_remaining_sector_unavailable(session, rep_24_def_ped, "BANK")
        session.commit()

        res_auth_ped = validate_extracted_report(session, "HNB_2024_DEF_PED_FAIL")
        assert res_auth_ped.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        ped_fail_b = next(
            f for f in res_auth_ped.findings if f.check_code == "RESTATED_PERIOD_END_DATE_MISMATCH"
        )
        assert "authoritative=2023-03-31" in ped_fail_b.message
        assert ped_fail_b.exception_id is not None

    # --- Scenario 3: Multi-hop direct authoritative PUBLISHED links (Stage 5 -> Stage 6) ---
    cache_root = tmp_path / "cache_pr2_p13_direct"
    for rep_id, curr_fy, comp_fy, comp_l, comp_e in (
        ("SAMP_2022_PUB_DIRECT", 2022, None, None, None),
        ("SAMP_2023_DEF1_DIRECT", 2023, 2022, "440", "560"),
        ("SAMP_2024_DEF2_DIRECT", 2024, 2022, "460", "540"),
    ):
        if comp_fy is None:
            pl_rows: tuple[tuple[str, ...], ...] = (
                ("For the year ended 31 December (Rs. Mn)", f"Group {curr_fy}"),
                ("Profit before tax", "200"),
                ("Income tax expense", "(50)"),
                ("Profit for the year", "150"),
            )
            bs_rows: tuple[tuple[str, ...], ...] = (
                ("As at 31 December (Rs. Mn)", f"Group {curr_fy}"),
                ("Total assets", "1,000"),
                ("Total liabilities", "400"),
                ("Total equity", "600"),
            )
        else:
            assert comp_l is not None and comp_e is not None
            pl_rows = (
                (
                    "For the year ended 31 December (Rs. Mn)",
                    f"Group {curr_fy}",
                    f"Group {comp_fy}",
                ),
                ("Profit before tax", "240", "200"),
                ("Income tax expense", "(60)", "(50)"),
                ("Profit for the year", "180", "150"),
            )
            bs_rows = (
                ("As at 31 December (Rs. Mn)", f"Group {curr_fy}", f"Group {comp_fy} Restated"),
                ("Total assets", "1,200", "1,000"),
                ("Total liabilities", "500", comp_l),
                ("Total equity", "700", comp_e),
            )
        _store_synthetic_cached_doc(
            cache_root,
            report_id=rep_id,
            ticker="SAMP",
            fiscal_year=curr_fy,
            tables=(
                _make_primary_table(
                    table_id=f"T_PL_{curr_fy}",
                    pdf_page_index=104,
                    printed_page_label="102",
                    title="INCOME STATEMENT",
                    rows=pl_rows,
                ),
                _make_primary_table(
                    table_id=f"T_BS_{curr_fy}",
                    pdf_page_index=106,
                    printed_page_label="104",
                    title="STATEMENT OF FINANCIAL POSITION",
                    rows=bs_rows,
                ),
            ),
            prose_segments=(),
        )

    with factory() as session:
        r22 = _create_report(
            session,
            report_id="SAMP_2022_PUB_DIRECT",
            ticker="SAMP",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        _create_report(
            session,
            report_id="SAMP_2023_DEF1_DIRECT",
            ticker="SAMP",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        _create_report(
            session,
            report_id="SAMP_2024_DEF2_DIRECT",
            ticker="SAMP",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        normalize_extracted_report(session, "SAMP_2022_PUB_DIRECT", cache_root=cache_root)
        r22.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        normalize_extracted_report(session, "SAMP_2023_DEF1_DIRECT", cache_root=cache_root)
        res_def1 = validate_extracted_report(session, "SAMP_2023_DEF1_DIRECT")
        assert res_def1.outcome == Stage6Outcome.PASSED_CLEAN

        normalize_extracted_report(session, "SAMP_2024_DEF2_DIRECT", cache_root=cache_root)
        res_def2 = validate_extracted_report(session, "SAMP_2024_DEF2_DIRECT")
        assert res_def2.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_def2.failed_check_count == 0
        assert res_def2.incomplete_check_count == 0

    with factory() as fresh_session:
        samp_22_liabs = list(
            fresh_session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "SAMP",
                    FinancialFact.fiscal_year == 2022,
                    FinancialFact.metric_code == "COMMON_TOTAL_LIABILITIES",
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert len(samp_22_liabs) == 3
        pub_fact, def1_fact, def2_fact = samp_22_liabs
        assert pub_fact.is_authoritative is True
        assert def1_fact.is_authoritative is False
        assert def2_fact.is_authoritative is False
        # Both deferred restatements link DIRECTLY to the PUBLISHED authoritative fact!
        assert def1_fact.supersedes_fact_id == pub_fact.fact_id
        assert def2_fact.supersedes_fact_id == pub_fact.fact_id


def test_pr2_04_05_06_group_detected_complete_partial_and_total_extraction_failures(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_pr2_group_ext"

    # --- Scenario 4: GROUP detected with complete extraction (including 0 REPORTED CF facts) ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2025_GRP_CLEAN",
        ticker="ACL",
        fiscal_year=2025,
        tables=(
            _make_primary_table(
                table_id="T_PL",
                pdf_page_index=110,
                printed_page_label="108",
                title="CONSOLIDATED STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2025"),
                    ("Revenue", "5,000"),
                    ("Profit before tax", "1,000"),
                    ("Income tax expense", "(250)"),
                    ("Profit for the year", "750"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS",
                pdf_page_index=112,
                printed_page_label="110",
                title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Group 2025"),
                    ("Total assets", "10,000"),
                    ("Total liabilities", "4,000"),
                    ("Total equity", "6,000"),
                ),
            ),
            # Clean Cash Flow table whose line items disclose no catalogue OCF/CAPEX totals
            # (0 REPORTED facts on CASH_FLOW, 0 OPEN exceptions -> clean genuine unavailability!)
            _make_primary_table(
                table_id="T_CF",
                pdf_page_index=114,
                printed_page_label="112",
                title="CONSOLIDATED STATEMENT OF CASH FLOWS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2025"),
                    ("Net increase in cash and cash equivalents", "320"),
                ),
            ),
        ),
        prose_segments=(),
    )

    # --- Scenario 5: GROUP detected with partial extraction failure on BALANCE_SHEET ---
    # All 3 BS equation metrics (Assets, Liabilities, Equity) succeed and balance (10,000 ==
    # 4,000 + 6,000), while CORP_TOTAL_DEBT on the same BS table fails with M-01 collapse!
    _store_synthetic_cached_doc(
        cache_root,
        report_id="JKH_2025_GRP_PARTIAL_FAIL",
        ticker="JKH",
        fiscal_year=2025,
        tables=(
            _make_primary_table(
                table_id="T_PL",
                pdf_page_index=110,
                printed_page_label="108",
                title="CONSOLIDATED STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2025"),
                    ("Profit before tax", "1,000"),
                    ("Income tax expense", "(250)"),
                    ("Profit for the year", "750"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS",
                pdf_page_index=112,
                printed_page_label="110",
                title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Group 2025"),
                    ("Total assets", "10,000"),
                    ("Total borrowings", "1,500 1,200"),  # M-01 blocking CORP_TOTAL_DEBT!
                    ("Total liabilities", "4,000"),
                    ("Total equity", "6,000"),
                ),
            ),
        ),
        prose_segments=(),
    )

    # --- Scenario 6: GROUP detected with total BS extraction failure + clean GROUP P&L +
    #     clean COMPANY BS on the same report (must NEVER hide BS failure or fall back to COMPANY)
    _store_synthetic_cached_doc(
        cache_root,
        report_id="DIAL_2024_GRP_TOTAL_BS_FAIL",
        ticker="DIAL",
        fiscal_year=2024,
        tables=(
            _make_primary_table(
                table_id="T_PL_GRP",
                pdf_page_index=110,
                printed_page_label="108",
                title="CONSOLIDATED STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 December (Rs. Mn)", "Group 2024"),
                    ("Profit before tax", "1,000"),
                    ("Income tax expense", "(250)"),
                    ("Profit for the year", "750"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS_CMP",
                pdf_page_index=114,
                printed_page_label="112",
                title="COMPANY STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 December (Rs. Mn)", "Company 2024"),
                    ("Total assets", "8,000"),
                    ("Total liabilities", "3,000"),
                    ("Total equity", "5,000"),
                ),
            ),
        ),
        prose_segments=(
            ProseSegmentArtifact(
                segment_id="SEG_112_MISSED_GRP_BS",
                pdf_page_index=112,
                printed_page_label="110",
                display_page_label="110",
                segment_type="section_header",
                text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                source_engine="docling",
            ),
        ),
    )

    with factory() as session:
        for rep_id, tkr, fy, ped in (
            ("ACL_2025_GRP_CLEAN", "ACL", 2025, date(2025, 3, 31)),
            ("JKH_2025_GRP_PARTIAL_FAIL", "JKH", 2025, date(2025, 3, 31)),
            ("DIAL_2024_GRP_TOTAL_BS_FAIL", "DIAL", 2024, date(2024, 12, 31)),
        ):
            _create_report(
                session,
                report_id=rep_id,
                ticker=tkr,
                fiscal_year=fy,
                period_end_date=ped,
                lifecycle_state=ReportLifecycleState.PROCESSING,
            )
        session.commit()

        # Verify Scenario 4: PASSED_CLEAN
        normalize_extracted_report(session, "ACL_2025_GRP_CLEAN", cache_root=cache_root)
        res_clean = validate_extracted_report(session, "ACL_2025_GRP_CLEAN")
        assert res_clean.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_clean.failed_check_count == 0
        assert res_clean.incomplete_check_count == 0
        ev_ok = next(
            f
            for f in res_clean.findings
            if f.check_code == "PRIMARY_SCOPE_AND_STATEMENT_EVIDENCE_OK"
        )
        assert ev_ok.reporting_scope == "GROUP"

        # Verify Scenario 5: Partial BS extraction failure detected despite balanced BS identity!
        normalize_extracted_report(session, "JKH_2025_GRP_PARTIAL_FAIL", cache_root=cache_root)
        res_partial = validate_extracted_report(session, "JKH_2025_GRP_PARTIAL_FAIL")
        assert res_partial.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        partial_codes = {f.check_code for f in res_partial.findings}
        assert "BALANCE_SHEET_IDENTITY_OK" in partial_codes
        assert "PRIMARY_STATEMENT_PARTIAL_EXTRACTION_FAILURE_BALANCE_SHEET" in partial_codes
        p_find = next(
            f
            for f in res_partial.findings
            if f.check_code == "PRIMARY_STATEMENT_PARTIAL_EXTRACTION_FAILURE_BALANCE_SHEET"
        )
        assert p_find.status == CheckStatus.FAILED
        assert p_find.reporting_scope == "GROUP"
        assert p_find.pdf_page_index == 112  # 1-based physical PDF page preserved (printed='110')
        assert "printed_pages=['110']" in p_find.message
        assert "CORP_TOTAL_DEBT" in p_find.message
        assert "extracted_reported_facts=3" in p_find.message

        # Verify Scenario 6: Total BS extraction failure on GROUP; clean GROUP P&L & clean COMPANY
        # BS neither hide the GROUP BS failure nor trigger COMPANY fallback!
        normalize_extracted_report(session, "DIAL_2024_GRP_TOTAL_BS_FAIL", cache_root=cache_root)
        res_total = validate_extracted_report(session, "DIAL_2024_GRP_TOTAL_BS_FAIL")
        assert res_total.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        t_find = next(
            f
            for f in res_total.findings
            if f.check_code == "PRIMARY_STATEMENT_TOTAL_EXTRACTION_FAILURE_BALANCE_SHEET"
        )
        assert t_find.status == CheckStatus.FAILED
        assert t_find.reporting_scope == "GROUP"
        assert t_find.pdf_page_index == 112
        assert "extracted_reported_facts=0" in t_find.message
        # GROUP P&L passed while GROUP BS is INCOMPLETE (and COMPANY BS was evaluated separately)
        assert any(
            f.check_code == "INCOME_STATEMENT_IDENTITY_OK" and f.reporting_scope == "GROUP"
            for f in res_total.findings
        )
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE" and f.reporting_scope == "GROUP"
            for f in res_total.findings
        )


def test_pr2_07_08_09_10_company_only_missing_company_indeterminate_and_legacy_null(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_pr2_scopes"

    # --- Scenario 7: Genuine standalone COMPANY-only report (Stage 5 -> Stage 6) ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2025_STANDALONE_CLEAN",
        ticker="ACL",
        fiscal_year=2025,
        tables=(
            _make_primary_table(
                table_id="T_PL_CO",
                pdf_page_index=90,
                printed_page_label="88",
                title="COMPANY STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Company 2025"),
                    ("Revenue", "3,000"),
                    ("Profit before tax", "600"),
                    ("Income tax expense", "(150)"),
                    ("Profit for the year", "450"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS_CO",
                pdf_page_index=92,
                printed_page_label="90",
                title="COMPANY STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Company 2025"),
                    ("Total assets", "5,000"),
                    ("Total liabilities", "2,000"),
                    ("Total equity", "3,000"),
                ),
            ),
            _make_primary_table(
                table_id="T_CF_CO",
                pdf_page_index=94,
                printed_page_label="92",
                title="COMPANY STATEMENT OF CASH FLOWS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Company 2025"),
                    ("Net cash generated from operating activities", "520"),
                ),
            ),
        ),
        prose_segments=(),
    )

    # --- Scenario 8A: Standalone NOT_DETECTED report where COMPANY BS failed extraction ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2024_STANDALONE_BS_FAIL",
        ticker="ACL",
        fiscal_year=2024,
        tables=(
            _make_primary_table(
                table_id="T_PL_CO",
                pdf_page_index=90,
                printed_page_label="88",
                title="COMPANY STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Company 2024"),
                    ("Profit before tax", "600"),
                    ("Income tax expense", "(150)"),
                    ("Profit for the year", "450"),
                ),
            ),
            # Positively identified COMPANY BS table where all 3 equation rows fail M-01
            # extraction -> group_statement_availability='NOT_DETECTED' with 0 COMPANY BS facts!
            _make_primary_table(
                table_id="T_BS_CO_ROW_FAIL",
                pdf_page_index=92,
                printed_page_label="90",
                title="COMPANY STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Company 2024"),
                    ("Total assets", "5,000 4,800"),
                    ("Total liabilities", "2,000 1,900"),
                    ("Total equity", "3,000 2,900"),
                ),
            ),
        ),
        prose_segments=(),
    )

    # --- Scenario 9: INDETERMINATE scope (unqualified bare-year BS + clean COMPANY P&L) ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2023_INDETERMINATE_SCOPE",
        ticker="ACL",
        fiscal_year=2023,
        tables=(
            _make_primary_table(
                table_id="T_PL_CO_ONLY",
                pdf_page_index=90,
                printed_page_label="88",
                title="COMPANY STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Company 2023"),
                    ("Profit before tax", "600"),
                    ("Income tax expense", "(150)"),
                    ("Profit for the year", "450"),
                ),
            ),
            # Bare-year column without Group/Company qualifier -> INDETERMINATE!
            _make_primary_table(
                table_id="T_BS_BARE",
                pdf_page_index=92,
                printed_page_label="90",
                title="STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "2023"),
                    ("Total assets", "5,000"),
                    ("Total liabilities", "2,000"),
                    ("Total equity", "3,000"),
                ),
            ),
        ),
        prose_segments=(),
    )

    with factory() as session:
        for rep_id, fy in (
            ("ACL_2025_STANDALONE_CLEAN", 2025),
            ("ACL_2024_STANDALONE_BS_FAIL", 2024),
            ("ACL_2023_INDETERMINATE_SCOPE", 2023),
        ):
            _create_report(
                session,
                report_id=rep_id,
                ticker="ACL",
                fiscal_year=fy,
                period_end_date=date(fy, 3, 31),
                lifecycle_state=ReportLifecycleState.PROCESSING,
            )

        # Scenario 8B: Persisted NOT_DETECTED report with ZERO COMPANY facts in DB (and even
        # stray GROUP facts present) -> COMPANY must ALWAYS remain primary_scope!
        rep_not_det_empty = _create_report(
            session,
            report_id="JKH_2025_NOT_DET_ZERO_COMPANY",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            group_statement_availability=GroupStatementAvailability.NOT_DETECTED,
        )
        _add_clean_primary_equations(
            session,
            rep_not_det_empty,
            prefix="FF_JKH_STRAY_GRP",
            reporting_scope=ReportingScope.GROUP,
        )

        # Scenario 10 (PO-DEC-16): Legacy NULL group_statement_availability with complete,
        # balanced COMPANY facts -> fails closed on GROUP, creates human-review OPEN exception,
        # and strictly prohibits COMPANY fallback!
        rep_legacy_null = _create_report(
            session,
            report_id="DIAL_2024_LEGACY_NULL_AVAIL",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            explicit_null_availability=True,
        )
        _add_clean_primary_equations(
            session,
            rep_legacy_null,
            prefix="FF_DIAL_LEG_CO",
            reporting_scope=ReportingScope.COMPANY,
        )
        _fill_remaining_sector_unavailable(
            session,
            rep_legacy_null,
            "CORPORATE",
            reporting_scope=ReportingScope.COMPANY,
        )
        session.commit()

        # Assert Scenario 7
        s5_co = normalize_extracted_report(
            session, "ACL_2025_STANDALONE_CLEAN", cache_root=cache_root
        )
        assert s5_co.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        res_co = validate_extracted_report(session, "ACL_2025_STANDALONE_CLEAN")
        assert res_co.outcome == Stage6Outcome.PASSED_CLEAN
        assert any(
            f.check_code == "PRIMARY_SCOPE_AND_STATEMENT_EVIDENCE_OK"
            and f.reporting_scope == "COMPANY"
            for f in res_co.findings
        )

        # Assert Scenario 8A & 8B
        s5_co_fail = normalize_extracted_report(
            session, "ACL_2024_STANDALONE_BS_FAIL", cache_root=cache_root
        )
        assert (
            s5_co_fail.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        )
        res_co_fail = validate_extracted_report(session, "ACL_2024_STANDALONE_BS_FAIL")
        assert res_co_fail.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        co_bs_ext_fail = next(
            f
            for f in res_co_fail.findings
            if f.check_code == "PRIMARY_STATEMENT_TOTAL_EXTRACTION_FAILURE_BALANCE_SHEET"
        )
        assert co_bs_ext_fail.reporting_scope == "COMPANY"
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE" and f.reporting_scope == "COMPANY"
            for f in res_co_fail.findings
        )

        res_8b = validate_extracted_report(session, "JKH_2025_NOT_DET_ZERO_COMPANY")
        assert res_8b.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        cov_8b = next(
            f for f in res_8b.findings if f.check_code == "MISSING_SECTOR_METRIC_COVERAGE"
        )
        # Never switched primary scope to GROUP despite 0 COMPANY facts & 6 stray GROUP facts!
        assert cov_8b.reporting_scope == "COMPANY"
        assert any(
            f.check_code == "STATEMENT_EVIDENCE_FACT_SCOPE_CONTRADICTION"
            and f.reporting_scope == "COMPANY"
            for f in res_8b.findings
        )
        assert any(
            f.check_code == "BALANCE_SHEET_EQUATION_INCOMPLETE" and f.reporting_scope == "COMPANY"
            for f in res_8b.findings
        )

        # Assert Scenario 9: INDETERMINATE fails closed on GROUP
        s5_ind = normalize_extracted_report(
            session, "ACL_2023_INDETERMINATE_SCOPE", cache_root=cache_root
        )
        assert s5_ind.group_statement_availability == GroupStatementAvailability.INDETERMINATE.value
        res_ind = validate_extracted_report(session, "ACL_2023_INDETERMINATE_SCOPE")
        assert res_ind.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        ind_find = next(
            f
            for f in res_ind.findings
            if f.check_code == "GROUP_STATEMENT_AVAILABILITY_INDETERMINATE"
        )
        assert ind_find.reporting_scope == "GROUP"
        assert ind_find.exception_id is not None
        assert any(
            f.check_code == "SECTOR_METRIC_COVERAGE_OK" and f.reporting_scope == "GROUP"
            for f in res_ind.findings
        )

        # Assert Scenario 10: Legacy NULL fails closed on GROUP with OPEN human-review exception
        res_null = validate_extracted_report(session, "DIAL_2024_LEGACY_NULL_AVAIL")
        assert res_null.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        null_find = next(
            f
            for f in res_null.findings
            if f.check_code == "LEGACY_NULL_GROUP_STATEMENT_AVAILABILITY"
        )
        assert null_find.reporting_scope == "GROUP"
        assert null_find.exception_id is not None
        null_exc = session.get(IngestionException, null_find.exception_id)
        assert null_exc is not None
        assert null_exc.resolution_status == ExceptionResolutionStatus.OPEN.value
        assert "PO-DEC-16" in null_exc.details
        # COMPANY fallback was prohibited -> coverage & primary equations evaluated on GROUP!
        cov_null = next(
            f for f in res_null.findings if f.check_code == "MISSING_SECTOR_METRIC_COVERAGE"
        )
        assert cov_null.reporting_scope == "GROUP"


def test_pr2_11_12_missing_malformed_evidence_json_and_cross_statement_scope_inconsistencies(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_pr2_evidence_integrity"

    # End-to-end Scenario 12A: GROUP Balance Sheet + COMPANY_ONLY Income Statement
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2025_MIXED_GRP_BS_CMP_PL",
        ticker="ACL",
        fiscal_year=2025,
        tables=(
            _make_primary_table(
                table_id="T_BS_GRP",
                pdf_page_index=100,
                printed_page_label="98",
                title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Group 2025"),
                    ("Total assets", "10,000"),
                    ("Total liabilities", "4,000"),
                    ("Total equity", "6,000"),
                ),
            ),
            _make_primary_table(
                table_id="T_PL_CMP",
                pdf_page_index=102,
                printed_page_label="100",
                title="COMPANY STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Company 2025"),
                    ("Profit before tax", "1,000"),
                    ("Income tax expense", "(250)"),
                    ("Profit for the year", "750"),
                ),
            ),
        ),
        prose_segments=(),
    )

    with factory() as session:
        # Scenario 11 cases: missing JSON, malformed JSON, schema-invalid JSON (0-based page &
        # missing CASH_FLOW), and rollup mismatch (each on a distinct fiscal year)
        bad_evidence_cases: tuple[
            tuple[str, int, GroupStatementAvailability, str | None, str], ...
        ] = (
            (
                "ACL_2024_EV_MISSING",
                2024,
                GroupStatementAvailability.DETECTED,
                "",
                "STATEMENT_EVIDENCE_JSON_MISSING",
            ),
            (
                "ACL_2023_EV_MALFORMED",
                2023,
                GroupStatementAvailability.DETECTED,
                "{not-valid-json",
                "STATEMENT_EVIDENCE_JSON_MALFORMED",
            ),
            (
                "ACL_2022_EV_NON_OBJ",
                2022,
                GroupStatementAvailability.DETECTED,
                '["list_root"]',
                "STATEMENT_EVIDENCE_JSON_MALFORMED",
            ),
            (
                "ACL_2021_EV_ZERO_PAGE",
                2021,
                GroupStatementAvailability.DETECTED,
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "statements": {
                            "BALANCE_SHEET": {
                                "state": "GROUP_DETECTED",
                                "signal_source": "TABLE_HEADER",
                                "pdf_page_indices": [0],  # Illegal 0-based page index!
                                "printed_page_labels": ["1"],
                                "table_ids": ["T1"],
                                "extraction_failures": [],
                            },
                            "INCOME_STMT": {
                                "state": "GROUP_DETECTED",
                                "signal_source": "TABLE_HEADER",
                                "pdf_page_indices": [2],
                                "printed_page_labels": ["2"],
                                "table_ids": ["T2"],
                                "extraction_failures": [],
                            },
                            "CASH_FLOW": {
                                "state": "GENUINELY_ABSENT",
                                "signal_source": "NONE",
                                "pdf_page_indices": [],
                                "printed_page_labels": [],
                                "table_ids": [],
                                "extraction_failures": [],
                            },
                        },
                    }
                ),
                "STATEMENT_EVIDENCE_JSON_SCHEMA_INVALID",
            ),
            (
                "ACL_2020_EV_ROLLUP_BAD",
                2020,
                GroupStatementAvailability.NOT_DETECTED,
                _build_synthetic_statement_evidence_json(GroupStatementAvailability.DETECTED),
                "STATEMENT_EVIDENCE_ROLLUP_MISMATCH",
            ),
        )

        for rep_id, fy_case, avail_enum, raw_ev, _expected_code in bad_evidence_cases:
            rep_ev = _create_report(
                session,
                report_id=rep_id,
                ticker="ACL",
                fiscal_year=fy_case,
                period_end_date=date(fy_case, 3, 31),
                group_statement_availability=avail_enum.value,
                group_statement_evidence_json=raw_ev,
                explicit_null_availability=(raw_ev == ""),
            )
            scope_for_fill = (
                ReportingScope.COMPANY
                if avail_enum == GroupStatementAvailability.NOT_DETECTED
                else ReportingScope.GROUP
            )
            _add_clean_primary_equations(
                session,
                rep_ev,
                prefix=f"FF_{rep_id}",
                reporting_scope=scope_for_fill,
            )
            _fill_remaining_sector_unavailable(
                session,
                rep_ev,
                "CORPORATE",
                reporting_scope=scope_for_fill,
            )

        # Scenario 12B: GROUP_DETECTED BS + INDETERMINATE P&L
        rep_mixed_ind = _create_report(
            session,
            report_id="JKH_2025_MIXED_GRP_IND",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            group_statement_availability=GroupStatementAvailability.DETECTED,
            group_statement_evidence_json=json.dumps(
                {
                    "schema_version": "1.0",
                    "statements": {
                        "BALANCE_SHEET": {
                            "state": "GROUP_DETECTED",
                            "signal_source": "TABLE_HEADER",
                            "pdf_page_indices": [100],
                            "printed_page_labels": ["98"],
                            "table_ids": ["T_BS"],
                            "extraction_failures": [],
                        },
                        "INCOME_STMT": {
                            "state": "INDETERMINATE",
                            "signal_source": "TABLE_CONTEXT",
                            "pdf_page_indices": [102],
                            "printed_page_labels": ["100"],
                            "table_ids": ["T_PL"],
                            "extraction_failures": [],
                        },
                        "CASH_FLOW": {
                            "state": "GENUINELY_ABSENT",
                            "signal_source": "NONE",
                            "pdf_page_indices": [],
                            "printed_page_labels": [],
                            "table_ids": [],
                            "extraction_failures": [],
                        },
                    },
                }
            ),
        )
        _add_clean_primary_equations(session, rep_mixed_ind, prefix="FF_MIX_IND")
        _fill_remaining_sector_unavailable(session, rep_mixed_ind, "CORPORATE")

        _create_report(
            session,
            report_id="ACL_2025_MIXED_GRP_BS_CMP_PL",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            lifecycle_state=ReportLifecycleState.PROCESSING,
        )
        session.commit()

        for rep_id, _fy_case, _avail_enum, _raw_ev, expected_code in bad_evidence_cases:
            res_ev = validate_extracted_report(session, rep_id)
            assert res_ev.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
            ev_fail = next(f for f in res_ev.findings if f.check_code == expected_code)
            assert ev_fail.status == CheckStatus.FAILED
            assert ev_fail.exception_id is not None
            db_exc = session.get(IngestionException, ev_fail.exception_id)
            assert db_exc is not None
            assert db_exc.resolution_status == ExceptionResolutionStatus.OPEN.value

        # Assert Scenario 12A (Stage 5 -> Stage 6 mixed GROUP BS + COMPANY_ONLY P&L)
        normalize_extracted_report(session, "ACL_2025_MIXED_GRP_BS_CMP_PL", cache_root=cache_root)
        res_12a = validate_extracted_report(session, "ACL_2025_MIXED_GRP_BS_CMP_PL")
        assert res_12a.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        cross_12a = next(
            f for f in res_12a.findings if f.check_code == "CROSS_STATEMENT_SCOPE_INCONSISTENCY"
        )
        assert cross_12a.reporting_scope == "GROUP"
        assert "BALANCE_SHEET=GROUP_DETECTED, INCOME_STMT=COMPANY_ONLY" in cross_12a.message
        # COMPANY P&L facts were never mixed into GROUP P&L!
        assert any(
            f.check_code == "INCOME_STATEMENT_EQUATION_INCOMPLETE" and f.reporting_scope == "GROUP"
            for f in res_12a.findings
        )

        # Assert Scenario 12B (GROUP_DETECTED BS + INDETERMINATE P&L)
        res_12b = validate_extracted_report(session, "JKH_2025_MIXED_GRP_IND")
        assert res_12b.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert any(f.check_code == "CROSS_STATEMENT_SCOPE_INCONSISTENCY" for f in res_12b.findings)


def test_pr2_13_14_15_non_catalogue_exceptions_human_resolved_and_ownership_metadata_mismatch(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_pr2_exc_filtering"

    # --- Scenario 13: Non-catalogue OPEN row exception (M-01 on non-catalogue row) +
    #     secondary COMPANY column unparseable cell on a GROUP report (negative controls!) ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2025_NON_CAT_OPEN",
        ticker="ACL",
        fiscal_year=2025,
        tables=(
            _make_primary_table(
                table_id="T_PL",
                pdf_page_index=104,
                printed_page_label="102",
                title="STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2025", "Company 2025"),
                    ("Profit before tax", "1,000", "600"),
                    ("Income tax expense", "(250)", "(150)"),
                    ("Profit for the year", "750", "450"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS",
                pdf_page_index=106,
                printed_page_label="104",
                title="STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Group 2025", "Company 2025"),
                    ("Deferred capital grant reserve", "120 95", "80"),  # Non-catalogue M-01!
                    ("Total borrowings", "1,200", "ERR_BAD_TOKEN"),  # COMPANY-only cell failure!
                    ("Total assets", "10,000", "5,000"),
                    ("Total liabilities", "4,000", "2,000"),
                    ("Total equity", "6,000", "3,000"),
                ),
            ),
        ),
        prose_segments=(),
    )

    # --- Scenario 14: Human-resolved RESOLVED and ACCEPTED_UNAVAILABLE exceptions ---
    _store_synthetic_cached_doc(
        cache_root,
        report_id="ACL_2024_HUMAN_RESOLVED",
        ticker="ACL",
        fiscal_year=2024,
        tables=(
            _make_primary_table(
                table_id="T_PL",
                pdf_page_index=104,
                printed_page_label="102",
                title="CONSOLIDATED STATEMENT OF PROFIT OR LOSS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2024"),
                    ("Profit before tax", "1,000"),
                    ("Income tax expense", "(250)"),
                    ("Profit for the year", "750"),
                ),
            ),
            _make_primary_table(
                table_id="T_BS",
                pdf_page_index=106,
                printed_page_label="104",
                title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                rows=(
                    ("As at 31 March (Rs. Mn)", "Group 2024"),
                    ("Total assets", "10,000"),
                    ("Total borrowings", "1,500 1,200"),  # M-01 on CORP_TOTAL_DEBT
                    ("Total liabilities", "4,000"),
                    ("Total equity", "6,000"),
                ),
            ),
            _make_primary_table(
                table_id="T_CF",
                pdf_page_index=108,
                printed_page_label="106",
                title="CONSOLIDATED STATEMENT OF CASH FLOWS",
                rows=(
                    ("For the year ended 31 March (Rs. Mn)", "Group 2024"),
                    ("Net cash generated from operating activities", "ERR_CF"),
                ),
            ),
        ),
        prose_segments=(),
    )

    with factory() as session:
        for rep_id, fy in (
            ("ACL_2025_NON_CAT_OPEN", 2025),
            ("ACL_2024_HUMAN_RESOLVED", 2024),
        ):
            _create_report(
                session,
                report_id=rep_id,
                ticker="ACL",
                fiscal_year=fy,
                period_end_date=date(fy, 3, 31),
                lifecycle_state=ReportLifecycleState.PROCESSING,
            )

        # Scenario 15: Exception ownership & metadata mismatch cases
        other_rep = _create_report(
            session,
            report_id="JKH_2025_OTHER_OWNER",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
        )
        session.add(
            IngestionException(
                exception_id="EXC_FOREIGN_REPORT_01",
                report_id=other_rep.report_id,
                pdf_page_index=50,
                exception_type=ExceptionType.PARSER_ERROR.value,
                details="[M-01_MULTI_NUMBER_CELL] Foreign report exception.",
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )

        rep_meta = _create_report(
            session,
            report_id="ACL_2023_EXC_META_BAD",
            ticker="ACL",
            fiscal_year=2023,
            period_end_date=date(2023, 3, 31),
        )
        session.add_all(
            [
                IngestionException(
                    exception_id="EXC_META_PAGE_DIFF",
                    report_id=rep_meta.report_id,
                    pdf_page_index=112,
                    exception_type=ExceptionType.PARSER_ERROR.value,
                    details="[M-01_MULTI_NUMBER_CELL] Real page is 112.",
                    resolution_status=ExceptionResolutionStatus.OPEN.value,
                ),
                IngestionException(
                    exception_id="EXC_META_TAG_DIFF",
                    report_id=rep_meta.report_id,
                    pdf_page_index=112,
                    exception_type=ExceptionType.PARSER_ERROR.value,
                    details="[M-01_MULTI_NUMBER_CELL] Bracket tag is M-01, not TABLE_UNIT.",
                    resolution_status=ExceptionResolutionStatus.OPEN.value,
                ),
                IngestionException(
                    exception_id="EXC_META_SCANNED_PAGE",
                    report_id=rep_meta.report_id,
                    pdf_page_index=3,
                    exception_type=ExceptionType.SCANNED_PAGE.value,
                    details="Stage 2 low density page.",
                    resolution_status=ExceptionResolutionStatus.OPEN.value,
                ),
            ]
        )
        rep_meta.group_statement_evidence_json = json.dumps(
            {
                "schema_version": "1.0",
                "statements": {
                    "BALANCE_SHEET": {
                        "state": "GROUP_DETECTED",
                        "signal_source": "TABLE_HEADER",
                        "pdf_page_indices": [112],
                        "printed_page_labels": ["110"],
                        "table_ids": ["T_BS"],
                        "extraction_failures": [
                            # 15a: Non-existent exception_id
                            {
                                "exception_id": "EXC_DOES_NOT_EXIST",
                                "failure_level": "ROW",
                                "failure_code": "M-01_MULTI_NUMBER_CELL",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_BS",
                                "pdf_page_index": 112,
                                "printed_page_label": "110",
                                "affected_metric_codes": ["CORP_TOTAL_DEBT"],
                            },
                            # 15b: Exception owned by a different report_id
                            {
                                "exception_id": "EXC_FOREIGN_REPORT_01",
                                "failure_level": "ROW",
                                "failure_code": "M-01_MULTI_NUMBER_CELL",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_BS",
                                "pdf_page_index": 50,
                                "printed_page_label": "48",
                                "affected_metric_codes": ["CORP_TOTAL_DEBT"],
                            },
                            # 15c: Invalid 0-based pdf_page_index & wrong-sector metric BANK_NIM
                            {
                                "exception_id": "EXC_META_PAGE_DIFF",
                                "failure_level": "ROW",
                                "failure_code": "M-01_MULTI_NUMBER_CELL",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_BS",
                                "pdf_page_index": 0,
                                "printed_page_label": "110",
                                "affected_metric_codes": ["BANK_NIM"],
                            },
                        ],
                    },
                    "INCOME_STMT": {
                        "state": "GROUP_DETECTED",
                        "signal_source": "TABLE_HEADER",
                        "pdf_page_indices": [110],
                        "printed_page_labels": ["108"],
                        "table_ids": ["T_PL"],
                        "extraction_failures": [
                            # 15d: DB page mismatch (114 vs 112)
                            {
                                "exception_id": "EXC_META_PAGE_DIFF",
                                "failure_level": "ROW",
                                "failure_code": "M-01_MULTI_NUMBER_CELL",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_PL",
                                "pdf_page_index": 114,
                                "printed_page_label": "112",
                                "affected_metric_codes": ["COMMON_PBT"],
                            },
                            # 15e: Bracket tag mismatch (PROSE_ONLY_MISSING_TABLE vs M-01)
                            {
                                "exception_id": "EXC_META_TAG_DIFF",
                                "failure_level": "TABLE",
                                "failure_code": "PROSE_ONLY_MISSING_TABLE",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_PL",
                                "pdf_page_index": 112,
                                "printed_page_label": "110",
                                "affected_metric_codes": ["COMMON_PBT"],
                            },
                        ],
                    },
                    "CASH_FLOW": {
                        "state": "GROUP_DETECTED",
                        "signal_source": "TABLE_HEADER",
                        "pdf_page_indices": [116],
                        "printed_page_labels": ["114"],
                        "table_ids": ["T_CF"],
                        "extraction_failures": [
                            # 15f: Stage 2 SCANNED_PAGE masquerading as extraction failure
                            {
                                "exception_id": "EXC_META_SCANNED_PAGE",
                                "failure_level": "TABLE",
                                "failure_code": "STAGE4_AMBIGUOUS_TABLE",
                                "reporting_scopes": ["GROUP"],
                                "table_id": "T_CF",
                                "pdf_page_index": 3,
                                "printed_page_label": "1",
                                "affected_metric_codes": ["CORP_OCF"],
                            },
                        ],
                    },
                },
            }
        )
        _add_clean_primary_equations(session, rep_meta, prefix="FF_META")
        _fill_remaining_sector_unavailable(session, rep_meta, "CORPORATE")
        session.commit()

        # Assert Scenario 13: Non-catalogue OPEN row exception & COMPANY-only cell exception
        # produce ZERO primary-statement extraction-failure findings (failed_check_count == 0!),
        # while preserving both upstream OPEN exceptions in preexisting_open_exception_ids!
        normalize_extracted_report(session, "ACL_2025_NON_CAT_OPEN", cache_root=cache_root)
        res_13 = validate_extracted_report(session, "ACL_2025_NON_CAT_OPEN")
        assert res_13.failed_check_count == 0
        assert res_13.incomplete_check_count == 0
        assert not any("EXTRACTION_FAILURE" in f.check_code for f in res_13.findings)
        assert len(res_13.preexisting_open_exception_ids) == 2
        assert res_13.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS

        # Assert Scenario 14: Initially fails with partial BS & total CF extraction failures;
        # after marking one RESOLVED and one ACCEPTED_UNAVAILABLE, --force passes cleanly!
        normalize_extracted_report(session, "ACL_2024_HUMAN_RESOLVED", cache_root=cache_root)
        res_14_open = validate_extracted_report(session, "ACL_2024_HUMAN_RESOLVED")
        assert res_14_open.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        open_fail_codes = {
            f.check_code for f in res_14_open.findings if f.status == CheckStatus.FAILED
        }
        assert {
            "PRIMARY_STATEMENT_PARTIAL_EXTRACTION_FAILURE_BALANCE_SHEET",
            "PRIMARY_STATEMENT_TOTAL_EXTRACTION_FAILURE_CASH_FLOW",
        }.issubset(open_fail_codes)

        human_excs = list(
            session.scalars(
                select(IngestionException)
                .where(IngestionException.report_id == "ACL_2024_HUMAN_RESOLVED")
                .order_by(IngestionException.exception_id.asc())
            ).all()
        )
        assert len(human_excs) == 2
        human_excs[0].resolution_status = ExceptionResolutionStatus.RESOLVED.value
        human_excs[1].resolution_status = ExceptionResolutionStatus.ACCEPTED_UNAVAILABLE.value
        session.commit()

        res_14_resolved = validate_extracted_report(
            session,
            "ACL_2024_HUMAN_RESOLVED",
            force_revalidate=True,
        )
        assert res_14_resolved.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_14_resolved.failed_check_count == 0
        assert res_14_resolved.total_open_exception_count == 0

        # Assert Scenario 15: Missing exception, foreign report ownership, and all metadata errors
        res_15 = validate_extracted_report(session, "ACL_2023_EXC_META_BAD")
        assert res_15.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        codes_15 = [f.check_code for f in res_15.findings if f.status == CheckStatus.FAILED]
        assert "EXTRACTION_FAILURE_EXCEPTION_MISSING" in codes_15
        assert "EXTRACTION_FAILURE_REPORT_OWNERSHIP_MISMATCH" in codes_15
        assert codes_15.count("EXTRACTION_FAILURE_METADATA_MISMATCH") == 4


def test_pr2_16_17_18_bank_cash_flow_reprocessing_force_and_e2e_stage5_stage6_integration(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_url, factory = seeded_db
    cache_root = tmp_path / "cache_pr2_bank_cf_and_force"

    bank_pl = _make_primary_table(
        table_id="T_BANK_PL",
        pdf_page_index=130,
        printed_page_label="128",
        title="CONSOLIDATED INCOME STATEMENT",
        rows=(
            ("For the year ended 31 December (Rs. Mn)", "Group 2024"),
            ("Net interest income", "80,000"),
            ("Profit before income tax", "50,000"),
            ("Income tax expense", "(15,000)"),
            ("Profit for the year", "35,000"),
        ),
    )
    bank_bs = _make_primary_table(
        table_id="T_BANK_BS",
        pdf_page_index=132,
        printed_page_label="130",
        title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
        rows=(
            ("As at 31 December (Rs. Mn)", "Group 2024"),
            ("Total assets", "2,000,000"),
            ("Deposits from customers", "1,500,000"),
            ("Total liabilities", "1,800,000"),
            ("Total equity", "200,000"),
        ),
    )

    # 16A: BANK report with clean GROUP Cash Flow table (0 BANK CF catalogue metrics -> clean!)
    _store_synthetic_cached_doc(
        cache_root,
        report_id="COMB_2024_CF_CLEAN",
        ticker="COMB",
        fiscal_year=2024,
        tables=(
            bank_pl,
            bank_bs,
            _make_primary_table(
                table_id="T_BANK_CF_OK",
                pdf_page_index=134,
                printed_page_label="132",
                title="CONSOLIDATED STATEMENT OF CASH FLOWS",
                rows=(
                    ("For the year ended 31 December (Rs. Mn)", "Group 2024"),
                    ("Net cash generated from operating activities", "62,000"),
                ),
            ),
        ),
        prose_segments=(),
        max_page=140,
    )

    # 16B: BANK report with ROW-level M-01 on Cash Flow (non-catalogue for BANK -> no CF statement
    #      extraction-failure finding, while preserving the upstream OPEN exception!)
    _store_synthetic_cached_doc(
        cache_root,
        report_id="HNB_2024_CF_NONCAT_ROW",
        ticker="HNB",
        fiscal_year=2024,
        tables=(
            bank_pl,
            bank_bs,
            _make_primary_table(
                table_id="T_BANK_CF_M01",
                pdf_page_index=134,
                printed_page_label="132",
                title="CONSOLIDATED STATEMENT OF CASH FLOWS",
                rows=(
                    ("For the year ended 31 December (Rs. Mn)", "Group 2024"),
                    ("Cash generated from operations", "62,000 58,000"),
                ),
            ),
        ),
        prose_segments=(),
        max_page=140,
    )

    # 16C/17/18: BANK report where Consolidated Cash Flow heading exists on PDF page 135
    #            (printed page '133', 1-based offset verified!) but table extraction failed!
    _store_synthetic_cached_doc(
        cache_root,
        report_id="SAMP_2024_CF_TABLE_FAIL",
        ticker="SAMP",
        fiscal_year=2024,
        tables=(bank_pl, bank_bs),
        prose_segments=(
            ProseSegmentArtifact(
                segment_id="SEG_CF_HEADING_135",
                pdf_page_index=135,
                printed_page_label="133",
                display_page_label="133",
                segment_type="section_header",
                text="CONSOLIDATED STATEMENT OF CASH FLOWS",
                source_engine="docling",
            ),
        ),
        max_page=140,
    )

    with factory() as session:
        for rep_id, tkr in (
            ("COMB_2024_CF_CLEAN", "COMB"),
            ("HNB_2024_CF_NONCAT_ROW", "HNB"),
            ("SAMP_2024_CF_TABLE_FAIL", "SAMP"),
        ):
            _create_report(
                session,
                report_id=rep_id,
                ticker=tkr,
                fiscal_year=2024,
                period_end_date=date(2024, 12, 31),
                lifecycle_state=ReportLifecycleState.PROCESSING,
            )

        # Scenario 17: Legacy NULL report initially validated by Stage 6 (creating Stage 6 OPEN
        # exceptions), then re-normalized by Stage 5 and re-validated via CLI `validate --force`!
        rep_reproc = _create_report(
            session,
            report_id="COMB_2023_REPROC_FORCE",
            ticker="COMB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            explicit_null_availability=True,
        )
        session.add(
            IngestionException(
                exception_id="EXC_REPROC_HUMAN_RESOLVED_KEEP",
                report_id=rep_reproc.report_id,
                pdf_page_index=4,
                exception_type=ExceptionType.SCANNED_PAGE.value,
                details="Human-resolved scanned page record.",
                resolution_status=ExceptionResolutionStatus.RESOLVED.value,
            )
        )
        session.commit()

        # 16A: Clean BANK Cash Flow -> PASSED_CLEAN
        normalize_extracted_report(session, "COMB_2024_CF_CLEAN", cache_root=cache_root)
        res_16a = validate_extracted_report(session, "COMB_2024_CF_CLEAN")
        assert res_16a.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_16a.failed_check_count == 0

        # 16B: Non-catalogue ROW M-01 on BANK Cash Flow -> 0 failed checks, upstream OPEN kept
        normalize_extracted_report(session, "HNB_2024_CF_NONCAT_ROW", cache_root=cache_root)
        res_16b = validate_extracted_report(session, "HNB_2024_CF_NONCAT_ROW")
        assert res_16b.failed_check_count == 0
        assert not any("CASH_FLOW" in f.check_code for f in res_16b.findings)
        assert len(res_16b.preexisting_open_exception_ids) == 1
        assert res_16b.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS

        # 16C: TABLE-level failure on BANK Cash Flow triggers TOTAL_EXTRACTION_FAILURE_CASH_FLOW
        normalize_extracted_report(session, "SAMP_2024_CF_TABLE_FAIL", cache_root=cache_root)
        res_16c = validate_extracted_report(session, "SAMP_2024_CF_TABLE_FAIL")
        assert res_16c.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        cf_fail = next(
            f
            for f in res_16c.findings
            if f.check_code == "PRIMARY_STATEMENT_TOTAL_EXTRACTION_FAILURE_CASH_FLOW"
        )
        assert cf_fail.reporting_scope == "GROUP"
        assert cf_fail.pdf_page_index == 135  # 1-based physical PDF page != printed '133'
        assert "printed_pages=['133']" in cf_fail.message

        # 16D: Human marks BANK CF table exception ACCEPTED_UNAVAILABLE -> --force passes cleanly!
        assert cf_fail.exception_id is not None
        cf_db_exc = session.get(IngestionException, cf_fail.exception_id)
        assert cf_db_exc is not None
        cf_db_exc.resolution_status = ExceptionResolutionStatus.ACCEPTED_UNAVAILABLE.value
        session.commit()

        res_16d = validate_extracted_report(
            session,
            "SAMP_2024_CF_TABLE_FAIL",
            force_revalidate=True,
        )
        assert res_16d.outcome == Stage6Outcome.PASSED_CLEAN
        assert res_16d.failed_check_count == 0

        # 17 & 18: End-to-end recovery from legacy NULL -> Stage 6 fail -> Stage 5 normalize ->
        # CLI `validate --force` pruning stale Stage 6 exceptions & preserving RESOLVED records
        res_reproc_fail = validate_extracted_report(session, "COMB_2023_REPROC_FORCE")
        assert res_reproc_fail.outcome == Stage6Outcome.HALTED_WITH_EXCEPTIONS
        assert len(res_reproc_fail.new_exception_ids) >= 4  # NULL avail + no facts + coverage + eqs

        bank_pl_23 = _make_primary_table(
            table_id="T_BANK_PL_23",
            pdf_page_index=130,
            printed_page_label="128",
            title="CONSOLIDATED INCOME STATEMENT",
            rows=(
                ("For the year ended 31 December (Rs. Mn)", "Group 2023"),
                ("Net interest income", "80,000"),
                ("Profit before income tax", "50,000"),
                ("Income tax expense", "(15,000)"),
                ("Profit for the year", "35,000"),
            ),
        )
        bank_bs_23 = _make_primary_table(
            table_id="T_BANK_BS_23",
            pdf_page_index=132,
            printed_page_label="130",
            title="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
            rows=(
                ("As at 31 December (Rs. Mn)", "Group 2023"),
                ("Total assets", "2,000,000"),
                ("Deposits from customers", "1,500,000"),
                ("Total liabilities", "1,800,000"),
                ("Total equity", "200,000"),
            ),
        )
        _store_synthetic_cached_doc(
            cache_root,
            report_id="COMB_2023_REPROC_FORCE",
            ticker="COMB",
            fiscal_year=2023,
            tables=(bank_pl_23, bank_bs_23),
            prose_segments=(),
            max_page=140,
        )
        rep_reproc.lifecycle_state = ReportLifecycleState.PROCESSING.value
        session.commit()

        normalize_extracted_report(
            session,
            "COMB_2023_REPROC_FORCE",
            cache_root=cache_root,
            force_renormalize=True,
        )

    rc = cli_main(
        [
            "validate",
            "--report-id",
            "COMB_2023_REPROC_FORCE",
            "--force",
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc == EXIT_OK
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["outcome"] == Stage6Outcome.PASSED_CLEAN.value
    assert cli_payload["failed_check_count"] == 0
    assert cli_payload["incomplete_check_count"] == 0
    assert cli_payload["total_open_exception_count"] == 0

    with factory() as fresh_session:
        rem_excs = list(
            fresh_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == "COMB_2023_REPROC_FORCE"
                )
            ).all()
        )
        assert [(e.exception_id, e.resolution_status) for e in rem_excs] == [
            ("EXC_REPROC_HUMAN_RESOLVED_KEEP", ExceptionResolutionStatus.RESOLVED.value)
        ]
