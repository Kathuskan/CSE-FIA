"""SQLAlchemy 2.0 relational models for CSE-FIA (T-003, ADR-002, docs/03-data/).

Implements all 10 approved tables with exact ``Decimal`` storage, zero ``FLOAT``
columns, non-destructive restatement lineage, SHA-256 deduplication, and
single-authoritative partial unique indexes portable across SQLite and PostgreSQL.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    literal,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from cse_fia.db.enums import (
    ApplicableSchema,
    ChunkIndexState,
    DefaultValueOrigin,
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    FiscalYearEndMMDD,
    GroupStatementAvailability,
    NarrativeScope,
    NarrativeSectionType,
    NormalizedUnit,
    OriginalUnit,
    ProfileItemType,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SectorSchema,
    SignRepresentation,
    StatementSection,
    ValueStatus,
)
from cse_fia.db.types import ConfidenceDecimal, ExactDecimal


def _enum_values_sql(enum_cls: type[StrEnum]) -> str:
    """Format allowed string enum literals for SQL ``IN (...)`` CheckConstraints."""
    return ", ".join(f"'{member.value}'" for member in enum_cls)


class Base(DeclarativeBase):
    """Declarative base for all CSE-FIA relational models."""


class PublicationRelease(Base):
    """Coordinates atomic visibility across SQL and Qdrant ``cse_narrative_prod``."""

    __tablename__ = "publication_release"

    release_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    release_number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    qdrant_collection_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active_prod: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    release_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("release_number >= 1", name="ck_publication_release_number_pos"),
        Index(
            "uq_publication_release_single_active_prod",
            literal(1),
            unique=True,
            sqlite_where=(is_active_prod == true()),
            postgresql_where=(is_active_prod == true()),
        ),
    )

    annual_reports: Mapped[list[AnnualReport]] = relationship(back_populates="release")
    narrative_chunks: Mapped[list[NarrativeChunk]] = relationship(back_populates="release")


class Company(Base):
    """Curated 11-company CSE registry and fiscal calendar metadata."""

    __tablename__ = "company"
    __table_args__ = (
        CheckConstraint(
            f"sector_schema IN ({_enum_values_sql(SectorSchema)})",
            name="ck_company_sector_schema",
        ),
        CheckConstraint(
            f"fiscal_year_end_mmdd IN ({_enum_values_sql(FiscalYearEndMMDD)})",
            name="ck_company_fye_mmdd",
        ),
        CheckConstraint("rollout_batch IN (1, 2)", name="ck_company_rollout_batch"),
    )

    ticker: Mapped[str] = mapped_column(String(16), primary_key=True)
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sector_schema: Mapped[str] = mapped_column(String(16), nullable=False)
    gics_sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fiscal_year_end_mmdd: Mapped[str] = mapped_column(String(5), nullable=False)
    rollout_batch: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    annual_reports: Mapped[list[AnnualReport]] = relationship(back_populates="company")
    financial_facts: Mapped[list[FinancialFact]] = relationship(back_populates="company")
    profile_items: Mapped[list[CompanyProfileItem]] = relationship(back_populates="company")


class AnnualReport(Base):
    """Tracks PDF integrity, lifecycle state, public URL, and missing-year notes."""

    __tablename__ = "annual_report"
    __table_args__ = (
        UniqueConstraint("file_sha256", name="uq_annual_report_file_sha256"),
        UniqueConstraint(
            "ticker",
            "fiscal_year",
            "report_version",
            name="uq_annual_report_ticker_year_version",
        ),
        CheckConstraint("report_version >= 1", name="ck_annual_report_version_pos"),
        CheckConstraint("fiscal_year >= 1990", name="ck_annual_report_fiscal_year_valid"),
        CheckConstraint(
            f"lifecycle_state IN ({_enum_values_sql(ReportLifecycleState)})",
            name="ck_annual_report_lifecycle_state",
        ),
        CheckConstraint(
            "is_missing_year = 1 OR (file_sha256 IS NOT NULL AND official_source_url IS NOT NULL)",
            name="ck_annual_report_non_missing_requires_sha_and_url",
        ),
        CheckConstraint(
            "is_missing_year = 0 OR missing_year_note IS NOT NULL",
            name="ck_annual_report_missing_requires_note",
        ),
        CheckConstraint(
            "group_statement_availability IS NULL OR "
            f"group_statement_availability IN ({_enum_values_sql(GroupStatementAvailability)})",
            name="ck_annual_report_group_statement_availability",
        ),
    )

    report_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ticker: Mapped[str] = mapped_column(
        String(16), ForeignKey("company.ticker", ondelete="RESTRICT"), nullable=False, index=True
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    report_publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    report_title: Mapped[str] = mapped_column(String(512), nullable=False)
    report_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    internal_pdf_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    official_source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ReportLifecycleState.STAGED.value
    )
    release_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("publication_release.release_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_missing_year: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    missing_year_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    group_statement_availability: Mapped[str | None] = mapped_column(String(24), nullable=True)
    group_statement_evidence_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    company: Mapped[Company] = relationship(back_populates="annual_reports")
    release: Mapped[PublicationRelease | None] = relationship(back_populates="annual_reports")
    financial_facts: Mapped[list[FinancialFact]] = relationship(back_populates="source_report")
    narrative_chunks: Mapped[list[NarrativeChunk]] = relationship(back_populates="report")
    profile_items: Mapped[list[CompanyProfileItem]] = relationship(back_populates="source_report")
    ingestion_exceptions: Mapped[list[IngestionException]] = relationship(back_populates="report")


class MetricDefinition(Base):
    """Canonical registry of all financial metrics and current ``formula_version``."""

    __tablename__ = "metric_definition"
    __table_args__ = (
        CheckConstraint(
            f"applicable_schema IN ({_enum_values_sql(ApplicableSchema)})",
            name="ck_metric_definition_applicable_schema",
        ),
        CheckConstraint(
            f"canonical_unit IN ({_enum_values_sql(NormalizedUnit)})",
            name="ck_metric_definition_canonical_unit",
        ),
        CheckConstraint(
            f"default_value_origin IN ({_enum_values_sql(DefaultValueOrigin)})",
            name="ck_metric_definition_default_value_origin",
        ),
    )

    metric_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    applicable_schema: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_unit: Mapped[str] = mapped_column(String(24), nullable=False)
    default_value_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    current_formula_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    formula_expression: Mapped[str | None] = mapped_column(Text, nullable=True)

    financial_facts: Mapped[list[FinancialFact]] = relationship(back_populates="metric_definition")
    glossary_tooltip: Mapped[GlossaryTooltip | None] = relationship(
        back_populates="metric_definition", uselist=False
    )


class FinancialFact(Base):
    """Immutable store of every reported, derived, or unavailable financial figure."""

    __tablename__ = "financial_fact"

    fact_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    ticker: Mapped[str] = mapped_column(
        String(16), ForeignKey("company.ticker", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_report_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("annual_report.report_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    metric_code: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("metric_definition.metric_code", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    period_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    report_publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reporting_scope: Mapped[str] = mapped_column(String(16), nullable=False)
    statement_section: Mapped[str] = mapped_column(String(24), nullable=False)

    # Exact fixed-point Decimal values (up to 6 fractional digits to preserve both
    # monetary figures in LKR/LKR_000/LKR_MN and ratios/per-share figures losslessly).
    original_value: Mapped[Decimal | None] = mapped_column(
        ExactDecimal(precision=24, scale=6), nullable=True
    )
    original_unit: Mapped[str | None] = mapped_column(String(24), nullable=True)
    original_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="LKR")
    normalized_value: Mapped[Decimal | None] = mapped_column(
        ExactDecimal(precision=24, scale=6), nullable=True
    )
    normalized_unit: Mapped[str] = mapped_column(String(24), nullable=False)
    sign_representation: Mapped[str | None] = mapped_column(String(24), nullable=True)

    value_status: Mapped[str] = mapped_column(String(16), nullable=False)
    unavailable_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    printed_page_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pdf_page_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    table_cell_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(24), nullable=False)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(
        ConfidenceDecimal(), nullable=True
    )

    is_comparative_column: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    restatement_status: Mapped[str] = mapped_column(String(24), nullable=False)
    supersedes_fact_id: Mapped[str | None] = mapped_column(
        String(96),
        ForeignKey("financial_fact.fact_id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    is_authoritative: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    formula_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    definition_variance_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("fiscal_year >= 1990", name="ck_financial_fact_fiscal_year_valid"),
        CheckConstraint(
            f"reporting_scope IN ({_enum_values_sql(ReportingScope)})",
            name="ck_financial_fact_reporting_scope",
        ),
        CheckConstraint(
            f"statement_section IN ({_enum_values_sql(StatementSection)})",
            name="ck_financial_fact_statement_section",
        ),
        CheckConstraint(
            f"original_unit IS NULL OR original_unit IN ({_enum_values_sql(OriginalUnit)})",
            name="ck_financial_fact_original_unit",
        ),
        CheckConstraint(
            f"normalized_unit IN ({_enum_values_sql(NormalizedUnit)})",
            name="ck_financial_fact_normalized_unit",
        ),
        CheckConstraint(
            "sign_representation IS NULL "
            f"OR sign_representation IN ({_enum_values_sql(SignRepresentation)})",
            name="ck_financial_fact_sign_representation",
        ),
        CheckConstraint(
            f"value_status IN ({_enum_values_sql(ValueStatus)})",
            name="ck_financial_fact_value_status",
        ),
        CheckConstraint(
            f"extraction_method IN ({_enum_values_sql(ExtractionMethod)})",
            name="ck_financial_fact_extraction_method",
        ),
        CheckConstraint(
            f"restatement_status IN ({_enum_values_sql(RestatementStatus)})",
            name="ck_financial_fact_restatement_status",
        ),
        CheckConstraint(
            "pdf_page_index IS NULL OR pdf_page_index >= 1",
            name="ck_financial_fact_pdf_page_index_1based",
        ),
        CheckConstraint(
            "value_status != 'REPORTED' OR ("
            "source_report_id IS NOT NULL "
            "AND printed_page_label IS NOT NULL "
            "AND pdf_page_index IS NOT NULL "
            "AND original_value IS NOT NULL "
            "AND original_unit IS NOT NULL "
            "AND normalized_value IS NOT NULL"
            ")",
            name="ck_financial_fact_reported_requires_provenance",
        ),
        CheckConstraint(
            "value_status != 'DERIVED' "
            "OR (formula_version IS NOT NULL AND normalized_value IS NOT NULL)",
            name="ck_financial_fact_derived_requires_formula_version",
        ),
        CheckConstraint(
            "value_status != 'UNAVAILABLE' OR ("
            "unavailable_reason IS NOT NULL AND normalized_value IS NULL"
            ")",
            name="ck_financial_fact_unavailable_requires_reason",
        ),
        CheckConstraint(
            "restatement_status != 'RESTATED' OR supersedes_fact_id IS NOT NULL",
            name="ck_financial_fact_restated_requires_supersedes",
        ),
        CheckConstraint(
            "supersedes_fact_id IS NULL OR supersedes_fact_id != fact_id",
            name="ck_financial_fact_no_self_supersede",
        ),
        Index(
            "uq_financial_fact_single_authoritative",
            "ticker",
            "fiscal_year",
            "metric_code",
            "reporting_scope",
            unique=True,
            sqlite_where=(is_authoritative == true()),
            postgresql_where=(is_authoritative == true()),
        ),
    )

    company: Mapped[Company] = relationship(back_populates="financial_facts")
    source_report: Mapped[AnnualReport] = relationship(back_populates="financial_facts")
    metric_definition: Mapped[MetricDefinition] = relationship(back_populates="financial_facts")
    superseded_fact: Mapped[FinancialFact | None] = relationship(
        remote_side="FinancialFact.fact_id", foreign_keys=[supersedes_fact_id]
    )
    derived_lineage_edges: Mapped[list[CalculationLineage]] = relationship(
        back_populates="derived_fact",
        foreign_keys="CalculationLineage.derived_fact_id",
    )
    used_in_lineage_edges: Mapped[list[CalculationLineage]] = relationship(
        back_populates="input_fact",
        foreign_keys="CalculationLineage.input_fact_id",
    )


class CalculationLineage(Base):
    """Directed graph tracing every derived ratio back to verified input facts."""

    __tablename__ = "calculation_lineage"
    __table_args__ = (
        UniqueConstraint(
            "derived_fact_id",
            "input_fact_id",
            "input_role",
            name="uq_calculation_lineage_edge",
        ),
        CheckConstraint(
            "derived_fact_id != input_fact_id",
            name="ck_calculation_lineage_no_self_loop",
        ),
    )

    lineage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    derived_fact_id: Mapped[str] = mapped_column(
        String(96),
        ForeignKey("financial_fact.fact_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    input_fact_id: Mapped[str] = mapped_column(
        String(96),
        ForeignKey("financial_fact.fact_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    input_role: Mapped[str] = mapped_column(String(64), nullable=False)
    formula_version: Mapped[str] = mapped_column(String(32), nullable=False)

    derived_fact: Mapped[FinancialFact] = relationship(
        back_populates="derived_lineage_edges", foreign_keys=[derived_fact_id]
    )
    input_fact: Mapped[FinancialFact] = relationship(
        back_populates="used_in_lineage_edges", foreign_keys=[input_fact_id]
    )


class NarrativeChunk(Base):
    """Tracks narrative passages, printed page labels, and Qdrant index state."""

    __tablename__ = "narrative_chunk"
    __table_args__ = (
        UniqueConstraint("qdrant_point_id", name="uq_narrative_chunk_qdrant_point_id"),
        CheckConstraint("pdf_page_index >= 1", name="ck_narrative_chunk_pdf_page_index_1based"),
        CheckConstraint(
            f"section_type IN ({_enum_values_sql(NarrativeSectionType)})",
            name="ck_narrative_chunk_section_type",
        ),
        CheckConstraint(
            f"reporting_scope IN ({_enum_values_sql(NarrativeScope)})",
            name="ck_narrative_chunk_reporting_scope",
        ),
        CheckConstraint(
            f"index_state IN ({_enum_values_sql(ChunkIndexState)})",
            name="ck_narrative_chunk_index_state",
        ),
    )

    chunk_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("annual_report.report_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    release_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("publication_release.release_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ticker: Mapped[str] = mapped_column(
        String(16), ForeignKey("company.ticker", ondelete="RESTRICT"), nullable=False, index=True
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False)
    section_type: Mapped[str] = mapped_column(String(24), nullable=False)
    reporting_scope: Mapped[str] = mapped_column(String(16), nullable=False)
    printed_page_label: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    qdrant_point_id: Mapped[str] = mapped_column(String(64), nullable=False)
    index_state: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ChunkIndexState.STAGED.value
    )

    report: Mapped[AnnualReport] = relationship(back_populates="narrative_chunks")
    release: Mapped[PublicationRelease | None] = relationship(back_populates="narrative_chunks")


class CompanyProfileItem(Base):
    """Layer 1 & 2 plain-English company overviews, segments, risks, and Share Info."""

    __tablename__ = "company_profile_item"
    __table_args__ = (
        CheckConstraint(
            f"item_type IN ({_enum_values_sql(ProfileItemType)})",
            name="ck_company_profile_item_type",
        ),
        CheckConstraint(
            "pdf_page_index >= 1", name="ck_company_profile_item_pdf_page_index_1based"
        ),
    )

    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    ticker: Mapped[str] = mapped_column(
        String(16), ForeignKey("company.ticker", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_report_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("annual_report.report_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    item_type: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    plain_english_content: Mapped[str] = mapped_column(Text, nullable=False)
    printed_page_label: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)

    company: Mapped[Company] = relationship(back_populates="profile_items")
    source_report: Mapped[AnnualReport] = relationship(back_populates="profile_items")


class GlossaryTooltip(Base):
    """1:1 inline beginner-friendly definition and interpretation guide per metric."""

    __tablename__ = "glossary_tooltip"

    metric_code: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("metric_definition.metric_code", ondelete="CASCADE"),
        primary_key=True,
    )
    beginner_summary: Mapped[str] = mapped_column(Text, nullable=False)
    interpretation_guide: Mapped[str] = mapped_column(Text, nullable=False)

    metric_definition: Mapped[MetricDefinition] = relationship(back_populates="glossary_tooltip")


class IngestionException(Base):
    """Audit log of scanned pages, equation failures, and ambiguous tables."""

    __tablename__ = "ingestion_exception"
    __table_args__ = (
        CheckConstraint(
            "pdf_page_index IS NULL OR pdf_page_index >= 1",
            name="ck_ingestion_exception_pdf_page_index_1based",
        ),
        CheckConstraint(
            f"exception_type IN ({_enum_values_sql(ExceptionType)})",
            name="ck_ingestion_exception_type",
        ),
        CheckConstraint(
            f"resolution_status IN ({_enum_values_sql(ExceptionResolutionStatus)})",
            name="ck_ingestion_exception_resolution_status",
        ),
    )

    exception_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("annual_report.report_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pdf_page_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exception_type: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ExceptionResolutionStatus.OPEN.value
    )

    report: Mapped[AnnualReport] = relationship(back_populates="ingestion_exceptions")
