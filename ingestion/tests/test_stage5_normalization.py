"""Comprehensive unit, regression, and CLI tests for T-007 Stage 5 normalization & restatements.

Covers all approved T-007 requirements and Product Owner decisions:
  * DI-001 & DI-006: Multi-row header flattening (`Group | Company` and reversed
    `Bank | Group`), quarterly exclusion, and fail-closed ambiguous scope headers.
  * DI-002: Lossless `decimal.Decimal` scaling across all CSE unit variants
    (`Rs. '000`, `Rs 000`, `In Rs.'000s`, curly-quote `LKR '000`, `Rs.million`, prose
    `(all amounts in Sri Lanka Rupees thousands)`, per-share row overrides, `%`, `x`),
    facing-spread primary-statement unit inheritance, and strict float rejection.
  * DI-003 & G.2 (DEC-010): Verbatim accounting sign preservation (`(x)` -> negative
    `Decimal` with `NEGATIVE_PARENTHESES`; positive stays positive; empty != zero).
  * DI-004, G.1 (DEC-009) & G.4 (DEC-012): Non-destructive restatement chains
    (`2023 -> 2024 -> 2025`), two-mode authority promotion (immediate for unpublished
    superseded reports; deferred `is_authoritative=False` when superseded report is
    `PUBLISHED`), and `0.5 LKR_MN` cross-scale display-rounding tolerance (disabled
    when explicitly marked `Restated` / `Reclassified`).
  * DI-005: `12-31` vs `03-31` split-year (`2024/25 -> 2025`) period resolution.
  * DI-007: Dual page provenance (`printed_page_label` + 1-based `pdf_page_index`)
    and fail-closed rejection of `Ambiguous` printed page labels.
  * DI-008 & T-006 Finding M-01: Collapsed multi-number cells (`"5,394,658 7,261,728"`
    and `"7,633,711 43,653,798"`) create `OPEN` `INGESTION_EXCEPTION` records with
    raw text and page provenance and NEVER emit guessed `FINANCIAL_FACT` rows.
  * DI-009 & G.3 (DEC-011): 30 `REPORTED` vs 10 `DERIVED` catalog boundary, OCI vs
    Profit-or-Loss attributable guard, legacy NPL exclusion, `definition_variance_note`
    extraction, and single-line-only multi-component totals (`CORP_TOTAL_DEBT`,
    `BANK_CASA_DEPOSITS`, `CORP_CAPEX`).
  * CLI `normalize` & `normalize-pending` subcommands and idempotent `--force` re-runs.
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
    FiscalYearEndMMDD,
    IngestionException,
    NormalizedUnit,
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SectorSchema,
    SignRepresentation,
    StatementSection,
    ValueStatus,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia.seeds import seed_reference_data
from cse_fia_ingestion import (
    DERIVED_METRIC_CODES,
    CellParseStatus,
    ColumnRole,
    DocumentPageMap,
    ExtractionConfigSpec,
    PageLabelEntry,
    PageLabelKind,
    PageLabelSource,
    PageMappingIssue,
    PageMappingIssueType,
    ParsedDocumentArtifact,
    ParsedDocumentCache,
    ParsedPageSummary,
    ProseSegmentArtifact,
    ResolvedTableArtifact,
    Stage5Outcome,
    UnitCompatibilityError,
    UnitResolutionStatus,
    applicable_reported_metrics_for_sector,
    are_values_within_comparative_parity,
    build_runtime_cache_metadata,
    detect_monetary_or_metric_unit,
    flatten_table_headers,
    has_multiple_numeric_values,
    match_row_to_metrics,
    normalize_extracted_report,
    normalize_pending_reports_sequentially,
    parse_accounting_cell,
    scale_to_canonical_unit,
)
from cse_fia_ingestion.cli import EXIT_OK
from cse_fia_ingestion.cli import main as cli_main


def _sha256_for_tag(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _make_table(
    *,
    table_id: str,
    pdf_page_index: int,
    printed_page_label: str | None,
    display_page_label: str | None = None,
    title: str | None,
    rows: list[list[str]],
    extraction_method: str = ExtractionMethod.DOCLING.value,
    confidence: Decimal = Decimal("0.9600"),
    is_ambiguous: bool = False,
) -> ResolvedTableArtifact:
    disp = (
        display_page_label
        if display_page_label is not None
        else (printed_page_label if printed_page_label is not None else "Unnumbered")
    )
    row_tuples = tuple(tuple(cell for cell in r) for r in rows)
    num_cols = max((len(r) for r in row_tuples), default=0)
    return ResolvedTableArtifact(
        table_id=table_id,
        pdf_page_index=pdf_page_index,
        printed_page_label=printed_page_label,
        display_page_label=disp,
        table_index_on_page=0,
        title=title,
        extraction_method=extraction_method,
        confidence=confidence,
        is_financial_candidate=True,
        fallback_triggered=(extraction_method == ExtractionMethod.PDFPLUMBER.value),
        fallback_reason=None,
        is_ambiguous=is_ambiguous,
        issues=("LOW_CONFIDENCE",) if is_ambiguous else (),
        num_rows=len(row_tuples),
        num_cols=num_cols,
        rows=row_tuples,
    )


def _stage_report_and_cache(
    session: Session,
    cache_root: Path,
    *,
    report_id: str,
    ticker: str,
    fiscal_year: int,
    period_end_date: date,
    tables: list[ResolvedTableArtifact],
    prose_by_page: dict[int, str] | None = None,
    page_issues: list[PageMappingIssue] | None = None,
    report_version: int = 1,
    lifecycle_state: ReportLifecycleState = ReportLifecycleState.PROCESSING,
) -> AnnualReport:
    file_sha = _sha256_for_tag(f"{report_id}|v{report_version}")
    report = AnnualReport(
        report_id=report_id,
        ticker=ticker,
        fiscal_year=fiscal_year,
        period_end_date=period_end_date,
        report_publication_date=date(fiscal_year, 5, 30),
        report_title=f"{ticker} Annual Report {fiscal_year}",
        report_version=report_version,
        internal_pdf_path=f"data/raw/{report_id}.pdf",
        official_source_url=f"https://cdn.cse.lk/{report_id}.pdf",
        file_sha256=file_sha,
        lifecycle_state=lifecycle_state.value,
        is_missing_year=False,
    )
    session.add(report)
    session.flush()

    prose_map = prose_by_page or {}
    all_page_nums = sorted(
        {t.pdf_page_index for t in tables}
        | set(prose_map.keys())
        | ({i.pdf_page_index for i in page_issues} if page_issues else set())
        | {1}
    )
    max_page = max(all_page_nums)

    page_label_by_idx: dict[int, tuple[str | None, str]] = {}
    for tbl in tables:
        page_label_by_idx[tbl.pdf_page_index] = (tbl.printed_page_label, tbl.display_page_label)

    entries: list[PageLabelEntry] = []
    summaries: list[ParsedPageSummary] = []
    prose_segments: list[ProseSegmentArtifact] = []

    for p_idx in range(1, max_page + 1):
        printed, disp = page_label_by_idx.get(p_idx, (str(p_idx), str(p_idx)))
        kind = (
            PageLabelKind.AMBIGUOUS
            if disp == "Ambiguous"
            else (PageLabelKind.UNNUMBERED if printed is None else PageLabelKind.ARABIC)
        )
        entries.append(
            PageLabelEntry(
                pdf_page_index=p_idx,
                printed_page_label=printed,
                display_page_label=disp,
                label_kind=kind,
                label_source=PageLabelSource.HEADER_FOOTER,
                numeric_value=int(printed) if printed and printed.isdigit() else None,
            )
        )
        p_txt = prose_map.get(p_idx, "")
        if p_txt:
            prose_segments.append(
                ProseSegmentArtifact(
                    segment_id=f"SEG_{p_idx}_0",
                    pdf_page_index=p_idx,
                    printed_page_label=printed,
                    display_page_label=disp,
                    segment_type="section_header",
                    text=p_txt,
                    source_engine="docling",
                )
            )
        summaries.append(
            ParsedPageSummary(
                pdf_page_index=p_idx,
                printed_page_label=printed,
                display_page_label=disp,
                label_kind=kind.value,
                prose_char_count=len(p_txt),
                table_count=sum(1 for t in tables if t.pdf_page_index == p_idx),
                was_ocr_targeted=False,
                ocr_engine_used=None,
            )
        )

    page_map = DocumentPageMap(
        page_count=max_page,
        entries=tuple(entries),
        issues=tuple(page_issues or ()),
    )
    artifact = ParsedDocumentArtifact(
        report_id=report_id,
        ticker=ticker,
        fiscal_year=fiscal_year,
        file_sha256=file_sha,
        page_count=max_page,
        extracted_page_range=(1, max_page),
        page_map=page_map,
        pages=tuple(summaries),
        prose_segments=tuple(prose_segments),
        tables=tuple(tables),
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
    cache = ParsedDocumentCache(cache_root=cache_root)
    cache.store(artifact, build_runtime_cache_metadata(cfg))
    session.commit()
    return report


@pytest.fixture()
def seeded_db(tmp_path: Path) -> tuple[str, sessionmaker[Session]]:
    db_path = tmp_path / "t007_test.db"
    db_url = f"sqlite:///{db_path}"
    engine = create_write_engine(db_url)
    init_db(engine)
    factory = create_write_session_factory(engine)
    with factory() as session:
        seed_reference_data(session)
        session.commit()
    return (db_url, factory)


# =============================================================================
# 1. Unit Tests: Cell Normalizer, Exact Decimal Scaling, Signs & M-01 Guard
# =============================================================================


def test_di003_and_g2_verbatim_accounting_sign_parsing() -> None:
    p_paren = parse_accounting_cell("(266,993)")
    assert p_paren.status == CellParseStatus.PARSED
    assert p_paren.original_value == Decimal("-266993")
    assert p_paren.sign_representation == SignRepresentation.NEGATIVE_PARENTHESES

    p_minus_pct = parse_accounting_cell("-14.45%")
    assert p_minus_pct.status == CellParseStatus.PARSED
    assert p_minus_pct.original_value == Decimal("-14.45")
    assert p_minus_pct.sign_representation == SignRepresentation.NEGATIVE_MINUS
    assert p_minus_pct.inline_unit_hint == OriginalUnit.PERCENT
    assert p_minus_pct.decimal_places == 2

    p_pos = parse_accounting_cell("37,486,900")
    assert p_pos.status == CellParseStatus.PARSED
    assert p_pos.original_value == Decimal("37486900")
    assert p_pos.sign_representation == SignRepresentation.POSITIVE

    for zero_tok in ("-", "\u2013", "\u2014", "nil", "0", "(0.00)"):
        p_zero = parse_accounting_cell(zero_tok)
        assert p_zero.status == CellParseStatus.PARSED
        assert p_zero.original_value is not None and p_zero.original_value.is_zero()
        assert p_zero.sign_representation == SignRepresentation.ZERO

    for empty_tok in ("", "   ", "N/A", "n.a.", "Not Applicable"):
        p_empty = parse_accounting_cell(empty_tok)
        assert p_empty.status == CellParseStatus.EMPTY_OR_NA
        assert p_empty.original_value is None


def test_m01_multi_number_cells_strictly_rejected_without_guessing() -> None:
    # Exact ACL FY2024/25 p.126 collapsed multi-number cells
    for raw in (
        "5,394,658 7,261,728",
        "7,633,711 43,653,798",
        "(1,250) (980)",
        "19.11 11.93",
    ):
        assert has_multiple_numeric_values(raw) is True
        parsed = parse_accounting_cell(raw)
        assert parsed.status == CellParseStatus.MULTI_NUMBER_ERROR
        assert parsed.original_value is None
        assert parsed.raw_text == raw
        assert parsed.error_detail is not None
        assert "[M-01_MULTI_NUMBER_CELL]" in parsed.error_detail

    # Malformed typographical comma cell ("19,11" on ACL p.124 EPS) must also fail closed
    malformed = parse_accounting_cell("19,11")
    assert malformed.status == CellParseStatus.UNPARSEABLE_ERROR
    assert malformed.original_value is None


def test_di002_exact_decimal_scaling_and_float_rejection() -> None:
    assert scale_to_canonical_unit(
        Decimal("37486900"), OriginalUnit.LKR_000, NormalizedUnit.LKR_MN
    ) == Decimal("37486.900000")
    assert scale_to_canonical_unit(
        Decimal("12500000"), OriginalUnit.LKR, NormalizedUnit.LKR_MN
    ) == Decimal("12.500000")
    assert scale_to_canonical_unit(
        Decimal("-266.993"), OriginalUnit.LKR_MN, NormalizedUnit.LKR_MN
    ) == Decimal("-266.993000")
    assert scale_to_canonical_unit(
        Decimal("4.12"), OriginalUnit.PERCENT, NormalizedUnit.PERCENT
    ) == Decimal("4.120000")
    assert scale_to_canonical_unit(
        Decimal("1.25"), OriginalUnit.LKR_PER_SHARE, NormalizedUnit.LKR_PER_SHARE
    ) == Decimal("1.250000")

    with pytest.raises(TypeError, match="float"):
        scale_to_canonical_unit(12.5, OriginalUnit.LKR_MN, NormalizedUnit.LKR_MN)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="float"):
        parse_accounting_cell(12.5)  # type: ignore[arg-type]

    with pytest.raises(UnitCompatibilityError):
        scale_to_canonical_unit(Decimal("10"), OriginalUnit.PERCENT, NormalizedUnit.LKR_MN)


# =============================================================================
# 2. Unit Tests: Multi-Row Header Flattening, Units & Fiscal Calendars
# =============================================================================


def test_di001_di005_di006_group_company_and_reversed_bank_group_headers() -> None:
    # 1. ACL / JKH style: Group left, Company right, 03-31 FYE, prose unit banner
    acl_rows = [
        ["", "Note", "Group", "", "Company", ""],
        ["For the year ended 31 March", "Note", "2025", "2024", "2025", "2024"],
        [
            "Revenue from contracts with customers",
            "4",
            "37,486,900",
            "29,196,329",
            "17,330,042",
            "13,889,096",
        ],
    ]
    acl_hdr = flatten_table_headers(
        acl_rows,
        report_fiscal_year=2025,
        company_fye=FiscalYearEndMMDD.MAR_31,
        table_title="STATEMENT OF PROFIT OR LOSS",
        page_prose="STATEMENT OF PROFIT OR LOSS\n(all amounts in Sri Lanka Rupees thousands)",
    )
    assert acl_hdr.is_valid_annual_grid is True
    assert acl_hdr.table_unit == OriginalUnit.LKR_000
    assert acl_hdr.columns[1].role == ColumnRole.NOTE_REF
    data_cols = acl_hdr.data_columns
    assert [
        (c.reporting_scope, c.fiscal_year, c.period_end_date, c.is_comparative_column)
        for c in data_cols
    ] == [
        (ReportingScope.GROUP, 2025, date(2025, 3, 31), False),
        (ReportingScope.GROUP, 2024, date(2024, 3, 31), True),
        (ReportingScope.COMPANY, 2025, date(2025, 3, 31), False),
        (ReportingScope.COMPANY, 2024, date(2024, 3, 31), True),
    ]

    # 2. HNB style: Reversed "Bank | Group" order with "Rs 000" and "Change %" column, 12-31 FYE
    hnb_rows = [
        ["", "Bank", "Bank", "Change %", "Group", "Group", "Change %"],
        [
            "For the year ended 31 December",
            "2024 Rs 000",
            "2023 Rs 000",
            "%",
            "2024 Rs 000",
            "2023 Rs 000",
            "%",
        ],
        [
            "Net interest income",
            "105,000,000",
            "98,000,000",
            "7.1",
            "118,000,000",
            "109,000,000",
            "8.3",
        ],
    ]
    hnb_hdr = flatten_table_headers(
        hnb_rows,
        report_fiscal_year=2024,
        company_fye=FiscalYearEndMMDD.DEC_31,
        table_title="INCOME STATEMENT",
    )
    assert hnb_hdr.is_valid_annual_grid is True
    assert [
        (c.col_index, c.reporting_scope, c.fiscal_year, c.column_unit) for c in hnb_hdr.data_columns
    ] == [
        (1, ReportingScope.COMPANY, 2024, OriginalUnit.LKR_000),
        (2, ReportingScope.COMPANY, 2023, OriginalUnit.LKR_000),
        (4, ReportingScope.GROUP, 2024, OriginalUnit.LKR_000),
        (5, ReportingScope.GROUP, 2023, OriginalUnit.LKR_000),
    ]

    # 3. Split-year headers ("2024/25" -> 2025)
    split_rows = [
        ["Consolidated Highlights (Rs. Mn)", "2024/25", "2023/24 (Restated)"],
        ["Revenue", "37,487", "29,196"],
    ]
    split_hdr = flatten_table_headers(
        split_rows,
        report_fiscal_year=2025,
        company_fye=FiscalYearEndMMDD.MAR_31,
    )
    assert split_hdr.is_valid_annual_grid is True
    assert split_hdr.data_columns[0].fiscal_year == 2025
    assert split_hdr.data_columns[0].period_end_date == date(2025, 3, 31)
    assert split_hdr.data_columns[1].fiscal_year == 2024
    assert split_hdr.data_columns[1].is_restated_column is True


def test_di002_cse_unit_variants_and_conflicting_scale_ambiguity() -> None:
    for sample, expected in (
        ("Rs. '000", OriginalUnit.LKR_000),
        ("Rs 000", OriginalUnit.LKR_000),
        ("In Rs.'000s", OriginalUnit.LKR_000),
        ("LKR \u2018000", OriginalUnit.LKR_000),
        ("(all amounts in Sri Lanka Rupees thousands)", OriginalUnit.LKR_000),
        ("Rs.million", OriginalUnit.LKR_MN),
        ("Rs Mn", OriginalUnit.LKR_MN),
        ("Rupees in Millions", OriginalUnit.LKR_MN),
        ("Rs. per share", OriginalUnit.LKR_PER_SHARE),
    ):
        det = detect_monetary_or_metric_unit(sample)
        assert det.status == UnitResolutionStatus.RESOLVED
        assert det.unit == expected

    amb = detect_monetary_or_metric_unit("Table values in Rs. '000 and Rs. Mn")
    assert amb.status == UnitResolutionStatus.AMBIGUOUS


def test_di009_catalog_partition_and_variance_notes() -> None:
    bank_specs = applicable_reported_metrics_for_sector(SectorSchema.BANK)
    corp_specs = applicable_reported_metrics_for_sector(SectorSchema.CORPORATE)
    assert len(bank_specs) == 25
    assert len(corp_specs) == 18
    assert len(DERIVED_METRIC_CODES) == 10
    assert DERIVED_METRIC_CODES.isdisjoint({s.metric_code for s in bank_specs})
    assert DERIVED_METRIC_CODES.isdisjoint({s.metric_code for s in corp_specs})

    # Legacy NPL must NEVER match BANK_STAGE3_RATIO
    npl_matches = match_row_to_metrics(
        raw_row_label="Gross Non-Performing Loans (NPL) Ratio (%)",
        section=StatementSection.RATIOS,
        sector_schema=SectorSchema.BANK,
    )
    assert npl_matches == ()

    # SLFRS 9 Stage 3 Net ratio matches with Net basis variance note
    s3_matches = match_row_to_metrics(
        raw_row_label="Impaired Loans (Stage 3) Ratio - Net (%)",
        section=StatementSection.RATIOS,
        sector_schema=SectorSchema.BANK,
    )
    assert len(s3_matches) == 1
    assert s3_matches[0].metric_code == "BANK_STAGE3_RATIO"
    assert s3_matches[0].definition_variance_note is not None
    assert "Net basis" in s3_matches[0].definition_variance_note

    # Cost-to-Income excluding VAT variance note
    cti_matches = match_row_to_metrics(
        raw_row_label="Cost to Income Ratio (excluding VAT on financial services) (%)",
        section=StatementSection.RATIOS,
        sector_schema=SectorSchema.BANK,
    )
    assert len(cti_matches) == 1
    assert cti_matches[0].metric_code == "BANK_COST_TO_INCOME"
    assert (
        cti_matches[0].definition_variance_note
        == "Stated excluding VAT/SSCL on financial services."
    )


def test_label_prefix_and_equity_attributable_subrow_matching() -> None:
    # HNB 2024 p.290 prints "Less: Income tax expense" (positive figure kept verbatim per G.2)
    tax = match_row_to_metrics(
        raw_row_label="Less: Income tax expense",
        section=StatementSection.INCOME_STMT,
        sector_schema=SectorSchema.BANK,
    )
    assert [m.metric_code for m in tax] == ["COMMON_INCOME_TAX"]
    # "Less: Taxes on financial services" must never map to income tax
    assert (
        match_row_to_metrics(
            raw_row_label="Less: Taxes on financial services",
            section=StatementSection.INCOME_STMT,
            sector_schema=SectorSchema.BANK,
        )
        == ()
    )
    # ACL FY2023/24 p.114: "Equity attributable to" heading + "Owners of the Company" sub-row
    sub = match_row_to_metrics(
        raw_row_label="Owners of the Company",
        section=StatementSection.BALANCE_SHEET,
        sector_schema=SectorSchema.CORPORATE,
        active_attributable_context="EQUITY",
    )
    assert [m.metric_code for m in sub] == ["COMMON_EQUITY_ATTRIBUTABLE"]
    # Without the heading context the bare sub-row label must not match anything
    assert (
        match_row_to_metrics(
            raw_row_label="Owners of the Company",
            section=StatementSection.BALANCE_SHEET,
            sector_schema=SectorSchema.CORPORATE,
        )
        == ()
    )


# =============================================================================
# 3. End-to-End Stage 5 Tests: M-01, OCI Guard, G.3, Spread Units & Provenance
# =============================================================================


def test_stage5_acl_layout_m01_quarantine_oci_guard_g3_and_spread_units(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache"

    # Mirrors actual ACL FY2024/25 pages 124-129 including:
    # - p.124 Profit or Loss ("- Owners of the company" = 4,579,459 and typo "19,11")
    # - p.125 Comprehensive Income ("- Owners" = 4,473,060; MUST NOT overwrite PAT!)
    # - p.126 Financial Position (M-01 cells "5,394,658 7,261,728" on Total liabilities
    #   and "7,633,711 43,653,798" on Total equity & liabilities, plus split Borrowings)
    # - p.129 Cash Flows omitting unit subtitle on right-hand facing spread page
    t_pl = _make_table(
        table_id="T_P124_0",
        pdf_page_index=124,
        printed_page_label="122",
        title="STATEMENT OF PROFIT OR LOSS",
        rows=[
            ["For the year ended 31 March", "Note", "Group", "Group", "Company", "Company"],
            ["", "", "2025", "2024", "2025", "2024"],
            [
                "Revenue from contracts with customers",
                "4",
                "37,486,900",
                "29,196,329",
                "17,330,042",
                "13,889,096",
            ],
            ["Operating profit", "", "7,466,034", "4,819,482", "3,387,554", "2,116,243"],
            ["Finance costs", "", "(266,993)", "(1,013,436)", "(167,920)", "(607,712)"],
            ["Profit before income tax", "", "7,979,938", "4,662,927", "3,351,665", "1,632,266"],
            ["Income tax expense", "9", "(2,560,401)", "(1,217,107)", "(943,441)", "(238,123)"],
            ["Profit for the year", "", "5,419,537", "3,445,820", "2,408,224", "1,394,143"],
            ["Profit attributable to :", "", "", "", "", ""],
            ["- Owners of the company", "", "4,579,459", "2,858,432", "2,408,224", "1,394,143"],
            ["- Non-controlling interests", "", "840,078", "587,388", "-", "-"],
            ["Earnings per share - basic/ diluted", "10", "19,11", "11.93", "10.05", "5.82"],
            ["Dividend per share", "11", "1.25", "1.25", "1.25", "1.25"],
        ],
    )
    t_oci = _make_table(
        table_id="T_P125_0",
        pdf_page_index=125,
        printed_page_label="123",
        title="STATEMENT OF COMPREHENSIVE INCOME",
        rows=[
            ["For the year ended 31 March", "Note", "Group", "Group", "Company", "Company"],
            ["", "", "2025", "2024", "2025", "2024"],
            ["Profit for the year", "", "5,419,537", "3,445,820", "2,408,224", "1,394,143"],
            [
                "Other comprehensive income for the year, net of tax",
                "",
                "(109,611)",
                "571,398",
                "(18,316)",
                "300,100",
            ],
            [
                "Total comprehensive income for the year, net of tax",
                "",
                "5,309,928",
                "4,017,218",
                "2,389,908",
                "1,694,243",
            ],
            ["Attributable to;", "", "", "", "", ""],
            ["- Owners of the company", "", "4,473,060", "3,423,876", "2,389,908", "1,694,243"],
        ],
    )
    t_bs = _make_table(
        table_id="T_P126_0",
        pdf_page_index=126,
        printed_page_label="124",
        title="STATEMENT OF FINANCIAL POSITION",
        rows=[
            ["As at 31 March", "Note", "Group", "Group", "Company", "Company"],
            ["", "", "2025", "2024", "2025", "2024"],
            ["Total assets", "", "43,653,798", "38,268,232", "18,710,440", "17,381,407"],
            [
                "Equity attributable to owners of the company",
                "",
                "30,798,178",
                "26,624,587",
                "13,522,699",
                "11,432,260",
            ],
            ["Total equity", "", "36,020,087", "31,006,504", "13,522,699", "11,432,260"],
            ["Borrowings", "26", "120,319", "335,241", "95,497", "230,156"],
            ["Borrowings", "26", "1,265,180", "1,569,359", "688,695", "1,005,259"],
            # Exact M-01 multi-number collapsed cells from Docling on ACL p.126!
            ["Total liabilities", "", "5,394,658 7,261,728", "5,187,741", "5,949,147", ""],
            [
                "Total equity and liabilities",
                "",
                "7,633,711 43,653,798",
                "38,268,232",
                "18,710,440",
                "17,381,407",
            ],
        ],
    )
    t_cf = _make_table(
        table_id="T_P129_0",
        pdf_page_index=129,
        printed_page_label="127",
        title="STATEMENT OF CASH FLOWS",
        rows=[
            ["For the year ended 31 March", "Note", "Group", "Group", "Company", "Company"],
            ["", "", "2025", "2024", "2025", "2024"],
            [
                "Cash generated from operations",
                "38",
                "6,299,835",
                "6,245,920",
                "2,441,787",
                "2,239,224",
            ],
            [
                "Net cash generated from operating activities",
                "",
                "3,928,955",
                "3,762,360",
                "1,475,781",
                "1,435,185",
            ],
            [
                "Purchase of property, plant and equipment",
                "12",
                "(250,294)",
                "(141,532)",
                "(9,730)",
                "(24,400)",
            ],
            [
                "Cost incurred on capital work in progress",
                "13",
                "(56,533)",
                "(108,335)",
                "-",
                "(52,853)",
            ],
        ],
    )

    prose_by_page = {
        124: "STATEMENT OF PROFIT OR LOSS\n(all amounts in Sri Lanka Rupees thousands)",
        125: "STATEMENT OF COMPREHENSIVE INCOME",
        126: "STATEMENT OF FINANCIAL POSITION\n(all amounts in Sri Lanka Rupees thousands)",
        129: "STATEMENT OF CASH FLOWS",
    }

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="ACL_AR_2025_V1",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[t_pl, t_oci, t_bs, t_cf],
            prose_by_page=prose_by_page,
        )
        res = normalize_extracted_report(session, "ACL_AR_2025_V1", cache_root=cache_root)
        assert res.outcome == Stage5Outcome.NORMALIZED
        assert res.lifecycle_state == ReportLifecycleState.EXTRACTED.value

        # 1. Verify CORP_REVENUE scaled cleanly from Rs. '000 -> LKR_MN for both GROUP and COMPANY
        rev_grp_25 = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "CORP_REVENUE",
                FinancialFact.fiscal_year == 2025,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert rev_grp_25 is not None
        assert rev_grp_25.original_value == Decimal("37486900.000000")
        assert rev_grp_25.original_unit == OriginalUnit.LKR_000.value
        assert rev_grp_25.normalized_value == Decimal("37486.900000")
        assert rev_grp_25.normalized_unit == NormalizedUnit.LKR_MN.value
        assert rev_grp_25.printed_page_label == "122"
        assert rev_grp_25.pdf_page_index == 124
        assert rev_grp_25.is_authoritative is True

        # 2. Verify G.2 verbatim negative sign preservation on Finance costs "(266,993)"
        fc_grp_25 = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "CORP_FINANCE_COSTS",
                FinancialFact.fiscal_year == 2025,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert fc_grp_25 is not None
        assert fc_grp_25.original_value == Decimal("-266993.000000")
        assert fc_grp_25.normalized_value == Decimal("-266.993000")
        assert fc_grp_25.sign_representation == SignRepresentation.NEGATIVE_PARENTHESES.value

        # 3. Verify OCI guard: COMMON_PAT_ATTRIBUTABLE is 4,579.459 (Profit), NOT 4,473.060 (TCI)!
        pat_attr = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "COMMON_PAT_ATTRIBUTABLE",
                FinancialFact.fiscal_year == 2025,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert pat_attr is not None
        assert pat_attr.normalized_value == Decimal("4579.459000")

        # 4. Verify facing-spread unit inheritance on p.129 Cash Flow (CORP_OCF = 3,928.955)
        ocf_grp_25 = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "CORP_OCF",
                FinancialFact.fiscal_year == 2025,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert ocf_grp_25 is not None
        assert ocf_grp_25.original_unit == OriginalUnit.LKR_000.value
        assert ocf_grp_25.normalized_value == Decimal("3928.955000")

        # 5. MANDATORY M-01 VERIFICATION:
        #    "5,394,658 7,261,728" and "7,633,711 43,653,798" MUST NEVER produce any REPORTED fact
        #    for COMMON_TOTAL_LIABILITIES across ANY column (even shifted adjacent columns)!
        liab_reported = session.scalars(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "COMMON_TOTAL_LIABILITIES",
                FinancialFact.value_status == ValueStatus.REPORTED.value,
            )
        ).all()
        assert liab_reported == []

        open_excs = session.scalars(
            select(IngestionException).where(
                IngestionException.report_id == "ACL_AR_2025_V1",
                IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
            )
        ).all()
        m01_excs = [e for e in open_excs if "[M-01_MULTI_NUMBER_CELL]" in e.details]
        assert len(m01_excs) == 2
        assert any("5,394,658 7,261,728" in e.details and e.pdf_page_index == 126 for e in m01_excs)
        assert any(
            "7,633,711 43,653,798" in e.details and e.pdf_page_index == 126 for e in m01_excs
        )

        # Typo "19,11" on p.124 EPS Group 2025 also quarantined into OPEN PARSER_ERROR
        assert any("19,11" in e.details and e.pdf_page_index == 124 for e in open_excs)

        # COMMON_TOTAL_LIABILITIES Group 2025 has UNAVAILABLE fact citing blocking exception
        liab_unavail = session.scalar(
            select(FinancialFact).where(
                FinancialFact.ticker == "ACL",
                FinancialFact.metric_code == "COMMON_TOTAL_LIABILITIES",
                FinancialFact.fiscal_year == 2025,
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert liab_unavail is not None
        assert liab_unavail.value_status == ValueStatus.UNAVAILABLE.value
        assert liab_unavail.normalized_value is None
        assert liab_unavail.unavailable_reason is not None
        assert "OPEN ingestion exception" in liab_unavail.unavailable_reason

        # 6. Verify G.3 (DEC-011): split Borrowings & split PPE+CWIP are NEVER silently summed
        for g3_code in ("CORP_TOTAL_DEBT", "CORP_CAPEX"):
            g3_fact = session.scalar(
                select(FinancialFact).where(
                    FinancialFact.ticker == "ACL",
                    FinancialFact.metric_code == g3_code,
                    FinancialFact.fiscal_year == 2025,
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
            )
            assert g3_fact is not None
            assert g3_fact.value_status == ValueStatus.UNAVAILABLE.value
            assert g3_fact.unavailable_reason is not None
            assert "DEC-011 / G.3" in g3_fact.unavailable_reason

        # 7. Zero DERIVED metrics inserted by Stage 5
        derived_count = session.scalar(
            select(func.count())
            .select_from(FinancialFact)
            .where(FinancialFact.metric_code.in_(DERIVED_METRIC_CODES))
        )
        assert derived_count == 0


# =============================================================================
# 4. Restatement Chains (DI-004), G.1 Two-Mode Authority & G.4 Rounding Parity
# =============================================================================


def test_g4_comparative_rounding_tolerance_and_explicit_restated_override() -> None:
    # 29,196,329 LKR_000 (29,196.329) vs integer 29,196 LKR_MN -> diff 0.329 <= 0.5 -> parity!
    assert (
        are_values_within_comparative_parity(
            candidate_normalized=Decimal("29196.000000"),
            candidate_original_unit=OriginalUnit.LKR_MN,
            candidate_decimal_places=0,
            prior_normalized=Decimal("29196.329000"),
            prior_original_unit=OriginalUnit.LKR_000,
            prior_decimal_places=0,
            canonical_unit=NormalizedUnit.LKR_MN,
            is_explicitly_restated=False,
        )
        is True
    )
    # Same 0.329 LKR_MN diff when explicitly marked "Restated" -> tolerance disabled!
    assert (
        are_values_within_comparative_parity(
            candidate_normalized=Decimal("29196.000000"),
            candidate_original_unit=OriginalUnit.LKR_MN,
            candidate_decimal_places=0,
            prior_normalized=Decimal("29196.329000"),
            prior_original_unit=OriginalUnit.LKR_000,
            prior_decimal_places=0,
            canonical_unit=NormalizedUnit.LKR_MN,
            is_explicitly_restated=True,
        )
        is False
    )
    # Same printed unit LKR_000 with 0.329 LKR_MN (329 thousand) diff -> NOT parity!
    assert (
        are_values_within_comparative_parity(
            candidate_normalized=Decimal("29196.000000"),
            candidate_original_unit=OriginalUnit.LKR_000,
            candidate_decimal_places=0,
            prior_normalized=Decimal("29196.329000"),
            prior_original_unit=OriginalUnit.LKR_000,
            prior_decimal_places=0,
            canonical_unit=NormalizedUnit.LKR_MN,
            is_explicitly_restated=False,
        )
        is False
    )
    # Exceeds 0.5 LKR_MN (diff = 0.600 > 0.5) -> NOT parity!
    assert (
        are_values_within_comparative_parity(
            candidate_normalized=Decimal("29197.000000"),
            candidate_original_unit=OriginalUnit.LKR_MN,
            candidate_decimal_places=0,
            prior_normalized=Decimal("29196.329000"),
            prior_original_unit=OriginalUnit.LKR_000,
            prior_decimal_places=0,
            canonical_unit=NormalizedUnit.LKR_MN,
            is_explicitly_restated=False,
        )
        is False
    )


def test_di004_and_g1_unpublished_three_hop_restatement_chain_and_g4_parity(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache"

    with factory() as session:
        # Report 1: DIAL FY2022 (in Rs. '000)
        # Revenue 2022 = 178,123,400 Rs.'000, PAT 2022 = (33,400,000) Rs.'000
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2022_V1",
            ticker="DIAL",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            tables=[
                _make_table(
                    table_id="T_2022",
                    pdf_page_index=80,
                    printed_page_label="78",
                    title="Consolidated Statement of Profit or Loss (Rs. '000)",
                    rows=[
                        ["For the year ended 31 December", "Group 2022", "Group 2021"],
                        ["Revenue", "178,123,400", "141,900,000"],
                        ["Profit for the year", "(33,400,000)", "17,000,000"],
                    ],
                )
            ],
        )

        # Report 2: DIAL FY2023 (switches presentation to integer Rs. Mn!)
        # - Revenue 2022 comp = "178,123" Rs. Mn -> diff 0.400 <= 0.5 -> G.4 PARITY!
        # - PAT 2022 comp = "(34,150)" Rs. Mn -> restated from -33,400 to -34,150 -> RESTATED!
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2023_V1",
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_2023",
                    pdf_page_index=82,
                    printed_page_label="80",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2023", "Group 2022"],
                        ["Revenue", "187,800", "178,123"],
                        ["Profit for the year", "20,100", "(34,150)"],
                    ],
                )
            ],
        )

        # Report 3: DIAL FY2024 (restatement of FY2022 PAT again to "(34,900)" Rs. Mn!)
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2024_V1",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_2024",
                    pdf_page_index=85,
                    printed_page_label="83",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        [
                            "For the year ended 31 December",
                            "Group 2024",
                            "Group 2023",
                            "Group 2022 (Restated)",
                        ],
                        ["Revenue", "195,000", "187,800", "178,123"],
                        ["Profit for the year", "22,500", "20,100", "(34,900)"],
                    ],
                )
            ],
        )

        results = normalize_pending_reports_sequentially(
            session, ticker="DIAL", cache_root=cache_root
        )
        assert [r.report_id for r in results] == [
            "DIAL_AR_2022_V1",
            "DIAL_AR_2023_V1",
            "DIAL_AR_2024_V1",
        ]

        # Verify 3-hop chain on DIAL FY2022 COMMON_PAT_TOTAL:
        # F_2022 (-33,400, ORIG) <- F_2023 (-34,150, RESTATED) <- F_2024 (-34,900, RESTATED, auth)
        pat_2022_rows = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "DIAL",
                    FinancialFact.fiscal_year == 2022,
                    FinancialFact.metric_code == "COMMON_PAT_TOTAL",
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert len(pat_2022_rows) == 3
        f22, f23, f24 = pat_2022_rows

        assert f22.normalized_value == Decimal("-33400.000000")
        assert f22.restatement_status == RestatementStatus.ORIGINAL.value
        assert f22.supersedes_fact_id is None
        assert f22.is_authoritative is False

        assert f23.normalized_value == Decimal("-34150.000000")
        assert f23.restatement_status == RestatementStatus.RESTATED.value
        assert f23.supersedes_fact_id == f22.fact_id
        assert f23.is_authoritative is False

        assert f24.normalized_value == Decimal("-34900.000000")
        assert f24.restatement_status == RestatementStatus.RESTATED.value
        assert f24.supersedes_fact_id == f23.fact_id
        assert f24.is_authoritative is True

        # Verify G.4 Parity in Report 2 vs Explicit "Restated" override in Report 3:
        rev_2022_rows = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "DIAL",
                    FinancialFact.fiscal_year == 2022,
                    FinancialFact.metric_code == "CORP_REVENUE",
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        # Report 2 skipped parity (0.4 <= 0.5); Report 3 had "Group 2022 (Restated)" -> RESTATED!
        assert [r.source_report_id for r in rev_2022_rows] == [
            "DIAL_AR_2022_V1",
            "DIAL_AR_2024_V1",
        ]
        assert rev_2022_rows[0].is_authoritative is False
        assert rev_2022_rows[1].is_authoritative is True
        assert rev_2022_rows[1].supersedes_fact_id == rev_2022_rows[0].fact_id


def test_g1_published_report_defers_restatement_authority_promotion(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache"

    with factory() as session:
        # FY2023 report is normalized and then promoted to PUBLISHED
        rep_23 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="COMB_AR_2023_V1",
            ticker="COMB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_COMB_23",
                    pdf_page_index=150,
                    printed_page_label="148",
                    title="Income Statement (Rs. '000)",
                    rows=[
                        ["For the year ended 31 December", "Group 2023"],
                        ["Net interest income", "86,000,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "COMB_AR_2023_V1", cache_root=cache_root)
        rep_23.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        # FY2024 report arrives in PROCESSING with restated FY2023 NII = 88,500,000
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="COMB_AR_2024_V1",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_COMB_24",
                    pdf_page_index=152,
                    printed_page_label="150",
                    title="Income Statement (Rs. '000)",
                    rows=[
                        ["For the year ended 31 December", "Group 2024", "Group 2023 (Restated)"],
                        ["Net interest income", "118,000,000", "88,500,000"],
                    ],
                )
            ],
        )
        res_24 = normalize_extracted_report(session, "COMB_AR_2024_V1", cache_root=cache_root)
        assert res_24.restated_facts_deferred == 1
        assert res_24.restated_facts_promoted == 0

        nii_2023_facts = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "COMB",
                    FinancialFact.fiscal_year == 2023,
                    FinancialFact.metric_code == "BANK_NII",
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert len(nii_2023_facts) == 2
        orig_pub, restated_staged = nii_2023_facts

        # Published FY2023 fact MUST remain authoritative until Stage 9 release!
        assert orig_pub.is_authoritative is True
        assert orig_pub.normalized_value == Decimal("86000.000000")

        # Staged FY2024 comparative restatement has supersedes_fact_id set & is_authoritative=False
        assert restated_staged.restatement_status == RestatementStatus.RESTATED.value
        assert restated_staged.supersedes_fact_id == orig_pub.fact_id
        assert restated_staged.is_authoritative is False
        assert restated_staged.normalized_value == Decimal("88500.000000")


# =============================================================================
# 5. Failure Conditions, Ambiguity Gates & CLI Subcommands (`normalize` / `--force`)
# =============================================================================


def test_ambiguous_headers_missing_units_and_ambiguous_pages_fail_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache"

    # 1. Missing Group/Company scope on table -> PARSER_ERROR
    t_no_scope = _make_table(
        table_id="T_NOSCOPE",
        pdf_page_index=10,
        printed_page_label="10",
        title="Financial Summary (Rs. Mn)",
        rows=[
            ["Line Item", "2025", "2024"],
            ["Revenue", "10,000", "9,000"],
        ],
    )
    # 2. Missing monetary unit -> UNIT_AMBIGUOUS
    t_no_unit = _make_table(
        table_id="T_NOUNIT",
        pdf_page_index=20,
        printed_page_label="20",
        title="Financial Summary",
        rows=[
            ["Line Item", "Group 2025"],
            ["Operating profit", "2,500"],
        ],
    )
    # 3. Ambiguous printed_page_label -> PARSER_ERROR (DI-007)
    t_amb_page = _make_table(
        table_id="T_AMBPAGE",
        pdf_page_index=30,
        printed_page_label=None,
        display_page_label="Ambiguous",
        title="Consolidated Balance Sheet (Rs. Mn)",
        rows=[
            ["As at 31 March", "Group 2025"],
            ["Total assets", "50,000"],
        ],
    )

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2025_V1",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[t_no_scope, t_no_unit, t_amb_page],
            page_issues=[
                PageMappingIssue(
                    pdf_page_index=30,
                    issue_type=PageMappingIssueType.AMBIGUOUS_PAGE_LABEL,
                    details="Conflicting header/footer numbers on page 30.",
                )
            ],
        )
        res = normalize_extracted_report(session, "JKH_AR_2025_V1", cache_root=cache_root)
        assert res.reported_facts_inserted == 0
        assert len(res.new_exception_ids) == 3

        excs = list(
            session.scalars(
                select(IngestionException).where(IngestionException.report_id == "JKH_AR_2025_V1")
            ).all()
        )
        assert any("[AMBIGUOUS_TABLE_HEADERS]" in e.details for e in excs)
        assert any(
            e.exception_type == ExceptionType.UNIT_AMBIGUOUS.value
            and "[UNIT_RESOLUTION_FAILED]" in e.details
            for e in excs
        )
        assert any("[AMBIGUOUS_PAGE_PROVENANCE]" in e.details for e in excs)


def test_cli_normalize_and_idempotent_force_rerun(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_url, factory = seeded_db
    cache_root = tmp_path / "cache"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="HNB_AR_2024_V1",
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_HNB_PL",
                    pdf_page_index=290,
                    printed_page_label="288",
                    title="Income Statement",
                    rows=[
                        ["", "Bank", "Bank", "Group", "Group"],
                        [
                            "For the year ended 31 December",
                            "2024 Rs 000",
                            "2023 Rs 000",
                            "2024 Rs 000",
                            "2023 Rs 000",
                        ],
                        [
                            "Net interest income",
                            "105,200,000",
                            "98,400,000",
                            "118,500,000",
                            "109,100,000",
                        ],
                        [
                            "Total operating income",
                            "130,000,000",
                            "120,000,000",
                            "148,000,000",
                            "136,000,000",
                        ],
                        [
                            "Total operating expenses",
                            "(52,000,000)",
                            "(48,000,000)",
                            "(61,000,000)",
                            "(56,000,000)",
                        ],
                    ],
                )
            ],
        )

    rc = cli_main(
        [
            "normalize",
            "--report-id",
            "HNB_AR_2024_V1",
            "--cache-dir",
            str(cache_root),
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc == EXIT_OK
    payload1 = json.loads(capsys.readouterr().out)
    assert payload1["lifecycle_state"] == "EXTRACTED"
    assert payload1["reported_facts_inserted"] == 12  # 3 metrics * 2 scopes * 2 years

    # Re-running without --force on an EXTRACTED report must fail closed with exit code 1
    rc_no_force = cli_main(
        [
            "normalize",
            "--report-id",
            "HNB_AR_2024_V1",
            "--cache-dir",
            str(cache_root),
            "--database-url",
            db_url,
        ]
    )
    assert rc_no_force == 1
    _ = capsys.readouterr()

    # Re-running WITH --force via normalize-pending succeeds idempotently with identical row count
    rc_force = cli_main(
        [
            "normalize-pending",
            "--ticker",
            "HNB",
            "--force",
            "--cache-dir",
            str(cache_root),
            "--database-url",
            db_url,
            "--json",
        ]
    )
    assert rc_force == EXIT_OK
    payload2 = json.loads(capsys.readouterr().out)
    assert payload2["total"] == 1
    assert payload2["results"][0]["reported_facts_inserted"] == 12

    with factory() as session:
        total_facts = session.scalar(
            select(func.count()).select_from(FinancialFact).where(FinancialFact.ticker == "HNB")
        )
        # 12 REPORTED + 22 UNAVAILABLE (for remaining 25 - 3 = 22 BANK GROUP 2024 metrics) = 34
        assert total_facts == 34
