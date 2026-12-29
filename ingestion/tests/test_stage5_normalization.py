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
    custom_prose_segments: list[ProseSegmentArtifact] | None = None,
    table_exceptions: list[tuple[int, str]] | None = None,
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
    extra_segs = custom_prose_segments or []
    tbl_excs = table_exceptions or []
    all_page_nums = sorted(
        {t.pdf_page_index for t in tables}
        | set(prose_map.keys())
        | {s.pdf_page_index for s in extra_segs}
        | {p_idx for p_idx, _ in tbl_excs}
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

    prose_segments.extend(extra_segs)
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
        table_exceptions=tuple(tbl_excs),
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


# =============================================================================
# 6. PR 1 T-007 Correction Tests (PO-DEC-13..16, Statement Detection & Linkage)
# =============================================================================


def test_po_dec_13_deferred_restated_facts_point_directly_to_published_authoritative_fact(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Every deferred RESTATED fact (single-hop and multi-hop) points directly to PUBLISHED auth."""
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_po_dec_13"

    with factory() as session:
        # Report 1: DIAL FY2022 PUBLISHED (Revenue 2022 = 100,000 Mn)
        rep_22 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2022_PUB",
            ticker="DIAL",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            tables=[
                _make_table(
                    table_id="T_22",
                    pdf_page_index=80,
                    printed_page_label="78",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2022"],
                        ["Revenue", "100,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "DIAL_AR_2022_PUB", cache_root=cache_root)
        rep_22.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        pub_auth = session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == "DIAL_AR_2022_PUB",
                FinancialFact.metric_code == "CORP_REVENUE",
            )
        )
        assert pub_auth is not None
        assert pub_auth.is_authoritative is True

        # Report 2: DIAL FY2023 (unpublished) restates 2022 Revenue to 105,000 -> deferred R1
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2023_DEF1",
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_23",
                    pdf_page_index=82,
                    printed_page_label="80",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2023", "Group 2022 Restated"],
                        ["Revenue", "120,000", "105,000"],
                    ],
                )
            ],
        )
        res_23 = normalize_extracted_report(session, "DIAL_AR_2023_DEF1", cache_root=cache_root)
        assert res_23.restated_facts_deferred == 1
        assert res_23.restated_facts_promoted == 0

        # Report 3: DIAL FY2024 (unpublished) restates 2022 Revenue again to 108,000 -> deferred R2
        # Under PO-DEC-13, R2 MUST point directly to pub_auth.fact_id (NOT R1.fact_id)!
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2024_DEF2",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_24",
                    pdf_page_index=84,
                    printed_page_label="82",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        [
                            "For the year ended 31 December",
                            "Group 2024",
                            "Group 2023",
                            "Group 2022 Restated",
                        ],
                        ["Revenue", "130,000", "120,000", "108,000"],
                    ],
                )
            ],
        )
        res_24 = normalize_extracted_report(session, "DIAL_AR_2024_DEF2", cache_root=cache_root)
        assert res_24.restated_facts_deferred == 1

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
        assert len(rev_2022_rows) == 3
        r_pub, r_def1, r_def2 = rev_2022_rows
        assert r_pub.is_authoritative is True
        assert r_def1.is_authoritative is False
        assert r_def2.is_authoritative is False
        assert r_def1.supersedes_fact_id == r_pub.fact_id
        assert r_def2.supersedes_fact_id == r_pub.fact_id


def test_po_dec_14_15_statement_detection_cash_flow_cases_and_primary_scope_placeholders(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify BS/P&L/CF independent detection, Cash Flow 3-way rules, and placeholder scoping."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_po_dec_14_15"

    with factory() as session:
        # 1. Genuine standalone COMPANY report with GENUINELY_ABSENT Cash Flow ->
        #    NOT_DETECTED + UNAVAILABLE placeholders strictly under COMPANY (0 GROUP rows!)
        rep_sa = _stage_report_and_cache(
            session,
            cache_root,
            report_id="ACL_AR_2025_STANDALONE_OK",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_SA_PL",
                    pdf_page_index=100,
                    printed_page_label="98",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Company 2025"],
                        ["Revenue", "15,000"],
                        ["Profit before tax", "2,000"],
                        ["Income tax expense", "(500)"],
                        ["Profit for the year", "1,500"],
                    ],
                ),
                _make_table(
                    table_id="T_SA_BS",
                    pdf_page_index=102,
                    printed_page_label="100",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Company 2025"],
                        ["Total assets", "25,000"],
                        ["Total liabilities", "10,000"],
                        ["Total equity", "15,000"],
                    ],
                ),
            ],
        )
        res_sa = normalize_extracted_report(
            session, "ACL_AR_2025_STANDALONE_OK", cache_root=cache_root
        )
        session.refresh(rep_sa)
        assert rep_sa.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        assert res_sa.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        assert res_sa.statement_group_detection == {
            "BALANCE_SHEET": StatementGroupDetectionState.COMPANY_ONLY.value,
            "INCOME_STMT": StatementGroupDetectionState.COMPANY_ONLY.value,
            "CASH_FLOW": StatementGroupDetectionState.GENUINELY_ABSENT.value,
        }
        assert rep_sa.group_statement_evidence_json is not None
        sa_ev = json.loads(rep_sa.group_statement_evidence_json)
        assert sa_ev["statements"]["BALANCE_SHEET"]["pdf_page_indices"] == [102]
        assert sa_ev["statements"]["BALANCE_SHEET"]["printed_page_labels"] == ["100"]

        # Confirm UNAVAILABLE placeholders exist ONLY under COMPANY (0 GROUP rows!)
        sa_facts = list(
            session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == "ACL_AR_2025_STANDALONE_OK"
                )
            ).all()
        )
        assert all(f.reporting_scope == ReportingScope.COMPANY.value for f in sa_facts)
        assert any(f.value_status == ValueStatus.UNAVAILABLE.value for f in sa_facts)

        # 2. Standalone COMPANY BS & P&L + prose-only "Statement of Cash Flows" heading (failed CF
        #    extraction, no "Consolidated" token) -> INDETERMINATE, placeholders under GROUP!
        rep_cf_prose = _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2025_CF_PROSE_MISS",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_CFP_PL",
                    pdf_page_index=100,
                    printed_page_label="98",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Company 2025"],
                        ["Revenue", "15,000"],
                    ],
                ),
                _make_table(
                    table_id="T_CFP_BS",
                    pdf_page_index=102,
                    printed_page_label="100",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Company 2025"],
                        ["Total assets", "25,000"],
                    ],
                ),
            ],
            prose_by_page={104: "STATEMENT OF CASH FLOWS"},
        )
        res_cfp = normalize_extracted_report(
            session, "JKH_AR_2025_CF_PROSE_MISS", cache_root=cache_root
        )
        session.refresh(rep_cf_prose)
        assert (
            rep_cf_prose.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        assert res_cfp.statement_group_detection["CASH_FLOW"] == (
            StatementGroupDetectionState.INDETERMINATE.value
        )
        assert rep_cf_prose.group_statement_evidence_json is not None
        cfp_ev = json.loads(rep_cf_prose.group_statement_evidence_json)
        cf_failures = cfp_ev["statements"]["CASH_FLOW"]["extraction_failures"]
        assert len(cf_failures) == 1
        assert cf_failures[0]["failure_level"] == "TABLE"
        assert cf_failures[0]["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        assert cf_failures[0]["pdf_page_index"] == 104
        assert cf_failures[0]["printed_page_label"] == "104"
        assert cf_failures[0]["affected_metric_codes"] == ["CORP_CAPEX", "CORP_OCF"]
        # Fail-closed: UNAVAILABLE placeholders generated under GROUP (not COMPANY)
        cfp_unav = list(
            session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == "JKH_AR_2025_CF_PROSE_MISS",
                    FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                )
            ).all()
        )
        assert cfp_unav
        assert all(f.reporting_scope == ReportingScope.GROUP.value for f in cfp_unav)

        # 3. Standalone COMPANY BS & P&L + ambiguous-scope CASH_FLOW table -> INDETERMINATE
        rep_cf_amb = _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2024_CF_AMB_SCOPE",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_CFA_PL",
                    pdf_page_index=100,
                    printed_page_label="98",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Company 2024"],
                        ["Revenue", "15,000"],
                    ],
                ),
                _make_table(
                    table_id="T_CFA_BS",
                    pdf_page_index=102,
                    printed_page_label="100",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 December", "Company 2024"],
                        ["Total assets", "25,000"],
                    ],
                ),
                _make_table(
                    table_id="T_CFA_CF",
                    pdf_page_index=104,
                    printed_page_label="102",
                    title="Statement of Cash Flows (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "2024"],
                        ["Net cash from operating activities", "3,200"],
                    ],
                ),
            ],
        )
        res_cfa = normalize_extracted_report(
            session, "DIAL_AR_2024_CF_AMB_SCOPE", cache_root=cache_root
        )
        session.refresh(rep_cf_amb)
        assert (
            rep_cf_amb.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        assert res_cfa.statement_group_detection["CASH_FLOW"] == (
            StatementGroupDetectionState.INDETERMINATE.value
        )


def test_stage5_exception_to_metric_linkage_non_catalog_vs_catalog_and_force_rerun_cleanup(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify catalog vs. non-catalog M-01 linkage, 1-based page offset, and --force cleanup."""
    from cse_fia.db import GroupStatementAvailability

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_linkage"
    report_id = "ACL_AR_2025_LINKAGE"

    with factory() as session:
        rep = _stage_report_and_cache(
            session,
            cache_root,
            report_id=report_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_LNK_BS",
                    pdf_page_index=126,
                    printed_page_label="124",
                    title="Consolidated Statement of Financial Position (Rs. '000)",
                    rows=[
                        ["As at 31 March", "Group 2025", "Company 2025"],
                        ["Total assets", "43,653,798", "18,000,000"],
                        ["Total equity", "36,020,087", "14,000,000"],
                        # Catalog row M-01 -> affected_metric_codes == ["COMMON_TOTAL_LIABILITIES"]
                        ["Total liabilities", "5,394,658 7,261,728", "4,000,000"],
                        # Non-catalog row M-01 -> affected_metric_codes == []
                        ["Other non-current receivables", "120,000 130,000", "50,000"],
                    ],
                )
            ],
        )
        # Pre-existing Stage 2 SCANNED_PAGE exception (must survive --force Stage 5 cleanup!)
        session.add(
            IngestionException(
                exception_id="EXC_ACL_AR_2025_LINKAGE_SCANNED_PAGE_P0002",
                report_id=report_id,
                pdf_page_index=2,
                exception_type=ExceptionType.SCANNED_PAGE.value,
                details="Page 2 had 12 extractable chars (< 50 threshold).",
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )
        session.commit()

        normalize_extracted_report(session, report_id, cache_root=cache_root)
        session.refresh(rep)
        assert rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        assert rep.group_statement_evidence_json is not None

        ev_1 = json.loads(rep.group_statement_evidence_json)
        bs_ev_1 = ev_1["statements"]["BALANCE_SHEET"]
        # Verify 1-based physical pdf_page_index (126) vs printed_page_label ("124")
        assert bs_ev_1["pdf_page_indices"] == [126]
        assert bs_ev_1["printed_page_labels"] == ["124"]

        failures_1 = bs_ev_1["extraction_failures"]
        assert len(failures_1) == 2
        catalog_fail = next(f for f in failures_1 if f["affected_metric_codes"])
        non_catalog_fail = next(f for f in failures_1 if not f["affected_metric_codes"])
        assert catalog_fail["failure_level"] == "ROW"
        assert catalog_fail["failure_code"] == "M-01_MULTI_NUMBER_CELL"
        assert catalog_fail["affected_metric_codes"] == ["COMMON_TOTAL_LIABILITIES"]
        assert catalog_fail["pdf_page_index"] == 126
        assert catalog_fail["printed_page_label"] == "124"
        assert non_catalog_fail["failure_level"] == "ROW"
        assert non_catalog_fail["affected_metric_codes"] == []

        # Replace cache with clean BS table and re-run Stage 5 with --force:
        # stale Stage 5 M-01 OPEN exceptions are pruned, evidence is overwritten cleanly,
        # and Stage 2 SCANNED_PAGE remains untouched!
        clean_tbl = _make_table(
            table_id="T_LNK_BS",
            pdf_page_index=126,
            printed_page_label="124",
            title="Consolidated Statement of Financial Position (Rs. '000)",
            rows=[
                ["As at 31 March", "Group 2025", "Company 2025"],
                ["Total assets", "43,653,798", "18,000,000"],
                ["Total equity", "36,020,087", "14,000,000"],
                ["Total liabilities", "7,633,711", "4,000,000"],
                ["Other non-current receivables", "120,000", "50,000"],
            ],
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
            for idx in range(1, 131)
        )
        summaries = tuple(
            ParsedPageSummary(
                pdf_page_index=e.pdf_page_index,
                printed_page_label=e.printed_page_label,
                display_page_label=e.display_page_label,
                label_kind=e.label_kind.value,
                prose_char_count=50,
                table_count=1 if e.pdf_page_index == 126 else 0,
                was_ocr_targeted=False,
                ocr_engine_used=None,
            )
            for e in entries
        )
        assert rep.file_sha256 is not None
        clean_artifact = ParsedDocumentArtifact(
            report_id=report_id,
            ticker="ACL",
            fiscal_year=2025,
            file_sha256=rep.file_sha256,
            page_count=130,
            extracted_page_range=(1, 130),
            page_map=DocumentPageMap(page_count=130, entries=entries, issues=()),
            pages=summaries,
            prose_segments=(),
            tables=(clean_tbl,),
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
        ParsedDocumentCache(cache_root=cache_root).store(
            clean_artifact, build_runtime_cache_metadata(cfg)
        )

        normalize_extracted_report(
            session, report_id, cache_root=cache_root, force_renormalize=True
        )
        session.refresh(rep)
        assert rep.group_statement_evidence_json is not None
        ev_2 = json.loads(rep.group_statement_evidence_json)
        assert ev_2["statements"]["BALANCE_SHEET"]["extraction_failures"] == []

        remaining_open = list(
            session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == report_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert [e.exception_id for e in remaining_open] == [
            "EXC_ACL_AR_2025_LINKAGE_SCANNED_PAGE_P0002"
        ]


def test_defect_pr1_01_separate_page_failed_group_statement_and_prose_toc_non_overmatch(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify separate-page GROUP detection (prose & Stage 4) and no narrative/TOC over-matching."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_01"

    with factory() as session:
        # 1A. Separate-page prose-only failed Consolidated Balance Sheet (p.120) + clean
        #     Company Balance Sheet (p.122) MUST detect GROUP_DETECTED -> DETECTED (no COMPANY
        #     fallback) and record PROSE_ONLY_MISSING_TABLE on p.120!
        rep_sep_prose = _stage_report_and_cache(
            session,
            cache_root,
            report_id="ACL_AR_2025_SEP_GRP_PROSE",
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_SEP_COMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Company 2025"],
                        ["Revenue", "18,000"],
                    ],
                ),
                _make_table(
                    table_id="T_SEP_COMP_BS",
                    pdf_page_index=122,
                    printed_page_label="120",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Company 2025"],
                        ["Total assets", "25,000"],
                    ],
                ),
            ],
            prose_by_page={
                120: "CONSOLIDATED STATEMENT OF FINANCIAL POSITION\nAs at 31 March 2025",
            },
        )
        res_sep_prose = normalize_extracted_report(
            session, "ACL_AR_2025_SEP_GRP_PROSE", cache_root=cache_root
        )
        session.refresh(rep_sep_prose)
        assert (
            rep_sep_prose.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert (
            res_sep_prose.statement_group_detection["BALANCE_SHEET"]
            == StatementGroupDetectionState.GROUP_DETECTED.value
        )
        assert rep_sep_prose.group_statement_evidence_json is not None
        ev_sep_prose = json.loads(rep_sep_prose.group_statement_evidence_json)
        bs_fails = ev_sep_prose["statements"]["BALANCE_SHEET"]["extraction_failures"]
        assert len(bs_fails) == 1
        assert bs_fails[0]["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        assert bs_fails[0]["pdf_page_index"] == 120
        assert bs_fails[0]["reporting_scopes"] == ["GROUP"]
        assert "COMMON_TOTAL_ASSETS" in bs_fails[0]["affected_metric_codes"]
        # Placeholders generated strictly under GROUP (never COMPANY!)
        sep_unav = list(
            session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == "ACL_AR_2025_SEP_GRP_PROSE",
                    FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                )
            ).all()
        )
        assert sep_unav
        assert all(f.reporting_scope == ReportingScope.GROUP.value for f in sep_unav)

        # 1B. Separate-page Stage 4 table_exceptions failed Consolidated Balance Sheet (p.120)
        #     + clean Company Balance Sheet (p.122) MUST detect GROUP_DETECTED -> DETECTED!
        rep_sep_s4 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2025_SEP_GRP_S4",
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_S4_COMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Company 2025"],
                        ["Revenue", "18,000"],
                    ],
                ),
                _make_table(
                    table_id="T_S4_COMP_BS",
                    pdf_page_index=122,
                    printed_page_label="120",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Company 2025"],
                        ["Total assets", "25,000"],
                    ],
                ),
            ],
            prose_by_page={120: "CONSOLIDATED STATEMENT OF FINANCIAL POSITION\n(Rs. Mn)"},
            table_exceptions=[
                (
                    120,
                    "[TABLE_FALLBACK_ERROR] Page 120 (printed '118'): Docling extracted 0 "
                    "tables on financial-statement page and pdfplumber fallback failed.",
                )
            ],
        )
        res_sep_s4 = normalize_extracted_report(
            session, "JKH_AR_2025_SEP_GRP_S4", cache_root=cache_root
        )
        session.refresh(rep_sep_s4)
        assert rep_sep_s4.group_statement_availability == GroupStatementAvailability.DETECTED.value
        assert (
            res_sep_s4.statement_group_detection["BALANCE_SHEET"]
            == StatementGroupDetectionState.GROUP_DETECTED.value
        )
        assert rep_sep_s4.group_statement_evidence_json is not None
        ev_sep_s4 = json.loads(rep_sep_s4.group_statement_evidence_json)
        s4_bs_fails = ev_sep_s4["statements"]["BALANCE_SHEET"]["extraction_failures"]
        assert len(s4_bs_fails) == 1
        assert s4_bs_fails[0]["failure_code"] == "STAGE4_AMBIGUOUS_TABLE"
        assert s4_bs_fails[0]["pdf_page_index"] == 120
        assert s4_bs_fails[0]["reporting_scopes"] == ["GROUP"]

        # 1C. Consolidated Cash Flow prose-only heading -> GROUP_DETECTED -> DETECTED
        rep_cf_grp = _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2024_CF_GRP_PROSE",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_CFG_PL",
                    pdf_page_index=100,
                    printed_page_label="98",
                    title="Company Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Company 2024"],
                        ["Revenue", "15,000"],
                    ],
                ),
                _make_table(
                    table_id="T_CFG_BS",
                    pdf_page_index=102,
                    printed_page_label="100",
                    title="Company Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 December", "Company 2024"],
                        ["Total assets", "25,000"],
                    ],
                ),
            ],
            prose_by_page={104: "CONSOLIDATED STATEMENT OF CASH FLOWS"},
        )
        res_cf_grp = normalize_extracted_report(
            session, "DIAL_AR_2024_CF_GRP_PROSE", cache_root=cache_root
        )
        session.refresh(rep_cf_grp)
        assert rep_cf_grp.group_statement_availability == GroupStatementAvailability.DETECTED.value
        assert (
            res_cf_grp.statement_group_detection["CASH_FLOW"]
            == StatementGroupDetectionState.GROUP_DETECTED.value
        )

        # 1D. Genuine standalone COMPANY report containing Table of Contents entries and
        #     narrative body prose mentioning "Statement of Cash Flows" MUST NOT over-match!
        rep_no_overmatch = _stage_report_and_cache(
            session,
            cache_root,
            report_id="HNB_AR_2024_STANDALONE_PROSE_CLEAN",
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_NO_PL",
                    pdf_page_index=100,
                    printed_page_label="98",
                    title="Bank Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Bank 2024"],
                        ["Net interest income", "85,000"],
                    ],
                ),
                _make_table(
                    table_id="T_NO_BS",
                    pdf_page_index=102,
                    printed_page_label="100",
                    title="Bank Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 December", "Bank 2024"],
                        ["Total assets", "1,500,000"],
                    ],
                ),
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_TOC_P3",
                    pdf_page_index=3,
                    printed_page_label="iii",
                    display_page_label="iii",
                    segment_type="TEXT",
                    text=(
                        "Table of Contents\n"
                        "Income Statement ................. 98\n"
                        "Statement of Financial Position .. 100\n"
                        "Statement of Cash Flows .......... 104"
                    ),
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_TOC_LINE_P4",
                    pdf_page_index=4,
                    printed_page_label="iv",
                    display_page_label="iv",
                    segment_type="SECTION_HEADER",
                    text="Statement of Cash Flows 104",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_NOTE_P110",
                    pdf_page_index=110,
                    printed_page_label="108",
                    display_page_label="108",
                    segment_type="TEXT",
                    text=(
                        "Note 2.1 Basis of Preparation: As permitted by LKAS 7, the Bank "
                        "has not prepared a separate Statement of Cash Flows in this summary."
                    ),
                    source_engine="docling",
                ),
            ],
        )
        res_no_over = normalize_extracted_report(
            session, "HNB_AR_2024_STANDALONE_PROSE_CLEAN", cache_root=cache_root
        )
        session.refresh(rep_no_overmatch)
        assert (
            rep_no_overmatch.group_statement_availability
            == GroupStatementAvailability.NOT_DETECTED.value
        )
        assert res_no_over.statement_group_detection == {
            "BALANCE_SHEET": StatementGroupDetectionState.COMPANY_ONLY.value,
            "INCOME_STMT": StatementGroupDetectionState.COMPANY_ONLY.value,
            "CASH_FLOW": StatementGroupDetectionState.GENUINELY_ABSENT.value,
        }
        assert res_no_over.new_exception_ids == ()


def test_defect_pr1_02_cross_scope_and_comparative_cell_failures_do_not_leak_to_primary_unavailable(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify COMPANY-column & comparative-year cell failures never leak into GROUP UNAVAILABLE."""
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_02"
    report_id = "ACL_AR_2025_SCOPE_ISOLATION"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=report_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_ISO_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        [
                            "For the year ended 31 March",
                            "Group 2025",
                            "Group 2024",
                            "Company 2025",
                        ],
                        ["Revenue", "32,000", "29,000", "18,000"],
                        # Current-year GROUP cell fails -> MUST cite OPEN exception on GROUP 2025
                        ["Finance costs", "corrupt_grp_2025", "(400)", "(200)"],
                    ],
                ),
                _make_table(
                    table_id="T_ISO_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025", "Group 2024", "Company 2025"],
                        ["Total assets", "43,000", "40,000", "22,000"],
                        # GROUP 2025 is "" (empty), while GROUP 2024 & COMPANY 2025 fail ->
                        # GROUP 2025 UNAVAILABLE MUST NOT be contaminated!
                        ["Total borrowings", "", "corrupt_grp_2024", "corrupt_comp_2025"],
                    ],
                ),
                _make_table(
                    table_id="T_ISO_CF",
                    pdf_page_index=122,
                    printed_page_label="120",
                    title="Statement of Cash Flows (Rs. Mn)",
                    rows=[
                        [
                            "For the year ended 31 March",
                            "Group 2025",
                            "Group 2024",
                            "Company 2025",
                        ],
                        ["Net cash from operating activities", "2,400", "2,100", "1,100"],
                        # GROUP 2025 is "", COMPANY 2025 has "%" causing UNIT_RESOLUTION_FAILED
                        ["Purchase of property, plant and equipment", "", "(500)", "12.5%"],
                    ],
                ),
            ],
        )
        normalize_extracted_report(session, report_id, cache_root=cache_root)

        unav_by_code = {
            f.metric_code: f
            for f in session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == report_id,
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                    FinancialFact.fiscal_year == 2025,
                    FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                )
            ).all()
        }
        assert "CORP_TOTAL_DEBT" in unav_by_code
        assert unav_by_code["CORP_TOTAL_DEBT"].unavailable_reason is not None
        assert "OPEN ingestion exception" not in unav_by_code["CORP_TOTAL_DEBT"].unavailable_reason
        assert (
            "Single disclosed total line item not present"
            in unav_by_code["CORP_TOTAL_DEBT"].unavailable_reason
        )

        assert "CORP_CAPEX" in unav_by_code
        assert unav_by_code["CORP_CAPEX"].unavailable_reason is not None
        assert "OPEN ingestion exception" not in unav_by_code["CORP_CAPEX"].unavailable_reason

        assert "CORP_FINANCE_COSTS" in unav_by_code
        assert unav_by_code["CORP_FINANCE_COSTS"].unavailable_reason is not None
        assert (
            "Extraction blocked by OPEN ingestion exception"
            in unav_by_code["CORP_FINANCE_COSTS"].unavailable_reason
        )


def test_defect_pr1_03_ambiguous_printed_page_stores_none_and_table_level_failure_linkage(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify unresolved printed_page_label stores None and TABLE failures link expected metrics."""
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_03"
    report_id = "JKH_AR_2025_PROVENANCE_AND_TBL_LINK"

    with factory() as session:
        rep = _stage_report_and_cache(
            session,
            cache_root,
            report_id=report_id,
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                # 1. Ambiguous page provenance on Balance Sheet -> printed_page_label MUST be None
                _make_table(
                    table_id="T_BS_AMBPAGE",
                    pdf_page_index=30,
                    printed_page_label=None,
                    display_page_label="Ambiguous",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "50,000"],
                        ["Total equity", "30,000"],
                    ],
                ),
                # 2. Conflicting unit header on Income Statement with parseable rows -> matched
                _make_table(
                    table_id="T_PL_UNITAMB",
                    pdf_page_index=32,
                    printed_page_label="28",
                    title="Consolidated Statement of Profit or Loss (Rs. '000 / Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Group 2025"],
                        ["Revenue", "80,000"],
                        ["Profit before tax", "12,000"],
                    ],
                ),
                # 3. Empty/unparseable Cash Flow table -> falls back to expected sector CF metrics
                _make_table(
                    table_id="T_CF_EMPTY",
                    pdf_page_index=34,
                    printed_page_label=None,
                    display_page_label="Ambiguous",
                    title="Consolidated Statement of Cash Flows",
                    rows=[],
                    is_ambiguous=True,
                ),
            ],
            page_issues=[
                PageMappingIssue(
                    pdf_page_index=30,
                    issue_type=PageMappingIssueType.AMBIGUOUS_PAGE_LABEL,
                    details="Conflicting header/footer numbers on PDF page 30.",
                ),
                PageMappingIssue(
                    pdf_page_index=34,
                    issue_type=PageMappingIssueType.AMBIGUOUS_PAGE_LABEL,
                    details="Conflicting header/footer numbers on PDF page 34.",
                ),
            ],
        )
        normalize_extracted_report(session, report_id, cache_root=cache_root)
        session.refresh(rep)
        assert rep.group_statement_evidence_json is not None
        ev = json.loads(rep.group_statement_evidence_json)

        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["pdf_page_indices"] == [30]
        assert bs_ev["printed_page_labels"] == []
        assert len(bs_ev["extraction_failures"]) == 1
        assert bs_ev["extraction_failures"][0]["failure_level"] == "TABLE"
        assert bs_ev["extraction_failures"][0]["failure_code"] == "AMBIGUOUS_PAGE_PROVENANCE"
        assert bs_ev["extraction_failures"][0]["pdf_page_index"] == 30
        assert bs_ev["extraction_failures"][0]["printed_page_label"] is None
        assert bs_ev["extraction_failures"][0]["affected_metric_codes"] == [
            "COMMON_TOTAL_ASSETS",
            "COMMON_TOTAL_EQUITY",
        ]

        pl_ev = ev["statements"]["INCOME_STMT"]
        assert pl_ev["pdf_page_indices"] == [32]
        assert pl_ev["printed_page_labels"] == ["28"]
        assert len(pl_ev["extraction_failures"]) == 1
        assert pl_ev["extraction_failures"][0]["failure_level"] == "TABLE"
        assert pl_ev["extraction_failures"][0]["failure_code"] == "TABLE_UNIT_AMBIGUOUS"
        assert pl_ev["extraction_failures"][0]["pdf_page_index"] == 32
        assert pl_ev["extraction_failures"][0]["printed_page_label"] == "28"
        assert pl_ev["extraction_failures"][0]["affected_metric_codes"] == [
            "COMMON_PBT",
            "CORP_REVENUE",
        ]

        cf_ev = ev["statements"]["CASH_FLOW"]
        assert cf_ev["pdf_page_indices"] == [34]
        assert cf_ev["printed_page_labels"] == []
        assert len(cf_ev["extraction_failures"]) == 1
        assert cf_ev["extraction_failures"][0]["failure_level"] == "TABLE"
        assert cf_ev["extraction_failures"][0]["failure_code"] == "STAGE4_AMBIGUOUS_TABLE"
        assert cf_ev["extraction_failures"][0]["printed_page_label"] is None
        assert cf_ev["extraction_failures"][0]["affected_metric_codes"] == [
            "CORP_CAPEX",
            "CORP_OCF",
        ]


def test_defect_pr1_04_force_rerun_preserves_resolved_and_accepted_unavailable_and_rolls_back(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify RESOLVED / ACCEPTED_UNAVAILABLE survival on --force and atomic rollback on error."""
    import cse_fia_ingestion.stage5 as stage5_mod
    from cse_fia.db import GroupStatementAvailability

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_04"
    report_id = "ACL_AR_2025_FORCE_RESOLVED"

    with factory() as session:
        rep = _stage_report_and_cache(
            session,
            cache_root,
            report_id=report_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_FR_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Consolidated Statement of Financial Position (Rs. '000)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,653,798"],
                        ["Total liabilities", "5,394,658 7,261,728"],
                    ],
                ),
                _make_table(
                    table_id="T_FR_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Consolidated Statement of Profit or Loss (Rs. '000)",
                    rows=[
                        ["For the year ended 31 March", "Group 2025"],
                        ["Revenue", "32,000,000"],
                        ["Finance costs", "corrupt_fin_cost"],
                    ],
                ),
            ],
        )
        res1 = normalize_extracted_report(session, report_id, cache_root=cache_root)
        assert len(res1.new_exception_ids) == 2

        excs = list(
            session.scalars(
                select(IngestionException)
                .where(IngestionException.report_id == report_id)
                .order_by(IngestionException.exception_id.asc())
            ).all()
        )
        m01_exc = next(e for e in excs if "[M-01_MULTI_NUMBER_CELL]" in e.details)
        cell_exc = next(e for e in excs if "[UNPARSEABLE_METRIC_CELL]" in e.details)

        # Simulate human reviewer resolving M-01 and marking cell error ACCEPTED_UNAVAILABLE
        m01_exc.resolution_status = ExceptionResolutionStatus.RESOLVED.value
        m01_exc.details = f"{m01_exc.details} | Human review note: resolved."
        cell_exc.resolution_status = ExceptionResolutionStatus.ACCEPTED_UNAVAILABLE.value
        cell_exc.details = f"{cell_exc.details} | Human review note: accepted unavailable."
        m01_saved_details = m01_exc.details
        cell_saved_details = cell_exc.details
        m01_id = m01_exc.exception_id
        cell_id = cell_exc.exception_id
        session.commit()

        # Re-run with --force: both human-resolved records MUST remain untouched and NOT be
        # treated as OPEN blocking exceptions!
        res2 = normalize_extracted_report(
            session, report_id, cache_root=cache_root, force_renormalize=True
        )
        assert res2.new_exception_ids == ()

        m01_after = session.get(IngestionException, m01_id)
        cell_after = session.get(IngestionException, cell_id)
        assert m01_after is not None
        assert m01_after.resolution_status == ExceptionResolutionStatus.RESOLVED.value
        assert m01_after.details == m01_saved_details
        assert cell_after is not None
        assert cell_after.resolution_status == ExceptionResolutionStatus.ACCEPTED_UNAVAILABLE.value
        assert cell_after.details == cell_saved_details

        session.refresh(rep)
        assert rep.group_statement_evidence_json is not None
        ev_after = json.loads(rep.group_statement_evidence_json)
        assert ev_after["statements"]["BALANCE_SHEET"]["extraction_failures"] == []
        assert ev_after["statements"]["INCOME_STMT"]["extraction_failures"] == []

        unav_rows = list(
            session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == report_id,
                    FinancialFact.metric_code.in_(
                        ["COMMON_TOTAL_LIABILITIES", "CORP_FINANCE_COSTS"]
                    ),
                )
            ).all()
        )
        assert len(unav_rows) == 2
        for u_row in unav_rows:
            assert u_row.unavailable_reason is not None
            assert "OPEN ingestion exception" not in u_row.unavailable_reason

        # Part B: Simulate mid-run crash during a subsequent --force rerun and verify rollback
        # preserves the entire committed database state (facts, availability, evidence, exceptions).
        pre_crash_fact_ids = sorted(
            session.scalars(
                select(FinancialFact.fact_id).where(FinancialFact.source_report_id == report_id)
            ).all()
        )
        pre_crash_evidence = rep.group_statement_evidence_json

        def _boom(*_args: object, **_kwargs: object) -> object:
            raise RuntimeError("Simulated mid-run persistence crash")

        monkeypatch.setattr(stage5_mod, "persist_unavailable_fact_if_missing", _boom)
        with pytest.raises(RuntimeError, match="Simulated mid-run persistence crash"):
            normalize_extracted_report(
                session, report_id, cache_root=cache_root, force_renormalize=True
            )
        session.rollback()

    with factory() as fresh_session:
        rep_reloaded = fresh_session.get(AnnualReport, report_id)
        assert rep_reloaded is not None
        assert rep_reloaded.lifecycle_state == ReportLifecycleState.EXTRACTED.value
        assert (
            rep_reloaded.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert rep_reloaded.group_statement_evidence_json == pre_crash_evidence
        post_crash_fact_ids = sorted(
            fresh_session.scalars(
                select(FinancialFact.fact_id).where(FinancialFact.source_report_id == report_id)
            ).all()
        )
        assert post_crash_fact_ids == pre_crash_fact_ids


def test_defect_pr1_05_published_restatement_repeated_value_out_of_order_and_same_year_v2(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify PUBLISHED parity reference, out-of-order deferred restatements, and Branch B v2/v3."""
    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_05"

    with factory() as session:
        # 5A. Multi-hop deferred chain repeating the SAME restated value (105,000) over PUBLISHED
        #     FY2022 (100,000) MUST NOT skip FY2024 via false parity against unpromoted FY2023!
        rep_d22 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2022_P5A",
            ticker="DIAL",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            tables=[
                _make_table(
                    table_id="T_D22",
                    pdf_page_index=80,
                    printed_page_label="78",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2022"],
                        ["Revenue", "100,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "DIAL_AR_2022_P5A", cache_root=cache_root)
        rep_d22.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2023_P5A",
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_D23",
                    pdf_page_index=82,
                    printed_page_label="80",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2023", "Group 2022"],
                        ["Revenue", "120,000", "105,000"],
                    ],
                )
            ],
        )
        res_d23 = normalize_extracted_report(session, "DIAL_AR_2023_P5A", cache_root=cache_root)
        assert res_d23.restated_facts_deferred == 1

        # FY2024 prints the EXACT SAME 105,000 for 2022 without "Restated" header -> must STILL
        # compare against PUBLISHED 100,000 and emit a deferred RESTATED row pointing to FY2022!
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="DIAL_AR_2024_P5A",
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_D24",
                    pdf_page_index=84,
                    printed_page_label="82",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2024", "Group 2022"],
                        ["Revenue", "130,000", "105,000"],
                    ],
                )
            ],
        )
        res_d24 = normalize_extracted_report(session, "DIAL_AR_2024_P5A", cache_root=cache_root)
        assert res_d24.restated_facts_deferred == 1

        dial_2022 = list(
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
        assert len(dial_2022) == 3
        a_d22, r1_d23, r2_d24 = dial_2022
        assert a_d22.is_authoritative is True
        assert r1_d23.is_authoritative is False
        assert r2_d24.is_authoritative is False
        assert r1_d23.supersedes_fact_id == a_d22.fact_id
        assert r2_d24.supersedes_fact_id == a_d22.fact_id

        # 5B. Out-of-order ingestion against PUBLISHED FY2022 (FY2024 ingested BEFORE FY2023):
        #     FY2023 MUST NOT rewrite FY2024's supersedes_fact_id away from PUBLISHED FY2022!
        rep_c22 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="COMB_AR_2022_OOO",
            ticker="COMB",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            tables=[
                _make_table(
                    table_id="T_C22",
                    pdf_page_index=150,
                    printed_page_label="148",
                    title="Consolidated Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2022"],
                        ["Net interest income", "80,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "COMB_AR_2022_OOO", cache_root=cache_root)
        rep_c22.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        # Ingest FY2024 FIRST
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="COMB_AR_2024_OOO",
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_C24",
                    pdf_page_index=154,
                    printed_page_label="152",
                    title="Consolidated Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2024", "Group 2022 Restated"],
                        ["Net interest income", "118,000", "84,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "COMB_AR_2024_OOO", cache_root=cache_root)

        # Ingest FY2023 SECOND (out-of-order!)
        _stage_report_and_cache(
            session,
            cache_root,
            report_id="COMB_AR_2023_OOO",
            ticker="COMB",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_C23",
                    pdf_page_index=152,
                    printed_page_label="150",
                    title="Consolidated Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Group 2023", "Group 2022 Restated"],
                        ["Net interest income", "96,000", "82,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "COMB_AR_2023_OOO", cache_root=cache_root)

        comb_2022 = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "COMB",
                    FinancialFact.fiscal_year == 2022,
                    FinancialFact.metric_code == "BANK_NII",
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert len(comb_2022) == 3
        a_c22, r1_c23, r2_c24 = comb_2022
        assert a_c22.is_authoritative is True
        assert r1_c23.is_authoritative is False
        assert r2_c24.is_authoritative is False
        assert r1_c23.supersedes_fact_id == a_c22.fact_id
        assert r2_c24.supersedes_fact_id == a_c22.fact_id

        # 5C. Branch B amended same-year v2 & v3 against PUBLISHED v1
        rep_j24_v1 = _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2024_V1_PUB",
            ticker="JKH",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            report_version=1,
            tables=[
                _make_table(
                    table_id="T_JV1",
                    pdf_page_index=90,
                    printed_page_label="88",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Group 2024"],
                        ["Revenue", "200,000"],
                    ],
                )
            ],
        )
        normalize_extracted_report(session, "JKH_AR_2024_V1_PUB", cache_root=cache_root)
        rep_j24_v1.lifecycle_state = ReportLifecycleState.PUBLISHED.value
        session.commit()

        _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2024_V2_AMD",
            ticker="JKH",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            report_version=2,
            tables=[
                _make_table(
                    table_id="T_JV2",
                    pdf_page_index=90,
                    printed_page_label="88",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Group 2024"],
                        ["Revenue", "210,000"],
                    ],
                )
            ],
        )
        res_jv2 = normalize_extracted_report(session, "JKH_AR_2024_V2_AMD", cache_root=cache_root)
        assert res_jv2.restated_facts_deferred == 1

        _stage_report_and_cache(
            session,
            cache_root,
            report_id="JKH_AR_2024_V3_AMD",
            ticker="JKH",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            report_version=3,
            tables=[
                _make_table(
                    table_id="T_JV3",
                    pdf_page_index=90,
                    printed_page_label="88",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Group 2024"],
                        ["Revenue", "210,000"],
                    ],
                )
            ],
        )
        res_jv3 = normalize_extracted_report(session, "JKH_AR_2024_V3_AMD", cache_root=cache_root)
        assert res_jv3.restated_facts_deferred == 1

        jkh_2024 = list(
            session.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.ticker == "JKH",
                    FinancialFact.fiscal_year == 2024,
                    FinancialFact.metric_code == "CORP_REVENUE",
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
                .order_by(FinancialFact.source_report_id.asc())
            ).all()
        )
        assert len(jkh_2024) == 3
        a_jv1, r_jv2, r_jv3 = jkh_2024
        assert a_jv1.is_authoritative is True
        assert r_jv2.is_authoritative is False
        assert r_jv3.is_authoritative is False
        assert r_jv2.supersedes_fact_id == a_jv1.fact_id
        assert r_jv3.supersedes_fact_id == a_jv1.fact_id


def test_defect_pr1_06_same_page_dual_table_single_and_multiline_group_headings(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify same-page dual-table GROUP headings (single-line & multi-line) detect GROUP loss."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_06_dual"

    # Variant 1: Single-line "CONSOLIDATED STATEMENT OF FINANCIAL POSITION" + clean COMPANY table
    #            on the SAME physical PDF page 120.
    # Variant 2: Multi-line "CONSOLIDATED\nSTATEMENT OF FINANCIAL POSITION" (scope on line 1,
    #            title on line 2) + clean untitled COMPANY table on the SAME physical PDF page 120.
    # Variant 3: Multi-line wrapped title "CONSOLIDATED STATEMENT OF\nFINANCIAL POSITION" +
    #            clean COMPANY table on the SAME physical PDF page 120.
    variants: list[tuple[str, str, list[ProseSegmentArtifact], str | None]] = [
        (
            "ACL_AR_2025_DUAL_SINGLE",
            "ACL",
            [
                ProseSegmentArtifact(
                    segment_id="SEG_120_GRP_SL",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_120_CMP_SL",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="COMPANY STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
            ],
            "Company Statement of Financial Position (Rs. Mn)",
        ),
        (
            "JKH_AR_2025_DUAL_MULTILINE_SCOPE",
            "JKH",
            [
                ProseSegmentArtifact(
                    segment_id="SEG_120_GRP_ML1",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED\nSTATEMENT OF FINANCIAL POSITION\nAs at 31 March 2025",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_120_CMP_ML1",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="COMPANY\nSTATEMENT OF FINANCIAL POSITION\nAs at 31 March 2025",
                    source_engine="docling",
                ),
            ],
            None,
        ),
        (
            "DIAL_AR_2024_DUAL_WRAPPED_TITLE",
            "DIAL",
            [
                ProseSegmentArtifact(
                    segment_id="SEG_120_GRP_ML2",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF\nFINANCIAL POSITION",
                    source_engine="docling",
                ),
            ],
            "Company Statement of Financial Position (Rs. Mn)",
        ),
    ]

    for rep_id, tkr, custom_segs, bs_title in variants:
        fy = 2024 if tkr == "DIAL" else 2025
        ped = date(2024, 12, 31) if tkr == "DIAL" else date(2025, 3, 31)
        fye_str = "31 December" if tkr == "DIAL" else "31 March"

        with factory() as session:
            _stage_report_and_cache(
                session,
                cache_root,
                report_id=rep_id,
                ticker=tkr,
                fiscal_year=fy,
                period_end_date=ped,
                tables=[
                    _make_table(
                        table_id=f"T_{rep_id}_PL",
                        pdf_page_index=118,
                        printed_page_label="116",
                        title="Company Statement of Profit or Loss (Rs. Mn)",
                        rows=[
                            [f"For the year ended {fye_str}", f"Company {fy}"],
                            ["Revenue", "18,000"],
                        ],
                    ),
                    _make_table(
                        table_id=f"T_{rep_id}_BS_CMP",
                        pdf_page_index=120,
                        printed_page_label="118",
                        title=bs_title,
                        rows=[
                            [f"As at {fye_str} (Rs. Mn)", f"Company {fy}"],
                            ["Total assets", "25,000"],
                            ["Total liabilities", "10,000"],
                            ["Total equity", "15,000"],
                        ],
                    ),
                ],
                custom_prose_segments=custom_segs,
            )
            normalize_extracted_report(session, rep_id, cache_root=cache_root)

        # Verify persisted SQLite state in a fresh session
        with factory() as verify_session:
            persisted_rep = verify_session.get(AnnualReport, rep_id)
            assert persisted_rep is not None
            assert (
                persisted_rep.group_statement_availability
                == GroupStatementAvailability.DETECTED.value
            )
            assert persisted_rep.group_statement_evidence_json is not None
            ev = json.loads(persisted_rep.group_statement_evidence_json)
            bs_ev = ev["statements"]["BALANCE_SHEET"]
            assert bs_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
            assert len(bs_ev["extraction_failures"]) == 1
            fail_entry = bs_ev["extraction_failures"][0]
            assert fail_entry["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
            assert fail_entry["reporting_scopes"] == ["GROUP"]
            assert fail_entry["pdf_page_index"] == 120
            assert fail_entry["printed_page_label"] == "118"
            assert "COMMON_TOTAL_ASSETS" in fail_entry["affected_metric_codes"]

            open_excs = list(
                verify_session.scalars(
                    select(IngestionException).where(
                        IngestionException.report_id == rep_id,
                        IngestionException.resolution_status
                        == ExceptionResolutionStatus.OPEN.value,
                    )
                ).all()
            )
            assert len(open_excs) == 1
            assert open_excs[0].exception_id == fail_entry["exception_id"]
            assert "[PROSE_ONLY_MISSING_TABLE]" in open_excs[0].details

            unav_facts = list(
                verify_session.scalars(
                    select(FinancialFact).where(
                        FinancialFact.source_report_id == rep_id,
                        FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                    )
                ).all()
            )
            assert unav_facts
            assert all(f.reporting_scope == ReportingScope.GROUP.value for f in unav_facts)
            grp_assets_unav = next(f for f in unav_facts if f.metric_code == "COMMON_TOTAL_ASSETS")
            assert grp_assets_unav.unavailable_reason is not None
            assert open_excs[0].exception_id in grp_assets_unav.unavailable_reason


def test_defect_pr1_06_two_unqualified_headings_with_one_company_table_fails_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify two unqualified headings with only one COMPANY table fail closed (INDETERMINATE)."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_06_unqual"
    rep_id = "HNB_AR_2024_DUAL_UNQUALIFIED"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_HNB_UNQ_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Bank Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Bank 2024"],
                        ["Net interest income", "85,000"],
                    ],
                ),
                _make_table(
                    table_id="T_HNB_UNQ_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Bank Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 December", "Bank 2024"],
                        ["Total assets", "1,500,000"],
                    ],
                ),
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_UNQ_120_TOP",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_UNQ_120_BOT",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_UNQ_120_SUB",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="TEXT",
                    text="Bank",
                    source_engine="docling",
                ),
            ],
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability
            != GroupStatementAvailability.NOT_DETECTED.value
        )
        assert (
            persisted_rep.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["state"] == StatementGroupDetectionState.INDETERMINATE.value
        assert len(bs_ev["extraction_failures"]) == 1
        assert bs_ev["extraction_failures"][0]["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        assert bs_ev["extraction_failures"][0]["reporting_scopes"] == ["COMPANY", "GROUP"]

        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(open_excs) == 1
        assert "[PROSE_ONLY_MISSING_TABLE]" in open_excs[0].details

        unav_facts = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                )
            ).all()
        )
        assert unav_facts
        assert all(f.reporting_scope == ReportingScope.GROUP.value for f in unav_facts)


def test_defect_pr1_06_plural_consolidated_statement_headings_without_group_table(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Verify plural CONSOLIDATED STATEMENTS OF ... headings detect GROUP without a GROUP table."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_06_plural"
    rep_id = "COMB_AR_2024_PLURAL_HEADINGS"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="COMB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_COMB_PL_BANK",
                    pdf_page_index=150,
                    printed_page_label="148",
                    title="Income Statement (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "Bank 2024"],
                        ["Net interest income", "86,000"],
                    ],
                ),
                _make_table(
                    table_id="T_COMB_BS_BANK",
                    pdf_page_index=152,
                    printed_page_label="150",
                    title="Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 December", "Bank 2024"],
                        ["Total assets", "2,400,000"],
                    ],
                ),
            ],
            prose_by_page={
                150: "CONSOLIDATED INCOME STATEMENTS",
                152: "CONSOLIDATED STATEMENTS OF FINANCIAL POSITION",
                154: "CONSOLIDATED STATEMENTS OF CASH FLOWS",
            },
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        for sec_name in ("BALANCE_SHEET", "INCOME_STMT", "CASH_FLOW"):
            sec_ev = ev["statements"][sec_name]
            assert sec_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
            assert len(sec_ev["extraction_failures"]) == 1
            assert sec_ev["extraction_failures"][0]["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
            assert sec_ev["extraction_failures"][0]["reporting_scopes"] == ["GROUP"]

        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(open_excs) == 3

        unav_facts = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                )
            ).all()
        )
        assert unav_facts
        assert all(f.reporting_scope == ReportingScope.GROUP.value for f in unav_facts)


def test_defect_pr1_06_normalize_extracted_report_auto_rolls_back_without_caller_rollback(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify normalize_extracted_report automatically calls session.rollback() on mid-run error."""
    import cse_fia_ingestion.stage5 as stage5_mod
    from cse_fia.db import GroupStatementAvailability

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_defect_pr1_06_rollback"
    rep_id = "ACL_AR_2025_AUTO_ROLLBACK"

    with factory() as session:
        rep = _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_AR_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Consolidated Statement of Profit or Loss (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 March", "Group 2025"],
                        ["Revenue", "32,500"],
                    ],
                ),
                _make_table(
                    table_id="T_AR_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,600"],
                    ],
                ),
            ],
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)
        session.refresh(rep)
        pre_evidence = rep.group_statement_evidence_json
        pre_fact_snapshot = sorted(
            (f.fact_id, f.value_status, f.normalized_value)
            for f in session.scalars(
                select(FinancialFact).where(FinancialFact.source_report_id == rep_id)
            ).all()
        )
        assert pre_fact_snapshot

        def _crash_mid_run(*_args: object, **_kwargs: object) -> object:
            raise ValueError("Simulated mid-run crash without manual caller rollback")

        monkeypatch.setattr(stage5_mod, "persist_unavailable_fact_if_missing", _crash_mid_run)

        # Do NOT call session.rollback() in the caller — normalize_extracted_report MUST
        # perform session.rollback() automatically and re-raise the original ValueError!
        with pytest.raises(
            ValueError, match="Simulated mid-run crash without manual caller rollback"
        ):
            normalize_extracted_report(
                session, rep_id, cache_root=cache_root, force_renormalize=True
            )

        # Same session must already be clean and queryable without PendingRollbackError
        rep_same_session = session.get(AnnualReport, rep_id)
        assert rep_same_session is not None
        assert rep_same_session.lifecycle_state == ReportLifecycleState.EXTRACTED.value
        assert (
            rep_same_session.group_statement_availability
            == GroupStatementAvailability.DETECTED.value
        )
        assert rep_same_session.group_statement_evidence_json == pre_evidence

    # Also confirm in a brand-new database session that committed SQLite rows are 100% intact
    with factory() as fresh_session:
        rep_fresh = fresh_session.get(AnnualReport, rep_id)
        assert rep_fresh is not None
        assert rep_fresh.lifecycle_state == ReportLifecycleState.EXTRACTED.value
        assert rep_fresh.group_statement_availability == GroupStatementAvailability.DETECTED.value
        assert rep_fresh.group_statement_evidence_json == pre_evidence
        post_fact_snapshot = sorted(
            (f.fact_id, f.value_status, f.normalized_value)
            for f in fresh_session.scalars(
                select(FinancialFact).where(FinancialFact.source_report_id == rep_id)
            ).all()
        )
        assert post_fact_snapshot == pre_fact_snapshot


def test_audit_pr1_a_group_heading_with_untitled_bare_year_company_table_never_persists_group(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """AUDIT-PR1-A: Untitled bare-year COMPANY table after GROUP heading/prose never emits GROUP."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_audit_pr1_a_bare"

    # 1A. Exact Scenario Y: CONSOLIDATED heading at top of page 120 + 8 prose lines from missed
    #     GROUP table pushing COMPANY heading past line 8 + untitled bare-year COMPANY table.
    rep_1a = "ACL_AR_2025_AUDIT_A_DUAL_BARE"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_1a,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_A1A_CMP_BARE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025", "2024"],
                        ["Total assets", "25,000", "22,000"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_A1A_GRP",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_A1A_MISSED_BODY",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="TEXT",
                    text="\n".join(
                        [
                            "As at 31 March 2025",
                            "Assets",
                            "Non-current assets",
                            "Current assets",
                            "Total assets 43,600 40,100",
                            "Equity and liabilities",
                            "Stated capital",
                            "Retained earnings",
                        ]
                    ),
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_A1A_CMP",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="COMPANY STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
            ],
        )
        normalize_extracted_report(session, rep_1a, cache_root=cache_root)

    with factory() as verify_session:
        rep_row = verify_session.get(AnnualReport, rep_1a)
        assert rep_row is not None
        assert rep_row.group_statement_availability == GroupStatementAvailability.DETECTED.value
        assert rep_row.group_statement_evidence_json is not None
        ev_1a = json.loads(rep_row.group_statement_evidence_json)
        assert (
            ev_1a["statements"]["BALANCE_SHEET"]["state"]
            == StatementGroupDetectionState.GROUP_DETECTED.value
        )
        reported_1a = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_1a,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        # Zero COMPANY values (25,000 / 22,000) persisted as REPORTED GROUP (or COMPANY) facts!
        assert reported_1a == []

        grp_assets_unav = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_1a,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_assets_unav is not None
        assert grp_assets_unav.value_status == ValueStatus.UNAVAILABLE.value
        assert grp_assets_unav.unavailable_reason is not None
        assert (
            "Extraction blocked by OPEN ingestion exception" in grp_assets_unav.unavailable_reason
        )

        excs_1a = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_1a,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert any("[AMBIGUOUS_TABLE_HEADERS]" in e.details for e in excs_1a)
        assert any("[PROSE_ONLY_MISSING_TABLE]" in e.details for e in excs_1a)

    # 1B. Unrelated narrative prose mentioning "The Group" above an untitled bare-year table
    #     must fail closed and never assign GROUP scope to the bare-year table.
    rep_1b = "JKH_AR_2025_AUDIT_A_NARRATIVE"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_1b,
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_A1B_BARE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025", "2024"],
                        ["Total assets", "25,000", "22,000"],
                        ["Total liabilities", "10,000", "9,000"],
                        ["Total equity", "15,000", "13,000"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_A1B_NARR",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="TEXT",
                    text="The Group disposed of its subsidiary during the year ended 31 March 2025",
                    source_engine="docling",
                ),
            ],
        )
        normalize_extracted_report(session, rep_1b, cache_root=cache_root)

    with factory() as verify_session:
        rep_1b_row = verify_session.get(AnnualReport, rep_1b)
        assert rep_1b_row is not None
        assert (
            rep_1b_row.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        reported_1b = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_1b,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert reported_1b == []
        excs_1b = list(
            verify_session.scalars(
                select(IngestionException).where(IngestionException.report_id == rep_1b)
            ).all()
        )
        assert any("[AMBIGUOUS_TABLE_HEADERS]" in e.details for e in excs_1b)


def test_audit_pr1_a_conflicting_page_level_scope_signals_fail_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """AUDIT-PR1-A: Conflicting GROUP and COMPANY page-level scope signals fail closed."""
    from cse_fia.db import GroupStatementAvailability

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_audit_pr1_a_conflict"
    rep_id = "DIAL_AR_2024_AUDIT_A_CONFLICT"

    conflicting_prose = "\n".join(
        [
            "The Group",
            "Financial Statements",
            "(All amounts in Rs. Mn)",
            "Line 4",
            "Line 5",
            "Line 6",
            "Line 7",
            "Line 8",
            "Line 9",
            "Line 10",
            "The Company",
        ]
    )
    hdrs = flatten_table_headers(
        [
            ["As at 31 December (Rs. Mn)", "2024", "2023"],
            ["Total assets", "50,000", "45,000"],
        ],
        report_fiscal_year=2024,
        company_fye=FiscalYearEndMMDD.DEC_31,
        table_title=None,
        page_prose=conflicting_prose,
    )
    assert hdrs.context_scope is None
    assert hdrs.is_valid_annual_grid is False
    assert any("[AMBIGUOUS_COLUMN_SCOPE]" in r for r in hdrs.ambiguity_reasons)

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_DIAL_CONFLICT_BARE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2024", "2023"],
                        ["Total assets", "50,000", "45,000"],
                        ["Total liabilities", "20,000", "18,000"],
                        ["Total equity", "30,000", "27,000"],
                    ],
                )
            ],
            prose_by_page={120: conflicting_prose},
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        reported_rows = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert reported_rows == []
        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(open_excs) == 1
        assert "[AMBIGUOUS_TABLE_HEADERS]" in open_excs[0].details


def test_audit_pr1_b_clean_group_table_plus_unqualified_second_heading_does_not_inherit_group(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """AUDIT-PR1-B: Second unqualified heading alongside clean GROUP table never inherits GROUP."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_audit_pr1_b"
    rep_id = "ACL_AR_2025_AUDIT_B_CLEAN_GRP"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_AB_GRP_OK",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,600"],
                        ["Total liabilities", "7,600"],
                        ["Total equity", "36,000"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_AB_1",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_AB_2",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
            ],
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
        assert len(bs_ev["extraction_failures"]) == 1
        fail_entry = bs_ev["extraction_failures"][0]
        assert fail_entry["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        # Second unqualified heading MUST NOT inherit GROUP scope!
        assert fail_entry["reporting_scopes"] == []
        assert "GROUP" not in fail_entry["reporting_scopes"]

        # Cleanly extracted GROUP Balance Sheet facts are persisted, and genuinely absent GROUP
        # Balance Sheet metrics (e.g. CORP_TOTAL_DEBT) are NOT marked blocked by OPEN exception!
        grp_assets = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_assets is not None
        assert grp_assets.value_status == ValueStatus.REPORTED.value
        assert grp_assets.normalized_value == Decimal("43600.000000")

        grp_debt_unav = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.metric_code == "CORP_TOTAL_DEBT",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_debt_unav is not None
        assert grp_debt_unav.value_status == ValueStatus.UNAVAILABLE.value
        assert grp_debt_unav.unavailable_reason is not None
        assert "OPEN ingestion exception" not in grp_debt_unav.unavailable_reason


def test_audit_pr1_negative_controls_preserve_valid_group_and_company_scope_inference(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """Negative controls: valid single-heading GROUP/COMPANY & explicit column scopes still work."""
    from cse_fia.db import GroupStatementAvailability

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_audit_pr1_neg_ctrl"

    # Control A: Single-heading GROUP page with untitled bare-year table + Board sign-off sentence
    #            mentioning "Company" at bottom of page -> valid GROUP facts persisted!
    rep_grp_ok = "ACL_AR_2025_CTRL_GRP_BARE_OK"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_grp_ok,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_CTRL_GRP_BARE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025", "2024"],
                        ["Total assets", "43,600", "40,100"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_CTRL_GRP_HDR",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_CTRL_SIGNOFF",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="TEXT",
                    text="Signed on behalf of the Board of Directors of the Company:",
                    source_engine="docling",
                ),
            ],
        )
        res_grp = normalize_extracted_report(session, rep_grp_ok, cache_root=cache_root)
        assert res_grp.new_exception_ids == ()

    with factory() as verify_session:
        rep_g = verify_session.get(AnnualReport, rep_grp_ok)
        assert rep_g is not None
        assert rep_g.group_statement_availability == GroupStatementAvailability.DETECTED.value
        grp_reported = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_grp_ok,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert len(grp_reported) == 2
        assert all(f.reporting_scope == ReportingScope.GROUP.value for f in grp_reported)

    # Control B: Valid standalone COMPANY report with single-heading COMPANY pages & untitled
    #            bare-year tables -> valid COMPANY facts persisted & NOT_DETECTED!
    rep_cmp_ok = "JKH_AR_2025_CTRL_CMP_BARE_OK"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_cmp_ok,
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_CTRL_CMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 March (Rs. Mn)", "2025"],
                        ["Revenue", "18,000"],
                    ],
                ),
                _make_table(
                    table_id="T_CTRL_CMP_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025"],
                        ["Total assets", "25,000"],
                    ],
                ),
            ],
            prose_by_page={
                118: "COMPANY STATEMENT OF PROFIT OR LOSS",
                120: "COMPANY STATEMENT OF FINANCIAL POSITION",
            },
        )
        res_cmp = normalize_extracted_report(session, rep_cmp_ok, cache_root=cache_root)
        assert res_cmp.new_exception_ids == ()

    with factory() as verify_session:
        rep_c = verify_session.get(AnnualReport, rep_cmp_ok)
        assert rep_c is not None
        assert rep_c.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        cmp_facts = list(
            verify_session.scalars(
                select(FinancialFact).where(FinancialFact.source_report_id == rep_cmp_ok)
            ).all()
        )
        assert all(f.reporting_scope == ReportingScope.COMPANY.value for f in cmp_facts)
        assert sum(1 for f in cmp_facts if f.value_status == ValueStatus.REPORTED.value) == 2

    # Control C: Explicit per-column scopes (Group 2025 | Company 2025) on an untitled table
    #            still succeed cleanly even when page prose contains conflicting scope banners!
    rep_col_ok = "HNB_AR_2024_CTRL_EXPLICIT_COLS_OK"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_col_ok,
            ticker="HNB",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_CTRL_EXPLICIT_COLS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "Group 2024", "Bank 2024"],
                        ["Total assets", "2,100,000", "1,850,000"],
                    ],
                )
            ],
            prose_by_page={120: "The Group\nStatement of Financial Position\nThe Bank"},
        )
        res_col = normalize_extracted_report(session, rep_col_ok, cache_root=cache_root)
        assert res_col.new_exception_ids == ()

    with factory() as verify_session:
        col_reported = {
            f.reporting_scope: f.normalized_value
            for f in verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_col_ok,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        }
        assert col_reported == {
            ReportingScope.GROUP.value: Decimal("2100000.000000"),
            ReportingScope.COMPANY.value: Decimal("1850000.000000"),
        }


def test_final_audit_01_narrative_prose_group_expanded_operations_fails_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-01 (1): Narrative prose 'the Group expanded operations' never assigns GROUP."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import extract_unambiguous_page_prose_scope

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_01_expanded"
    rep_id = "ACL_AR_2025_FINAL_01_EXPANDED"

    narrative_prose = (
        "STATEMENT OF FINANCIAL POSITION\n"
        "During the year under review, the Group expanded operations into new markets\n"
        "while maintaining strong liquidity across all segments."
    )
    assert extract_unambiguous_page_prose_scope(narrative_prose) is None

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_FINAL_01_CMP_BARE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025", "2024"],
                        ["Total assets", "12,400", "11,200"],
                        ["Total liabilities", "4,100", "3,800"],
                        ["Total equity", "8,300", "7,400"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_F01_MERGED_HDR_NARR",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="TEXT",
                    text=narrative_prose,
                    source_engine="docling",
                )
            ],
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        reported_facts = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert reported_facts == []
        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(open_excs) == 1
        assert "[AMBIGUOUS_TABLE_HEADERS]" in open_excs[0].details


def test_final_audit_01_hard_wrapped_unpunctuated_narrative_and_captions_fail_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-01 (2): Hard-wrapped unpunctuated narrative, captions & TOC fail closed."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import extract_unambiguous_page_prose_scope

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_01_wrapped"

    rejected_samples = [
        (
            "The Group recorded strong profit growth across regional markets\n"
            "while sustaining healthy cash generation throughout the period"
        ),
        "Group revenue increased by 15 percent during the financial year",
        "Figure 4: Revenue trend - the Group",
        "Table 2 - Borrowings of ACL Cables PLC - Group",
        "Contents\nConsolidated Statement of Financial Position ............ 118",
        (
            "The Company achieved higher export volumes in core cable lines\n"
            "despite volatile copper prices in international markets"
        ),
    ]
    for sample in rejected_samples:
        assert extract_unambiguous_page_prose_scope(sample) is None, f"Failed to reject: {sample!r}"

    rep_id = "ACL_AR_2025_FINAL_01_WRAPPED"
    wrapped_unpunctuated_prose = (
        "Balance Sheet\n"
        "The Group recorded strong profit growth across regional markets\n"
        "while sustaining healthy cash generation throughout the period\n"
        "Figure 4: Asset mix - the Group"
    )
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_FINAL_01_WRAPPED",
                    pdf_page_index=122,
                    printed_page_label="120",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025"],
                        ["Total assets", "14,900"],
                    ],
                )
            ],
            prose_by_page={122: wrapped_unpunctuated_prose},
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        reported_cnt = verify_session.scalar(
            select(func.count())
            .select_from(FinancialFact)
            .where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.value_status == ValueStatus.REPORTED.value,
            )
        )
        assert reported_cnt == 0


def test_final_audit_01_genuine_standalone_group_and_company_banners_succeed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-01 (3): Genuine standalone GROUP and COMPANY banners resolve cleanly."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import extract_unambiguous_page_prose_scope

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_01_banners"

    assert (
        extract_unambiguous_page_prose_scope("The Group\nStatement of Financial Position")
        == ReportingScope.GROUP
    )
    assert (
        extract_unambiguous_page_prose_scope(
            "Consolidated Financial Statements\nStatement of Cash Flows"
        )
        == ReportingScope.GROUP
    )
    assert (
        extract_unambiguous_page_prose_scope("ACL CABLES PLC - GROUP\nIncome Statement")
        == ReportingScope.GROUP
    )
    assert (
        extract_unambiguous_page_prose_scope(
            "STATEMENT OF PROFIT OR LOSS\nAND OTHER COMPREHENSIVE INCOME - GROUP"
        )
        == ReportingScope.GROUP
    )
    assert (
        extract_unambiguous_page_prose_scope("The Company\nStatement of Financial Position")
        == ReportingScope.COMPANY
    )
    assert (
        extract_unambiguous_page_prose_scope(
            "CEYLON TOBACCO COMPANY PLC - COMPANY\nStatement of Profit or Loss"
        )
        == ReportingScope.COMPANY
    )

    # Persist GROUP via standalone "The Group" banner + unqualified heading
    rep_grp = "ACL_AR_2025_FINAL_01_BANNER_GRP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_grp,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_F01_BANNER_GRP",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025"],
                        ["Total assets", "43,600"],
                    ],
                )
            ],
            prose_by_page={120: "The Group\nStatement of Financial Position"},
        )
        res_g = normalize_extracted_report(session, rep_grp, cache_root=cache_root)
        assert res_g.new_exception_ids == ()

    with factory() as verify_session:
        rep_g = verify_session.get(AnnualReport, rep_grp)
        assert rep_g is not None
        assert rep_g.group_statement_availability == GroupStatementAvailability.DETECTED.value
        fact_g = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_grp,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert fact_g is not None
        assert fact_g.value_status == ValueStatus.REPORTED.value
        assert fact_g.normalized_value == Decimal("43600.000000")

    # Persist COMPANY via standalone "The Company" banner + unqualified heading
    rep_cmp = "JKH_AR_2025_FINAL_01_BANNER_CMP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_cmp,
            ticker="JKH",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_F01_BANNER_CMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 March (Rs. Mn)", "2025"],
                        ["Revenue", "18,500"],
                    ],
                ),
                _make_table(
                    table_id="T_F01_BANNER_CMP_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025"],
                        ["Total assets", "25,200"],
                    ],
                ),
            ],
            prose_by_page={
                118: "The Company\nStatement of Profit or Loss",
                120: "The Company\nStatement of Financial Position",
            },
        )
        res_c = normalize_extracted_report(session, rep_cmp, cache_root=cache_root)
        assert res_c.new_exception_ids == ()

    with factory() as verify_session:
        rep_c = verify_session.get(AnnualReport, rep_cmp)
        assert rep_c is not None
        assert rep_c.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        fact_c = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_cmp,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.COMPANY.value,
            )
        )
        assert fact_c is not None
        assert fact_c.value_status == ValueStatus.REPORTED.value
        assert fact_c.normalized_value == Decimal("25200.000000")


def test_final_audit_02_multipage_group_statement_missing_continuation_page_not_suppressed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-02 (4): Clean GROUP page 118 never suppresses missing continuation page 120."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_02_multipage"
    rep_id = "ACL_AR_2025_FINAL_02_MULTIPAGE"

    # Page 118: Consolidated Balance Sheet Assets table extracted cleanly.
    # Page 120: Continuation page ("STATEMENT OF FINANCIAL POSITION (CONTINUED)") with 0 extracted
    #           tables where Liabilities & Equity failed extraction!
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_F02_P118_ASSETS_OK",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,654"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_F02_P118_HDR",
                    pdf_page_index=118,
                    printed_page_label="116",
                    display_page_label="116",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_F02_P120_CONT_HDR",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION (CONTINUED)",
                    source_engine="docling",
                ),
            ],
        )
        res = normalize_extracted_report(session, rep_id, cache_root=cache_root)
        assert len(res.new_exception_ids) == 1

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
        assert len(bs_ev["extraction_failures"]) == 1
        fail_entry = bs_ev["extraction_failures"][0]
        assert fail_entry["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        assert fail_entry["pdf_page_index"] == 120
        assert fail_entry["printed_page_label"] == "118"
        # Page 120 had NO clean GROUP table, so it MUST fail closed with GROUP in reporting_scopes!
        assert fail_entry["reporting_scopes"] == ["COMPANY", "GROUP"]
        assert bs_ev["pdf_page_indices"] == [118, 120]
        assert "COMMON_TOTAL_LIABILITIES" in fail_entry["affected_metric_codes"]
        assert "COMMON_TOTAL_EQUITY" in fail_entry["affected_metric_codes"]
        exc_id = fail_entry["exception_id"]
        persisted_exc = verify_session.get(IngestionException, exc_id)
        assert persisted_exc is not None
        assert persisted_exc.resolution_status == ExceptionResolutionStatus.OPEN.value

        # Page 118 Total Assets remains REPORTED under GROUP
        grp_assets = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_assets is not None
        assert grp_assets.value_status == ValueStatus.REPORTED.value
        assert grp_assets.normalized_value == Decimal("43654.000000")

        # Missing continuation-page GROUP Balance Sheet metrics MUST cite the OPEN exception ID so
        # Stage 6 detects the partial GROUP Balance Sheet extraction failure!
        for missing_code in ("COMMON_TOTAL_LIABILITIES", "COMMON_TOTAL_EQUITY"):
            miss_fact = verify_session.scalar(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.metric_code == missing_code,
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
            )
            assert miss_fact is not None
            assert miss_fact.value_status == ValueStatus.UNAVAILABLE.value
            assert miss_fact.unavailable_reason is not None
            assert "OPEN ingestion exception" in miss_fact.unavailable_reason
            assert exc_id in miss_fact.unavailable_reason


def test_final_audit_02_same_page_clean_group_table_plus_unqualified_second_heading(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-02 (5): Same-page clean GROUP table still prevents false GROUP blame."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_02_samepage"
    rep_id = "ACL_AR_2025_FINAL_02_SAMEPAGE"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_F02_SAMEPAGE_GRP_OK",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,600"],
                        ["Total liabilities", "7,600"],
                        ["Total equity", "36,000"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_F02_SP_1",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_F02_SP_2",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
            ],
        )
        res = normalize_extracted_report(session, rep_id, cache_root=cache_root)
        assert len(res.new_exception_ids) == 1

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
        assert len(bs_ev["extraction_failures"]) == 1
        assert bs_ev["extraction_failures"][0]["reporting_scopes"] == []

        grp_debt = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.metric_code == "CORP_TOTAL_DEBT",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_debt is not None
        assert grp_debt.value_status == ValueStatus.UNAVAILABLE.value
        assert grp_debt.unavailable_reason is not None
        assert "OPEN ingestion exception" not in grp_debt.unavailable_reason


def test_final_audit_03_legal_entity_names_do_not_trigger_false_scope_conflicts(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """FINAL-AUDIT-03: COMPANY PLC / BANK PLC / LIMITED / LTD never cause false conflicts."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import (
        extract_scope_token,
        extract_unambiguous_page_prose_scope,
    )

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_final_audit_03_entities"

    # Legal entity names alone carry NO standalone reporting-scope token
    for entity_name in (
        "CEYLON TOBACCO COMPANY PLC",
        "DFCC BANK PLC",
        "ABC FINANCE COMPANY LIMITED",
        "ABC FINANCE COMPANY (PVT) LTD",
        "XYZ HOLDINGS GROUP LTD.",
        "COMMERCIAL BANK OF CEYLON PLC",
    ):
        assert extract_scope_token(entity_name) is None, f"Entity leaked scope: {entity_name!r}"
        assert (
            extract_unambiguous_page_prose_scope(f"{entity_name}\nSTATEMENT OF FINANCIAL POSITION")
            is None
        )

    # Genuine conflict alongside an entity name MUST still fail closed (conflict detection intact!)
    assert (
        extract_unambiguous_page_prose_scope(
            "CEYLON TOBACCO COMPANY PLC\nCONSOLIDATED STATEMENT OF FINANCIAL POSITION\nThe Company"
        )
        is None
    )

    # End-to-end persistence 1: COMPANY PLC + BANK PLC + LIMITED + LTD headers on Consolidated
    # pages with untitled bare-year tables -> zero false conflicts, GROUP REPORTED facts persisted!
    rep_grp = "DIAL_AR_2024_FINAL_03_ENTITIES_GRP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_grp,
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_F03_CTC_BS",
                    pdf_page_index=110,
                    printed_page_label="108",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2024"],
                        ["Total assets", "62,000"],
                    ],
                ),
                _make_table(
                    table_id="T_F03_BANK_PL",
                    pdf_page_index=112,
                    printed_page_label="110",
                    title=None,
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2024"],
                        ["Revenue", "184,000"],
                    ],
                ),
                _make_table(
                    table_id="T_F03_LTD_CF",
                    pdf_page_index=114,
                    printed_page_label="112",
                    title=None,
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2024"],
                        ["Net cash generated from operating activities", "48,500"],
                    ],
                ),
            ],
            prose_by_page={
                110: "CEYLON TOBACCO COMPANY PLC\nCONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                112: "DFCC BANK PLC\nCONSOLIDATED STATEMENT OF PROFIT OR LOSS",
                114: (
                    "ABC FINANCE COMPANY LIMITED\n"
                    "XYZ HOLDINGS COMPANY LTD\n"
                    "CONSOLIDATED STATEMENT OF CASH FLOWS"
                ),
            },
        )
        res_grp = normalize_extracted_report(session, rep_grp, cache_root=cache_root)
        assert res_grp.new_exception_ids == ()

    with factory() as verify_session:
        persisted_grp = verify_session.get(AnnualReport, rep_grp)
        assert persisted_grp is not None
        assert (
            persisted_grp.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        grp_reported = {
            f.metric_code: (f.reporting_scope, f.normalized_value)
            for f in verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_grp,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        }
        assert grp_reported == {
            "COMMON_TOTAL_ASSETS": (ReportingScope.GROUP.value, Decimal("62000.000000")),
            "CORP_REVENUE": (ReportingScope.GROUP.value, Decimal("184000.000000")),
            "CORP_OCF": (ReportingScope.GROUP.value, Decimal("48500.000000")),
        }

    # End-to-end persistence 2: Entity ending in GROUP LTD. + genuine COMPANY statement heading ->
    # resolves COMPANY cleanly with NOT_DETECTED (negative control for COMPANY detection)!
    rep_cmp = "DIAL_AR_2023_FINAL_03_GROUP_LTD_CMP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_cmp,
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_F03_CMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2023"],
                        ["Revenue", "180,000"],
                    ],
                ),
                _make_table(
                    table_id="T_F03_CMP_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2023"],
                        ["Total assets", "60,500"],
                    ],
                ),
            ],
            prose_by_page={
                118: "XYZ HOLDINGS GROUP LTD.\nCOMPANY STATEMENT OF PROFIT OR LOSS",
                120: "XYZ HOLDINGS GROUP LTD\nCOMPANY STATEMENT OF FINANCIAL POSITION",
            },
        )
        res_cmp = normalize_extracted_report(session, rep_cmp, cache_root=cache_root)
        assert res_cmp.new_exception_ids == ()

    with factory() as verify_session:
        persisted_cmp = verify_session.get(AnnualReport, rep_cmp)
        assert persisted_cmp is not None
        assert (
            persisted_cmp.group_statement_availability
            == GroupStatementAvailability.NOT_DETECTED.value
        )
        cmp_reported = {
            f.metric_code: (f.reporting_scope, f.normalized_value)
            for f in verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_cmp,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        }
        assert cmp_reported == {
            "CORP_REVENUE": (ReportingScope.COMPANY.value, Decimal("180000.000000")),
            "COMMON_TOTAL_ASSETS": (ReportingScope.COMPANY.value, Decimal("60500.000000")),
        }

    # End-to-end persistence 3: Entity name alone + unqualified heading + bare-year table MUST
    # fail closed rather than guessing COMPANY from "CEYLON TOBACCO COMPANY PLC"!
    rep_unqual = "DIAL_AR_2022_FINAL_03_ENTITY_ONLY_FAILS_CLOSED"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_unqual,
            ticker="DIAL",
            fiscal_year=2022,
            period_end_date=date(2022, 12, 31),
            tables=[
                _make_table(
                    table_id="T_F03_UNQUAL",
                    pdf_page_index=122,
                    printed_page_label="120",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2022"],
                        ["Total assets", "60,500"],
                    ],
                )
            ],
            prose_by_page={122: "CEYLON TOBACCO COMPANY PLC\nSTATEMENT OF FINANCIAL POSITION"},
        )
        normalize_extracted_report(session, rep_unqual, cache_root=cache_root)

    with factory() as verify_session:
        persisted_unq = verify_session.get(AnnualReport, rep_unqual)
        assert persisted_unq is not None
        assert (
            persisted_unq.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        unq_reported = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_unqual,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert unq_reported == []


def test_new_defect_01_wrapped_narrative_orphan_lines_and_table_title_captions_fail_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """NEW-DEFECT-01: Wrapped narrative orphan lines & table_title captions never assign scope."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import (
        extract_positive_title_or_banner_scopes,
        extract_unambiguous_page_prose_scope,
    )

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_new_defect_01"

    # 1A. Wrapped narrative paragraphs where "the Group" or uppercase "Group" lands on its own line
    for wrapped_prose in (
        (
            "STATEMENT OF FINANCIAL POSITION\n"
            "During the year under review, operations were expanded across\n"
            "the Group\n"
            "to strengthen export capacity"
        ),
        (
            "STATEMENT OF FINANCIAL POSITION\n"
            "During the year under review, operations were expanded across the\n"
            "Group\n"
            "to strengthen export capacity"
        ),
        (
            "STATEMENT OF FINANCIAL POSITION\n"
            "During the year under review domestic manufacturing helped\n"
            "Group\n"
            "Sri Lanka exports grow"
        ),
    ):
        assert extract_unambiguous_page_prose_scope(wrapped_prose) is None

    # 1B. Captions, narrative sentences & footer sign-offs in table_title yield empty scope set
    for bad_title in (
        "Figure 4: Asset growth across the Group expanded operations",
        "Table 4: Five-year asset trend of the Group",
        "During the year, the Group expanded operations",
        "Signed on behalf of the Board of Directors of the Company:",
    ):
        assert extract_positive_title_or_banner_scopes(bad_title) == frozenset()

    # End-to-end: wrapped orphan "the Group" + caption table_title on bare-year COMPANY table ->
    # fails closed with 0 REPORTED facts!
    rep_fail = "ACL_AR_2025_ND01_WRAPPED_AND_CAPTION"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_fail,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_ND01_WRAPPED",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 March (Rs. Mn)", "2025", "2024"],
                        ["Revenue", "17,330", "13,889"],
                    ],
                ),
                _make_table(
                    table_id="T_ND01_CAPTION_TITLE",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Figure 4: Asset growth across the Group expanded operations",
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2025", "2024"],
                        ["Total assets", "18,710", "17,381"],
                    ],
                ),
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_ND01_P118",
                    pdf_page_index=118,
                    printed_page_label="116",
                    display_page_label="116",
                    segment_type="OCR_TEXT",
                    text=(
                        "STATEMENT OF PROFIT OR LOSS\n"
                        "During the year under review, operations were expanded across\n"
                        "the Group\n"
                        "to strengthen export capacity"
                    ),
                    source_engine="ocrmac",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_ND01_P120_HDR",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_ND01_P120_CAP",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="CAPTION",
                    text="The Group",
                    source_engine="docling",
                ),
            ],
        )
        normalize_extracted_report(session, rep_fail, cache_root=cache_root)

    with factory() as verify_session:
        rep_row = verify_session.get(AnnualReport, rep_fail)
        assert rep_row is not None
        assert (
            rep_row.group_statement_availability == GroupStatementAvailability.INDETERMINATE.value
        )
        reported_rows = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_fail,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert reported_rows == []
        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_fail,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(open_excs) == 2
        assert all("[AMBIGUOUS_TABLE_HEADERS]" in e.details for e in open_excs)

    # Negative control: wrapped footer sign-off ("Signed on behalf of the Board of Directors of\n
    # the Company" / "... of the\nCompany") on a valid CONSOLIDATED page MUST NOT trigger a false
    # COMPANY conflict!
    rep_ctrl = "ACL_AR_2024_ND01_WRAPPED_SIGNOFF_OK"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_ctrl,
            ticker="ACL",
            fiscal_year=2024,
            period_end_date=date(2024, 3, 31),
            tables=[
                _make_table(
                    table_id="T_ND01_CTRL_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 March (Rs. Mn)", "2024"],
                        ["Total assets", "38,268"],
                    ],
                )
            ],
            prose_by_page={
                120: (
                    "CONSOLIDATED STATEMENT OF FINANCIAL POSITION\n"
                    "Signed on behalf of the Board of Directors of the\n"
                    "Company"
                )
            },
        )
        res_ctrl = normalize_extracted_report(session, rep_ctrl, cache_root=cache_root)
        assert res_ctrl.new_exception_ids == ()

    with factory() as verify_session:
        grp_asset = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_ctrl,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_asset is not None
        assert grp_asset.value_status == ValueStatus.REPORTED.value
        assert grp_asset.normalized_value == Decimal("38268.000000")


def test_new_defect_02_same_line_and_detached_group_company_conflicts_fail_closed(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """NEW-DEFECT-02: Same-line & detached dual-scope GROUP+COMPANY conflicts fail closed."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import extract_unambiguous_page_prose_scope

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_new_defect_02"

    for conflict_prose in (
        "STATEMENT OF FINANCIAL POSITION - GROUP / COMPANY\nThe Group",
        "CONSOLIDATED STATEMENT OF FINANCIAL POSITION\nGroup   Company",
        "CONSOLIDATED AND COMPANY FINANCIAL STATEMENTS\nThe Group\nSTATEMENT OF FINANCIAL POSITION",
        (
            "CONSOLIDATED AND SEPARATE FINANCIAL STATEMENTS\n"
            "The Group\n"
            "STATEMENT OF FINANCIAL POSITION"
        ),
        "DFCC BANK PLC - GROUP / BANK\nThe Group\nINCOME STATEMENT",
    ):
        assert extract_unambiguous_page_prose_scope(conflict_prose) is None, (
            f"Conflict disappeared on: {conflict_prose!r}"
        )

    # End-to-end: dual-scope table_title AND detached "Group   Company" prose spanner MUST fail
    # closed even when "The Group" or "CONSOLIDATED ..." also appears on the page!
    rep_id = "DIAL_AR_2024_ND02_DUAL_CONFLICT"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_ND02_TITLE_CONFLICT",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="Statement of Profit or Loss - Group and Company (Rs. Mn)",
                    rows=[
                        ["For the year ended 31 December", "2024"],
                        ["Revenue", "184,000"],
                    ],
                ),
                _make_table(
                    table_id="T_ND02_SPANNER_CONFLICT",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2024"],
                        ["Total assets", "62,000"],
                    ],
                ),
            ],
            prose_by_page={
                118: "The Group\nStatement of Profit or Loss",
                120: "CONSOLIDATED STATEMENT OF FINANCIAL POSITION\nGroup   Company",
            },
        )
        normalize_extracted_report(session, rep_id, cache_root=cache_root)

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        # Positive CONSOLIDATED heading on p.120 establishes DETECTED (no COMPANY fallback),
        # while BOTH bare-year tables fail closed with 0 REPORTED facts!
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        reported = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert reported == []
        open_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_id,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        amb_hdr_excs = [e for e in open_excs if "[AMBIGUOUS_TABLE_HEADERS]" in e.details]
        assert len(amb_hdr_excs) == 2

    # Sub-case B: Dual-scope headings/spanners without standalone CONSOLIDATED heading ->
    # INDETERMINATE + 0 REPORTED facts + 2 [AMBIGUOUS_TABLE_HEADERS] OPEN exceptions!
    rep_indet = "DIAL_AR_2023_ND02_INDETERMINATE"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_indet,
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_ND02_B_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2023"],
                        ["Revenue", "170,000"],
                    ],
                ),
                _make_table(
                    table_id="T_ND02_B_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2023"],
                        ["Total assets", "58,000"],
                    ],
                ),
            ],
            prose_by_page={
                118: "STATEMENT OF PROFIT OR LOSS - GROUP / COMPANY\nThe Group",
                120: "STATEMENT OF FINANCIAL POSITION\nGroup   Company",
            },
        )
        normalize_extracted_report(session, rep_indet, cache_root=cache_root)

    with factory() as verify_session:
        rep_ind_row = verify_session.get(AnnualReport, rep_indet)
        assert rep_ind_row is not None
        assert (
            rep_ind_row.group_statement_availability
            == GroupStatementAvailability.INDETERMINATE.value
        )
        ind_reported = list(
            verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_indet,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        )
        assert ind_reported == []
        ind_excs = list(
            verify_session.scalars(
                select(IngestionException).where(
                    IngestionException.report_id == rep_indet,
                    IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
                )
            ).all()
        )
        assert len(ind_excs) == 2
        assert all("[AMBIGUOUS_TABLE_HEADERS]" in e.details for e in ind_excs)


def test_new_defect_03_intermediate_descriptor_cse_entity_names_and_statutory_banks(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """NEW-DEFECT-03: CSE entities with intermediate descriptors never leak or mask scope."""
    from cse_fia.db import GroupStatementAvailability
    from cse_fia_ingestion.header_and_unit_parser import (
        extract_scope_token,
        extract_unambiguous_page_prose_scope,
    )

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_new_defect_03"

    tricky_entities = (
        "MERCHANT BANK OF SRI LANKA & FINANCE PLC",
        "ABC GROUP HOLDINGS PLC",
        "CEYLON COMPANY HOLDINGS PLC",
        "TOKYO CEMENT COMPANY (LANKA) PLC",
        "HOUSING DEVELOPMENT FINANCE CORPORATION BANK OF SRI LANKA",
        "PEOPLE'S BANK",
        "NATIONAL SAVINGS BANK",
    )
    for ent in tricky_entities:
        assert extract_scope_token(ent) is None, f"Entity leaked scope: {ent!r}"
        assert (
            extract_unambiguous_page_prose_scope(f"{ent}\nSTATEMENT OF FINANCIAL POSITION") is None
        )
        unq_hdr = flatten_table_headers(
            [["As at 31 March (Rs. Mn)", "2025"], ["Total assets", "10,000"]],
            report_fiscal_year=2025,
            company_fye=FiscalYearEndMMDD.MAR_31,
            table_title=f"{ent} - Statement of Financial Position",
        )
        assert unq_hdr.context_scope is None
        assert unq_hdr.is_valid_annual_grid is False

    # Genuine statement-leading scope tokens before entity names still resolve cleanly
    assert (
        extract_scope_token("COMPANY BALANCE SHEET - CEYLON TOBACCO COMPANY PLC")
        == ReportingScope.COMPANY
    )
    assert (
        extract_scope_token("GROUP STATEMENT OF PROFIT OR LOSS OF ABC GROUP HOLDINGS PLC")
        == ReportingScope.GROUP
    )

    # End-to-end: "MERCHANT BANK OF SRI LANKA & FINANCE PLC - CONSOLIDATED" and
    # "CEYLON COMPANY HOLDINGS PLC - Consolidated Statement of Profit or Loss" resolve GROUP;
    # "ABC GROUP HOLDINGS PLC - COMPANY" resolves COMPANY!
    rep_grp = "DIAL_AR_2024_ND03_MBSL_GRP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_grp,
            ticker="DIAL",
            fiscal_year=2024,
            period_end_date=date(2024, 12, 31),
            tables=[
                _make_table(
                    table_id="T_ND03_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title="CEYLON COMPANY HOLDINGS PLC - Consolidated Statement of Profit or Loss",
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2024"],
                        ["Revenue", "190,000"],
                    ],
                ),
                _make_table(
                    table_id="T_ND03_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2024"],
                        ["Total assets", "75,000"],
                    ],
                ),
            ],
            prose_by_page={
                120: (
                    "MERCHANT BANK OF SRI LANKA & FINANCE PLC - CONSOLIDATED\n"
                    "STATEMENT OF FINANCIAL POSITION"
                )
            },
        )
        res_g = normalize_extracted_report(session, rep_grp, cache_root=cache_root)
        assert res_g.new_exception_ids == ()

    with factory() as verify_session:
        rep_g = verify_session.get(AnnualReport, rep_grp)
        assert rep_g is not None
        assert rep_g.group_statement_availability == GroupStatementAvailability.DETECTED.value
        grp_map = {
            f.metric_code: (f.reporting_scope, f.normalized_value)
            for f in verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_grp,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        }
        assert grp_map == {
            "CORP_REVENUE": (ReportingScope.GROUP.value, Decimal("190000.000000")),
            "COMMON_TOTAL_ASSETS": (ReportingScope.GROUP.value, Decimal("75000.000000")),
        }

    rep_cmp = "DIAL_AR_2023_ND03_GRP_HOLDINGS_CMP"
    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_cmp,
            ticker="DIAL",
            fiscal_year=2023,
            period_end_date=date(2023, 12, 31),
            tables=[
                _make_table(
                    table_id="T_ND03_CMP_PL",
                    pdf_page_index=118,
                    printed_page_label="116",
                    title=None,
                    rows=[
                        ["For the year ended 31 December (Rs. Mn)", "2023"],
                        ["Revenue", "160,000"],
                    ],
                ),
                _make_table(
                    table_id="T_ND03_CMP_BS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title=None,
                    rows=[
                        ["As at 31 December (Rs. Mn)", "2023"],
                        ["Total assets", "68,000"],
                    ],
                ),
            ],
            prose_by_page={
                118: "ABC GROUP HOLDINGS PLC - COMPANY\nSTATEMENT OF PROFIT OR LOSS",
                120: "ABC GROUP HOLDINGS PLC - COMPANY\nSTATEMENT OF FINANCIAL POSITION",
            },
        )
        res_c = normalize_extracted_report(session, rep_cmp, cache_root=cache_root)
        assert res_c.new_exception_ids == ()

    with factory() as verify_session:
        rep_c = verify_session.get(AnnualReport, rep_cmp)
        assert rep_c is not None
        assert rep_c.group_statement_availability == GroupStatementAvailability.NOT_DETECTED.value
        cmp_map = {
            f.metric_code: (f.reporting_scope, f.normalized_value)
            for f in verify_session.scalars(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_cmp,
                    FinancialFact.value_status == ValueStatus.REPORTED.value,
                )
            ).all()
        }
        assert cmp_map == {
            "CORP_REVENUE": (ReportingScope.COMPANY.value, Decimal("160000.000000")),
            "COMMON_TOTAL_ASSETS": (ReportingScope.COMPANY.value, Decimal("68000.000000")),
        }


def test_new_defect_04_same_page_continued_subtable_failure_preserves_group_attribution(
    seeded_db: tuple[str, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """NEW-DEFECT-04: Explicit (CONTINUED)/(CONTD.) sub-table failure on same page is not hidden."""
    from cse_fia.db import GroupStatementAvailability, StatementGroupDetectionState

    _db_url, factory = seeded_db
    cache_root = tmp_path / "cache_new_defect_04"
    rep_id = "ACL_AR_2025_ND04_SAMEPAGE_CONT"

    with factory() as session:
        _stage_report_and_cache(
            session,
            cache_root,
            report_id=rep_id,
            ticker="ACL",
            fiscal_year=2025,
            period_end_date=date(2025, 3, 31),
            tables=[
                _make_table(
                    table_id="T_ND04_PART1_ASSETS",
                    pdf_page_index=120,
                    printed_page_label="118",
                    title="Consolidated Statement of Financial Position (Rs. Mn)",
                    rows=[
                        ["As at 31 March", "Group 2025"],
                        ["Total assets", "43,654"],
                    ],
                )
            ],
            custom_prose_segments=[
                ProseSegmentArtifact(
                    segment_id="SEG_ND04_H1",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="CONSOLIDATED STATEMENT OF FINANCIAL POSITION",
                    source_engine="docling",
                ),
                ProseSegmentArtifact(
                    segment_id="SEG_ND04_H2_CONT",
                    pdf_page_index=120,
                    printed_page_label="118",
                    display_page_label="118",
                    segment_type="SECTION_HEADER",
                    text="STATEMENT OF FINANCIAL POSITION (CONTINUED)",
                    source_engine="docling",
                ),
            ],
        )
        res = normalize_extracted_report(session, rep_id, cache_root=cache_root)
        assert len(res.new_exception_ids) == 1

    with factory() as verify_session:
        persisted_rep = verify_session.get(AnnualReport, rep_id)
        assert persisted_rep is not None
        assert (
            persisted_rep.group_statement_availability == GroupStatementAvailability.DETECTED.value
        )
        assert persisted_rep.group_statement_evidence_json is not None
        ev = json.loads(persisted_rep.group_statement_evidence_json)
        bs_ev = ev["statements"]["BALANCE_SHEET"]
        assert bs_ev["state"] == StatementGroupDetectionState.GROUP_DETECTED.value
        assert len(bs_ev["extraction_failures"]) == 1
        fail_entry = bs_ev["extraction_failures"][0]
        assert fail_entry["failure_code"] == "PROSE_ONLY_MISSING_TABLE"
        assert fail_entry["reporting_scopes"] == ["COMPANY", "GROUP"]
        exc_id = fail_entry["exception_id"]

        grp_assets = verify_session.scalar(
            select(FinancialFact).where(
                FinancialFact.source_report_id == rep_id,
                FinancialFact.metric_code == "COMMON_TOTAL_ASSETS",
                FinancialFact.reporting_scope == ReportingScope.GROUP.value,
            )
        )
        assert grp_assets is not None
        assert grp_assets.value_status == ValueStatus.REPORTED.value
        assert grp_assets.normalized_value == Decimal("43654.000000")

        for missing_code in ("COMMON_TOTAL_LIABILITIES", "COMMON_TOTAL_EQUITY"):
            miss_fact = verify_session.scalar(
                select(FinancialFact).where(
                    FinancialFact.source_report_id == rep_id,
                    FinancialFact.metric_code == missing_code,
                    FinancialFact.reporting_scope == ReportingScope.GROUP.value,
                )
            )
            assert miss_fact is not None
            assert miss_fact.value_status == ValueStatus.UNAVAILABLE.value
            assert miss_fact.unavailable_reason is not None
            assert "OPEN ingestion exception" in miss_fact.unavailable_reason
            assert exc_id in miss_fact.unavailable_reason
