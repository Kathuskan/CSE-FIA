"""Unit and constraint tests for CSE-FIA relational DB schema (T-003, ADR-002).

Verifies:
  1. All 10 approved tables exist and compile cleanly on SQLite and PostgreSQL.
  2. Zero ``FLOAT`` / ``REAL`` / ``DOUBLE`` columns anywhere in the schema.
  3. ``ExactDecimal`` round-trips exact ``Decimal`` precision, quantizes with
     ``ROUND_HALF_UP``, and rejects binary ``float``, ``bool``, and non-finite values.
  4. ``UNIQUE(file_sha256)`` and ``UNIQUE(ticker, fiscal_year, report_version)`` on
     ``ANNUAL_REPORT``.
  5. Single-active partial unique index on ``PUBLICATION_RELEASE``.
  6. Single-authoritative partial unique index on ``FINANCIAL_FACT`` and
     non-destructive restatement chain (``ORIGINAL`` -> ``RESTATED`` via
     ``supersedes_fact_id``).
  7. Provenance, formula-version, and unavailable-reason ``CHECK`` constraints on
     ``FINANCIAL_FACT``, plus ``CALCULATION_LINEAGE``, ``NARRATIVE_CHUNK``,
     ``COMPANY_PROFILE_ITEM``, ``GLOSSARY_TOOLTIP``, and ``INGESTION_EXCEPTION``.
  8. ``create_readonly_engine`` and ``create_readonly_session_factory`` allow
     reads while blocking ORM flushes, raw SQL writes, and missing DB files.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_mock_engine, select, text
from sqlalchemy.dialects.sqlite.base import SQLiteDialect
from sqlalchemy.exc import IntegrityError, OperationalError, StatementError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

from cse_fia.db import (
    AnnualReport,
    ApplicableSchema,
    Base,
    CalculationLineage,
    ChunkIndexState,
    Company,
    CompanyProfileItem,
    DefaultValueOrigin,
    ExactDecimal,
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    FinancialFact,
    FiscalYearEndMMDD,
    GlossaryTooltip,
    IngestionException,
    MetricDefinition,
    NarrativeChunk,
    NarrativeScope,
    NarrativeSectionType,
    NormalizedUnit,
    OriginalUnit,
    ProfileItemType,
    PublicationRelease,
    ReadOnlySessionError,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SectorSchema,
    SignRepresentation,
    StatementSection,
    ValueStatus,
    create_readonly_engine,
    create_readonly_session_factory,
    create_write_engine,
    create_write_session_factory,
    init_db,
)

EXPECTED_TABLES = {
    "publication_release",
    "company",
    "annual_report",
    "metric_definition",
    "financial_fact",
    "calculation_lineage",
    "narrative_chunk",
    "company_profile_item",
    "glossary_tooltip",
    "ingestion_exception",
}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_cse_fia.db"


@pytest.fixture
def write_session_factory(db_path: Path) -> sessionmaker[Session]:
    engine = create_write_engine(f"sqlite:///{db_path}")
    init_db(engine)
    return create_write_session_factory(engine)


def _seed_base_entities(session: Session) -> None:
    company = Company(
        ticker="COMB",
        legal_name="Commercial Bank of Ceylon PLC",
        sector_schema=SectorSchema.BANK.value,
        gics_sector="Banks",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31.value,
        rollout_batch=1,
        is_active=True,
    )
    report_2023 = AnnualReport(
        report_id="COMB_AR_2023_V1",
        ticker="COMB",
        fiscal_year=2023,
        period_end_date=date(2023, 12, 31),
        report_publication_date=date(2024, 3, 5),
        report_title="Commercial Bank of Ceylon PLC Annual Report 2023",
        report_version=1,
        official_source_url="https://www.combank.lk/ar2023.pdf",
        file_sha256="a" * 64,
        lifecycle_state=ReportLifecycleState.VERIFIED.value,
    )
    report_2024 = AnnualReport(
        report_id="COMB_AR_2024_V1",
        ticker="COMB",
        fiscal_year=2024,
        period_end_date=date(2024, 12, 31),
        report_publication_date=date(2025, 3, 7),
        report_title="Commercial Bank of Ceylon PLC Annual Report 2024",
        report_version=1,
        official_source_url="https://www.combank.lk/ar2024.pdf",
        file_sha256="b" * 64,
        lifecycle_state=ReportLifecycleState.VERIFIED.value,
    )
    metric_nim = MetricDefinition(
        metric_code="BANK_NIM",
        display_name="Net Interest Margin",
        applicable_schema=ApplicableSchema.BANK.value,
        canonical_unit=NormalizedUnit.PERCENT.value,
        default_value_origin=DefaultValueOrigin.REPORTED.value,
        current_formula_version="bank_nim_v1.0",
        formula_expression="NII / Avg_IEA * 100",
    )
    metric_nii = MetricDefinition(
        metric_code="BANK_NII",
        display_name="Net Interest Income",
        applicable_schema=ApplicableSchema.BANK.value,
        canonical_unit=NormalizedUnit.LKR_MN.value,
        default_value_origin=DefaultValueOrigin.REPORTED.value,
    )
    session.add_all([company, report_2023, report_2024, metric_nim, metric_nii])
    session.commit()


def test_all_10_tables_registered_and_zero_float_columns() -> None:
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES

    forbidden_tokens = ("FLOAT", "REAL", "DOUBLE")
    pg_dialect = create_mock_engine("postgresql+psycopg://", executor=lambda *_: None).dialect
    dialects = (SQLiteDialect(), pg_dialect)
    for dialect in dialects:
        for table in Base.metadata.sorted_tables:
            ddl = str(CreateTable(table).compile(dialect=dialect)).upper()
            for token in forbidden_tokens:
                assert token not in ddl, f"Forbidden {token} found in {table.name} DDL:\n{ddl}"
            for index in table.indexes:
                idx_ddl = str(CreateIndex(index).compile(dialect=dialect))
                assert idx_ddl


def test_exact_decimal_precision_and_float_rejection(
    write_session_factory: sessionmaker[Session],
) -> None:
    with write_session_factory() as session:
        _seed_base_entities(session)
        fact = FinancialFact(
            fact_id="FF_COMB_2024_NII_GRP_V1",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NII",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.INCOME_STMT.value,
            original_value=Decimal("118452345.67895"),
            original_unit=OriginalUnit.LKR_000.value,
            normalized_value=Decimal("118452.345679"),
            normalized_unit=NormalizedUnit.LKR_MN.value,
            sign_representation=SignRepresentation.POSITIVE.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="295",
            pdf_page_index=299,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            extraction_confidence=Decimal("0.98765"),
            is_comparative_column=False,
            restatement_status=RestatementStatus.ORIGINAL.value,
            is_authoritative=True,
        )
        session.add(fact)
        session.commit()

    with write_session_factory() as session:
        loaded = session.get(FinancialFact, "FF_COMB_2024_NII_GRP_V1")
        assert loaded is not None
        assert isinstance(loaded.original_value, Decimal)
        assert isinstance(loaded.normalized_value, Decimal)
        assert isinstance(loaded.extraction_confidence, Decimal)
        assert loaded.original_value == Decimal("118452345.678950")
        assert loaded.normalized_value == Decimal("118452.345679")
        # ROUND_HALF_UP from 0.98765 -> 0.9877
        assert loaded.extraction_confidence == Decimal("0.9877")

        # Verify raw SQLite storage is canonical string, never IEEE-754 float
        raw_typeof = session.execute(
            text(
                "SELECT typeof(normalized_value), normalized_value "
                "FROM financial_fact WHERE fact_id = 'FF_COMB_2024_NII_GRP_V1'"
            )
        ).one()
        assert raw_typeof[0] == "text"
        assert raw_typeof[1] == "118452.345679"

    # Reject Python float at bind time
    with write_session_factory() as session:
        sneaky_float: Any = 4.12
        bad_fact = FinancialFact(
            fact_id="FF_BAD_FLOAT",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NIM",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.RATIOS.value,
            original_value=sneaky_float,
            original_unit=OriginalUnit.PERCENT.value,
            normalized_value=Decimal("4.120000"),
            normalized_unit=NormalizedUnit.PERCENT.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="18",
            pdf_page_index=22,
            extraction_method=ExtractionMethod.DOCLING.value,
            restatement_status=RestatementStatus.ORIGINAL.value,
        )
        session.add(bad_fact)
        with pytest.raises(StatementError, match="Float values are forbidden"):
            session.commit()


def test_exact_decimal_validator_edge_cases() -> None:
    col_type = ExactDecimal(precision=10, scale=4)
    dialect = SQLiteDialect()
    assert col_type.process_bind_param(Decimal("-0.0000"), dialect) == "0.0000"
    assert col_type.process_bind_param(125, dialect) == "125.0000"
    assert col_type.process_bind_param("-1250.5", dialect) == "-1250.5000"
    with pytest.raises(TypeError, match="Boolean"):
        col_type.process_bind_param(True, dialect)
    with pytest.raises(ValueError, match="Non-finite"):
        col_type.process_bind_param(Decimal("NaN"), dialect)
    with pytest.raises(ValueError, match="exceeds precision"):
        col_type.process_bind_param(Decimal("1234567.0000"), dialect)
    with pytest.raises(ValueError, match="Invalid precision/scale"):
        ExactDecimal(precision=4, scale=4)


def test_annual_report_sha256_and_version_uniqueness(
    write_session_factory: sessionmaker[Session],
) -> None:
    with write_session_factory() as session:
        _seed_base_entities(session)
        dup_sha = AnnualReport(
            report_id="COMB_AR_2025_DUP_SHA",
            ticker="COMB",
            fiscal_year=2025,
            period_end_date=date(2025, 12, 31),
            report_title="Duplicate SHA Report",
            report_version=1,
            official_source_url="https://www.combank.lk/ar2025.pdf",
            file_sha256="a" * 64,  # collides with COMB_AR_2023_V1
            lifecycle_state=ReportLifecycleState.STAGED.value,
        )
        session.add(dup_sha)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        dup_ver = AnnualReport(
            report_id="COMB_AR_2024_DUP_VER",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            report_title="Duplicate Version Report",
            report_version=1,  # collides with (COMB, 2024, 1)
            official_source_url="https://www.combank.lk/ar2024_v2.pdf",
            file_sha256="c" * 64,
            lifecycle_state=ReportLifecycleState.STAGED.value,
        )
        session.add(dup_ver)
        with pytest.raises(IntegrityError):
            session.commit()


def test_single_active_publication_release_partial_index(
    write_session_factory: sessionmaker[Session],
) -> None:
    now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    with write_session_factory() as session:
        rel1 = PublicationRelease(
            release_id="REL_001",
            release_number=1,
            published_at=now,
            qdrant_collection_name="cse_narrative_prod",
            is_active_prod=True,
        )
        rel2_inactive = PublicationRelease(
            release_id="REL_002",
            release_number=2,
            published_at=now,
            qdrant_collection_name="cse_narrative_prod",
            is_active_prod=False,
        )
        session.add_all([rel1, rel2_inactive])
        session.commit()

        rel3_second_active = PublicationRelease(
            release_id="REL_003",
            release_number=3,
            published_at=now,
            qdrant_collection_name="cse_narrative_prod",
            is_active_prod=True,
        )
        session.add(rel3_second_active)
        with pytest.raises(IntegrityError):
            session.commit()


def test_single_authoritative_fact_and_non_destructive_restatement(
    write_session_factory: sessionmaker[Session],
) -> None:
    with write_session_factory() as session:
        _seed_base_entities(session)
        orig_2023 = FinancialFact(
            fact_id="FF_COMB_2023_NII_ORIG",
            ticker="COMB",
            source_report_id="COMB_AR_2023_V1",
            metric_code="BANK_NII",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.INCOME_STMT.value,
            original_value=Decimal("86400.0000"),
            original_unit=OriginalUnit.LKR_MN.value,
            normalized_value=Decimal("86400.0000"),
            normalized_unit=NormalizedUnit.LKR_MN.value,
            sign_representation=SignRepresentation.POSITIVE.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="267",
            pdf_page_index=271,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            is_comparative_column=False,
            restatement_status=RestatementStatus.ORIGINAL.value,
            is_authoritative=True,
        )
        session.add(orig_2023)
        session.commit()

        # Inserting a second authoritative row for the same (ticker, fy, metric, scope) must fail
        conflicting_auth = FinancialFact(
            fact_id="FF_COMB_2023_NII_CONFLICT",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NII",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.INCOME_STMT.value,
            original_value=Decimal("85900.0000"),
            original_unit=OriginalUnit.LKR_MN.value,
            normalized_value=Decimal("85900.0000"),
            normalized_unit=NormalizedUnit.LKR_MN.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="295",
            pdf_page_index=299,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED.value,
            supersedes_fact_id="FF_COMB_2023_NII_ORIG",
            is_authoritative=True,
        )
        session.add(conflicting_auth)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Non-destructive restatement: flip original is_authoritative=False, keep original intact
        orig_row = session.get(FinancialFact, "FF_COMB_2023_NII_ORIG")
        assert orig_row is not None
        orig_row.is_authoritative = False
        session.flush()

        restated_2023 = FinancialFact(
            fact_id="FF_COMB_2023_NII_RESTATED",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NII",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.INCOME_STMT.value,
            original_value=Decimal("85900.0000"),
            original_unit=OriginalUnit.LKR_MN.value,
            normalized_value=Decimal("85900.0000"),
            normalized_unit=NormalizedUnit.LKR_MN.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="295",
            pdf_page_index=299,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            is_comparative_column=True,
            restatement_status=RestatementStatus.RESTATED.value,
            supersedes_fact_id="FF_COMB_2023_NII_ORIG",
            is_authoritative=True,
        )
        session.add(restated_2023)
        session.commit()

        all_rows = session.scalars(
            select(FinancialFact).where(
                FinancialFact.ticker == "COMB",
                FinancialFact.fiscal_year == 2023,
                FinancialFact.metric_code == "BANK_NII",
            )
        ).all()
        assert len(all_rows) == 2
        auth_row = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "COMB",
                FinancialFact.fiscal_year == 2023,
                FinancialFact.metric_code == "BANK_NII",
                FinancialFact.is_authoritative.is_(True),
            )
        )
        assert auth_row is not None
        assert auth_row.fact_id == "FF_COMB_2023_NII_RESTATED"
        assert auth_row.superseded_fact is not None
        assert auth_row.superseded_fact.normalized_value == Decimal("86400.0000")


def test_provenance_lineage_and_supporting_tables(
    write_session_factory: sessionmaker[Session],
) -> None:
    with write_session_factory() as session:
        _seed_base_entities(session)

        # REPORTED without printed_page_label must fail CHECK constraint
        missing_prov = FinancialFact(
            fact_id="FF_MISSING_PROV",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NIM",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.RATIOS.value,
            original_value=Decimal("4.12"),
            original_unit=OriginalUnit.PERCENT.value,
            normalized_value=Decimal("4.12"),
            normalized_unit=NormalizedUnit.PERCENT.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label=None,
            pdf_page_index=22,
            extraction_method=ExtractionMethod.DOCLING.value,
            restatement_status=RestatementStatus.ORIGINAL.value,
        )
        session.add(missing_prov)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # UNAVAILABLE without unavailable_reason must fail CHECK constraint
        bad_unavail = FinancialFact(
            fact_id="FF_BAD_UNAVAIL",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NIM",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.RATIOS.value,
            normalized_unit=NormalizedUnit.PERCENT.value,
            value_status=ValueStatus.UNAVAILABLE.value,
            unavailable_reason=None,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            restatement_status=RestatementStatus.NOT_APPLICABLE.value,
        )
        session.add(bad_unavail)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Valid REPORTED input + DERIVED output + CalculationLineage + remaining tables
        nii_fact = FinancialFact(
            fact_id="FF_COMB_2024_NII",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NII",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.INCOME_STMT.value,
            original_value=Decimal("118000.00"),
            original_unit=OriginalUnit.LKR_MN.value,
            normalized_value=Decimal("118000.00"),
            normalized_unit=NormalizedUnit.LKR_MN.value,
            value_status=ValueStatus.REPORTED.value,
            printed_page_label="295",
            pdf_page_index=299,
            extraction_method=ExtractionMethod.MANUAL_VERIFIED.value,
            restatement_status=RestatementStatus.ORIGINAL.value,
        )
        nim_derived = FinancialFact(
            fact_id="FF_COMB_2024_NIM_DERIVED",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            metric_code="BANK_NIM",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            reporting_scope=ReportingScope.GROUP.value,
            statement_section=StatementSection.RATIOS.value,
            normalized_value=Decimal("4.250000"),
            normalized_unit=NormalizedUnit.PERCENT.value,
            value_status=ValueStatus.DERIVED.value,
            extraction_method=ExtractionMethod.PYTHON_CALC.value,
            restatement_status=RestatementStatus.ORIGINAL.value,
            formula_version="bank_nim_v1.0",
        )
        lineage = CalculationLineage(
            lineage_id="LIN_COMB_2024_NIM_NII",
            derived_fact_id="FF_COMB_2024_NIM_DERIVED",
            input_fact_id="FF_COMB_2024_NII",
            input_role="numerator_nii",
            formula_version="bank_nim_v1.0",
        )
        chunk = NarrativeChunk(
            chunk_id="CHK_COMB_2024_001",
            report_id="COMB_AR_2024_V1",
            ticker="COMB",
            fiscal_year=2024,
            section_type=NarrativeSectionType.RISK.value,
            reporting_scope=NarrativeScope.GROUP.value,
            printed_page_label="182",
            pdf_page_index=186,
            chunk_text="Credit risk management remains anchored on SLFRS 9 staging.",
            qdrant_point_id="550e8400-e29b-41d4-a716-446655440000",
            index_state=ChunkIndexState.STAGED.value,
        )
        profile_item = CompanyProfileItem(
            item_id="CPI_COMB_2024_OVW",
            ticker="COMB",
            source_report_id="COMB_AR_2024_V1",
            item_type=ProfileItemType.OVERVIEW.value,
            title="What Commercial Bank Does",
            plain_english_content="Sri Lanka's largest private commercial bank.",
            printed_page_label="4",
            pdf_page_index=8,
        )
        tooltip = GlossaryTooltip(
            metric_code="BANK_NIM",
            beginner_summary="Measures the interest spread earned on loans vs. paid on deposits.",
            interpretation_guide=(
                "Higher NIM generally indicates stronger core lending profitability."
            ),
        )
        ing_exc = IngestionException(
            exception_id="EXC_COMB_2024_P001",
            report_id="COMB_AR_2024_V1",
            pdf_page_index=1,
            exception_type=ExceptionType.SCANNED_PAGE.value,
            details="Cover artwork page has <50 characters.",
            resolution_status=ExceptionResolutionStatus.RESOLVED.value,
        )
        session.add_all([nii_fact, nim_derived, lineage, chunk, profile_item, tooltip, ing_exc])
        session.commit()

        loaded_derived = session.get(FinancialFact, "FF_COMB_2024_NIM_DERIVED")
        assert loaded_derived is not None
        assert len(loaded_derived.derived_lineage_edges) == 1
        assert loaded_derived.derived_lineage_edges[0].input_fact.fact_id == "FF_COMB_2024_NII"


def test_readonly_session_factory_enforces_read_only(
    db_path: Path, write_session_factory: sessionmaker[Session]
) -> None:
    with write_session_factory() as write_session:
        _seed_base_entities(write_session)

    ro_engine = create_readonly_engine(f"sqlite:///{db_path}")
    ro_factory = create_readonly_session_factory(ro_engine)

    with ro_factory() as ro_session:
        company = ro_session.get(Company, "COMB")
        assert company is not None
        assert company.legal_name == "Commercial Bank of Ceylon PLC"

        # 1. ORM mutation blocked by before_flush guard
        ro_session.add(
            Company(
                ticker="HNB",
                legal_name="Hatton National Bank PLC",
                sector_schema=SectorSchema.BANK.value,
                fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31.value,
                rollout_batch=1,
            )
        )
        with pytest.raises(ReadOnlySessionError):
            ro_session.commit()
        ro_session.rollback()

        # 2. Raw SQL write blocked by SQLite mode=ro + PRAGMA query_only=ON
        with pytest.raises(OperationalError):
            ro_session.execute(
                text(
                    "INSERT INTO company (ticker, legal_name, sector_schema, "
                    "fiscal_year_end_mmdd, rollout_batch, is_active) "
                    "VALUES ('HNB', 'Hatton National Bank PLC', 'BANK', '12-31', 1, 1)"
                )
            )

    # 3. Missing SQLite file raises FileNotFoundError instead of silently creating an empty DB
    missing_path = db_path.parent / "non_existent.db"
    with pytest.raises(FileNotFoundError):
        create_readonly_engine(f"sqlite:///{missing_path}")
    assert not missing_path.exists()


def test_annual_report_group_statement_availability_check_and_legacy_sqlite_migration(
    tmp_path: Path,
) -> None:
    """Verify PO-DEC-15 column CHECK constraints on fresh and pre-existing legacy SQLite DBs."""
    import sqlite3

    from sqlalchemy import text

    from cse_fia.db import GroupStatementAvailability

    # 1. Pre-existing legacy SQLite database created WITHOUT group_statement_availability
    #    or group_statement_evidence_json columns, containing an existing AnnualReport row.
    legacy_db_path = tmp_path / "legacy_pre_po_dec_15.db"
    raw_conn = sqlite3.connect(legacy_db_path)
    try:
        raw_conn.execute(
            """
            CREATE TABLE company (
                ticker VARCHAR(16) PRIMARY KEY,
                legal_name VARCHAR(255) NOT NULL,
                sector_schema VARCHAR(16) NOT NULL,
                gics_sector VARCHAR(128),
                fiscal_year_end_mmdd VARCHAR(5) NOT NULL,
                rollout_batch INTEGER NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 0
            )
            """
        )
        raw_conn.execute(
            """
            CREATE TABLE annual_report (
                report_id VARCHAR(64) PRIMARY KEY,
                ticker VARCHAR(16) NOT NULL,
                fiscal_year INTEGER NOT NULL,
                period_end_date DATE NOT NULL,
                report_publication_date DATE,
                report_title VARCHAR(512) NOT NULL,
                report_version INTEGER NOT NULL DEFAULT 1,
                internal_pdf_path VARCHAR(512),
                official_source_url VARCHAR(1024),
                file_sha256 VARCHAR(64),
                lifecycle_state VARCHAR(32) NOT NULL DEFAULT 'STAGED',
                release_id VARCHAR(64),
                is_missing_year BOOLEAN NOT NULL DEFAULT 0,
                missing_year_note TEXT
            )
            """
        )
        raw_conn.execute(
            """
            INSERT INTO company (
                ticker, legal_name, sector_schema, fiscal_year_end_mmdd, rollout_batch
            ) VALUES ('ACL', 'ACL Cables PLC', 'CORPORATE', '03-31', 1)
            """
        )
        raw_conn.execute(
            """
            INSERT INTO annual_report (
                report_id, ticker, fiscal_year, period_end_date, report_title,
                report_version, official_source_url, file_sha256, lifecycle_state, is_missing_year
            ) VALUES (
                'ACL_AR_2024_LEGACY', 'ACL', 2024, '2024-03-31', 'ACL Legacy Report',
                1, 'https://cdn.cse.lk/acl_legacy.pdf', 'abc123', 'EXTRACTED', 0
            )
            """
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    engine = create_write_engine(f"sqlite:///{legacy_db_path}")
    # Run init_db twice to verify idempotency on an existing database
    init_db(engine)
    init_db(engine)

    factory = create_write_session_factory(engine)
    with factory() as session:
        legacy_rep = session.get(AnnualReport, "ACL_AR_2024_LEGACY")
        assert legacy_rep is not None
        # Existing row preserved with NULL values (PO-DEC-16 fail-closed baseline)
        assert legacy_rep.group_statement_availability is None
        assert legacy_rep.group_statement_evidence_json is None

        # Valid enum values succeed
        for valid_val in (
            GroupStatementAvailability.DETECTED.value,
            GroupStatementAvailability.NOT_DETECTED.value,
            GroupStatementAvailability.INDETERMINATE.value,
            None,
        ):
            legacy_rep.group_statement_availability = valid_val
            session.commit()

        # Invalid enum value is rejected by DB-level CHECK constraint on migrated legacy table!
        legacy_rep.group_statement_availability = "INVALID_STATE"
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Verify 1-based pdf_page_index CHECK constraint rejects 0
        session.add(
            IngestionException(
                exception_id="EXC_ZERO_PAGE_TEST",
                report_id="ACL_AR_2024_LEGACY",
                pdf_page_index=0,
                exception_type=ExceptionType.PARSER_ERROR.value,
                details="Zero page index must fail 1-based constraint.",
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    with engine.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(annual_report)")).fetchall()}
        assert "group_statement_availability" in cols
        assert "group_statement_evidence_json" in cols


def test_fresh_db_annual_report_group_statement_availability_check_constraint(
    write_session_factory: sessionmaker[Session],
) -> None:
    """Verify table-level CHECK constraint on fresh ORM-created annual_report table (PO-DEC-15)."""
    from cse_fia.db import GroupStatementAvailability

    with write_session_factory() as session:
        _seed_base_entities(session)
        rep = session.get(AnnualReport, "COMB_AR_2024_V1")
        assert rep is not None
        assert rep.group_statement_availability is None

        for valid_val in (
            GroupStatementAvailability.DETECTED.value,
            GroupStatementAvailability.NOT_DETECTED.value,
            GroupStatementAvailability.INDETERMINATE.value,
            None,
        ):
            rep.group_statement_availability = valid_val
            session.commit()

        rep.group_statement_availability = "BOGUS_AVAILABILITY"
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
