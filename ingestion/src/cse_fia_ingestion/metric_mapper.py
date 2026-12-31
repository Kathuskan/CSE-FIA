"""Deterministic CSE financial table section classifier and 30-metric line-item mapper (T-007).

Implements:
  * **T-004 Catalog Alignment:** Maps strictly to the 30 ``DefaultValueOrigin.REPORTED``
    metrics in ``ALL_METRIC_SEEDS`` (12 ``BOTH``, 13 ``BANK``, 6 ``CORPORATE``; yielding
    ``25`` applicable ``REPORTED`` metrics for ``BANK`` tickers and ``18`` for
    ``CORPORATE`` tickers). Never emits the 10 ``DERIVED`` metrics owned by ``T-011``.
  * **Section Priority & Exclusion Guards:** Classifies tables into ``StatementSection``
    (``INCOME_STMT``, ``BALANCE_SHEET``, ``CASH_FLOW``, ``NOTES``, ``RATIOS``,
    ``SHARE_INFO``) so primary audited face statements always outrank summary/highlight
    tables, while excluding Segment, Maturity/Sensitivity, Equity-Movement Matrix,
    Related-Party, and Shareholding-Distribution tables.
  * **G.3 (DEC-011):** Multi-line component metrics (``CORP_TOTAL_DEBT``,
    ``BANK_CASA_DEPOSITS``, ``CORP_CAPEX``) match strictly when a single disclosed total
    row exists; component sub-rows are never silently summed.
  * **DI-009:** Captures ``definition_variance_note`` for ``BANK_COST_TO_INCOME``
    (VAT/SSCL basis), ``BANK_STAGE3_RATIO`` (Gross vs. Net basis; legacy NPL excluded),
    ``CORP_TOTAL_DEBT`` (SLFRS 16 lease treatment), and ``COMMON_DPS`` (cash/scrip basis).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from cse_fia.db.enums import (
    ApplicableSchema,
    DefaultValueOrigin,
    NormalizedUnit,
    SectorSchema,
    StatementSection,
)
from cse_fia.seeds.catalog_data import ALL_METRIC_SEEDS, MetricSeedSpec

# Canonical lookup of the 30 REPORTED-origin metrics from T-004 seed catalog
REPORTED_METRIC_SPECS_BY_CODE: dict[str, MetricSeedSpec] = {
    spec.metric_code: spec
    for spec in ALL_METRIC_SEEDS
    if spec.default_value_origin == DefaultValueOrigin.REPORTED
}

DERIVED_METRIC_CODES: frozenset[str] = frozenset(
    spec.metric_code
    for spec in ALL_METRIC_SEEDS
    if spec.default_value_origin == DefaultValueOrigin.DERIVED
)

# Priority rank by StatementSection (lower integer = higher authority)
SECTION_PRIORITY_RANK: dict[StatementSection, int] = {
    StatementSection.INCOME_STMT: 1,
    StatementSection.BALANCE_SHEET: 1,
    StatementSection.CASH_FLOW: 1,
    StatementSection.NOTES: 2,
    StatementSection.SHARE_INFO: 3,
    StatementSection.RATIOS: 3,
}

# Hard-excluded table headings/contexts (never map entity-level headline metrics)
_EXCLUDED_TABLE_CONTEXT_RE = re.compile(
    r"\b(?:"
    r"statement\s+of\s+changes\s+in\s+equity"
    r"|operating\s+segments?"
    r"|segment(?:al)?\s+(?:information|analysis|reporting|results|assets|liabilities)"
    r"|geographical\s+segments?"
    r"|business\s+segments?"
    r"|maturity\s+analysis"
    r"|contractual\s+maturity"
    r"|residual\s+maturity"
    r"|interest\s+rate\s+(?:risk|sensitivity|repricing)"
    r"|foreign\s+(?:currency|exchange)\s+(?:risk|sensitivity)"
    r"|equity\s+price\s+risk"
    r"|fair\s+value\s+hierarchy"
    r"|related\s+party\s+(?:transactions|disclosures)"
    r"|directors['\u2019]?\s+(?:interest|remuneration|shareholding)"
    r"|(?:twenty|top\s+20)\s+(?:largest|major)\s+shareholders"
    r"|distribution\s+of\s+shareholding"
    r"|analysis\s+of\s+shareholders"
    r"|useful\s+lives"
    r"|value\s+added\s+statement"
    r")\b",
    re.IGNORECASE,
)

# Primary statement title classifiers
_INCOME_STMT_RE = re.compile(
    r"\b(?:"
    r"statements?\s+of\s+profit\s+or\s+loss"
    r"|income\s+statements?"
    r"|statements?\s+of\s+comprehensive\s+income"
    r")\b",
    re.IGNORECASE,
)
_STANDALONE_OCI_ONLY_RE = re.compile(
    r"\bstatements?\s+of\s+(?:other\s+)?comprehensive\s+income\b",
    re.IGNORECASE,
)
_PROFIT_OR_LOSS_TITLE_RE = re.compile(
    r"\b(?:statements?\s+of\s+profit\s+or\s+loss|income\s+statements?)\b",
    re.IGNORECASE,
)
_BALANCE_SHEET_RE = re.compile(
    r"\b(?:statements?\s+of\s+financial\s+position|balance\s+sheets?)\b",
    re.IGNORECASE,
)
_CASH_FLOW_RE = re.compile(
    r"\b(?:statements?\s+of\s+cash\s+flows?|cash\s+flow\s+statements?)\b",
    re.IGNORECASE,
)
_SHARE_INFO_RE = re.compile(
    r"\b(?:"
    r"investor\s+information"
    r"|share(?:holder)?\s+information"
    r"|market\s+value\s+of\s+shares"
    r")\b",
    re.IGNORECASE,
)
_RATIOS_SUMMARY_RE = re.compile(
    r"\b(?:"
    r"financial\s+(?:highlights|summary)"
    r"|performance\s+highlights"
    r"|(?:group|company|bank)\s+highlights"
    r"|key\s+(?:financial\s+)?(?:ratios|indicators|figures)"
    r"|(?:ten|five|decade)\s*[\-\s]?(?:year\s+summary|at\s+a\s+glance)"
    r"|capital\s+adequacy"
    r"|basel\s+iii"
    r")\b",
    re.IGNORECASE,
)

# Trailing footnote markers / note refs attached to row labels e.g. "Revenue (Note 4)", "Basic EPS*"
_TRAILING_NOTE_IN_LABEL_RE = re.compile(
    r"(?:\s*\(\s*notes?\s+\d+[a-z0-9(),\s/-]*\)|\s*[\*†‡]+)$",
    re.IGNORECASE,
)
_INLINE_UNIT_IN_LABEL_RE = re.compile(
    r"\s*\(\s*(?:in\s+)?(?:lkr|slr|rs\.?|%|times|x|rs\.?\s*(?:/|per)\s*share|"
    r"rs\.?\s*['\u2018\u2019]?\s*000s?|rs\.?\s*(?:mn|millions?))\s*\)",
    re.IGNORECASE,
)
_PUNCT_CLEAN_RE = re.compile(r"[^a-z0-9/%()+\-\s']")


@dataclass(frozen=True, slots=True)
class ClassifiedTableSection:
    """Section classification and authority priority for a financial table."""

    section: StatementSection | None
    priority_rank: int
    is_standalone_oci: bool = False
    exclusion_reason: str | None = None


@dataclass(frozen=True, slots=True)
class RowMetricMatch:
    """Deterministic match between a table row label and a T-004 ``REPORTED`` metric."""

    metric_code: str
    canonical_unit: NormalizedUnit
    match_specificity: int  # Lower = tighter exact match (1 = exact primary phrase, 2 = synonym)
    definition_variance_note: str | None = None


def applicable_reported_metrics_for_sector(
    sector_schema: SectorSchema | str,
) -> tuple[MetricSeedSpec, ...]:
    """Return the exact ``REPORTED``-origin T-004 metrics applicable to ``sector_schema``.

    Returns ``25`` metrics for ``SectorSchema.BANK`` and ``18`` for ``SectorSchema.CORPORATE``.
    """
    schema = SectorSchema(sector_schema)
    allowed = (
        {ApplicableSchema.BOTH, ApplicableSchema.BANK}
        if schema == SectorSchema.BANK
        else {ApplicableSchema.BOTH, ApplicableSchema.CORPORATE}
    )
    return tuple(
        spec
        for spec in ALL_METRIC_SEEDS
        if spec.default_value_origin == DefaultValueOrigin.REPORTED
        and spec.applicable_schema in allowed
    )


def is_metric_applicable_to_sector(
    metric_code: str,
    sector_schema: SectorSchema | str,
) -> bool:
    """Return ``True`` if ``metric_code`` is a ``REPORTED`` metric valid for ``sector_schema``."""
    spec = REPORTED_METRIC_SPECS_BY_CODE.get(metric_code)
    if spec is None:
        return False
    schema = SectorSchema(sector_schema)
    if spec.applicable_schema == ApplicableSchema.BOTH:
        return True
    return spec.applicable_schema.value == schema.value


def normalize_line_item_label(raw_label: str) -> str:
    """Canonicalize a financial statement line-item label for deterministic matching."""
    text = " ".join(raw_label.replace("\u2013", "-").replace("\u2014", "-").split())
    text = _TRAILING_NOTE_IN_LABEL_RE.sub("", text)
    text = _INLINE_UNIT_IN_LABEL_RE.sub("", text)
    # Strip leading bullets / dashes / numbering such as "- Owners of the company" or "1.2 Revenue"
    text = re.sub(r"^(?:[\-\u2022]+|\([a-z0-9]+\)|\d+\.)\s*", "", text, flags=re.IGNORECASE)
    # Strip leading arithmetic presentation prefixes ("Less: Income tax expense", "Add : ...")
    # without altering the printed sign of the cell value (DEC-010 / G.2).
    text = re.sub(r"^(?:less|add)\s*:\s*", "", text, flags=re.IGNORECASE)
    text = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    text = _PUNCT_CLEAN_RE.sub(" ", text)
    text = re.sub(r"\s*/\s*", "/", text)
    return " ".join(text.split()).strip(" :;-")


def _table_body_labels(rows: Sequence[Sequence[str]], header_row_count: int) -> list[str]:
    return [normalize_line_item_label(r[0]) for r in rows[header_row_count:] if r and r[0].strip()]


def classify_table_section(
    *,
    table_title: str | None,
    page_prose: str,
    rows: Sequence[Sequence[str]],
    header_row_count: int,
) -> ClassifiedTableSection:
    """Classify a table into ``StatementSection`` or exclude non-entity/matrix tables."""
    top_prose = "\n".join(page_prose.splitlines()[:10]) if page_prose else ""
    header_text = " ".join(" ".join(r) for r in rows[: max(header_row_count, 1)])
    heading_context = f"{table_title or ''}\n{top_prose}".strip()
    combined_header_ctx = f"{heading_context}\n{header_text}".strip()

    if _EXCLUDED_TABLE_CONTEXT_RE.search(heading_context):
        return ClassifiedTableSection(
            section=None,
            priority_rank=99,
            exclusion_reason=(
                "Excluded table category (equity matrix, segment, maturity, or governance)."
            ),
        )

    # Also exclude matrix tables whose columns are reserve buckets or Stage 1/2/3 buckets
    low_hdr = header_text.lower()
    if ("stated capital" in low_hdr and "retained earnings" in low_hdr) or (
        "stage 1" in low_hdr and "stage 2" in low_hdr and "stage 3" in low_hdr
    ):
        return ClassifiedTableSection(
            section=None,
            priority_rank=99,
            exclusion_reason="Excluded multi-bucket component matrix table.",
        )

    if _CASH_FLOW_RE.search(combined_header_ctx):
        return ClassifiedTableSection(
            section=StatementSection.CASH_FLOW,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.CASH_FLOW],
        )

    if _BALANCE_SHEET_RE.search(combined_header_ctx):
        return ClassifiedTableSection(
            section=StatementSection.BALANCE_SHEET,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.BALANCE_SHEET],
        )

    if _INCOME_STMT_RE.search(combined_header_ctx):
        standalone_oci = bool(
            _STANDALONE_OCI_ONLY_RE.search(heading_context)
            and not _PROFIT_OR_LOSS_TITLE_RE.search(heading_context)
        )
        return ClassifiedTableSection(
            section=StatementSection.INCOME_STMT,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.INCOME_STMT],
            is_standalone_oci=standalone_oci,
        )

    if _SHARE_INFO_RE.search(combined_header_ctx):
        return ClassifiedTableSection(
            section=StatementSection.SHARE_INFO,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.SHARE_INFO],
        )

    if _RATIOS_SUMMARY_RE.search(combined_header_ctx):
        return ClassifiedTableSection(
            section=StatementSection.RATIOS,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.RATIOS],
        )

    # Heuristic fallback from unmistakable primary statement body line items when
    # a continuation or untitled page omits the statement banner
    body_labels = _table_body_labels(rows, header_row_count)
    body_blob = " | ".join(body_labels)
    if "net cash generated from operating activities" in body_blob or (
        "cash flows from operating activities" in body_blob and "investing activities" in body_blob
    ):
        return ClassifiedTableSection(
            section=StatementSection.CASH_FLOW,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.CASH_FLOW],
        )
    if "total assets" in body_labels and (
        "total equity" in body_labels or "total liabilities" in body_labels
    ):
        return ClassifiedTableSection(
            section=StatementSection.BALANCE_SHEET,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.BALANCE_SHEET],
        )
    if ("profit before tax" in body_labels or "profit before income tax" in body_labels) and (
        "profit for the year" in body_labels or "income tax expense" in body_labels
    ):
        return ClassifiedTableSection(
            section=StatementSection.INCOME_STMT,
            priority_rank=SECTION_PRIORITY_RANK[StatementSection.INCOME_STMT],
        )

    return ClassifiedTableSection(
        section=StatementSection.NOTES,
        priority_rank=SECTION_PRIORITY_RANK[StatementSection.NOTES],
    )


def extract_definition_variance_note(
    *,
    metric_code: str,
    raw_row_label: str,
    table_title: str | None,
    page_prose: str,
) -> str | None:
    """Capture ``DI-009`` definition variance notes from row, title, or footnote text."""
    row_clean = " ".join(raw_row_label.split())
    context = f"{row_clean} | {table_title or ''} | {' '.join(page_prose.split())[:600]}"
    low_row = row_clean.lower()
    low_ctx = context.lower()

    if metric_code == "BANK_COST_TO_INCOME":
        excl_re = r"\b(?:excluding|before|without)\s+(?:vat|taxes\s+on\s+financial\s+services)"
        incl_re = r"\b(?:including|after|with)\s+(?:vat|taxes\s+on\s+financial\s+services)"
        if re.search(excl_re, low_ctx):
            return "Stated excluding VAT/SSCL on financial services."
        if re.search(incl_re, low_ctx):
            return "Stated including VAT/SSCL on financial services."
        if "vat" in low_row or "sscl" in low_row or "financial services" in low_row:
            return f"Cost-to-Income basis note in label: {row_clean[:140]}"

    elif metric_code == "BANK_STAGE3_RATIO":
        if re.search(r"\bnet\b", low_row):
            return "Stated on Net basis (net of Stage 3 impairment allowance)."
        if re.search(r"\bgross\b", low_row):
            return "Stated on Gross basis (before Stage 3 impairment allowance)."
        if re.search(r"net\s+of\s+stage\s*3\s+impairment", low_ctx):
            return "Footnote indicates Net of Stage 3 impairment allowance."

    elif metric_code == "CORP_TOTAL_DEBT":
        if re.search(r"\b(?:including|incl\.?)\s+(?:slfrs\s*16\s+)?lease", low_ctx):
            return "Disclosed total debt explicitly includes SLFRS 16 lease liabilities."
        if re.search(r"\b(?:excluding|excl\.?)\s+(?:slfrs\s*16\s+)?lease", low_ctx):
            return "Disclosed total debt explicitly excludes lease liabilities."

    elif metric_code == "COMMON_DPS":
        notes: list[str] = []
        if "scrip" in low_row or ("scrip dividend" in low_ctx and "dividend per share" in low_ctx):
            notes.append("includes/notes scrip dividend disclosure")
        if "cash dividend" in low_row:
            notes.append("explicitly labeled cash dividend per share")
        if "interim" in low_row and "final" in low_row:
            notes.append("combined interim and final dividend per share")
        elif "first and final" in low_row:
            notes.append("first and final dividend per share")
        if notes:
            return "Disclosed DPS basis: " + "; ".join(notes) + "."

    return None


def _has_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(p in text for p in phrases)


def match_row_to_metrics(
    *,
    raw_row_label: str,
    section: StatementSection,
    sector_schema: SectorSchema | str,
    in_oci_section: bool = False,
    active_attributable_context: str = "NONE",
    table_title: str | None = None,
    page_prose: str = "",
) -> tuple[RowMetricMatch, ...]:
    """Match one statement/note/ratio row label to 0+ applicable ``REPORTED`` metrics.

    Note: Returns 2 matches ONLY in the SLFRS 33 combined-line case where a single row
    explicitly declares BOTH ``basic`` and ``diluted`` earnings per share (e.g.,
    ``"Earnings per share - basic/ diluted"``), in which case Basic EPS == Diluted EPS.
    All other rows return at most 1 deterministic ``RowMetricMatch``.
    """
    norm = normalize_line_item_label(raw_row_label)
    if not norm:
        return ()

    schema = SectorSchema(sector_schema)
    candidates: list[tuple[str, int]] = []

    # -------------------------------------------------------------------------
    # 1. Per-Share Metrics (BASIC_EPS, DILUTED_EPS, COMMON_DPS, NAV_PER_SHARE)
    # -------------------------------------------------------------------------
    if "discontinued" not in norm and "weighted average" not in norm and "growth" not in norm:
        is_eps_phrase = (
            "earnings per share" in norm
            or "earnings/(loss) per share" in norm
            or "profit/(loss) per share" in norm
            or "earnings per ordinary share" in norm
            or re.search(r"\beps\b", norm) is not None
        )
        if is_eps_phrase and "dividend" not in norm and "cash flow" not in norm:
            has_basic = bool(re.search(r"\bbasic\b", norm))
            has_diluted = bool(re.search(r"\bdiluted\b", norm))
            if has_basic and has_diluted:
                candidates.append(("BASIC_EPS", 1))
                candidates.append(("DILUTED_EPS", 1))
            elif has_basic:
                candidates.append(("BASIC_EPS", 1))
            elif has_diluted:
                candidates.append(("DILUTED_EPS", 1))
            else:
                candidates.append(("BASIC_EPS", 2))

    if norm in {
        "dividend per share",
        "dividends per share",
        "dividend per ordinary share",
        "dividends per ordinary share",
        "cash dividend per share",
        "total dividend per share",
        "dps",
        "gross dividend per share",
    } or (
        ("dividend per share" in norm or "dividends per share" in norm)
        and not _has_any(
            norm,
            (
                "non-voting",
                "non voting",
                "preference",
                "yield",
                "payout",
                "cover",
                "paid",
                "growth",
            ),
        )
    ):
        candidates.append(("COMMON_DPS", 1))

    if norm in {
        "net assets per share",
        "net asset per share",
        "net asset value per share",
        "net assets value per share",
        "net assets per ordinary share",
        "net asset value per ordinary share",
        "nav per share",
        "book value per share",
    } and not _has_any(norm, ("growth", "change", "price", "market")):
        candidates.append(("NAV_PER_SHARE", 1))

    # -------------------------------------------------------------------------
    # 2. Income Statement Shared Metrics (PBT, Tax, PAT Total, PAT Attributable)
    # -------------------------------------------------------------------------
    if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and not in_oci_section:
        # COMMON_PBT (strictly exclude pre-VAT/SSCL financial-services profit lines in banks)
        if norm in {
            "profit before tax",
            "profit before income tax",
            "profit before taxation",
            "profit/(loss) before tax",
            "profit/(loss) before income tax",
            "profit/(loss) before taxation",
            "loss before tax",
            "loss before income tax",
        } and not _has_any(norm, ("vat", "sscl", "financial services", "impairment")):
            candidates.append(("COMMON_PBT", 1))

        # COMMON_INCOME_TAX (Income Statement only; never Cash Flow tax paid or BS tax liability)
        if (
            section == StatementSection.INCOME_STMT
            and norm
            in {
                "income tax expense",
                "income tax expenses",
                "income tax (expense)/reversal",
                "income tax reversal/(expense)",
                "tax expense",
                "income tax",
                "taxation",
                "income tax credit/(expense)",
            }
            and not _has_any(
                norm,
                (
                    "before",
                    "after",
                    "paid",
                    "liabilit",
                    "asset",
                    "deferred",
                    "vat",
                    "sscl",
                    "financial services",
                    "effective",
                ),
            )
        ):
            candidates.append(("COMMON_INCOME_TAX", 1))

        # COMMON_PAT_TOTAL
        if norm in {
            "profit for the year",
            "profit/(loss) for the year",
            "loss for the year",
            "profit after tax",
            "profit after income tax",
            "profit after taxation",
            "profit/(loss) after tax",
            "profit/(loss) after income tax",
            "net profit for the year",
            "net profit after tax",
        } and not _has_any(norm, ("attributable", "comprehensive", "discontinued", "before")):
            candidates.append(("COMMON_PAT_TOTAL", 1))

    # COMMON_PAT_ATTRIBUTABLE (never match inside OCI / Total Comprehensive Income block!)
    if (
        section in {StatementSection.INCOME_STMT, StatementSection.RATIOS}
        and not in_oci_section
        and active_attributable_context != "TCI"
        and "comprehensive" not in norm
        and "non-controlling" not in norm
        and "non controlling" not in norm
        and "minority" not in norm
        and "per share" not in norm
    ):
        direct_pat_attr = _has_any(
            norm,
            (
                "profit attributable to equity holders",
                "profit attributable to owners",
                "profit attributable to ordinary shareholders",
                "profit attributable to shareholders",
                "profit/(loss) attributable to equity holders",
                "profit/(loss) attributable to owners",
                "net profit attributable to equity holders",
                "net profit attributable to owners",
            ),
        )
        subrow_pat_attr = active_attributable_context == "PROFIT" and norm in {
            "owners of the company",
            "owners of the parent",
            "equity holders of the parent",
            "equity holders of the company",
            "equity holders of the bank",
            "ordinary shareholders of the company",
            "shareholders of the company",
            "parent company shareholders",
        }
        if direct_pat_attr or subrow_pat_attr:
            candidates.append(("COMMON_PAT_ATTRIBUTABLE", 1))

    # -------------------------------------------------------------------------
    # 3. Balance Sheet Shared Metrics (Assets, Liabilities, Total Equity, Parent Equity)
    # -------------------------------------------------------------------------
    if section in {StatementSection.BALANCE_SHEET, StatementSection.RATIOS}:
        if norm == "total assets":
            candidates.append(("COMMON_TOTAL_ASSETS", 1))

        if norm == "total liabilities":
            candidates.append(("COMMON_TOTAL_LIABILITIES", 1))

        if norm in {
            "total equity",
            "total shareholders' funds",
            "total equity and reserves",
        }:
            candidates.append(("COMMON_TOTAL_EQUITY", 1))

        if (
            norm
            in {
                "equity attributable to owners of the company",
                "equity attributable to owners of the parent",
                "equity attributable to equity holders of the parent",
                "equity attributable to equity holders of the company",
                "equity attributable to equity holders of the bank",
                "total equity attributable to equity holders of the parent",
                "total equity attributable to owners of the company",
                "total equity attributable to equity holders of the bank",
                "shareholders' funds",
            }
            and "liabilities" not in norm
            and "profit" not in norm
        ):
            spec_rank = 2 if norm == "shareholders' funds" else 1
            candidates.append(("COMMON_EQUITY_ATTRIBUTABLE", spec_rank))
        elif (
            section == StatementSection.BALANCE_SHEET
            and active_attributable_context == "EQUITY"
            and norm
            in {
                "owners of the company",
                "owners of the parent",
                "equity holders of the parent",
                "equity holders of the company",
                "equity holders of the bank",
                "shareholders of the company",
            }
        ):
            # Sub-row under an "Equity attributable to" heading (e.g. ACL FY2023/24 p.114)
            candidates.append(("COMMON_EQUITY_ATTRIBUTABLE", 1))

    # -------------------------------------------------------------------------
    # 4. Corporate-Only Metrics (SectorSchema.CORPORATE)
    # -------------------------------------------------------------------------
    if schema == SectorSchema.CORPORATE:
        # CORP_REVENUE
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "revenue",
            "revenue from contracts with customers",
            "group revenue",
            "turnover",
            "gross revenue",
        }:
            spec_rank = 2 if norm == "gross revenue" else 1
            candidates.append(("CORP_REVENUE", spec_rank))

        # CORP_EBIT
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "operating profit",
            "operating profit/(loss)",
            "operating loss",
            "results from operating activities",
            "result from operating activities",
            "profit from operations",
            "profit/(loss) from operations",
            "profit from operating activities",
            "earnings before interest and tax",
            "ebit",
        }:
            candidates.append(("CORP_EBIT", 1))

        # CORP_FINANCE_COSTS (Income Statement / Ratios only — never Cash Flow "Interest paid")
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "finance costs",
            "finance cost",
            "finance expenses",
            "finance expense",
        }:
            candidates.append(("CORP_FINANCE_COSTS", 1))

        # CORP_OCF
        if section in {StatementSection.CASH_FLOW, StatementSection.RATIOS} and norm in {
            "net cash generated from operating activities",
            "net cash from operating activities",
            "net cash flows from operating activities",
            "net cash flow from operating activities",
            "net cash used in operating activities",
            "net cash flows used in operating activities",
            "net cash generated from/(used in) operating activities",
            "net cash (used in)/generated from operating activities",
            "net cash from/(used in) operating activities",
            "operating cash flow",
            "cash flows from operating activities - net",
        }:
            candidates.append(("CORP_OCF", 1))

        # CORP_TOTAL_DEBT (G.3: single disclosed total row ONLY — never sum non-current + current!)
        if section in {
            StatementSection.BALANCE_SHEET,
            StatementSection.NOTES,
            StatementSection.RATIOS,
        } and (
            norm
            in {
                "total debt",
                "total borrowings",
                "total interest-bearing debt",
                "total interest bearing debt",
                "total interest-bearing borrowings",
                "total interest bearing borrowings",
                "total interest-bearing loans and borrowings",
                "total interest bearing loans and borrowings",
            }
            and not _has_any(norm, ("to equity", "ratio", "net debt", "repayment", "proceeds"))
        ):
            candidates.append(("CORP_TOTAL_DEBT", 1))

        # CORP_CAPEX (G.3: single disclosed total row ONLY — never sum PPE + CWIP + Intangibles!)
        if section in {
            StatementSection.RATIOS,
            StatementSection.NOTES,
            StatementSection.CASH_FLOW,
        } and norm in {
            "capital expenditure",
            "total capital expenditure",
            "capital expenditures",
            "capex",
        }:
            candidates.append(("CORP_CAPEX", 1))

    # -------------------------------------------------------------------------
    # 5. Bank-Only Metrics (SectorSchema.BANK)
    # -------------------------------------------------------------------------
    if schema == SectorSchema.BANK:
        # BANK_NII
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "net interest income",
        }:
            candidates.append(("BANK_NII", 1))

        # BANK_TOTAL_OP_INCOME (strictly BEFORE impairment — exclude "net operating income"!)
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "total operating income",
        }:
            candidates.append(("BANK_TOTAL_OP_INCOME", 1))

        # BANK_OPERATING_EXPENSES (exclude "other operating expenses" component sub-line!)
        if section in {StatementSection.INCOME_STMT, StatementSection.RATIOS} and norm in {
            "total operating expenses",
            "operating expenses",
        }:
            spec_rank = 1 if norm == "total operating expenses" else 2
            candidates.append(("BANK_OPERATING_EXPENSES", spec_rank))

        # BANK_TOTAL_DEPOSITS
        if section in {
            StatementSection.BALANCE_SHEET,
            StatementSection.NOTES,
            StatementSection.RATIOS,
        } and norm in {
            "financial liabilities at amortised cost - due to depositors",
            "financial liabilities at amortized cost - due to depositors",
            "due to depositors",
            "due to customers",
            "deposits from customers",
            "customer deposits",
            "total customer deposits",
            "total deposits",
        }:
            candidates.append(("BANK_TOTAL_DEPOSITS", 1))

        # BANK_CASA_DEPOSITS (G.3: single disclosed total row ONLY — never sum Current + Savings!)
        if section in {
            StatementSection.BALANCE_SHEET,
            StatementSection.NOTES,
            StatementSection.RATIOS,
        } and (
            norm
            in {
                "total casa",
                "total casa deposits",
                "casa deposits",
                "current and savings account deposits",
                "current and savings accounts (casa)",
                "total current and savings deposits",
            }
            and "ratio" not in norm
        ):
            candidates.append(("BANK_CASA_DEPOSITS", 1))

        # BANK_INTEREST_EARNING_ASSETS
        if section in {
            StatementSection.BALANCE_SHEET,
            StatementSection.NOTES,
            StatementSection.RATIOS,
        } and norm in {
            "interest earning assets",
            "interest-earning assets",
            "total interest earning assets",
            "total interest-earning assets",
        }:
            candidates.append(("BANK_INTEREST_EARNING_ASSETS", 1))

        # BANK_NIM
        if section in {StatementSection.RATIOS, StatementSection.NOTES} and (
            norm
            in {
                "net interest margin",
                "net interest margin (nim)",
                "nim",
            }
            or ("net interest margin" in norm and "growth" not in norm)
        ):
            candidates.append(("BANK_NIM", 1))

        # BANK_COST_TO_INCOME
        if (
            section in {StatementSection.RATIOS, StatementSection.NOTES}
            and ("cost to income" in norm or "cost-to-income" in norm or "cost/income" in norm)
            and "growth" not in norm
        ):
            candidates.append(("BANK_COST_TO_INCOME", 1))

        # BANK_STAGE3_RATIO (DI-009: strictly SLFRS 9 Stage 3 ratio; NEVER legacy NPL!)
        if (
            section in {StatementSection.RATIOS, StatementSection.NOTES}
            and ("stage 3" in norm or "stage iii" in norm)
            and ("ratio" in norm or "to total" in norm or "loans" in norm)
            and ("ratio" in norm or "%" in raw_row_label)
            and not _has_any(
                norm,
                (
                    "non-performing",
                    "non performing",
                    "npl",
                    "coverage",
                    "provision cover",
                    "impairment allowance to",
                ),
            )
        ):
            candidates.append(("BANK_STAGE3_RATIO", 1))

        # BANK_TIER1_CAR (exclude CET1 / Common Equity Tier 1)
        if (
            section in {StatementSection.RATIOS, StatementSection.NOTES}
            and ("tier 1" in norm or "tier i" in norm)
            and ("capital" in norm or "car" in norm or "ratio" in norm)
            and not _has_any(
                norm,
                (
                    "common equity",
                    "cet1",
                    "cet 1",
                    "tier 2",
                    "tier ii",
                    "minimum",
                    "statutory",
                    "risk weighted",
                    "risk-weighted",
                ),
            )
            and ("ratio" in norm or "adequacy" in norm or "car" in norm or "%" in raw_row_label)
        ):
            candidates.append(("BANK_TIER1_CAR", 1))

        # BANK_TOTAL_CAR
        if (
            section in {StatementSection.RATIOS, StatementSection.NOTES}
            and (
                norm
                in {
                    "total capital ratio",
                    "total capital adequacy ratio",
                    "total car",
                    "overall capital adequacy ratio",
                    "capital adequacy ratio - total",
                }
                or ("total capital" in norm and ("ratio" in norm or "adequacy" in norm))
            )
            and not _has_any(
                norm,
                ("tier 1", "tier i", "tier 2", "tier ii", "cet", "minimum", "statutory"),
            )
        ):
            candidates.append(("BANK_TOTAL_CAR", 1))

        # BANK_CASA_RATIO
        if section in {StatementSection.RATIOS, StatementSection.NOTES} and (
            norm
            in {
                "casa ratio",
                "casa",
                "current and savings accounts (casa) ratio",
                "casa to total deposits",
            }
            or ("casa" in norm and "ratio" in norm)
        ):
            spec_rank = 2 if norm == "casa" else 1
            candidates.append(("BANK_CASA_RATIO", spec_rank))

        # BANK_ROE
        if section in {StatementSection.RATIOS, StatementSection.NOTES} and (
            norm
            in {
                "return on equity",
                "return on average equity",
                "return on shareholders' funds",
                "return on average shareholders' funds",
                "return on equity (roe)",
                "roe",
            }
            and not _has_any(norm, ("assets", "roa", "capital employed", "invested"))
        ):
            candidates.append(("BANK_ROE", 1))

    if not candidates:
        return ()

    results: list[RowMetricMatch] = []
    seen_codes: set[str] = set()
    for code, specificity in candidates:
        if code in seen_codes:
            continue
        spec = REPORTED_METRIC_SPECS_BY_CODE.get(code)
        if spec is None or not is_metric_applicable_to_sector(code, schema):
            continue
        seen_codes.add(code)
        variance_note = extract_definition_variance_note(
            metric_code=code,
            raw_row_label=raw_row_label,
            table_title=table_title,
            page_prose=page_prose,
        )
        results.append(
            RowMetricMatch(
                metric_code=code,
                canonical_unit=spec.canonical_unit,
                match_specificity=specificity,
                definition_variance_note=variance_note,
            )
        )
    return tuple(results)


def build_table_cell_ref(
    *,
    table_id: str,
    table_title: str | None,
    section: StatementSection,
    raw_row_label: str,
    col_header: str,
    row_index: int,
    col_index: int,
) -> str:
    """Build deterministic ``table_cell_ref`` guaranteed ``<= 512`` chars (T-003)."""
    heading = " ".join((table_title or section.value).split())[:120]
    row_lbl = " ".join(raw_row_label.split())[:180]
    col_lbl = " ".join(col_header.split())[:100]
    ref = f"{table_id} [{row_index},{col_index}] | {heading} | {row_lbl} | {col_lbl}"
    return ref[:512]


def build_source_excerpt(
    *,
    raw_row: Sequence[str],
    col_header: str,
    raw_cell: str,
) -> str:
    """Build verbatim ``source_excerpt`` guaranteed ``<= 300`` chars (``data-dictionary.md``)."""
    row_label = " ".join((raw_row[0] if raw_row else "").split())
    cell_clean = " ".join(raw_cell.split())
    col_clean = " ".join(col_header.split())
    full_row_snippet = " | ".join(" ".join(c.split()) for c in raw_row if c.strip())
    excerpt = f"{row_label} [{col_clean}: {cell_clean}] :: {full_row_snippet}"
    return excerpt[:300]
