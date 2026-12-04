"""Canonical company catalog, 19-metric registry, glossary tooltips, and starter prompts.

Implements the authoritative Stage 05 T-004 seed definitions matching:
  * ``docs/00-project-overview/product-scope.md`` & ``FR-001`` / ``FR-002`` (11 CSE companies)
  * ``docs/03-data/financial-metric-catalog.md`` & ``OQ-008`` (19 core metrics + supporting
    reported statement line-item inputs for deterministic Python calculations)
  * ``docs/00-project-overview/project-glossary.md`` & ``FR-006`` (1:1 beginner tooltips)
  * ``FR-019`` & ``docs/06-api/api-overview.md`` (curated beginner starter prompts)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from cse_fia.db.enums import (
    ApplicableSchema,
    DefaultValueOrigin,
    FiscalYearEndMMDD,
    NormalizedUnit,
    SectorSchema,
)


class MetricCategory(StrEnum):
    """Logical grouping of ``METRIC_DEFINITION`` codes."""

    VALUATION = "VALUATION"
    BANK_CORE = "BANK_CORE"
    CORPORATE_CORE = "CORPORATE_CORE"
    SUPPORTING_INPUT = "SUPPORTING_INPUT"


class StarterPromptSurface(StrEnum):
    """UI surface where a curated beginner starter prompt is displayed (FR-019)."""

    COMPANY_BANK = "COMPANY_BANK"
    COMPANY_CORPORATE = "COMPANY_CORPORATE"
    PEER_COMPARISON = "PEER_COMPARISON"


@dataclass(frozen=True, slots=True)
class CompanySeedSpec:
    """Immutable seed specification for one curated CSE company."""

    ticker: str
    legal_name: str
    sector_schema: SectorSchema
    gics_sector: str
    fiscal_year_end_mmdd: FiscalYearEndMMDD
    rollout_batch: int
    is_active: bool


@dataclass(frozen=True, slots=True)
class MetricSeedSpec:
    """Immutable seed specification for one metric and its 1:1 beginner tooltip."""

    metric_code: str
    display_name: str
    category: MetricCategory
    applicable_schema: ApplicableSchema
    canonical_unit: NormalizedUnit
    default_value_origin: DefaultValueOrigin
    current_formula_version: str | None
    formula_expression: str | None
    beginner_summary: str
    interpretation_guide: str


@dataclass(frozen=True, slots=True)
class GlossaryTermSpec:
    """Plain-English explanation of general CSE & accounting concepts (FR-006)."""

    term_code: str
    term_label: str
    beginner_summary: str
    why_it_matters: str


@dataclass(frozen=True, slots=True)
class StarterPromptSpec:
    """Curated beginner starter prompt template (FR-019, zero investment advice)."""

    prompt_id: str
    surface: StarterPromptSurface
    label: str
    question_template: str
    expected_route_hint: str


# =============================================================================
# 1. Curated 11-Company CSE Catalog (Batch 1 active = True; Batch 2 active = False)
# =============================================================================

COMPANY_SEEDS: tuple[CompanySeedSpec, ...] = (
    # --- Batch 1 (6 flagship stocks — active for MVP validation) -------------
    CompanySeedSpec(
        ticker="COMB",
        legal_name="Commercial Bank of Ceylon PLC",
        sector_schema=SectorSchema.BANK,
        gics_sector="Banks",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31,
        rollout_batch=1,
        is_active=True,
    ),
    CompanySeedSpec(
        ticker="HNB",
        legal_name="Hatton National Bank PLC",
        sector_schema=SectorSchema.BANK,
        gics_sector="Banks",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31,
        rollout_batch=1,
        is_active=True,
    ),
    CompanySeedSpec(
        ticker="SAMP",
        legal_name="Sampath Bank PLC",
        sector_schema=SectorSchema.BANK,
        gics_sector="Banks",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31,
        rollout_batch=1,
        is_active=True,
    ),
    CompanySeedSpec(
        ticker="DIAL",
        legal_name="Dialog Axiata PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Telecommunication Services",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.DEC_31,
        rollout_batch=1,
        is_active=True,
    ),
    CompanySeedSpec(
        ticker="JKH",
        legal_name="John Keells Holdings PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Industrial Conglomerates",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=1,
        is_active=True,
    ),
    CompanySeedSpec(
        ticker="ACL",
        legal_name="ACL Cables PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Electrical Equipment",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=1,
        is_active=True,
    ),
    # --- Batch 2 (5 expansion stocks — inactive until Batch 1 gate M5 passes)
    CompanySeedSpec(
        ticker="HHL",
        legal_name="Hemas Holdings PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Industrial Conglomerates",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=2,
        is_active=False,
    ),
    CompanySeedSpec(
        ticker="HAYL",
        legal_name="Hayleys PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Industrial Conglomerates",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=2,
        is_active=False,
    ),
    CompanySeedSpec(
        ticker="SINS",
        legal_name="Singer (Sri Lanka) PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Consumer Durables & Retail",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=2,
        is_active=False,
    ),
    CompanySeedSpec(
        ticker="LIOC",
        legal_name="Lanka IOC PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Oil, Gas & Consumable Fuels",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=2,
        is_active=False,
    ),
    CompanySeedSpec(
        ticker="PKME",
        legal_name="Digital Mobility Solutions Lanka PLC",
        sector_schema=SectorSchema.CORPORATE,
        gics_sector="Passenger Ground Transportation",
        fiscal_year_end_mmdd=FiscalYearEndMMDD.MAR_31,
        rollout_batch=2,
        is_active=False,
    ),
)


# =============================================================================
# 2. Canonical 19 Core Financial Metrics (3 Valuation + 8 Bank + 8 Corporate)
# =============================================================================

CORE_19_METRIC_SEEDS: tuple[MetricSeedSpec, ...] = (
    # --- 2A. Valuation Metrics (3 — manual user share price) -----------------
    MetricSeedSpec(
        metric_code="VAL_PE_RATIO",
        display_name="Price-to-Earnings (P/E) Ratio",
        category=MetricCategory.VALUATION,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.RATIO,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="val_pe_v1.0",
        formula_expression="User_Share_Price / BASIC_EPS",
        beginner_summary=(
            "Shows how many Sri Lankan Rupees you are paying for each LKR 1 of annual "
            "profit per share, using the share price you entered and Basic EPS."
        ),
        interpretation_guide=(
            "Compare P/E against same-sector peers (e.g., bank vs. bank). If a company "
            "made a loss (EPS <= 0), P/E is marked Not Applicable rather than shown as negative."
        ),
    ),
    MetricSeedSpec(
        metric_code="VAL_PB_RATIO",
        display_name="Price-to-Book (P/B) Ratio",
        category=MetricCategory.VALUATION,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.RATIO,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="val_pb_v1.0",
        formula_expression="User_Share_Price / NAV_PER_SHARE",
        beginner_summary=(
            "Compares the share price you entered against the company's accounting net "
            "asset value (book value) per share at the latest balance-sheet date."
        ),
        interpretation_guide=(
            "Especially useful when comparing Sri Lankan banks alongside Return on Equity (ROE). "
            "A P/B below 1.0x means the share trades below reported net assets per share."
        ),
    ),
    MetricSeedSpec(
        metric_code="VAL_DIVIDEND_YIELD",
        display_name="Dividend Yield",
        category=MetricCategory.VALUATION,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="val_dy_v1.0",
        formula_expression="(Annual_DPS / User_Share_Price) * 100",
        beginner_summary=(
            "Shows the total annual dividend declared per ordinary voting share for the "
            "latest financial year as a percentage of the share price you entered."
        ),
        interpretation_guide=(
            "Calculated from historical annual-report dividends (cash and any disclosed scrip "
            "dividends are noted); past dividends do not guarantee future payouts."
        ),
    ),
    # --- 2B. Banking Metrics (8 — COMB, HNB, SAMP) ---------------------------
    MetricSeedSpec(
        metric_code="BANK_NIM",
        display_name="Net Interest Margin (NIM)",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version="bank_nim_v1.0",
        formula_expression="NII / Avg_Interest_Earning_Assets * 100",
        beginner_summary=(
            "Measures a bank's core lending spread — the net interest earned on loans and "
            "investments relative to its average interest-earning assets."
        ),
        interpretation_guide=(
            "A higher or stable NIM indicates stronger core lending profitability, though "
            "very high margins should always be checked alongside credit-risk (Stage 3) trends."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_COST_TO_INCOME",
        display_name="Cost-to-Income Ratio",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version="bank_cti_v1.0",
        formula_expression="Operating_Expenses / Total_Operating_Income * 100",
        beginner_summary=(
            "Shows what percentage of a bank's operating income is consumed by day-to-day "
            "operating costs such as staff, branches, and technology."
        ),
        interpretation_guide=(
            "Lower ratios generally mean leaner cost efficiency. Check footnote badges when "
            "comparing banks, as some report this before or after VAT/SSCL on financial services."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_STAGE3_RATIO",
        display_name="Stage 3 Impaired Loans Ratio",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Shows the share of loans classified as credit-impaired (defaulted or seriously "
            "overdue) under SLFRS 9 accounting rules."
        ),
        interpretation_guide=(
            "A lower or declining Stage 3 ratio signals healthier loan quality. Always check "
            "whether the disclosed ratio is stated net or gross of Stage 3 impairment allowances."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_TIER1_CAR",
        display_name="Tier 1 Capital Adequacy Ratio",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Measures a bank's core loss-absorbing regulatory capital (primarily shareholders' "
            "equity and retained profits) relative to risk-weighted assets under CBSL Basel III."
        ),
        interpretation_guide=(
            "Higher Tier 1 CAR provides a stronger cushion to absorb unexpected loan or market "
            "losses while staying comfortably above Central Bank of Sri Lanka minimums."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_TOTAL_CAR",
        display_name="Total Capital Adequacy Ratio",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Measures a bank's total Basel III regulatory capital buffer (Tier 1 core capital "
            "plus Tier 2 supplementary capital) relative to risk-weighted assets."
        ),
        interpretation_guide=(
            "Total CAR must always be greater than or equal to Tier 1 CAR; healthy headroom "
            "above CBSL statutory minimums supports safer balance-sheet growth."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_CASA_RATIO",
        display_name="CASA Ratio",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version="bank_casa_v1.0",
        formula_expression="(Current_Deposits + Savings_Deposits) / Total_Deposits * 100",
        beginner_summary=(
            "Shows the proportion of total customer deposits held in Current Accounts and "
            "Savings Accounts rather than higher-interest fixed deposits."
        ),
        interpretation_guide=(
            "Because Current and Savings accounts pay lower interest than fixed deposits, "
            "a higher CASA ratio gives a bank a lower-cost funding advantage."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_ROE",
        display_name="Return on Equity (ROE — Bank)",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version="bank_roe_v1.0",
        formula_expression="PAT_Attributable / Avg_Equity_Attributable * 100",
        beginner_summary=(
            "Shows how much annual profit attributable to ordinary shareholders the bank "
            "generated for every LKR 100 of average shareholders' equity."
        ),
        interpretation_guide=(
            "Measures overall return to shareholders; read ROE together with Tier 1 CAR so "
            "you can tell whether high ROE comes from strong profitability or thin capital."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_DPS",
        display_name="Dividend Per Share (DPS — Bank)",
        category=MetricCategory.BANK_CORE,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total annual dividend declared per ordinary voting share for the financial year, "
            "expressed in Sri Lankan Rupees per share."
        ),
        interpretation_guide=(
            "Sri Lankan banks sometimes pay part of their dividend in cash and part in new "
            "shares (scrip); check the citation excerpt for the cash vs. scrip split."
        ),
    ),
    # --- 2C. Corporate Metrics (8 — DIAL, JKH, ACL, HHL, HAYL, SINS, LIOC, PKME)
    MetricSeedSpec(
        metric_code="CORP_REVENUE",
        display_name="Revenue",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total consolidated top-line sales earned from the company's continuing business "
            "operations during the financial year, normalized to LKR Millions."
        ),
        interpretation_guide=(
            "Steady multi-year revenue growth shows expanding customer demand, though revenue "
            "should be compared alongside profit margins and Sri Lankan inflation trends."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_OPERATING_MARGIN",
        display_name="Operating Profit Margin",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_opm_v1.0",
        formula_expression="EBIT / Revenue * 100",
        beginner_summary=(
            "Shows how many rupees of core operating profit (EBIT — before interest and tax) "
            "the company keeps from every LKR 100 of revenue."
        ),
        interpretation_guide=(
            "Focuses on core business profitability before borrowing costs or tax changes. "
            "Expanding or resilient operating margins indicate pricing power and cost control."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_NET_MARGIN",
        display_name="Net Profit Margin",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_npm_v1.0",
        formula_expression="PAT_Attributable / Revenue * 100",
        beginner_summary=(
            "Shows bottom-line profit attributable to parent shareholders after all operating "
            "expenses, interest costs, and taxes as a percentage of revenue."
        ),
        interpretation_guide=(
            "If Net Margin differs sharply from Operating Margin, check interest expenses, "
            "foreign-exchange gains/losses, one-off items, or non-controlling subsidiary shares."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_DEBT_TO_EQUITY",
        display_name="Debt-to-Equity Ratio",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.RATIO,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_dte_v1.0",
        formula_expression="Total_Interest_Bearing_Debt / Total_Equity",
        beginner_summary=(
            "Compares a company's total interest-bearing borrowings (including SLFRS 16 lease "
            "liabilities where applicable) against total shareholders' equity."
        ),
        interpretation_guide=(
            "Lower multiples mean the business relies less on borrowed debt. High Debt-to-Equity "
            "increases vulnerability when Sri Lankan interest rates rise."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_INTEREST_COVERAGE",
        display_name="Interest Coverage Ratio",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.RATIO,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_ic_v1.0",
        formula_expression="EBIT / Finance_Costs",
        beginner_summary=(
            "Measures how many times over the company's operating profit (EBIT) can cover its "
            "annual interest and finance costs."
        ),
        interpretation_guide=(
            "Higher multiples indicate comfortable debt-servicing safety. Values near or below "
            "1.5x signal tight coverage; if finance costs are zero, it is marked Not Applicable."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_OCF",
        display_name="Operating Cash Flow (OCF)",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version="corp_cf_v1.0",
        formula_expression="Reported_OCF (with companion FCF = OCF - CapEx and OCF / PAT)",
        beginner_summary=(
            "Actual cash generated (or used) by core day-to-day business operations after "
            "working-capital changes and taxes paid, normalized to LKR Millions."
        ),
        interpretation_guide=(
            "Compare Operating Cash Flow against reported Profit After Tax: consistently "
            "positive OCF confirms accounting profits are turning into real cash."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_ROE",
        display_name="Return on Equity (ROE — Corporate)",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.PERCENT,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_roe_v1.0",
        formula_expression="PAT_Attributable / Avg_Equity_Attributable * 100",
        beginner_summary=(
            "Shows annual profit attributable to parent shareholders earned per LKR 100 of "
            "average owners' equity."
        ),
        interpretation_guide=(
            "Higher ROE indicates efficient use of shareholder capital, but check Debt-to-Equity "
            "to verify high ROE is driven by strong margins rather than heavy debt."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_DPS",
        display_name="Dividend Per Share (DPS — Corporate)",
        category=MetricCategory.CORPORATE_CORE,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total annual dividend declared per ordinary share for the financial year, "
            "expressed in Sri Lankan Rupees per share."
        ),
        interpretation_guide=(
            "Displayed as LKR 0.00 only when the report explicitly confirms zero dividend was "
            "declared; if undisclosed, it is marked Unavailable."
        ),
    ),
)


# =============================================================================
# 3. Supporting Statement Line-Item Metric Codes (for Python Calc Engine & Lineage)
# =============================================================================

SUPPORTING_INPUT_METRIC_SEEDS: tuple[MetricSeedSpec, ...] = (
    MetricSeedSpec(
        metric_code="COMMON_BASIC_EPS",
        display_name="Basic Earnings Per Share (EPS)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Net profit attributable to ordinary shareholders divided by the weighted-average "
            "number of ordinary shares during the financial year."
        ),
        interpretation_guide=(
            "Used as the verified denominator in the manual Price-to-Earnings (P/E) calculator."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_DILUTED_EPS",
        display_name="Diluted Earnings Per Share",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Earnings per share assuming all dilutive share options or convertible instruments "
            "were converted into ordinary shares."
        ),
        interpretation_guide=(
            "Recorded alongside Basic EPS when disclosed so dilution effects remain transparent."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_NAV_PER_SHARE",
        display_name="Net Asset Value (NAV) Per Share",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Shareholders' equity (net book value of assets minus liabilities) per ordinary "
            "share at the financial year-end date."
        ),
        interpretation_guide=(
            "Used as the verified denominator in the manual Price-to-Book (P/B) calculator."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_DPS",
        display_name="Declared Annual Dividend Per Share",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_PER_SHARE,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Canonical declared total annual dividend per ordinary voting share across both "
            "banks and corporate issuers."
        ),
        interpretation_guide=(
            "Used as the verified numerator in the manual Dividend Yield calculator."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_PAT_ATTRIBUTABLE",
        display_name="Profit After Tax Attributable to Equity Holders",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Bottom-line net profit belonging to parent company shareholders after taxes and "
            "after deducting non-controlling (minority) interests."
        ),
        interpretation_guide=(
            "Used to compute Return on Equity (ROE) and Corporate Net Profit Margin (`OQ-008`)."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_PAT_TOTAL",
        display_name="Total Profit After Tax (PAT)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total consolidated profit or loss for the year after income tax, including both "
            "parent owners and non-controlling interests."
        ),
        interpretation_guide=(
            "Used in automated accounting checks (`PBT - Tax ≈ PAT`) and cash-flow comparisons."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_PBT",
        display_name="Profit Before Tax (PBT)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Profit earned before corporate income tax expense is deducted on the income statement."
        ),
        interpretation_guide=(
            "Verified during Stage 6 accounting validation (`PBT - Income Tax ≈ PAT`)."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_INCOME_TAX",
        display_name="Income Tax Expense",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Corporate income tax expense (or tax credit) recognized on the income statement."
        ),
        interpretation_guide=(
            "Paired with PBT and PAT in Stage 6 automated statement reconciliation checks."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_TOTAL_ASSETS",
        display_name="Total Assets",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total economic resources owned or controlled by the Group or Company at the "
            "balance-sheet date."
        ),
        interpretation_guide=(
            "Must satisfy the fundamental accounting identity "
            "`Total Assets == Total Liabilities + Total Equity`."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_TOTAL_LIABILITIES",
        display_name="Total Liabilities",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total obligations owed to depositors, lenders, suppliers, and other creditors at "
            "the balance-sheet date."
        ),
        interpretation_guide=(
            "Checked against Total Assets and Total Equity during automated ingestion validation."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_TOTAL_EQUITY",
        display_name="Total Equity",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total net assets (`Total Assets - Total Liabilities`), including both parent "
            "shareholders' equity and any non-controlling interests."
        ),
        interpretation_guide=(
            "Used in balance-sheet identity checks and Corporate Debt-to-Equity calculations."
        ),
    ),
    MetricSeedSpec(
        metric_code="COMMON_EQUITY_ATTRIBUTABLE",
        display_name="Equity Attributable to Parent Shareholders",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BOTH,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Shareholders' funds belonging specifically to ordinary equity holders of the "
            "parent company (excluding minority interests in subsidiaries)."
        ),
        interpretation_guide=(
            "Opening and closing balances are averaged to calculate Return on Equity (ROE)."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_NII",
        display_name="Net Interest Income (NII)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Interest earned by a bank on loans and securities minus interest paid on customer "
            "deposits and borrowings."
        ),
        interpretation_guide=(
            "Primary revenue engine of a commercial bank and numerator of fallback NIM."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_INTEREST_EARNING_ASSETS",
        display_name="Interest-Earning Assets",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total loans, advances, and financial investments on a bank's balance sheet that "
            "generate interest income."
        ),
        interpretation_guide=(
            "Averaged across opening and closing balances when deriving fallback NIM."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_TOTAL_OP_INCOME",
        display_name="Total Operating Income (Bank)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "A bank's combined Net Interest Income, net fee/commission income, trading gains, "
            "and other operating income before impairment and expenses."
        ),
        interpretation_guide=("Denominator when deriving a bank's Cost-to-Income Ratio."),
    ),
    MetricSeedSpec(
        metric_code="BANK_OPERATING_EXPENSES",
        display_name="Total Operating Expenses (Bank)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Personnel, premises, depreciation, and administrative expenses incurred to run "
            "the bank's operations."
        ),
        interpretation_guide=("Numerator when deriving a bank's Cost-to-Income Ratio."),
    ),
    MetricSeedSpec(
        metric_code="BANK_CASA_DEPOSITS",
        display_name="Current and Savings Account (CASA) Deposits",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Combined customer balances held in demand Current Accounts and Savings Accounts."
        ),
        interpretation_guide=(
            "Numerator when deriving fallback CASA Ratio against Total Customer Deposits."
        ),
    ),
    MetricSeedSpec(
        metric_code="BANK_TOTAL_DEPOSITS",
        display_name="Total Customer Deposits",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.BANK,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Total amounts due to customers across current, savings, time/fixed, and other "
            "deposit accounts."
        ),
        interpretation_guide=(
            "Core funding base of a commercial bank and denominator of the CASA Ratio."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_EBIT",
        display_name="Operating Profit (EBIT)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Earnings Before Interest and Taxes — profit from core operations before financing "
            "costs and corporate taxes."
        ),
        interpretation_guide=(
            "Numerator for both Corporate Operating Profit Margin and Interest Coverage Ratio."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_FINANCE_COSTS",
        display_name="Finance Costs",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Interest and borrowing expenses incurred on loans, debentures, overdrafts, and "
            "lease liabilities during the year."
        ),
        interpretation_guide=(
            "Denominator of the Corporate Interest Coverage Ratio (`EBIT / Finance Costs`)."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_TOTAL_DEBT",
        display_name="Total Interest-Bearing Debt",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Sum of short-term and long-term interest-bearing borrowings (and SLFRS 16 lease "
            "liabilities when included in total debt disclosures)."
        ),
        interpretation_guide=("Numerator of the Corporate Debt-to-Equity Ratio."),
    ),
    MetricSeedSpec(
        metric_code="CORP_CAPEX",
        display_name="Capital Expenditure (CapEx)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.REPORTED,
        current_formula_version=None,
        formula_expression=None,
        beginner_summary=(
            "Cash spent acquiring or upgrading property, plant, equipment, and intangible "
            "operating assets on the cash-flow statement."
        ),
        interpretation_guide=(
            "Subtracted from Operating Cash Flow (`OCF - CapEx`) to compute Free Cash Flow."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_FCF",
        display_name="Free Cash Flow (FCF)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.LKR_MN,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_cf_v1.0",
        formula_expression="CORP_OCF - CORP_CAPEX",
        beginner_summary=(
            "Cash remaining from core operations after paying for capital expenditures needed "
            "to maintain and grow the business."
        ),
        interpretation_guide=(
            "Positive Free Cash Flow gives a company flexibility to reduce debt or pay dividends."
        ),
    ),
    MetricSeedSpec(
        metric_code="CORP_OCF_TO_PAT",
        display_name="Operating Cash Flow to Profit After Tax (OCF / PAT)",
        category=MetricCategory.SUPPORTING_INPUT,
        applicable_schema=ApplicableSchema.CORPORATE,
        canonical_unit=NormalizedUnit.RATIO,
        default_value_origin=DefaultValueOrigin.DERIVED,
        current_formula_version="corp_cf_v1.0",
        formula_expression="CORP_OCF / COMMON_PAT_TOTAL",
        beginner_summary=(
            "Earnings-quality ratio comparing cash generated from operations against reported "
            "accounting Profit After Tax."
        ),
        interpretation_guide=(
            "Ratios near or above 1.0x indicate reported profits are backed by cash collection; "
            "marked Not Applicable when PAT <= 0."
        ),
    ),
)

ALL_METRIC_SEEDS: tuple[MetricSeedSpec, ...] = (
    *CORE_19_METRIC_SEEDS,
    *SUPPORTING_INPUT_METRIC_SEEDS,
)


# =============================================================================
# 4. General Beginner Financial & CSE Glossary Terms (docs/00-project-overview/project-glossary.md)
# =============================================================================

GENERAL_GLOSSARY_TERMS: tuple[GlossaryTermSpec, ...] = (
    GlossaryTermSpec(
        term_code="CSE",
        term_label="Colombo Stock Exchange (CSE)",
        beginner_summary="Sri Lanka's official stock exchange where public companies list shares.",
        why_it_matters="All CSE-FIA reports come from official CSE-listed annual filings.",
    ),
    GlossaryTermSpec(
        term_code="SLFRS_LKAS",
        term_label="SLFRS / LKAS Accounting Standards",
        beginner_summary=(
            "Sri Lanka Financial Reporting Standards and Accounting Standards (aligned with "
            "IFRS) that govern how listed companies prepare audited statements."
        ),
        why_it_matters=(
            "Standardizes rules such as SLFRS 9 Stage 3 bank loan impairment and SLFRS 16 leases."
        ),
    ),
    GlossaryTermSpec(
        term_code="CBSL",
        term_label="Central Bank of Sri Lanka (CBSL)",
        beginner_summary="Sri Lanka's monetary authority and regulator of licensed banks.",
        why_it_matters=(
            "Sets Basel III capital adequacy (Tier 1 & Total CAR) disclosure rules for banks."
        ),
    ),
    GlossaryTermSpec(
        term_code="GROUP_CONSOLIDATED",
        term_label="Group (Consolidated) Statements",
        beginner_summary=(
            "Combined financial statements of the parent holding company together with all "
            "subsidiaries it controls."
        ),
        why_it_matters=(
            "CSE-FIA displays Group figures by default because shareholders own the entire group."
        ),
    ),
    GlossaryTermSpec(
        term_code="COMPANY_STANDALONE",
        term_label="Company / Bank (Standalone) Statements",
        beginner_summary=(
            "Financial statements of the parent legal entity alone, excluding subsidiary results."
        ),
        why_it_matters=(
            "Used only when a company has no subsidiaries or when checking parent cash flows."
        ),
    ),
    GlossaryTermSpec(
        term_code="RESTATED_COMPARATIVE",
        term_label="Restated Comparative Figure",
        beginner_summary=(
            "A prior-year figure revised in a newer annual report due to accounting policy "
            "updates, reclassifications, or discontinued operations."
        ),
        why_it_matters=(
            "CSE-FIA uses the latest restated figure for multi-year comparability while "
            "preserving the original as-published figure in the citation drawer."
        ),
    ),
    GlossaryTermSpec(
        term_code="REPORTED_VS_DERIVED",
        term_label="Reported vs. Derived vs. Unavailable",
        beginner_summary=(
            "'Reported' values are printed verbatim in the annual report; 'Derived' values are "
            "computed in Python from verified inputs; 'Unavailable' means undisclosed."
        ),
        why_it_matters="Guarantees zero LLM arithmetic and zero fabricated numbers.",
    ),
)


# =============================================================================
# 5. Curated Beginner Starter Prompts (FR-019 — Facts & Education Only)
# =============================================================================

STARTER_PROMPTS: tuple[StarterPromptSpec, ...] = (
    # --- Single-Company Bank View --------------------------------------------
    StarterPromptSpec(
        prompt_id="SP_BANK_PROFIT_DRIVERS",
        surface=StarterPromptSurface.COMPANY_BANK,
        label="Core lending & ROE trend",
        question_template=(
            "How did {ticker}'s Net Interest Margin (NIM) and Return on Equity (ROE) change "
            "over the last 3 annual reports, and what key drivers did management highlight?"
        ),
        expected_route_hint="HYBRID",
    ),
    StarterPromptSpec(
        prompt_id="SP_BANK_ASSET_QUALITY_CAPITAL",
        surface=StarterPromptSurface.COMPANY_BANK,
        label="Loan quality & capital safety",
        question_template=(
            "Summarize {ticker}'s Stage 3 impaired loans ratio, Tier 1 CAR, and Total CAR "
            "across the loaded years, and explain the main credit risks disclosed."
        ),
        expected_route_hint="HYBRID",
    ),
    StarterPromptSpec(
        prompt_id="SP_BANK_FUNDING_EFFICIENCY",
        surface=StarterPromptSurface.COMPANY_BANK,
        label="CASA deposits & cost efficiency",
        question_template=(
            "What happened to {ticker}'s CASA ratio, Cost-to-Income ratio, and Dividend Per "
            "Share over the last 3 years?"
        ),
        expected_route_hint="STRUCTURED_ONLY",
    ),
    # --- Single-Company Corporate View ---------------------------------------
    StarterPromptSpec(
        prompt_id="SP_CORP_REVENUE_MARGINS",
        surface=StarterPromptSurface.COMPANY_CORPORATE,
        label="Revenue & margin trend",
        question_template=(
            "How did {ticker}'s consolidated Revenue, Operating Margin, and Net Profit Margin "
            "perform over the last 3 annual reports, and which segments drove the results?"
        ),
        expected_route_hint="HYBRID",
    ),
    StarterPromptSpec(
        prompt_id="SP_CORP_CASHFLOW_VS_PROFIT",
        surface=StarterPromptSurface.COMPANY_CORPORATE,
        label="Cash flow vs. reported profit",
        question_template=(
            "Compare {ticker}'s Operating Cash Flow and Free Cash Flow against reported Profit "
            "After Tax over the loaded financial years."
        ),
        expected_route_hint="STRUCTURED_ONLY",
    ),
    StarterPromptSpec(
        prompt_id="SP_CORP_DEBT_AND_RISKS",
        surface=StarterPromptSurface.COMPANY_CORPORATE,
        label="Debt safety & disclosed risks",
        question_template=(
            "What are {ticker}'s Debt-to-Equity and Interest Coverage ratios, and what key "
            "operational or macroeconomic risks are disclosed in the latest annual report?"
        ),
        expected_route_hint="HYBRID",
    ),
    # --- Peer Comparison View ------------------------------------------------
    StarterPromptSpec(
        prompt_id="SP_COMPARE_PROFITABILITY",
        surface=StarterPromptSurface.PEER_COMPARISON,
        label="Compare profitability & ROE",
        question_template=(
            "Compare {ticker_a} and {ticker_b} on Return on Equity (ROE) and core profitability "
            "over the last 3 financial years, noting any fiscal calendar or sector differences."
        ),
        expected_route_hint="HYBRID",
    ),
    StarterPromptSpec(
        prompt_id="SP_COMPARE_BALANCE_SHEET_SAFETY",
        surface=StarterPromptSurface.PEER_COMPARISON,
        label="Compare financial safety buffers",
        question_template=(
            "How do {ticker_a} and {ticker_b} compare on balance-sheet safety and dividend "
            "payout history across their loaded annual reports?"
        ),
        expected_route_hint="STRUCTURED_ONLY",
    ),
)


def get_starter_prompts_for_company(
    ticker: str, sector_schema: SectorSchema | str
) -> list[dict[str, str]]:
    """Render single-company starter prompts populated with ``ticker`` (FR-019)."""
    normalized_ticker = ticker.strip().upper()
    schema = SectorSchema(sector_schema)
    target_surface = (
        StarterPromptSurface.COMPANY_BANK
        if schema == SectorSchema.BANK
        else StarterPromptSurface.COMPANY_CORPORATE
    )
    return [
        {
            "prompt_id": spec.prompt_id,
            "surface": spec.surface.value,
            "label": spec.label,
            "question": spec.question_template.format(ticker=normalized_ticker),
            "expected_route_hint": spec.expected_route_hint,
        }
        for spec in STARTER_PROMPTS
        if spec.surface == target_surface
    ]


def get_starter_prompts_for_comparison(ticker_a: str, ticker_b: str) -> list[dict[str, str]]:
    """Render peer-comparison starter prompts populated with ``ticker_a`` & ``ticker_b``."""
    norm_a = ticker_a.strip().upper()
    norm_b = ticker_b.strip().upper()
    return [
        {
            "prompt_id": spec.prompt_id,
            "surface": spec.surface.value,
            "label": spec.label,
            "question": spec.question_template.format(ticker_a=norm_a, ticker_b=norm_b),
            "expected_route_hint": spec.expected_route_hint,
        }
        for spec in STARTER_PROMPTS
        if spec.surface == StarterPromptSurface.PEER_COMPARISON
    ]
