"""Stage 6 offline automated accounting equation, domain-bound & provenance gate (T-008).

Implements the five mandatory Stage 6 checks defined in
``docs/04-ingestion/extraction-and-validation.md``,
``docs/03-data/financial-metric-catalog.md``, ``DEC-006``, ``DEC-009``..``DEC-012``,
and ``docs/10-governance/t008-po-decisions.md`` (``PO-DEC-01``..``PO-DEC-12``):

  1. **Accounting Equation Check:** ``Total Assets == Total Liabilities + Total Equity``
     within the approved ``<= 0.1%`` (``Decimal("0.001")``) rounding tolerance, evaluated
     strictly per ``(reporting_scope, fiscal_year)`` across report lineage without mixing
     ``GROUP`` and ``COMPANY`` or distinct periods.
  2. **Income Statement Consistency:** ``Profit Before Tax - Income Tax Expense ≈
     Total Profit After Tax`` within ``<= 0.1%`` rounding tolerance using denominator
     ``max(abs(PBT), abs(PAT))`` (with zero-reference fallback, ``PO-DEC-04``), interpreting
     printed tax signs deterministically via ``sign_representation`` and row context
     (``DEC-010``) and failing safely on ambiguous tax descriptions (``PO-DEC-05``).
  3. **Approved Domain, Ratio & Sign Bounds (``PO-DEC-01``..``PO-DEC-03``, ``PO-DEC-07``..``12``):**
     - ``BANK_TOTAL_CAR >= BANK_TIER1_CAR`` (no undocumented ``0%-100%`` hard limit on Total CAR)
     - ``0% <= BANK_TIER1_CAR <= 50%``
     - ``0% <= BANK_CASA_RATIO <= 100%``
     - ``0% <= BANK_NIM <= 25%``
     - ``0% <= BANK_COST_TO_INCOME <= 150%``
     - ``BANK_CASA_DEPOSITS <= BANK_TOTAL_DEPOSITS``
     - ``COMMON_TOTAL_ASSETS > 0``, ``CORP_REVENUE >= 0``, ``BANK_TOTAL_DEPOSITS >= 0``,
       ``BANK_CASA_DEPOSITS >= 0``, ``BANK_INTEREST_EARNING_ASSETS >= 0``,
       ``CORP_TOTAL_DEBT >= 0`` (no undocumented ``BANK_STAGE3_RATIO`` or ``COMMON_DPS`` limits)
     - Exact ``Decimal`` type, ``sign_representation`` vs. numeric sign consistency,
       canonical unit scaling consistency, and zero ``DERIVED`` rows prior to ``T-011``.
  4. **Reporting-Period & Restatement Lineage Continuity (``PO-DEC-13``):** Verifies
     ``period_end_date`` matches ``Company.fiscal_year_end_mmdd`` (``12-31`` or ``03-31``),
     comparative vs. current-year ``fiscal_year`` flags, exact ``supersedes_fact_id``
     identity against the authoritative ``PUBLISHED`` fact on deferred ``RESTATED`` rows,
     three-way ``period_end_date`` equality across current, superseded, and authoritative
     facts, comparative equation fact resolution across ``SKIPPED_COMPARATIVE_PARITY`` and
     ``DEC-009`` deferred restatements, and at most one ``is_authoritative = True`` row per
     ``(ticker, fiscal_year, metric_code, reporting_scope)``.
  5. **100% Provenance, Statement-Level Evidence & Primary-Scope Coverage Gate
     (``PO-DEC-06``, ``PO-DEC-14``..``PO-DEC-16``):** Rejects any ``REPORTED`` row missing
     ``source_report_id``, ``printed_page_label``, 1-based ``pdf_page_index``,
     ``original_value``, ``original_unit``, ``normalized_value``, ``table_cell_ref``, or
     ``source_excerpt``; selects primary reporting scope strictly from persisted
     ``AnnualReport.group_statement_availability`` (``NOT_DETECTED -> COMPANY``;
     ``DETECTED -> GROUP``; ``INDETERMINATE -> GROUP`` fail-closed; ``NULL -> GROUP``
     fail-closed human review); independently validates persisted ``BALANCE_SHEET``,
     ``INCOME_STMT``, and ``CASH_FLOW`` evidence, cross-statement scope consistency, and
     live ``OPEN`` extraction-failure metadata/ownership (including ``BANK`` Cash Flow);
     and verifies every applicable sector ``REPORTED``-origin metric (``25`` ``BANK`` /
     ``18`` ``CORPORATE``) has an explicit ``REPORTED`` or justified ``UNAVAILABLE`` record
     on the selected primary reporting scope.

Transitions ``ANNUAL_REPORT.lifecycle_state`` from ``EXTRACTED`` to
``VERIFICATION_REQUIRED``, logging deterministic ``OPEN`` ``INGESTION_EXCEPTION`` rows
with full source fact and page provenance for every failure or incomplete equation so
``T-009`` blocks ``VERIFIED`` sign-off until human inspection resolves all open
exceptions. Never overwrites, deletes, or silently "repairs" any ``FinancialFact``.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from cse_fia.db.enums import (
    ApplicableSchema,
    DefaultValueOrigin,
    ExceptionResolutionStatus,
    ExceptionType,
    ExtractionMethod,
    GroupStatementAvailability,
    NormalizedUnit,
    OriginalUnit,
    ReportingScope,
    ReportLifecycleState,
    RestatementStatus,
    SignRepresentation,
    StatementGroupDetectionState,
    StatementSection,
    ValueStatus,
)
from cse_fia.db.models import (
    AnnualReport,
    Company,
    FinancialFact,
    IngestionException,
    MetricDefinition,
)
from cse_fia_ingestion.cell_normalizer import UnitCompatibilityError, scale_to_canonical_unit
from cse_fia_ingestion.header_and_unit_parser import fye_month_day
from cse_fia_ingestion.metric_mapper import (
    applicable_reported_metrics_for_sector,
    match_row_to_metrics,
)
from cse_fia_ingestion.stage1_2 import IngestionError, InvalidLifecycleTransitionError

ACCOUNTING_EQUATION_TOLERANCE_RATIO = Decimal("0.001")  # Approved <= 0.1% tolerance
_ELAPSED_QUANT = Decimal("0.001")
_CONFIDENCE_MIN = Decimal("0.0000")
_CONFIDENCE_MAX = Decimal("1.0000")

# Approved single-metric domain bounds (docs/03-data/financial-metric-catalog.md &
# docs/10-governance/t008-po-decisions.md PO-DEC-01..03, PO-DEC-07..12).
# Note: BANK_TOTAL_CAR (PO-DEC-01), BANK_STAGE3_RATIO (PO-DEC-02), and COMMON_DPS
# (PO-DEC-03) have no single-metric hard bounds; COMMON_TOTAL_ASSETS > 0 (PO-DEC-07)
# is enforced in evaluate_metric_domain_bound and evaluate_balance_sheet_identity.
APPROVED_METRIC_BOUNDS: dict[str, tuple[Decimal | None, Decimal | None]] = {
    "BANK_NIM": (Decimal("0"), Decimal("25")),
    "BANK_COST_TO_INCOME": (Decimal("0"), Decimal("150")),
    "BANK_TIER1_CAR": (Decimal("0"), Decimal("50")),
    "BANK_CASA_RATIO": (Decimal("0"), Decimal("100")),
    "CORP_REVENUE": (Decimal("0"), None),
    "BANK_TOTAL_DEPOSITS": (Decimal("0"), None),
    "BANK_CASA_DEPOSITS": (Decimal("0"), None),
    "BANK_INTEREST_EARNING_ASSETS": (Decimal("0"), None),
    "CORP_TOTAL_DEBT": (Decimal("0"), None),
}

_STAGE6_EXC_MARKER = "[STAGE6:"
_LESS_PREFIX_RE = re.compile(r"\bless\s*:", re.IGNORECASE)
_ADD_PREFIX_RE = re.compile(r"\badd\s*:", re.IGNORECASE)
_TAX_EXPENSE_SIDE_RE = re.compile(
    r"\b(?:expenses?|charges?|provisions?|taxation)\b",
    re.IGNORECASE,
)
_TAX_CREDIT_SIDE_RE = re.compile(
    r"\b(?:reversals?|credits?|benefits?)\b",
    re.IGNORECASE,
)
_PAREN_EXPENSE_SLASH_CREDIT_RE = re.compile(
    r"\(\s*(?:expenses?|charges?)\s*\)\s*/\s*(?!\()(?:reversals?|credits?|benefits?)\b",
    re.IGNORECASE,
)
_CREDIT_SLASH_PAREN_EXPENSE_RE = re.compile(
    r"(?<!\()\b(?:reversals?|credits?|benefits?)\s*\(?\b(?<!\))\s*/\s*\(\s*(?:expenses?|charges?)\s*\)",
    re.IGNORECASE,
)
_EXPENSE_SLASH_PAREN_CREDIT_RE = re.compile(
    r"(?<!\()\b(?:expenses?|charges?)\b(?!\s*\))\s*/\s*\(\s*(?:reversals?|credits?|benefits?)\s*\)",
    re.IGNORECASE,
)
_AMBIGUOUS_TAX_VAGUE_RE = re.compile(
    r"\b(?:adjustments?|over\s*/?\s*\(?\s*under|under\s*/?\s*\(?\s*over|"
    r"write[\s-]*back|refunds?|recover(?:y|ies)|net\s+tax|tax\s+movement|"
    r"prior[\s-]+year\s+tax)\b",
    re.IGNORECASE,
)
_CONFLICT_EXC_SLOT_RE = re.compile(r"\(([A-Z0-9_]+),\s*(GROUP|COMPANY),\s*FY(\d{4})\)")
_UNIT_ERR_METRIC_RE = re.compile(r"Metric\s+'([A-Z0-9_]+)'")
_CELL_REF_AT_RE = re.compile(
    r"\bat\s+([^\n]+?)\s+\(printed_page=",
)
_YEAR_TOKEN_RE = re.compile(r"\b(20\d{2})\b")

_COMPARATIVE_EQUATION_CODES = frozenset(
    {
        "COMMON_TOTAL_ASSETS",
        "COMMON_TOTAL_LIABILITIES",
        "COMMON_TOTAL_EQUITY",
        "COMMON_PBT",
        "COMMON_INCOME_TAX",
        "COMMON_PAT_TOTAL",
        "BANK_TOTAL_CAR",
        "BANK_TIER1_CAR",
        "BANK_CASA_DEPOSITS",
        "BANK_TOTAL_DEPOSITS",
    }
)

_PRIMARY_STATEMENT_SECTIONS: tuple[StatementSection, ...] = (
    StatementSection.BALANCE_SHEET,
    StatementSection.INCOME_STMT,
    StatementSection.CASH_FLOW,
)
_PRIMARY_STATEMENT_KEYS: frozenset[str] = frozenset(s.value for s in _PRIMARY_STATEMENT_SECTIONS)
_VALID_EVIDENCE_SIGNAL_SOURCES: frozenset[str] = frozenset(
    {"NONE", "STAGE4_EXCEPTION", "PROSE_HEADING", "TABLE_CONTEXT", "TABLE_HEADER"}
)
_VALID_EXTRACTION_FAILURE_CODES_BY_LEVEL: dict[str, frozenset[str]] = {
    "TABLE": frozenset(
        {
            "PROSE_ONLY_MISSING_TABLE",
            "STAGE4_AMBIGUOUS_TABLE",
            "TABLE_UNIT_AMBIGUOUS",
            "AMBIGUOUS_PAGE_PROVENANCE",
            "AMBIGUOUS_TABLE_HEADERS",
        }
    ),
    "ROW": frozenset({"M-01_MULTI_NUMBER_CELL"}),
    "CELL": frozenset(
        {
            "UNPARSEABLE_METRIC_CELL",
            "UNIT_RESOLUTION_FAILED",
            "CONFLICTING_EXTRACTED_VALUES",
        }
    ),
}
_VALID_REPORTING_SCOPE_VALUES: frozenset[str] = frozenset(
    {ReportingScope.GROUP.value, ReportingScope.COMPANY.value}
)
_STAGE5_BRACKET_CODE_RE = re.compile(r"^\[([A-Z0-9_-]+)\]")


class Stage6ValidationError(IngestionError):
    """Raised when Stage 6 validation cannot execute due to missing entities or bad state."""


class ValidationCheckCategory(StrEnum):
    """Logical Stage 6 validation category."""

    BALANCE_SHEET_EQUATION = "BALANCE_SHEET_EQUATION"
    INCOME_STATEMENT_EQUATION = "INCOME_STATEMENT_EQUATION"
    DOMAIN_AND_RATIO_BOUNDS = "DOMAIN_AND_RATIO_BOUNDS"
    TYPE_SIGN_AND_UNIT_CONSISTENCY = "TYPE_SIGN_AND_UNIT_CONSISTENCY"
    PERIOD_AND_RESTATEMENT_CONTINUITY = "PERIOD_AND_RESTATEMENT_CONTINUITY"
    PROVENANCE_AND_COVERAGE = "PROVENANCE_AND_COVERAGE"


class CheckStatus(StrEnum):
    """Deterministic status of an individual Stage 6 check."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    INCOMPLETE = "INCOMPLETE"


class Stage6Outcome(StrEnum):
    """Summary outcome after transitioning ``EXTRACTED -> VERIFICATION_REQUIRED``."""

    PASSED_CLEAN = "PASSED_CLEAN"
    HALTED_WITH_EXCEPTIONS = "HALTED_WITH_EXCEPTIONS"


@dataclass(frozen=True, slots=True)
class EquationEvaluation:
    """Exact ``Decimal`` result of evaluating a balance-sheet or P&L accounting identity."""

    passed: bool
    lhs_value: Decimal
    rhs_value: Decimal
    absolute_diff: Decimal
    max_allowed_diff: Decimal
    relative_diff_ratio: Decimal | None
    detail: str
    is_ambiguous_tax: bool = False


@dataclass(frozen=True, slots=True)
class ValidationFinding:
    """Traceable per-check validation record anchored to source facts and scope/year."""

    category: ValidationCheckCategory
    check_code: str
    status: CheckStatus
    reporting_scope: str | None
    fiscal_year: int | None
    fact_ids: tuple[str, ...]
    pdf_page_index: int | None
    message: str
    exception_type: ExceptionType | None = None
    exception_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "check_code": self.check_code,
            "status": self.status.value,
            "reporting_scope": self.reporting_scope,
            "fiscal_year": self.fiscal_year,
            "fact_ids": list(self.fact_ids),
            "pdf_page_index": self.pdf_page_index,
            "message": self.message,
            "exception_type": self.exception_type.value if self.exception_type else None,
            "exception_id": self.exception_id,
        }


@dataclass(frozen=True, slots=True)
class Stage6RunResult:
    """Structured summary returned by ``validate_extracted_report``."""

    outcome: Stage6Outcome
    report_id: str
    ticker: str
    fiscal_year: int
    lifecycle_state: str
    passed_check_count: int
    failed_check_count: int
    incomplete_check_count: int
    new_exception_ids: tuple[str, ...]
    preexisting_open_exception_ids: tuple[str, ...]
    total_open_exception_count: int
    findings: tuple[ValidationFinding, ...]
    elapsed_seconds: Decimal

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["new_exception_ids"] = list(self.new_exception_ids)
        payload["preexisting_open_exception_ids"] = list(self.preexisting_open_exception_ids)
        payload["findings"] = [f.to_dict() for f in self.findings]
        payload["elapsed_seconds"] = str(self.elapsed_seconds)
        return payload


def _ensure_exact_decimal(value: object, field_name: str) -> Decimal:
    if isinstance(value, (float, bool)) or not isinstance(value, Decimal):
        raise TypeError(
            f"{field_name} must be exact decimal.Decimal (never float/bool), "
            f"got {type(value).__name__}."
        )
    if not value.is_finite():
        raise ValueError(f"{field_name} must be finite Decimal, got {value!r}.")
    return value


def evaluate_balance_sheet_identity(
    *,
    total_assets: Decimal,
    total_liabilities: Decimal,
    total_equity: Decimal,
    tolerance_ratio: Decimal = ACCOUNTING_EQUATION_TOLERANCE_RATIO,
) -> EquationEvaluation:
    """Evaluate ``Total Assets == Total Liabilities + Total Equity`` within ``<= 0.1%``."""
    assets = _ensure_exact_decimal(total_assets, "total_assets")
    liabilities = _ensure_exact_decimal(total_liabilities, "total_liabilities")
    equity = _ensure_exact_decimal(total_equity, "total_equity")
    tol = _ensure_exact_decimal(tolerance_ratio, "tolerance_ratio")

    rhs = liabilities + equity
    abs_diff = abs(assets - rhs)

    if assets <= Decimal("0"):
        return EquationEvaluation(
            passed=False,
            lhs_value=assets,
            rhs_value=rhs,
            absolute_diff=abs_diff,
            max_allowed_diff=Decimal("0"),
            relative_diff_ratio=None,
            detail=(
                f"Total Assets ({assets}) must be strictly positive (> 0); "
                f"Liabilities ({liabilities}) + Equity ({equity}) = {rhs}."
            ),
        )

    max_allowed = abs(assets) * tol
    rel_ratio = abs_diff / abs(assets)
    passed = abs_diff <= max_allowed
    comparator = "<=" if passed else ">"
    return EquationEvaluation(
        passed=passed,
        lhs_value=assets,
        rhs_value=rhs,
        absolute_diff=abs_diff,
        max_allowed_diff=max_allowed,
        relative_diff_ratio=rel_ratio,
        detail=(
            f"Assets={assets} vs Liabilities({liabilities})+Equity({equity})={rhs}; "
            f"diff={abs_diff} {comparator} max_tol={max_allowed} (tol_ratio={tol})."
        ),
    )


def _normalize_sign_str(
    tax_sign_representation: SignRepresentation | str | None,
) -> str:
    if isinstance(tax_sign_representation, SignRepresentation):
        return tax_sign_representation.value
    return (tax_sign_representation or "").strip()


def _detect_ambiguous_tax_description(
    *,
    tax_value: Decimal,
    tax_sign_representation: SignRepresentation | str | None,
    tax_row_context: str,
) -> str | None:
    """Return an explanation when ``tax_row_context`` has an ambiguous sign treatment (PO-DEC-05).

    Stage 6 must never guess income-tax sign or accounting direction when the row label
    is contradictory, vague, or uses an unbracketed/conflicting dual expense-vs-credit
    description. Returns ``None`` strictly when the accounting sign convention is
    deterministic.
    """
    ctx = " ".join(tax_row_context.split())
    sign_val = _normalize_sign_str(tax_sign_representation)
    is_negative_sign = sign_val in {
        SignRepresentation.NEGATIVE_PARENTHESES.value,
        SignRepresentation.NEGATIVE_MINUS.value,
    } or tax_value < Decimal("0")

    if not ctx:
        return None

    if _AMBIGUOUS_TAX_VAGUE_RE.search(ctx):
        return "unusual or non-directional income-tax label requires human verification"

    has_less = bool(_LESS_PREFIX_RE.search(ctx))
    has_add = bool(_ADD_PREFIX_RE.search(ctx))
    has_expense_token = bool(_TAX_EXPENSE_SIDE_RE.search(ctx))
    has_credit_token = bool(_TAX_CREDIT_SIDE_RE.search(ctx))

    if has_less and has_add:
        return "conflicting 'Less:' and 'Add:' prefixes in income-tax description"

    if has_add:
        if has_expense_token:
            return "conflicting 'Add:' prefix on income-tax expense/charge description"
        if is_negative_sign:
            return "conflicting 'Add:' prefix paired with negative/parenthesized tax amount"

    if has_less:
        if _PAREN_EXPENSE_SLASH_CREDIT_RE.search(ctx) or _CREDIT_SLASH_PAREN_EXPENSE_RE.search(ctx):
            return "conflicting 'Less:' prefix with parenthesized '(expense)' sign convention"
        if has_credit_token and not has_expense_token:
            return "conflicting 'Less:' prefix on tax credit/reversal description"
        if has_expense_token and has_credit_token:
            if not _EXPENSE_SLASH_PAREN_CREDIT_RE.search(ctx):
                return (
                    "dual expense/credit tax description under 'Less:' lacks explicit "
                    "'expense/(reversal)' or 'charge/(credit)' parenthetical convention"
                )
        elif is_negative_sign:
            return (
                "'Less:' income-tax expense row carries negative/parenthesized amount without "
                "explicit '/(reversal)' or '/(credit)' sign convention"
            )
        return None

    # No 'Less:' prefix
    if has_expense_token and has_credit_token:
        has_unambiguous_paren_expense = bool(
            _PAREN_EXPENSE_SLASH_CREDIT_RE.search(ctx) or _CREDIT_SLASH_PAREN_EXPENSE_RE.search(ctx)
        )
        if not has_unambiguous_paren_expense:
            return (
                "dual expense/credit tax description without 'Less:' lacks unambiguous "
                "parenthesized '(expense)/reversal' or 'credit/(expense)' sign convention"
            )
        return None

    if has_credit_token and not has_expense_token and is_negative_sign:
        return "tax credit/reversal row carries negative/parenthesized amount"

    return None


def _compute_expected_pat(
    *,
    pbt: Decimal,
    tax_value: Decimal,
    tax_sign_representation: SignRepresentation | str | None,
    tax_row_context: str = "",
) -> tuple[Decimal, str]:
    """Compute ``expected_pat`` from ``PBT`` and verbatim-signed ``COMMON_INCOME_TAX`` (DEC-010).

    Called only after ``_detect_ambiguous_tax_description`` has confirmed the row
    description is unambiguous:
      * **Parenthesized deduction (e.g. ACL ``(2,560,401)``):** ``tax_value < 0`` with
        ``NEGATIVE_PARENTHESES`` / ``NEGATIVE_MINUS``. Without ``Less:``, the negative
        sign already encodes the deduction -> ``expected_pat = pbt + tax_value``; under
        ``Less: Income tax expense/(reversal)``, subtracting a negative reversal adds ->
        ``expected_pat = pbt - tax_value``.
      * **Unsigned positive ``Less: Income tax expense`` (e.g. HNB ``39,259,810``):**
        ``tax_value > 0`` with ``POSITIVE`` -> ``expected_pat = pbt - tax_value``, unless
        the row label is an unambiguous standalone credit or ``(expense)/reversal`` row ->
        ``expected_pat = pbt + tax_value``.
    """
    sign_val = _normalize_sign_str(tax_sign_representation)
    if tax_value.is_zero() or sign_val == SignRepresentation.ZERO.value:
        return (pbt, "PBT - 0")

    has_less_prefix = bool(_LESS_PREFIX_RE.search(tax_row_context))
    has_expense_token = bool(_TAX_EXPENSE_SIDE_RE.search(tax_row_context))
    has_credit_token = bool(_TAX_CREDIT_SIDE_RE.search(tax_row_context))
    is_positive_credit_row = not has_less_prefix and (
        (has_credit_token and not has_expense_token)
        or bool(_PAREN_EXPENSE_SLASH_CREDIT_RE.search(tax_row_context))
        or bool(_CREDIT_SLASH_PAREN_EXPENSE_RE.search(tax_row_context))
    )

    if sign_val in {
        SignRepresentation.NEGATIVE_PARENTHESES.value,
        SignRepresentation.NEGATIVE_MINUS.value,
    }:
        if has_less_prefix:
            return (pbt - tax_value, "PBT - Less:(negative_tax_reversal)")
        return (pbt + tax_value, "PBT + parenthesized_tax_expense")

    # POSITIVE sign_representation
    if is_positive_credit_row:
        return (pbt + tax_value, "PBT + positive_tax_credit")
    return (pbt - tax_value, "PBT - positive_tax_expense")


def evaluate_income_statement_identity(
    *,
    pbt: Decimal,
    income_tax: Decimal,
    pat_total: Decimal,
    tax_sign_representation: SignRepresentation | str | None,
    tax_row_context: str = "",
    tolerance_ratio: Decimal = ACCOUNTING_EQUATION_TOLERANCE_RATIO,
) -> EquationEvaluation:
    """Evaluate ``Profit Before Tax - Income Tax Expense ≈ Total PAT`` within ``<= 0.1%``."""
    pbt_dec = _ensure_exact_decimal(pbt, "pbt")
    tax_dec = _ensure_exact_decimal(income_tax, "income_tax")
    pat_dec = _ensure_exact_decimal(pat_total, "pat_total")
    tol = _ensure_exact_decimal(tolerance_ratio, "tolerance_ratio")

    ambiguity_reason = _detect_ambiguous_tax_description(
        tax_value=tax_dec,
        tax_sign_representation=tax_sign_representation,
        tax_row_context=tax_row_context,
    )
    if ambiguity_reason is not None:
        return EquationEvaluation(
            passed=False,
            lhs_value=pbt_dec,
            rhs_value=pat_dec,
            absolute_diff=abs(pbt_dec - pat_dec),
            max_allowed_diff=Decimal("0"),
            relative_diff_ratio=None,
            detail=(
                f"Ambiguous income-tax description ({ambiguity_reason}) on row "
                f"{tax_row_context!r}; refused to guess sign or accounting treatment for "
                f"PBT={pbt_dec}, Tax={tax_dec} ({tax_sign_representation}), PAT={pat_dec}."
            ),
            is_ambiguous_tax=True,
        )

    expected_pat, formula_used = _compute_expected_pat(
        pbt=pbt_dec,
        tax_value=tax_dec,
        tax_sign_representation=tax_sign_representation,
        tax_row_context=tax_row_context,
    )
    abs_diff = abs(expected_pat - pat_dec)
    ref_base = max(abs(pbt_dec), abs(pat_dec))
    if ref_base.is_zero():
        ref_base = abs(tax_dec)

    max_allowed = ref_base * tol
    rel_ratio = (abs_diff / ref_base) if not ref_base.is_zero() else Decimal("0")
    passed = abs_diff <= max_allowed
    comparator = "<=" if passed else ">"
    return EquationEvaluation(
        passed=passed,
        lhs_value=expected_pat,
        rhs_value=pat_dec,
        absolute_diff=abs_diff,
        max_allowed_diff=max_allowed,
        relative_diff_ratio=rel_ratio,
        detail=(
            f"{formula_used}: PBT={pbt_dec}, Tax={tax_dec} ({tax_sign_representation}) "
            f"=> expected_PAT={expected_pat} vs reported_PAT={pat_dec}; "
            f"diff={abs_diff} {comparator} max_tol={max_allowed} (tol_ratio={tol})."
        ),
    )


def evaluate_metric_domain_bound(
    metric_code: str,
    normalized_value: Decimal,
) -> tuple[bool, str | None]:
    """Validate single-metric domain bounds approved in catalog and PO-DEC-01..12."""
    val = _ensure_exact_decimal(normalized_value, "normalized_value")
    if metric_code == "COMMON_TOTAL_ASSETS":
        if val <= Decimal("0"):
            return (False, f"COMMON_TOTAL_ASSETS must be > 0, got {val}.")
        return (True, None)

    bounds = APPROVED_METRIC_BOUNDS.get(metric_code)
    if bounds is None:
        return (True, None)

    lower, upper = bounds
    if lower is not None and val < lower:
        return (
            False,
            f"{metric_code}={val} violates approved lower bound >= {lower}.",
        )
    if upper is not None and val > upper:
        return (
            False,
            f"{metric_code}={val} violates approved upper bound <= {upper}.",
        )
    return (True, None)


def _build_stage6_exception_id(
    *,
    report_id: str,
    exception_type: ExceptionType,
    pdf_page_index: int | None,
    anchor_key: str,
) -> str:
    """Build deterministic Stage 6 ``exception_id`` guaranteed ``<= 96`` chars."""
    seed = f"S6|{report_id}|{exception_type.value}|{pdf_page_index}|{anchor_key}"
    digest12 = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    page_tag = f"P{pdf_page_index:04d}" if pdf_page_index is not None else "PDOC"
    prefix = f"EXC_{report_id[:44]}_{exception_type.value}_{page_tag}_{digest12}"
    return prefix[:96]


def _upsert_stage6_exception(
    session: Session,
    *,
    report_id: str,
    pdf_page_index: int | None,
    exception_type: ExceptionType,
    check_code: str,
    anchor_key: str,
    message: str,
    created_ids: list[str],
    active_stage6_ids: set[str],
) -> str:
    exc_id = _build_stage6_exception_id(
        report_id=report_id,
        exception_type=exception_type,
        pdf_page_index=pdf_page_index,
        anchor_key=anchor_key,
    )
    active_stage6_ids.add(exc_id)
    tagged_details = f"{_STAGE6_EXC_MARKER}{check_code}] {message}"
    existing = session.get(IngestionException, exc_id)
    if existing is None:
        session.add(
            IngestionException(
                exception_id=exc_id,
                report_id=report_id,
                pdf_page_index=pdf_page_index,
                exception_type=exception_type.value,
                details=tagged_details,
                resolution_status=ExceptionResolutionStatus.OPEN.value,
            )
        )
        session.flush()
        created_ids.append(exc_id)
    elif existing.details != tagged_details:
        existing.details = tagged_details
        session.flush()
    return exc_id


def _first_valid_page_index(facts: list[FinancialFact]) -> int | None:
    for f in facts:
        if f.pdf_page_index is not None and f.pdf_page_index >= 1:
            return f.pdf_page_index
    return None


def _format_printed_page(label: str | None) -> str:
    if label is None:
        return "unavailable"
    cleaned = label.strip()
    if not cleaned or cleaned.lower() == "ambiguous":
        return "unavailable"
    return repr(cleaned)


def _format_pdf_page(pdf_page_index: int | None) -> str:
    if pdf_page_index is None or pdf_page_index < 1:
        return "unavailable"
    return str(pdf_page_index)


def _format_fact_provenance_entry(
    fact: FinancialFact,
    metric_defs_by_code: dict[str, MetricDefinition],
) -> str:
    m_def = metric_defs_by_code.get(fact.metric_code)
    m_label = f"{fact.metric_code} ({m_def.display_name})" if m_def else fact.metric_code
    p_page = _format_printed_page(fact.printed_page_label)
    idx_page = _format_pdf_page(fact.pdf_page_index)
    return f"{m_label} [fact_id={fact.fact_id}, printed_page={p_page}, pdf_page={idx_page}]"


def _format_printed_pages_list(facts: list[FinancialFact]) -> str:
    entries = [f"{f.metric_code}={_format_printed_page(f.printed_page_label)}" for f in facts]
    return f"[{', '.join(entries)}]"


def _build_incomplete_equation_message(
    *,
    equation_label: str,
    scope_str: str,
    fy_int: int,
    slot_period_end: date,
    present_facts: list[FinancialFact],
    missing_codes: list[str],
    unavailable_by_slot_metric: dict[tuple[str, int, str], FinancialFact],
    metric_defs_by_code: dict[str, MetricDefinition],
) -> str:
    """Build full, transparent provenance details for ``*_EQUATION_INCOMPLETE`` (DEFECT-02)."""
    if present_facts:
        present_desc = (
            "["
            + ", ".join(
                _format_fact_provenance_entry(f, metric_defs_by_code) for f in present_facts
            )
            + "]"
        )
    else:
        present_desc = "none (fact_ids=unavailable, printed_pages=unavailable)"

    missing_entries: list[str] = []
    for code in missing_codes:
        m_def = metric_defs_by_code.get(code)
        m_label = f"{code} ({m_def.display_name})" if m_def else code
        unav_fact = unavailable_by_slot_metric.get((scope_str, fy_int, code))
        if unav_fact is not None:
            u_printed = _format_printed_page(unav_fact.printed_page_label)
            u_pdf = _format_pdf_page(unav_fact.pdf_page_index)
            missing_entries.append(
                f"{m_label} [status=UNAVAILABLE, fact_id={unav_fact.fact_id}, "
                f"printed_page={u_printed}, pdf_page={u_pdf}]"
            )
        else:
            missing_entries.append(
                f"{m_label} [fact_id=unavailable, printed_page=unavailable, pdf_page=unavailable]"
            )

    source_fact_ids = [f.fact_id for f in present_facts]
    return (
        f"{equation_label} unverified on ({scope_str}, FY{fy_int}, period_end={slot_period_end}): "
        f"missing REPORTED component(s) {missing_codes} "
        f"(missing_provenance=[{', '.join(missing_entries)}]); "
        f"available REPORTED facts={present_desc}. "
        f"Source facts: {source_fact_ids}."
    )


def _extract_tax_row_context(fact: FinancialFact) -> str:
    """Extract row-level label context from ``table_cell_ref`` / ``source_excerpt``."""
    parts_out: list[str] = []
    if fact.table_cell_ref:
        ref_parts = [p.strip() for p in fact.table_cell_ref.split("|")]
        if len(ref_parts) >= 4:
            row_lbl = ref_parts[2]
            if row_lbl and row_lbl != "Row":
                parts_out.append(row_lbl)
        elif fact.table_cell_ref.strip():
            parts_out.append(fact.table_cell_ref.strip())

    if fact.source_excerpt:
        excerpt_head = fact.source_excerpt.split("[", 1)[0].strip()
        if excerpt_head and excerpt_head != "Row" and excerpt_head not in parts_out:
            parts_out.append(excerpt_head)

    return " | ".join(parts_out)


@dataclass(frozen=True, slots=True)
class _ValidatedExtractionFailureRef:
    """Verified persisted Stage 5 extraction-failure reference joined to live DB status."""

    statement_section: StatementSection
    exception_id: str
    failure_level: str
    failure_code: str
    reporting_scopes: tuple[str, ...]
    table_id: str | None
    pdf_page_index: int | None
    printed_page_label: str | None
    affected_metric_codes: tuple[str, ...]
    live_exception: IngestionException


def _is_valid_1based_page_int(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 1


def _expected_rollup_availability(
    stmt_states: dict[StatementSection, StatementGroupDetectionState],
) -> GroupStatementAvailability:
    """Compute canonical report-level availability rollup from BS/P&L/CF states."""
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


def _validate_group_availability_and_statement_evidence(
    session: Session,
    *,
    report: AnnualReport,
    company: Company,
    report_facts: list[FinancialFact],
    applicable_sector_codes: set[str],
    findings: list[ValidationFinding],
    new_exception_ids: list[str],
    active_stage6_ids: set[str],
) -> tuple[str, dict[str, list[_ValidatedExtractionFailureRef]]]:
    """Select primary reporting scope and validate persisted statement evidence (PO-DEC-14..16).

    Never infers primary scope from the presence of ``REPORTED`` facts:
      - ``NOT_DETECTED``  -> ``COMPANY`` (unconditionally)
      - ``DETECTED``      -> ``GROUP``
      - ``INDETERMINATE`` -> ``GROUP`` (fail closed with OPEN Stage 6 exception)
      - ``NULL``          -> ``GROUP`` (fail closed with OPEN human-review exception, PO-DEC-16)
    """
    raw_avail = report.group_statement_availability
    raw_evidence_json = report.group_statement_evidence_json
    validated_failures_by_exc_id: dict[str, list[_ValidatedExtractionFailureRef]] = {}

    def record_evidence_fail(
        check_code: str,
        anchor_key: str,
        msg: str,
        *,
        scope_val: str | None = None,
        page_idx: int | None = None,
        fact_ids: tuple[str, ...] = (),
    ) -> None:
        safe_p = page_idx if (page_idx is not None and page_idx >= 1) else None
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=safe_p,
            exception_type=ExceptionType.PARSER_ERROR,
            check_code=check_code,
            anchor_key=anchor_key,
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code=check_code,
                status=CheckStatus.FAILED,
                reporting_scope=scope_val,
                fiscal_year=report.fiscal_year,
                fact_ids=fact_ids,
                pdf_page_index=safe_p,
                message=msg,
                exception_type=ExceptionType.PARSER_ERROR,
                exception_id=exc_id,
            )
        )

    findings_before = len(findings)

    # 1. Strict deterministic primary-scope selection from persisted availability column
    if raw_avail is None:
        primary_scope = ReportingScope.GROUP.value
        record_evidence_fail(
            "LEGACY_NULL_GROUP_STATEMENT_AVAILABILITY",
            "GROUP_AVAIL_NULL",
            (
                f"AnnualReport '{report.report_id}' has group_statement_availability=NULL "
                "(unrecorded legacy Stage 5 availability); failing closed with GROUP as "
                "primary reporting scope, prohibiting COMPANY fallback, and requiring human "
                "review or Stage 5 re-normalization (PO-DEC-16)."
            ),
            scope_val=primary_scope,
        )
    elif raw_avail == GroupStatementAvailability.NOT_DETECTED.value:
        primary_scope = ReportingScope.COMPANY.value
    elif raw_avail == GroupStatementAvailability.DETECTED.value:
        primary_scope = ReportingScope.GROUP.value
    elif raw_avail == GroupStatementAvailability.INDETERMINATE.value:
        primary_scope = ReportingScope.GROUP.value
        record_evidence_fail(
            "GROUP_STATEMENT_AVAILABILITY_INDETERMINATE",
            "GROUP_AVAIL_INDETERMINATE",
            (
                f"AnnualReport '{report.report_id}' has "
                "group_statement_availability='INDETERMINATE'; failing closed with GROUP as "
                "primary reporting scope and prohibiting COMPANY fallback "
                "(PO-DEC-14 / PO-DEC-15)."
            ),
            scope_val=primary_scope,
        )
    else:
        primary_scope = ReportingScope.GROUP.value
        record_evidence_fail(
            "INVALID_GROUP_STATEMENT_AVAILABILITY",
            "GROUP_AVAIL_INVALID",
            (
                f"AnnualReport '{report.report_id}' has invalid "
                f"group_statement_availability={raw_avail!r}; failing closed with GROUP as "
                "primary reporting scope."
            ),
            scope_val=primary_scope,
        )

    # Check if persisted NOT_DETECTED availability is contradicted by persisted GROUP facts
    if raw_avail == GroupStatementAvailability.NOT_DETECTED.value:
        contradicting_group_facts = [
            f
            for f in report_facts
            if f.reporting_scope == ReportingScope.GROUP.value
            and f.value_status == ValueStatus.REPORTED.value
        ]
        if contradicting_group_facts:
            record_evidence_fail(
                "STATEMENT_EVIDENCE_FACT_SCOPE_CONTRADICTION",
                "NOT_DETECTED_WITH_GROUP_FACTS",
                (
                    f"AnnualReport '{report.report_id}' is marked "
                    "group_statement_availability='NOT_DETECTED' (COMPANY primary scope), "
                    f"but {len(contradicting_group_facts)} GROUP REPORTED FinancialFact row(s) "
                    f"exist on this report: {[f.fact_id for f in contradicting_group_facts[:5]]}."
                ),
                scope_val=primary_scope,
                page_idx=_first_valid_page_index(contradicting_group_facts),
                fact_ids=tuple(f.fact_id for f in contradicting_group_facts),
            )

    # 2. Parse & validate persisted group_statement_evidence_json
    if raw_avail is None and (raw_evidence_json is None or not raw_evidence_json.strip()):
        return (primary_scope, validated_failures_by_exc_id)

    if raw_evidence_json is None or not raw_evidence_json.strip():
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_MISSING",
            "EVIDENCE_JSON_MISSING",
            (
                f"AnnualReport '{report.report_id}' has "
                f"group_statement_availability={raw_avail!r} but "
                "group_statement_evidence_json is missing or empty."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    try:
        parsed_root = json.loads(raw_evidence_json)
    except json.JSONDecodeError as exc:
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_MALFORMED",
            "EVIDENCE_JSON_MALFORMED",
            (
                f"AnnualReport '{report.report_id}' has malformed "
                f"group_statement_evidence_json: {exc}."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    if not isinstance(parsed_root, dict):
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_MALFORMED",
            "EVIDENCE_JSON_NON_OBJECT",
            (
                f"AnnualReport '{report.report_id}' group_statement_evidence_json root must be "
                f"a JSON object, got {type(parsed_root).__name__}."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    schema_version = parsed_root.get("schema_version")
    raw_statements = parsed_root.get("statements")
    if schema_version != "1.0" or not isinstance(raw_statements, dict):
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_SCHEMA_INVALID",
            "EVIDENCE_JSON_HEADER_INVALID",
            (
                f"AnnualReport '{report.report_id}' group_statement_evidence_json requires "
                f"schema_version='1.0' and object 'statements' (got "
                f"schema_version={schema_version!r}, "
                f"statements_type={type(raw_statements).__name__})."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    present_keys = set(raw_statements.keys())
    if present_keys != _PRIMARY_STATEMENT_KEYS:
        missing_k = sorted(_PRIMARY_STATEMENT_KEYS - present_keys)
        extra_k = sorted(present_keys - _PRIMARY_STATEMENT_KEYS)
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_SCHEMA_INVALID",
            "EVIDENCE_JSON_STATEMENT_KEYS",
            (
                f"AnnualReport '{report.report_id}' group_statement_evidence_json.statements "
                f"must contain exact keys {sorted(_PRIMARY_STATEMENT_KEYS)} "
                f"(missing={missing_k}, unexpected={extra_k})."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    valid_state_values = {st.value for st in StatementGroupDetectionState}
    stmt_states: dict[StatementSection, StatementGroupDetectionState] = {}
    stmt_raw_failures: dict[StatementSection, list[dict[str, Any]]] = {}
    schema_errors: list[str] = []

    for sec_enum in _PRIMARY_STATEMENT_SECTIONS:
        sec_key = sec_enum.value
        sec_obj = raw_statements.get(sec_key)
        if not isinstance(sec_obj, dict):
            schema_errors.append(f"{sec_key} entry is not an object")
            continue

        st_val = sec_obj.get("state")
        sig_val = sec_obj.get("signal_source")
        page_indices = sec_obj.get("pdf_page_indices")
        printed_labels = sec_obj.get("printed_page_labels")
        table_ids = sec_obj.get("table_ids")
        ext_failures = sec_obj.get("extraction_failures")

        if not isinstance(st_val, str) or st_val not in valid_state_values:
            schema_errors.append(f"{sec_key}.state={st_val!r} is invalid")
            continue
        if not isinstance(sig_val, str) or sig_val not in _VALID_EVIDENCE_SIGNAL_SOURCES:
            schema_errors.append(f"{sec_key}.signal_source={sig_val!r} is invalid")
        if not isinstance(page_indices, list) or not all(
            _is_valid_1based_page_int(p) for p in page_indices
        ):
            schema_errors.append(
                f"{sec_key}.pdf_page_indices={page_indices!r} must be a list of "
                "1-based integers (>= 1)"
            )
        if not isinstance(printed_labels, list) or not all(
            isinstance(lbl, str) and bool(lbl.strip()) and lbl.strip().lower() != "ambiguous"
            for lbl in printed_labels
        ):
            schema_errors.append(
                f"{sec_key}.printed_page_labels={printed_labels!r} contains invalid/ambiguous label"
            )
        if not isinstance(table_ids, list) or not all(
            isinstance(tid, str) and bool(tid.strip()) for tid in table_ids
        ):
            schema_errors.append(f"{sec_key}.table_ids={table_ids!r} is invalid")
        if not isinstance(ext_failures, list) or not all(
            isinstance(item, dict) for item in ext_failures
        ):
            schema_errors.append(f"{sec_key}.extraction_failures must be a list of JSON objects")
            continue

        resolved_state = StatementGroupDetectionState(st_val)
        if resolved_state == StatementGroupDetectionState.GENUINELY_ABSENT and (
            page_indices or table_ids or ext_failures
        ):
            schema_errors.append(
                f"{sec_key} is marked GENUINELY_ABSENT but records non-empty "
                "pages, table_ids, or extraction_failures"
            )

        stmt_states[sec_enum] = resolved_state
        stmt_raw_failures[sec_enum] = ext_failures

    if schema_errors or len(stmt_states) != len(_PRIMARY_STATEMENT_SECTIONS):
        record_evidence_fail(
            "STATEMENT_EVIDENCE_JSON_SCHEMA_INVALID",
            "EVIDENCE_JSON_FIELD_ERRORS",
            (
                f"AnnualReport '{report.report_id}' group_statement_evidence_json failed "
                f"schema validation: {'; '.join(schema_errors)}."
            ),
            scope_val=primary_scope,
        )
        return (primary_scope, validated_failures_by_exc_id)

    # 3. Rollup integrity & cross-statement scope consistency validation
    expected_rollup = _expected_rollup_availability(stmt_states)
    state_summary = {s.value: stmt_states[s].value for s in _PRIMARY_STATEMENT_SECTIONS}
    if raw_avail != expected_rollup.value:
        record_evidence_fail(
            "STATEMENT_EVIDENCE_ROLLUP_MISMATCH",
            "EVIDENCE_ROLLUP_MISMATCH",
            (
                f"AnnualReport '{report.report_id}' group_statement_availability={raw_avail!r} "
                f"contradicts persisted statement-level states {state_summary} "
                f"(expected rollup={expected_rollup.value!r})."
            ),
            scope_val=primary_scope,
        )

    bs_state = stmt_states[StatementSection.BALANCE_SHEET]
    pl_state = stmt_states[StatementSection.INCOME_STMT]
    cf_state = stmt_states[StatementSection.CASH_FLOW]
    non_absent_states = {
        st
        for st in (bs_state, pl_state, cf_state)
        if st != StatementGroupDetectionState.GENUINELY_ABSENT
    }
    has_missing_core_with_positive_scope = (
        non_absent_states
        & {
            StatementGroupDetectionState.GROUP_DETECTED,
            StatementGroupDetectionState.COMPANY_ONLY,
        }
    ) and (
        bs_state == StatementGroupDetectionState.GENUINELY_ABSENT
        or pl_state == StatementGroupDetectionState.GENUINELY_ABSENT
    )
    if len(non_absent_states) > 1 or has_missing_core_with_positive_scope:
        record_evidence_fail(
            "CROSS_STATEMENT_SCOPE_INCONSISTENCY",
            "CROSS_STATEMENT_SCOPE_INCONSISTENCY",
            (
                f"Cross-statement reporting-scope inconsistency detected on report "
                f"'{report.report_id}' (primary_scope={primary_scope}): "
                f"BALANCE_SHEET={bs_state.value}, INCOME_STMT={pl_state.value}, "
                f"CASH_FLOW={cf_state.value}. Stage 6 refuses to mix GROUP and COMPANY facts."
            ),
            scope_val=primary_scope,
        )

    # 4. Validate persisted extraction_failures metadata, DB ownership & live OPEN status
    reported_curr_by_section: dict[StatementSection, list[FinancialFact]] = {
        sec: [
            f
            for f in report_facts
            if f.reporting_scope == primary_scope
            and f.fiscal_year == report.fiscal_year
            and f.value_status == ValueStatus.REPORTED.value
            and f.statement_section == sec.value
        ]
        for sec in _PRIMARY_STATEMENT_SECTIONS
    }

    for sec_enum in _PRIMARY_STATEMENT_SECTIONS:
        sec_state = stmt_states[sec_enum]
        qualifying_open_refs: list[_ValidatedExtractionFailureRef] = []

        for idx, item in enumerate(stmt_raw_failures[sec_enum]):
            exc_id_raw = item.get("exception_id")
            f_level = item.get("failure_level")
            f_code = item.get("failure_code")
            rep_scopes = item.get("reporting_scopes")
            tbl_id = item.get("table_id")
            p_idx = item.get("pdf_page_index")
            p_lbl = item.get("printed_page_label")
            aff_metrics = item.get("affected_metric_codes")

            meta_issues: list[str] = []
            if not isinstance(exc_id_raw, str) or not exc_id_raw.strip():
                meta_issues.append("exception_id must be a non-empty string")
            if (
                not isinstance(f_level, str)
                or f_level not in _VALID_EXTRACTION_FAILURE_CODES_BY_LEVEL
            ):
                meta_issues.append(f"invalid failure_level={f_level!r}")
            elif (
                not isinstance(f_code, str)
                or f_code not in _VALID_EXTRACTION_FAILURE_CODES_BY_LEVEL[f_level]
            ):
                meta_issues.append(
                    f"failure_code={f_code!r} incompatible with failure_level={f_level!r}"
                )

            if (
                not isinstance(rep_scopes, list)
                or not rep_scopes
                or not all(
                    isinstance(s, str) and s in _VALID_REPORTING_SCOPE_VALUES for s in rep_scopes
                )
            ):
                meta_issues.append(f"invalid reporting_scopes={rep_scopes!r}")
            elif (
                sec_state == StatementGroupDetectionState.COMPANY_ONLY
                and ReportingScope.GROUP.value in rep_scopes
            ):
                meta_issues.append(
                    "statement state is COMPANY_ONLY but failure lists GROUP in "
                    f"reporting_scopes={rep_scopes!r}"
                )

            if tbl_id is not None and (not isinstance(tbl_id, str) or not tbl_id.strip()):
                meta_issues.append(f"invalid table_id={tbl_id!r}")
            if p_idx is not None and not _is_valid_1based_page_int(p_idx):
                meta_issues.append(
                    f"pdf_page_index={p_idx!r} must be None or 1-based integer (>= 1)"
                )
            if p_lbl is not None and (
                not isinstance(p_lbl, str)
                or not p_lbl.strip()
                or p_lbl.strip().lower() == "ambiguous"
            ):
                meta_issues.append(f"invalid printed_page_label={p_lbl!r}")
            if not isinstance(aff_metrics, list) or not all(
                isinstance(m, str) and m in applicable_sector_codes for m in aff_metrics
            ):
                meta_issues.append(
                    f"affected_metric_codes={aff_metrics!r} contains non-catalogue or "
                    f"wrong-sector metric code(s) for {company.sector_schema}"
                )

            safe_item_page = p_idx if _is_valid_1based_page_int(p_idx) else None
            if (
                meta_issues
                or not isinstance(exc_id_raw, str)
                or not isinstance(f_level, str)
                or not isinstance(f_code, str)
                or not isinstance(rep_scopes, list)
                or not isinstance(aff_metrics, list)
            ):
                record_evidence_fail(
                    "EXTRACTION_FAILURE_METADATA_MISMATCH",
                    f"EXT_META|{sec_enum.value}|{idx}|{exc_id_raw}",
                    (
                        f"Invalid extraction_failures[{idx}] metadata on "
                        f"{sec_enum.value} (exception_id={exc_id_raw!r}): "
                        f"{'; '.join(meta_issues)}."
                    ),
                    scope_val=primary_scope,
                    page_idx=safe_item_page,
                )
                continue

            db_exc = session.get(IngestionException, exc_id_raw)
            if db_exc is None:
                record_evidence_fail(
                    "EXTRACTION_FAILURE_EXCEPTION_MISSING",
                    f"EXT_MISSING|{sec_enum.value}|{exc_id_raw}",
                    (
                        f"Persisted {sec_enum.value} extraction_failures entry references "
                        f"non-existent IngestionException '{exc_id_raw}'."
                    ),
                    scope_val=primary_scope,
                    page_idx=safe_item_page,
                )
                continue

            if db_exc.report_id != report.report_id:
                record_evidence_fail(
                    "EXTRACTION_FAILURE_REPORT_OWNERSHIP_MISMATCH",
                    f"EXT_OWNER|{sec_enum.value}|{exc_id_raw}",
                    (
                        f"Persisted {sec_enum.value} extraction_failures entry references "
                        f"IngestionException '{exc_id_raw}' owned by report "
                        f"'{db_exc.report_id}', expected '{report.report_id}'."
                    ),
                    scope_val=primary_scope,
                    page_idx=safe_item_page,
                )
                continue

            db_meta_issues: list[str] = []
            if db_exc.pdf_page_index is not None and db_exc.pdf_page_index < 1:
                db_meta_issues.append(
                    f"DB IngestionException pdf_page_index={db_exc.pdf_page_index} is < 1"
                )
            if p_idx != db_exc.pdf_page_index:
                db_meta_issues.append(
                    f"evidence pdf_page_index={p_idx!r} != DB IngestionException "
                    f"pdf_page_index={db_exc.pdf_page_index!r}"
                )
            if (
                db_exc.details.startswith(_STAGE6_EXC_MARKER)
                or db_exc.exception_type == ExceptionType.SCANNED_PAGE.value
                or db_exc.exception_type == ExceptionType.EQUATION_FAIL.value
            ):
                db_meta_issues.append(
                    f"DB IngestionException type='{db_exc.exception_type}' is not a Stage 3-5 "
                    "table/row/cell extraction exception"
                )
            else:
                bracket_m = _STAGE5_BRACKET_CODE_RE.match(db_exc.details or "")
                if bracket_m is not None and bracket_m.group(1) != f_code:
                    db_meta_issues.append(
                        f"evidence failure_code={f_code!r} != DB exception tag "
                        f"{bracket_m.group(1)!r}"
                    )

            if db_meta_issues:
                record_evidence_fail(
                    "EXTRACTION_FAILURE_METADATA_MISMATCH",
                    f"EXT_DB_META|{sec_enum.value}|{exc_id_raw}",
                    (
                        f"Persisted {sec_enum.value} extraction_failures entry for "
                        f"IngestionException '{exc_id_raw}' disagrees with database record: "
                        f"{'; '.join(db_meta_issues)}."
                    ),
                    scope_val=primary_scope,
                    page_idx=safe_item_page,
                )
                continue

            ref = _ValidatedExtractionFailureRef(
                statement_section=sec_enum,
                exception_id=exc_id_raw,
                failure_level=f_level,
                failure_code=f_code,
                reporting_scopes=tuple(sorted(set(rep_scopes))),
                table_id=tbl_id,
                pdf_page_index=safe_item_page,
                printed_page_label=p_lbl.strip() if isinstance(p_lbl, str) else None,
                affected_metric_codes=tuple(sorted(set(aff_metrics))),
                live_exception=db_exc,
            )
            validated_failures_by_exc_id.setdefault(exc_id_raw, []).append(ref)

            # Live resolution status gate: RESOLVED / ACCEPTED_UNAVAILABLE must NEVER trigger
            if db_exc.resolution_status != ExceptionResolutionStatus.OPEN.value:
                continue
            # Scope gate: ignore secondary-scope failures when evaluating primary_scope
            if primary_scope not in ref.reporting_scopes:
                continue
            # Catalogue-metric / BANK Cash-Flow table-level gate:
            # Non-catalogue ROW/CELL exceptions have affected_metric_codes == () and must NOT
            # trigger statement extraction-failure findings; TABLE-level failures on primary_scope
            # qualify even when affected_metric_codes == () (covering BANK CASH_FLOW's 0 metrics).
            if not ref.affected_metric_codes and ref.failure_level != "TABLE":
                continue

            qualifying_open_refs.append(ref)

        if qualifying_open_refs:
            qualifying_open_refs.sort(key=lambda r: r.exception_id)
            stmt_rep_facts = reported_curr_by_section[sec_enum]
            is_total_failure = len(stmt_rep_facts) == 0
            failure_kind_label = "Total" if is_total_failure else "Partial"
            check_code = (
                f"PRIMARY_STATEMENT_TOTAL_EXTRACTION_FAILURE_{sec_enum.value}"
                if is_total_failure
                else f"PRIMARY_STATEMENT_PARTIAL_EXTRACTION_FAILURE_{sec_enum.value}"
            )
            lead_ref = qualifying_open_refs[0]
            qual_ids = [r.exception_id for r in qualifying_open_refs]
            blocked_metrics = sorted(
                {m for r in qualifying_open_refs for m in r.affected_metric_codes}
            )
            first_fail_page = next(
                (r.pdf_page_index for r in qualifying_open_refs if r.pdf_page_index is not None),
                _first_valid_page_index(stmt_rep_facts),
            )
            printed_pages = [
                _format_printed_page(r.printed_page_label) for r in qualifying_open_refs
            ]
            msg = (
                f"{failure_kind_label} extraction failure on primary {primary_scope} "
                f"{sec_enum.value} (FY{report.fiscal_year}, state={sec_state.value}): "
                f"extracted_reported_facts={len(stmt_rep_facts)}, "
                f"blocked_catalog_metrics={blocked_metrics}, "
                f"open_exception_ids={qual_ids}, "
                f"printed_pages=[{', '.join(printed_pages)}]."
            )
            findings.append(
                ValidationFinding(
                    category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                    check_code=check_code,
                    status=CheckStatus.FAILED,
                    reporting_scope=primary_scope,
                    fiscal_year=report.fiscal_year,
                    fact_ids=tuple(f.fact_id for f in stmt_rep_facts),
                    pdf_page_index=first_fail_page,
                    message=msg,
                    exception_type=ExceptionType(lead_ref.live_exception.exception_type),
                    exception_id=lead_ref.exception_id,
                )
            )

    if len(findings) == findings_before:
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code="PRIMARY_SCOPE_AND_STATEMENT_EVIDENCE_OK",
                status=CheckStatus.PASSED,
                reporting_scope=primary_scope,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=(
                    f"Primary reporting scope '{primary_scope}' selected from persisted "
                    f"group_statement_availability='{raw_avail}' with consistent statement "
                    f"evidence {state_summary} and zero qualifying OPEN extraction failures."
                ),
            )
        )

    return (primary_scope, validated_failures_by_exc_id)


def _extract_quarantined_comparative_guards(
    *,
    upstream_open_excs: list[IngestionException],
    validated_failures_by_exc_id: dict[str, list[_ValidatedExtractionFailureRef]],
    sector_schema: str,
    known_metric_codes: set[str],
) -> tuple[set[str], set[tuple[str, str]], set[tuple[str, str, int]]]:
    """Identify metrics/slots quarantined by upstream Stage 2-5 OPEN exceptions on ``report``."""
    quarantined_any_slot: set[str] = set()
    quarantined_scope_metrics: set[tuple[str, str]] = set()
    quarantined_specific_slots: set[tuple[str, str, int]] = set()

    for exc in upstream_open_excs:
        details = exc.details or ""
        validated_refs = validated_failures_by_exc_id.get(exc.exception_id)
        if validated_refs is not None:
            col_fy: int | None = None
            for _m_code, _scope_s, fy_s in _CONFLICT_EXC_SLOT_RE.findall(details):
                col_fy = int(fy_s)
            if col_fy is None:
                cell_ref_m = _CELL_REF_AT_RE.search(details)
                if cell_ref_m is not None:
                    ref_parts = [p.strip() for p in cell_ref_m.group(1).split("|")]
                    if len(ref_parts) >= 4:
                        yr_m = _YEAR_TOKEN_RE.search(ref_parts[3])
                        if yr_m is not None:
                            col_fy = int(yr_m.group(1))
            for ref in validated_refs:
                if not ref.affected_metric_codes:
                    continue
                for m_code in ref.affected_metric_codes:
                    for sc_val in ref.reporting_scopes:
                        if ref.failure_level == "CELL" and col_fy is not None:
                            quarantined_specific_slots.add((m_code, sc_val, col_fy))
                        else:
                            quarantined_scope_metrics.add((m_code, sc_val))
            continue

        for m_code, scope_s, fy_s in _CONFLICT_EXC_SLOT_RE.findall(details):
            quarantined_specific_slots.add((m_code, scope_s, int(fy_s)))

        cell_ref_match = _CELL_REF_AT_RE.search(details)
        matched_codes_from_ref: list[str] = []
        col_scope: str | None = None
        fallback_fy: int | None = None

        if cell_ref_match is not None:
            ref_parts = [p.strip() for p in cell_ref_match.group(1).split("|")]
            if len(ref_parts) >= 4:
                sec_candidate = ref_parts[1]
                row_lbl = ref_parts[2]
                col_lbl = ref_parts[3]
                col_upper = col_lbl.upper()
                if "GROUP" in col_upper or "CONSOLIDATED" in col_upper:
                    col_scope = ReportingScope.GROUP.value
                elif "COMPANY" in col_upper or "BANK" in col_upper:
                    col_scope = ReportingScope.COMPANY.value
                yr_match = _YEAR_TOKEN_RE.search(col_lbl)
                if yr_match is not None:
                    fallback_fy = int(yr_match.group(1))

                for sec_enum in (
                    StatementSection.BALANCE_SHEET,
                    StatementSection.INCOME_STMT,
                    StatementSection.CASH_FLOW,
                    StatementSection.RATIOS,
                ):
                    if sec_enum.value == sec_candidate or sec_enum in {
                        StatementSection.BALANCE_SHEET,
                        StatementSection.INCOME_STMT,
                    }:
                        for mm in match_row_to_metrics(
                            raw_row_label=row_lbl,
                            section=sec_enum,
                            sector_schema=sector_schema,
                        ):
                            if mm.metric_code not in matched_codes_from_ref:
                                matched_codes_from_ref.append(mm.metric_code)

        unit_err_m = _UNIT_ERR_METRIC_RE.search(details)
        if unit_err_m is not None and unit_err_m.group(1) not in matched_codes_from_ref:
            matched_codes_from_ref.append(unit_err_m.group(1))

        if "[M-01_MULTI_NUMBER_CELL]" in details:
            for code in matched_codes_from_ref:
                if col_scope is not None:
                    quarantined_scope_metrics.add((code, col_scope))
                else:
                    quarantined_any_slot.add(code)
        elif "[UNPARSEABLE_METRIC_CELL]" in details or "[UNIT_RESOLUTION_FAILED]" in details:
            for code in matched_codes_from_ref:
                if col_scope is not None and fallback_fy is not None:
                    quarantined_specific_slots.add((code, col_scope, fallback_fy))
                elif col_scope is not None:
                    quarantined_scope_metrics.add((code, col_scope))
                else:
                    quarantined_any_slot.add(code)
        else:
            mentioned_codes = [c for c in known_metric_codes if c in details]
            for code in set(matched_codes_from_ref) | set(mentioned_codes):
                quarantined_any_slot.add(code)

    return (quarantined_any_slot, quarantined_scope_metrics, quarantined_specific_slots)


def _is_report_fact_eligible_for_equation(
    session: Session,
    *,
    fact: FinancialFact,
    report: AnnualReport,
    expected_fye_mmdd: tuple[int, int],
) -> bool:
    """Verify a current-report ``REPORTED`` fact satisfies period & PO-DEC-13 authority rules.

    Never promotes or accepts a non-authoritative fact merely because it exists in a
    report:
      * Rejects any slot with multiple ``is_authoritative=True`` facts.
      * Requires every ``RESTATED`` fact (whether promoted or deferred) to link to a
        valid earlier same-slot ``superseded`` fact with matching ``period_end_date``.
      * Under ``DEC-009`` and ``PO-DEC-13``, a deferred ``RESTATED`` fact
        (``is_authoritative=False``) is eligible strictly when it is unsuperseded, points
        directly to the single authoritative ``PUBLISHED`` fact
        (``fact.supersedes_fact_id == auth_fact.fact_id``), and satisfies three-way
        ``period_end_date`` equality (``current == superseded == authoritative``).
    """
    if fact.value_status != ValueStatus.REPORTED.value or fact.normalized_value is None:
        return False
    if fact.ticker != report.ticker:
        return False

    exp_month, exp_day = expected_fye_mmdd
    expected_ped = date(fact.fiscal_year, exp_month, exp_day)
    if fact.period_end_date != expected_ped:
        return False
    if fact.is_comparative_column and fact.fiscal_year >= report.fiscal_year:
        return False
    if not fact.is_comparative_column and fact.fiscal_year != report.fiscal_year:
        return False

    auth_pairs = list(
        session.execute(
            select(FinancialFact, AnnualReport)
            .join(AnnualReport, FinancialFact.source_report_id == AnnualReport.report_id)
            .where(
                FinancialFact.ticker == fact.ticker,
                FinancialFact.fiscal_year == fact.fiscal_year,
                FinancialFact.metric_code == fact.metric_code,
                FinancialFact.reporting_scope == fact.reporting_scope,
                FinancialFact.is_authoritative.is_(True),
            )
        ).all()
    )
    if len(auth_pairs) != 1:
        return False
    auth_fact, auth_rep = auth_pairs[0]
    if auth_fact.period_end_date != fact.period_end_date:
        return False

    if fact.restatement_status == RestatementStatus.RESTATED.value:
        if not fact.supersedes_fact_id:
            return False
        superseded = session.get(FinancialFact, fact.supersedes_fact_id)
        if superseded is None:
            return False
        if (
            superseded.ticker != fact.ticker
            or superseded.fiscal_year != fact.fiscal_year
            or superseded.metric_code != fact.metric_code
            or superseded.reporting_scope != fact.reporting_scope
        ):
            return False
        if not (fact.period_end_date == superseded.period_end_date == auth_fact.period_end_date):
            return False
        sup_rep = session.get(AnnualReport, superseded.source_report_id)
        if sup_rep is None:
            return False
        if (sup_rep.fiscal_year, sup_rep.report_version) >= (
            report.fiscal_year,
            report.report_version,
        ):
            return False

        if fact.is_authoritative:
            return auth_fact.fact_id == fact.fact_id

        superseded_by_newer = session.scalar(
            select(FinancialFact.fact_id).where(FinancialFact.supersedes_fact_id == fact.fact_id)
        )
        if superseded_by_newer is not None:
            return False
        if auth_rep.lifecycle_state != ReportLifecycleState.PUBLISHED.value:
            return False
        if fact.supersedes_fact_id != auth_fact.fact_id:
            return False
        return (auth_rep.fiscal_year, auth_rep.report_version) < (
            report.fiscal_year,
            report.report_version,
        )

    if fact.is_authoritative:
        return auth_fact.fact_id == fact.fact_id

    # Non-authoritative ORIGINAL row: check strict DEC-009 deferred-authority criteria
    superseded_by_newer = session.scalar(
        select(FinancialFact.fact_id).where(FinancialFact.supersedes_fact_id == fact.fact_id)
    )
    if superseded_by_newer is not None:
        return False
    if auth_rep.lifecycle_state != ReportLifecycleState.PUBLISHED.value:
        return False

    if fact.restatement_status == RestatementStatus.ORIGINAL.value:
        if auth_fact.value_status == ValueStatus.UNAVAILABLE.value:
            return (auth_rep.fiscal_year, auth_rep.report_version) < (
                report.fiscal_year,
                report.report_version,
            )
        return (auth_rep.fiscal_year, auth_rep.report_version) > (
            report.fiscal_year,
            report.report_version,
        )

    return False


def _validate_single_fact_provenance_and_consistency(
    session: Session,
    *,
    fact: FinancialFact,
    report: AnnualReport,
    company: Company,
    metric_def: MetricDefinition | None,
    expected_fye_mmdd: tuple[int, int],
    findings: list[ValidationFinding],
    new_exception_ids: list[str],
    active_stage6_ids: set[str],
) -> None:
    """Run Checks 3, 4, and 5 on a single ``FinancialFact`` row."""
    exp_month, exp_day = expected_fye_mmdd
    safe_page = (
        fact.pdf_page_index
        if (fact.pdf_page_index is not None and fact.pdf_page_index >= 1)
        else None
    )

    def record_fail(
        category: ValidationCheckCategory,
        check_code: str,
        exc_type: ExceptionType,
        msg: str,
    ) -> None:
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=safe_page,
            exception_type=exc_type,
            check_code=check_code,
            anchor_key=f"{check_code}|{fact.fact_id}",
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=category,
                check_code=check_code,
                status=CheckStatus.FAILED,
                reporting_scope=fact.reporting_scope,
                fiscal_year=fact.fiscal_year,
                fact_ids=(fact.fact_id,),
                pdf_page_index=safe_page,
                message=msg,
                exception_type=exc_type,
                exception_id=exc_id,
            )
        )

    # --- Catalog & DERIVED boundary check ------------------------------------
    if metric_def is None:
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "UNKNOWN_METRIC_CODE",
            ExceptionType.PARSER_ERROR,
            f"Fact '{fact.fact_id}' references unknown metric_code '{fact.metric_code}'.",
        )
        return

    if (
        fact.value_status == ValueStatus.DERIVED.value
        or metric_def.default_value_origin == DefaultValueOrigin.DERIVED.value
        or fact.extraction_method == ExtractionMethod.PYTHON_CALC.value
    ):
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "UNEXPECTED_DERIVED_FACT_IN_STAGE6",
            ExceptionType.PARSER_ERROR,
            (
                f"Fact '{fact.fact_id}' ({fact.metric_code}) has DERIVED origin/status "
                f"(value_status={fact.value_status}, method={fact.extraction_method}) "
                "prior to T-011 calculation stage."
            ),
        )
        return

    if metric_def.applicable_schema not in {
        ApplicableSchema.BOTH.value,
        company.sector_schema,
    }:
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "SECTOR_SCHEMA_MISMATCH",
            ExceptionType.PARSER_ERROR,
            (
                f"Fact '{fact.fact_id}' ({fact.metric_code}, applicable_schema="
                f"{metric_def.applicable_schema}) is invalid for {company.ticker} "
                f"sector_schema={company.sector_schema}."
            ),
        )

    if fact.normalized_unit != metric_def.canonical_unit:
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "CANONICAL_UNIT_MISMATCH",
            ExceptionType.UNIT_AMBIGUOUS,
            (
                f"Fact '{fact.fact_id}' ({fact.metric_code}) has normalized_unit="
                f"'{fact.normalized_unit}', expected '{metric_def.canonical_unit}'."
            ),
        )

    # --- Check 4: Reporting-period & restatement lineage continuity ----------
    if fact.ticker != report.ticker:
        record_fail(
            ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
            "FACT_TICKER_MISMATCH",
            ExceptionType.PARSER_ERROR,
            f"Fact '{fact.fact_id}' ticker '{fact.ticker}' != report ticker '{report.ticker}'.",
        )

    expected_fact_ped = date(fact.fiscal_year, exp_month, exp_day)
    if fact.period_end_date != expected_fact_ped:
        record_fail(
            ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
            "FACT_PERIOD_END_DATE_MISMATCH",
            ExceptionType.PARSER_ERROR,
            (
                f"Fact '{fact.fact_id}' ({fact.metric_code}, FY{fact.fiscal_year}) has "
                f"period_end_date={fact.period_end_date}, expected {expected_fact_ped} "
                f"for FYE {company.fiscal_year_end_mmdd}."
            ),
        )

    if fact.is_comparative_column and fact.fiscal_year >= report.fiscal_year:
        record_fail(
            ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
            "COMPARATIVE_YEAR_ORDER_INVALID",
            ExceptionType.PARSER_ERROR,
            (
                f"Fact '{fact.fact_id}' has is_comparative_column=True but "
                f"fiscal_year={fact.fiscal_year} >= report.fiscal_year={report.fiscal_year}."
            ),
        )
    elif not fact.is_comparative_column and fact.fiscal_year != report.fiscal_year:
        record_fail(
            ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
            "CURRENT_COLUMN_YEAR_MISMATCH",
            ExceptionType.PARSER_ERROR,
            (
                f"Fact '{fact.fact_id}' has is_comparative_column=False but "
                f"fiscal_year={fact.fiscal_year} != report.fiscal_year={report.fiscal_year}."
            ),
        )

    if fact.restatement_status == RestatementStatus.RESTATED.value:
        if not fact.supersedes_fact_id:
            record_fail(
                ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                "RESTATED_MISSING_SUPERSEDES",
                ExceptionType.PARSER_ERROR,
                f"RESTATED fact '{fact.fact_id}' is missing supersedes_fact_id.",
            )
        else:
            superseded = session.get(FinancialFact, fact.supersedes_fact_id)
            if superseded is None:
                record_fail(
                    ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                    "RESTATED_BROKEN_SUPERSEDES_FK",
                    ExceptionType.PARSER_ERROR,
                    (
                        f"RESTATED fact '{fact.fact_id}' references missing "
                        f"supersedes_fact_id='{fact.supersedes_fact_id}'."
                    ),
                )
            elif (
                superseded.ticker != fact.ticker
                or superseded.fiscal_year != fact.fiscal_year
                or superseded.metric_code != fact.metric_code
                or superseded.reporting_scope != fact.reporting_scope
            ):
                record_fail(
                    ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                    "RESTATED_SLOT_MISMATCH",
                    ExceptionType.PARSER_ERROR,
                    (
                        f"RESTATED fact '{fact.fact_id}' supersedes '{superseded.fact_id}' "
                        "from a different (ticker, fiscal_year, metric_code, reporting_scope) slot."
                    ),
                )
            else:
                sup_rep = session.get(AnnualReport, superseded.source_report_id)
                if sup_rep is None or (sup_rep.fiscal_year, sup_rep.report_version) >= (
                    report.fiscal_year,
                    report.report_version,
                ):
                    record_fail(
                        ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                        "RESTATED_CHRONOLOGY_INVALID",
                        ExceptionType.PARSER_ERROR,
                        (
                            f"RESTATED fact '{fact.fact_id}' on report '{report.report_id}' "
                            f"(FY{report.fiscal_year} v{report.report_version}) supersedes "
                            f"'{superseded.fact_id}' from non-prior report "
                            f"'{superseded.source_report_id}'."
                        ),
                    )

                auth_pairs = list(
                    session.execute(
                        select(FinancialFact, AnnualReport)
                        .join(
                            AnnualReport,
                            FinancialFact.source_report_id == AnnualReport.report_id,
                        )
                        .where(
                            FinancialFact.ticker == fact.ticker,
                            FinancialFact.fiscal_year == fact.fiscal_year,
                            FinancialFact.metric_code == fact.metric_code,
                            FinancialFact.reporting_scope == fact.reporting_scope,
                            FinancialFact.is_authoritative.is_(True),
                        )
                    ).all()
                )
                auth_fact_single = auth_pairs[0][0] if len(auth_pairs) == 1 else None
                auth_rep_single = auth_pairs[0][1] if len(auth_pairs) == 1 else None

                # PO-DEC-13: Three-way period_end_date equality (current == superseded == auth)
                if auth_fact_single is not None:
                    if not (
                        fact.period_end_date
                        == superseded.period_end_date
                        == auth_fact_single.period_end_date
                    ):
                        record_fail(
                            ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                            "RESTATED_PERIOD_END_DATE_MISMATCH",
                            ExceptionType.PARSER_ERROR,
                            (
                                f"RESTATED fact '{fact.fact_id}' ({fact.metric_code}, "
                                f"{fact.reporting_scope}, FY{fact.fiscal_year}) failed three-way "
                                f"period_end_date equality (PO-DEC-13): "
                                f"current={fact.period_end_date} (fact_id={fact.fact_id}), "
                                f"superseded={superseded.period_end_date} "
                                f"(fact_id={superseded.fact_id}), "
                                f"authoritative={auth_fact_single.period_end_date} "
                                f"(fact_id={auth_fact_single.fact_id})."
                            ),
                        )
                elif fact.period_end_date != superseded.period_end_date:
                    record_fail(
                        ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                        "RESTATED_PERIOD_END_DATE_MISMATCH",
                        ExceptionType.PARSER_ERROR,
                        (
                            f"RESTATED fact '{fact.fact_id}' ({fact.metric_code}, "
                            f"{fact.reporting_scope}, FY{fact.fiscal_year}) failed "
                            f"period_end_date equality (PO-DEC-13): "
                            f"current={fact.period_end_date} (fact_id={fact.fact_id}) != "
                            f"superseded={superseded.period_end_date} "
                            f"(fact_id={superseded.fact_id})."
                        ),
                    )

                # PO-DEC-13: Exact authoritative PUBLISHED identity on deferred RESTATED facts
                if not fact.is_authoritative:
                    superseded_by_newer = session.scalar(
                        select(FinancialFact.fact_id).where(
                            FinancialFact.supersedes_fact_id == fact.fact_id
                        )
                    )
                    has_earlier_published_auth = (
                        auth_fact_single is not None
                        and auth_rep_single is not None
                        and auth_rep_single.lifecycle_state == ReportLifecycleState.PUBLISHED.value
                        and (auth_rep_single.fiscal_year, auth_rep_single.report_version)
                        < (report.fiscal_year, report.report_version)
                    )
                    if (
                        has_earlier_published_auth
                        and auth_fact_single is not None
                        and auth_rep_single is not None
                    ):
                        if fact.supersedes_fact_id != auth_fact_single.fact_id:
                            record_fail(
                                ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                                "RESTATED_AUTHORITATIVE_ID_MISMATCH",
                                ExceptionType.PARSER_ERROR,
                                (
                                    f"Deferred RESTATED fact '{fact.fact_id}' "
                                    f"({fact.metric_code}, {fact.reporting_scope}, "
                                    f"FY{fact.fiscal_year}) has "
                                    f"supersedes_fact_id='{fact.supersedes_fact_id}', which does "
                                    "not match the authoritative PUBLISHED fact "
                                    f"'{auth_fact_single.fact_id}' on report "
                                    f"'{auth_rep_single.report_id}' (PO-DEC-13)."
                                ),
                            )
                    elif superseded_by_newer is None:
                        has_later_published_auth = (
                            auth_fact_single is not None
                            and auth_rep_single is not None
                            and auth_rep_single.lifecycle_state
                            == ReportLifecycleState.PUBLISHED.value
                            and (auth_rep_single.fiscal_year, auth_rep_single.report_version)
                            > (report.fiscal_year, report.report_version)
                        )
                        if not has_later_published_auth:
                            record_fail(
                                ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                                "RESTATED_MISSING_PUBLISHED_AUTHORITY",
                                ExceptionType.PARSER_ERROR,
                                (
                                    f"Deferred non-authoritative RESTATED fact '{fact.fact_id}' "
                                    f"({fact.metric_code}, {fact.reporting_scope}, "
                                    f"FY{fact.fiscal_year}) is unsuperseded and lacks a prior "
                                    "PUBLISHED authoritative fact (DEC-009 / PO-DEC-13)."
                                ),
                            )

    # --- UNAVAILABLE row validation ------------------------------------------
    if fact.value_status == ValueStatus.UNAVAILABLE.value:
        if (
            fact.unavailable_reason is None
            or not fact.unavailable_reason.strip()
            or fact.normalized_value is not None
            or fact.original_value is not None
            or fact.restatement_status != RestatementStatus.NOT_APPLICABLE.value
        ):
            record_fail(
                ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                "INVALID_UNAVAILABLE_FACT_SHAPE",
                ExceptionType.PARSER_ERROR,
                (
                    f"UNAVAILABLE fact '{fact.fact_id}' ({fact.metric_code}) must carry a "
                    "non-empty unavailable_reason, null original/normalized values, and "
                    "restatement_status='NOT_APPLICABLE'."
                ),
            )
        return

    # --- Check 5: 100% REPORTED Provenance Completeness Gate -----------------
    missing_prov: list[str] = []
    if not fact.source_report_id or not fact.source_report_id.strip():
        missing_prov.append("source_report_id")
    if (
        fact.printed_page_label is None
        or not fact.printed_page_label.strip()
        or fact.printed_page_label.strip().lower() == "ambiguous"
    ):
        missing_prov.append("printed_page_label")
    if fact.pdf_page_index is None or fact.pdf_page_index < 1:
        missing_prov.append("pdf_page_index(>=1)")
    if fact.original_value is None:
        missing_prov.append("original_value")
    if fact.original_unit is None or not fact.original_unit.strip():
        missing_prov.append("original_unit")
    if fact.normalized_value is None:
        missing_prov.append("normalized_value")
    if fact.table_cell_ref is None or not fact.table_cell_ref.strip():
        missing_prov.append("table_cell_ref")
    if fact.source_excerpt is None or not fact.source_excerpt.strip():
        missing_prov.append("source_excerpt")

    if missing_prov:
        record_fail(
            ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
            "REPORTED_PROVENANCE_INCOMPLETE",
            ExceptionType.PARSER_ERROR,
            (
                f"REPORTED fact '{fact.fact_id}' ({fact.metric_code}, {fact.reporting_scope}, "
                f"FY{fact.fiscal_year}) failed 100% provenance gate; missing/invalid: "
                f"{', '.join(missing_prov)}."
            ),
        )
        return

    if fact.extraction_confidence is not None and not (
        _CONFIDENCE_MIN <= fact.extraction_confidence <= _CONFIDENCE_MAX
    ):
        record_fail(
            ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
            "EXTRACTION_CONFIDENCE_OUT_OF_RANGE",
            ExceptionType.PARSER_ERROR,
            (
                f"REPORTED fact '{fact.fact_id}' has extraction_confidence="
                f"{fact.extraction_confidence} outside [0.0000, 1.0000]."
            ),
        )

    if fact.original_value is None or fact.normalized_value is None or fact.original_unit is None:
        return

    # --- Check 3A: Exact Decimal type, sign & unit scaling consistency -------
    orig_obj: object = fact.original_value
    norm_obj: object = fact.normalized_value
    if (
        isinstance(orig_obj, (float, bool))
        or isinstance(norm_obj, (float, bool))
        or not isinstance(orig_obj, Decimal)
        or not isinstance(norm_obj, Decimal)
    ):
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "NON_DECIMAL_NUMERIC_TYPE",
            ExceptionType.PARSER_ERROR,
            f"Fact '{fact.fact_id}' stores non-Decimal numeric type.",
        )
        return

    sign_rep = fact.sign_representation
    if sign_rep in {
        SignRepresentation.NEGATIVE_PARENTHESES.value,
        SignRepresentation.NEGATIVE_MINUS.value,
    }:
        if fact.original_value >= Decimal("0") or fact.normalized_value > Decimal("0"):
            record_fail(
                ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
                "SIGN_CONSISTENCY_FAIL",
                ExceptionType.PARSER_ERROR,
                (
                    f"Fact '{fact.fact_id}' ({fact.metric_code}) has sign_representation="
                    f"'{sign_rep}' but original_value={fact.original_value}, "
                    f"normalized_value={fact.normalized_value} (parentheses/minus sign stripped)."
                ),
            )
    elif sign_rep == SignRepresentation.POSITIVE.value:
        if fact.original_value <= Decimal("0") or fact.normalized_value < Decimal("0"):
            record_fail(
                ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
                "SIGN_CONSISTENCY_FAIL",
                ExceptionType.PARSER_ERROR,
                (
                    f"Fact '{fact.fact_id}' ({fact.metric_code}) has sign_representation="
                    f"'POSITIVE' but original_value={fact.original_value}, "
                    f"normalized_value={fact.normalized_value}."
                ),
            )
    elif sign_rep == SignRepresentation.ZERO.value:
        if not (fact.original_value.is_zero() and fact.normalized_value.is_zero()):
            record_fail(
                ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
                "SIGN_CONSISTENCY_FAIL",
                ExceptionType.PARSER_ERROR,
                (
                    f"Fact '{fact.fact_id}' ({fact.metric_code}) has sign_representation='ZERO' "
                    f"but original_value={fact.original_value}, "
                    f"normalized_value={fact.normalized_value}."
                ),
            )
    else:
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "MISSING_SIGN_REPRESENTATION",
            ExceptionType.PARSER_ERROR,
            f"REPORTED fact '{fact.fact_id}' ({fact.metric_code}) is missing sign_representation.",
        )

    try:
        recomputed = scale_to_canonical_unit(
            fact.original_value,
            OriginalUnit(fact.original_unit),
            NormalizedUnit(fact.normalized_unit),
        )
        if recomputed != fact.normalized_value:
            record_fail(
                ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
                "UNIT_SCALING_MISMATCH",
                ExceptionType.UNIT_AMBIGUOUS,
                (
                    f"Fact '{fact.fact_id}' ({fact.metric_code}) scaling mismatch: "
                    f"{fact.original_value} {fact.original_unit} scales to {recomputed} "
                    f"{fact.normalized_unit}, stored normalized_value={fact.normalized_value}."
                ),
            )
    except (ValueError, UnitCompatibilityError) as exc:
        record_fail(
            ValidationCheckCategory.TYPE_SIGN_AND_UNIT_CONSISTENCY,
            "UNIT_COMPATIBILITY_FAIL",
            ExceptionType.UNIT_AMBIGUOUS,
            f"Fact '{fact.fact_id}' ({fact.metric_code}) unit error: {exc}",
        )

    # --- Check 3B: Approved single-metric domain bounds ----------------------
    bound_ok, bound_err = evaluate_metric_domain_bound(
        fact.metric_code,
        fact.normalized_value,
    )
    if not bound_ok and bound_err is not None:
        record_fail(
            ValidationCheckCategory.DOMAIN_AND_RATIO_BOUNDS,
            f"BOUND_FAIL_{fact.metric_code}",
            ExceptionType.EQUATION_FAIL,
            (
                f"Fact '{fact.fact_id}' ({fact.reporting_scope}, FY{fact.fiscal_year}, "
                f"printed_page={_format_printed_page(fact.printed_page_label)}): {bound_err}"
            ),
        )


def validate_extracted_report(
    session: Session,
    report_id: str,
    *,
    force_revalidate: bool = False,
) -> Stage6RunResult:
    """Run Stage 6 automated accounting & provenance validation on one ``AnnualReport``."""
    started_at = time.monotonic()
    report = session.get(AnnualReport, report_id)
    if report is None:
        raise Stage6ValidationError(f"AnnualReport '{report_id}' not found.")

    allowed_states = {ReportLifecycleState.EXTRACTED.value}
    if force_revalidate:
        allowed_states.add(ReportLifecycleState.VERIFICATION_REQUIRED.value)

    if report.lifecycle_state not in allowed_states:
        hint = (
            " (pass --force to re-validate a VERIFICATION_REQUIRED report)"
            if (
                report.lifecycle_state == ReportLifecycleState.VERIFICATION_REQUIRED.value
                and not force_revalidate
            )
            else ""
        )
        raise InvalidLifecycleTransitionError(
            f"Report '{report_id}' is in lifecycle_state='{report.lifecycle_state}'; "
            f"Stage 6 validation requires 'EXTRACTED'{hint}."
        )

    company = session.get(Company, report.ticker)
    if company is None:
        raise Stage6ValidationError(
            f"Company '{report.ticker}' not found for report '{report_id}'."
        )

    expected_fye = fye_month_day(company.fiscal_year_end_mmdd)
    exp_month, exp_day = expected_fye

    # Collect pre-existing OPEN exceptions from earlier stages (Stages 2-5), while pruning
    # any stale OPEN Stage 6 exceptions on --force reruns before recomputing Stage 6 checks.
    existing_open_excs = list(
        session.scalars(
            select(IngestionException)
            .where(
                IngestionException.report_id == report.report_id,
                IngestionException.resolution_status == ExceptionResolutionStatus.OPEN.value,
            )
            .order_by(IngestionException.exception_id.asc())
        ).all()
    )
    preexisting_upstream_excs: list[IngestionException] = []
    preexisting_upstream_open_ids: list[str] = []
    prior_stage6_open_excs: list[IngestionException] = []
    for exc in existing_open_excs:
        if exc.details.startswith(_STAGE6_EXC_MARKER):
            prior_stage6_open_excs.append(exc)
        else:
            preexisting_upstream_excs.append(exc)
            preexisting_upstream_open_ids.append(exc.exception_id)

    findings: list[ValidationFinding] = []
    new_exception_ids: list[str] = []
    active_stage6_ids: set[str] = set()

    # --- Report-level fiscal year-end check (Check 4) ------------------------
    expected_report_ped = date(report.fiscal_year, exp_month, exp_day)
    if report.period_end_date != expected_report_ped:
        msg = (
            f"AnnualReport '{report.report_id}' has period_end_date={report.period_end_date}, "
            f"expected {expected_report_ped} for {company.ticker} FYE "
            f"{company.fiscal_year_end_mmdd}."
        )
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=None,
            exception_type=ExceptionType.PARSER_ERROR,
            check_code="REPORT_PERIOD_END_DATE_MISMATCH",
            anchor_key="REPORT_PED",
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                check_code="REPORT_PERIOD_END_DATE_MISMATCH",
                status=CheckStatus.FAILED,
                reporting_scope=None,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=msg,
                exception_type=ExceptionType.PARSER_ERROR,
                exception_id=exc_id,
            )
        )
    else:
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                check_code="REPORT_PERIOD_END_DATE_OK",
                status=CheckStatus.PASSED,
                reporting_scope=None,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=(
                    f"Report period_end_date={report.period_end_date} matches "
                    f"{company.ticker} FYE {company.fiscal_year_end_mmdd}."
                ),
            )
        )

    # Load all MetricDefinitions and all FinancialFacts emitted by this report
    metric_defs_by_code: dict[str, MetricDefinition] = {
        m.metric_code: m for m in session.scalars(select(MetricDefinition)).all()
    }
    report_facts = list(
        session.scalars(
            select(FinancialFact)
            .where(FinancialFact.source_report_id == report.report_id)
            .order_by(
                FinancialFact.reporting_scope.asc(),
                FinancialFact.fiscal_year.asc(),
                FinancialFact.metric_code.asc(),
                FinancialFact.fact_id.asc(),
            )
        ).all()
    )

    if not report_facts:
        msg = (
            f"Report '{report.report_id}' has zero FinancialFact rows in database; "
            "Stage 5 normalization output is missing."
        )
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=None,
            exception_type=ExceptionType.PARSER_ERROR,
            check_code="NO_FINANCIAL_FACTS_FOR_REPORT",
            anchor_key="NO_FACTS",
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code="NO_FINANCIAL_FACTS_FOR_REPORT",
                status=CheckStatus.FAILED,
                reporting_scope=None,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=msg,
                exception_type=ExceptionType.PARSER_ERROR,
                exception_id=exc_id,
            )
        )

    # Validate each individual FinancialFact (Checks 3, 4, 5)
    findings_before_fact_loop = len(findings)
    for fact in report_facts:
        _validate_single_fact_provenance_and_consistency(
            session,
            fact=fact,
            report=report,
            company=company,
            metric_def=metric_defs_by_code.get(fact.metric_code),
            expected_fye_mmdd=expected_fye,
            findings=findings,
            new_exception_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
    if report_facts and len(findings) == findings_before_fact_loop:
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code="ALL_FACT_PROVENANCE_SIGN_UNIT_OK",
                status=CheckStatus.PASSED,
                reporting_scope=None,
                fiscal_year=report.fiscal_year,
                fact_ids=tuple(f.fact_id for f in report_facts),
                pdf_page_index=None,
                message=(
                    f"All {len(report_facts)} FinancialFact rows passed provenance, "
                    "Decimal type, sign, unit scaling, period, and single-metric bound checks."
                ),
            )
        )

    # --- Select primary reporting scope & validate persisted statement evidence
    #     (PO-DEC-06, PO-DEC-14, PO-DEC-15, PO-DEC-16) ------------------------
    applicable_specs = applicable_reported_metrics_for_sector(company.sector_schema)
    applicable_sector_codes = {spec.metric_code for spec in applicable_specs}
    primary_scope, validated_failures_by_exc_id = (
        _validate_group_availability_and_statement_evidence(
            session,
            report=report,
            company=company,
            report_facts=report_facts,
            applicable_sector_codes=applicable_sector_codes,
            findings=findings,
            new_exception_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
    )

    # --- Check 5B: Required sector catalog coverage on (ticker, report.fy, primary_scope)
    primary_scope_curr_facts = list(
        session.scalars(
            select(FinancialFact).where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.fiscal_year == report.fiscal_year,
                FinancialFact.reporting_scope == primary_scope,
                (FinancialFact.source_report_id == report.report_id)
                | (FinancialFact.is_authoritative.is_(True)),
            )
        ).all()
    )
    covered_primary_codes = {f.metric_code for f in primary_scope_curr_facts}
    missing_catalog_codes = [
        spec.metric_code
        for spec in applicable_specs
        if spec.metric_code not in covered_primary_codes
    ]
    if missing_catalog_codes:
        msg = (
            f"Missing required {primary_scope} FY{report.fiscal_year} FinancialFact records "
            f"(neither REPORTED nor UNAVAILABLE) for {len(missing_catalog_codes)} "
            f"{company.sector_schema} metric(s): {', '.join(missing_catalog_codes)}."
        )
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=None,
            exception_type=ExceptionType.PARSER_ERROR,
            check_code="MISSING_SECTOR_METRIC_COVERAGE",
            anchor_key=f"MISSING_COVERAGE|{primary_scope}",
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code="MISSING_SECTOR_METRIC_COVERAGE",
                status=CheckStatus.FAILED,
                reporting_scope=primary_scope,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=msg,
                exception_type=ExceptionType.PARSER_ERROR,
                exception_id=exc_id,
            )
        )
    else:
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PROVENANCE_AND_COVERAGE,
                check_code="SECTOR_METRIC_COVERAGE_OK",
                status=CheckStatus.PASSED,
                reporting_scope=primary_scope,
                fiscal_year=report.fiscal_year,
                fact_ids=(),
                pdf_page_index=None,
                message=(
                    f"All {len(applicable_specs)} applicable {company.sector_schema} "
                    f"REPORTED-origin metrics accounted for on "
                    f"({primary_scope}, FY{report.fiscal_year})."
                ),
            )
        )

    # --- Duplicate slot check & Comparative / Restatement Lineage Resolution (DEFECT-01)
    reported_by_slot: dict[tuple[str, int], dict[str, FinancialFact]] = {}
    duplicate_slot_metrics: list[tuple[str, int, str, list[FinancialFact]]] = []
    grouped_lists: dict[tuple[str, int, str], list[FinancialFact]] = {}
    report_touched_slots: set[tuple[str, int]] = set()
    report_all_slot_metrics: set[tuple[str, int, str]] = set()

    for fact in report_facts:
        report_all_slot_metrics.add((fact.reporting_scope, fact.fiscal_year, fact.metric_code))
        if fact.value_status == ValueStatus.REPORTED.value and fact.normalized_value is not None:
            report_touched_slots.add((fact.reporting_scope, fact.fiscal_year))
            grouped_lists.setdefault(
                (fact.reporting_scope, fact.fiscal_year, fact.metric_code), []
            ).append(fact)

    for (scope_str, fy_int, m_code), f_list in sorted(grouped_lists.items()):
        if len(f_list) > 1:
            duplicate_slot_metrics.append((scope_str, fy_int, m_code, f_list))
        chosen_fact = f_list[0]
        if _is_report_fact_eligible_for_equation(
            session,
            fact=chosen_fact,
            report=report,
            expected_fye_mmdd=expected_fye,
        ):
            reported_by_slot.setdefault((scope_str, fy_int), {})[m_code] = chosen_fact

    for scope_str, fy_int, m_code, f_list in duplicate_slot_metrics:
        msg = (
            f"Duplicate REPORTED facts emitted by report '{report.report_id}' for "
            f"({m_code}, {scope_str}, FY{fy_int}): {[f.fact_id for f in f_list]}."
        )
        exc_id = _upsert_stage6_exception(
            session,
            report_id=report.report_id,
            pdf_page_index=_first_valid_page_index(f_list),
            exception_type=ExceptionType.DUPLICATE,
            check_code="DUPLICATE_REPORT_SLOT_FACT",
            anchor_key=f"DUP|{scope_str}|{fy_int}|{m_code}",
            message=msg,
            created_ids=new_exception_ids,
            active_stage6_ids=active_stage6_ids,
        )
        findings.append(
            ValidationFinding(
                category=ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                check_code="DUPLICATE_REPORT_SLOT_FACT",
                status=CheckStatus.FAILED,
                reporting_scope=scope_str,
                fiscal_year=fy_int,
                fact_ids=tuple(f.fact_id for f in f_list),
                pdf_page_index=_first_valid_page_index(f_list),
                message=msg,
                exception_type=ExceptionType.DUPLICATE,
                exception_id=exc_id,
            )
        )

    # Identify metrics/slots quarantined on this report by upstream Stage 2-5 OPEN exceptions
    (
        quarantined_any_slot,
        quarantined_scope_metrics,
        quarantined_specific_slots,
    ) = _extract_quarantined_comparative_guards(
        upstream_open_excs=preexisting_upstream_excs,
        validated_failures_by_exc_id=validated_failures_by_exc_id,
        sector_schema=company.sector_schema,
        known_metric_codes=set(metric_defs_by_code.keys()),
    )

    # Resolve unchanged authoritative comparative facts retained via SKIPPED_COMPARATIVE_PARITY
    # from earlier non-REJECTED reports in the company's reporting lineage (DEFECT-01).
    active_report_scopes = {s for s, _ in report_touched_slots} or {primary_scope}
    candidate_comparative_slots: set[tuple[str, int]] = {
        (s, fy) for s, fy in report_touched_slots if fy < report.fiscal_year
    }
    for act_scope in active_report_scopes:
        candidate_comparative_slots.add((act_scope, report.fiscal_year - 1))
        if report.report_version > 1:
            candidate_comparative_slots.add((act_scope, report.fiscal_year))

    prior_auth_pairs = list(
        session.execute(
            select(FinancialFact, AnnualReport)
            .join(AnnualReport, FinancialFact.source_report_id == AnnualReport.report_id)
            .where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.source_report_id != report.report_id,
                FinancialFact.value_status == ValueStatus.REPORTED.value,
                FinancialFact.is_authoritative.is_(True),
                AnnualReport.lifecycle_state != ReportLifecycleState.REJECTED.value,
            )
            .order_by(
                AnnualReport.fiscal_year.asc(),
                AnnualReport.report_version.asc(),
                FinancialFact.fact_id.asc(),
            )
        ).all()
    )

    retained_prior_by_slot: dict[tuple[str, int], dict[str, FinancialFact]] = {}
    for p_fact, p_rep in prior_auth_pairs:
        if (p_rep.fiscal_year, p_rep.report_version) >= (
            report.fiscal_year,
            report.report_version,
        ):
            continue
        if p_fact.normalized_value is None:
            continue
        if (p_fact.reporting_scope, p_fact.fiscal_year) not in candidate_comparative_slots:
            continue
        if p_fact.period_end_date != date(p_fact.fiscal_year, exp_month, exp_day):
            continue
        if (
            p_fact.reporting_scope,
            p_fact.fiscal_year,
            p_fact.metric_code,
        ) in report_all_slot_metrics:
            continue
        if p_fact.metric_code in quarantined_any_slot:
            continue
        if (p_fact.metric_code, p_fact.reporting_scope) in quarantined_scope_metrics:
            continue
        if (
            p_fact.metric_code,
            p_fact.reporting_scope,
            p_fact.fiscal_year,
        ) in quarantined_specific_slots:
            continue
        retained_prior_by_slot.setdefault((p_fact.reporting_scope, p_fact.fiscal_year), {})[
            p_fact.metric_code
        ] = p_fact

    for slot_pair, prior_map in retained_prior_by_slot.items():
        slot_was_explicitly_touched = slot_pair in report_touched_slots
        has_equation_input = any(c in _COMPARATIVE_EQUATION_CODES for c in prior_map)
        if not slot_was_explicitly_touched and not has_equation_input:
            continue
        dest_map = reported_by_slot.setdefault(slot_pair, {})
        for m_code, p_fact in prior_map.items():
            if m_code not in dest_map:
                dest_map[m_code] = p_fact

    # Verify single-authoritative invariant across every (ticker, fy, metric, scope) slot
    # touched by this report's FinancialFact rows (Check 4).
    touched_auth_slots = sorted(
        {(f.ticker, f.fiscal_year, f.metric_code, f.reporting_scope) for f in report_facts}
    )
    for t_str, fy_val, m_str, sc_str in touched_auth_slots:
        auth_rows = list(
            session.scalars(
                select(FinancialFact).where(
                    FinancialFact.ticker == t_str,
                    FinancialFact.fiscal_year == fy_val,
                    FinancialFact.metric_code == m_str,
                    FinancialFact.reporting_scope == sc_str,
                    FinancialFact.is_authoritative.is_(True),
                )
            ).all()
        )
        if len(auth_rows) > 1:
            msg = (
                f"Multiple authoritative facts ({len(auth_rows)}) found for "
                f"({t_str}, FY{fy_val}, {m_str}, {sc_str}): {[r.fact_id for r in auth_rows]}."
            )
            exc_id = _upsert_stage6_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=_first_valid_page_index(auth_rows),
                exception_type=ExceptionType.DUPLICATE,
                check_code="MULTIPLE_AUTHORITATIVE_FACTS",
                anchor_key=f"MULTI_AUTH|{t_str}|{fy_val}|{m_str}|{sc_str}",
                message=msg,
                created_ids=new_exception_ids,
                active_stage6_ids=active_stage6_ids,
            )
            findings.append(
                ValidationFinding(
                    category=ValidationCheckCategory.PERIOD_AND_RESTATEMENT_CONTINUITY,
                    check_code="MULTIPLE_AUTHORITATIVE_FACTS",
                    status=CheckStatus.FAILED,
                    reporting_scope=sc_str,
                    fiscal_year=fy_val,
                    fact_ids=tuple(r.fact_id for r in auth_rows),
                    pdf_page_index=_first_valid_page_index(auth_rows),
                    message=msg,
                    exception_type=ExceptionType.DUPLICATE,
                    exception_id=exc_id,
                )
            )

    # Index UNAVAILABLE rows for transparent incomplete-equation provenance (DEFECT-02)
    unavailable_by_slot_metric: dict[tuple[str, int, str], FinancialFact] = {}
    all_ticker_unavail = list(
        session.scalars(
            select(FinancialFact)
            .where(
                FinancialFact.ticker == report.ticker,
                FinancialFact.value_status == ValueStatus.UNAVAILABLE.value,
                (FinancialFact.source_report_id == report.report_id)
                | (FinancialFact.is_authoritative.is_(True)),
            )
            .order_by(FinancialFact.fact_id.asc())
        ).all()
    )
    for u_fact in all_ticker_unavail:
        key = (u_fact.reporting_scope, u_fact.fiscal_year, u_fact.metric_code)
        if key not in unavailable_by_slot_metric or u_fact.source_report_id == report.report_id:
            unavailable_by_slot_metric[key] = u_fact

    slots_to_evaluate = sorted(
        set(reported_by_slot.keys()) | report_touched_slots | {(primary_scope, report.fiscal_year)},
        key=lambda pair: (0 if pair[0] == ReportingScope.GROUP.value else 1, pair[1]),
    )

    # --- Check 1, Check 2 & Cross-Metric Ratio Bounds per (scope, fiscal_year)
    for scope_str, fy_int in slots_to_evaluate:
        slot_facts = reported_by_slot.get((scope_str, fy_int), {})
        is_primary_slot = scope_str == primary_scope and fy_int == report.fiscal_year
        slot_ped = date(fy_int, exp_month, exp_day)
        slot_was_touched_by_report = (scope_str, fy_int) in report_touched_slots

        # 1. Balance Sheet Identity: Total Assets == Total Liabilities + Total Equity (<= 0.1%)
        bs_codes = ("COMMON_TOTAL_ASSETS", "COMMON_TOTAL_LIABILITIES", "COMMON_TOTAL_EQUITY")
        present_bs = [slot_facts[c] for c in bs_codes if c in slot_facts]
        missing_bs = [c for c in bs_codes if c not in slot_facts]
        report_attempted_bs = slot_was_touched_by_report and any(
            (scope_str, fy_int, c) in report_all_slot_metrics for c in bs_codes
        )

        if len(present_bs) == 3:
            f_assets = slot_facts["COMMON_TOTAL_ASSETS"]
            f_liab = slot_facts["COMMON_TOTAL_LIABILITIES"]
            f_eq = slot_facts["COMMON_TOTAL_EQUITY"]
            if (
                f_assets.normalized_value is not None
                and f_liab.normalized_value is not None
                and f_eq.normalized_value is not None
            ):
                bs_eval = evaluate_balance_sheet_identity(
                    total_assets=f_assets.normalized_value,
                    total_liabilities=f_liab.normalized_value,
                    total_equity=f_eq.normalized_value,
                )
                bs_ids = (f_assets.fact_id, f_liab.fact_id, f_eq.fact_id)
                bs_page = _first_valid_page_index([f_assets, f_liab, f_eq])
                if bs_eval.passed:
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.BALANCE_SHEET_EQUATION,
                            check_code="BALANCE_SHEET_IDENTITY_OK",
                            status=CheckStatus.PASSED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=bs_ids,
                            pdf_page_index=bs_page,
                            message=f"({scope_str}, FY{fy_int}) {bs_eval.detail}",
                        )
                    )
                else:
                    bs_pages = _format_printed_pages_list([f_assets, f_liab, f_eq])
                    msg = (
                        f"Balance-sheet equation failed on "
                        f"({scope_str}, FY{fy_int}, period_end={slot_ped}): "
                        f"{bs_eval.detail} Source facts: {list(bs_ids)}. "
                        f"Printed pages: {bs_pages}."
                    )
                    exc_id = _upsert_stage6_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=bs_page,
                        exception_type=ExceptionType.EQUATION_FAIL,
                        check_code="BALANCE_SHEET_EQUATION_FAIL",
                        anchor_key=f"BS_EQ|{scope_str}|{fy_int}",
                        message=msg,
                        created_ids=new_exception_ids,
                        active_stage6_ids=active_stage6_ids,
                    )
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.BALANCE_SHEET_EQUATION,
                            check_code="BALANCE_SHEET_EQUATION_FAIL",
                            status=CheckStatus.FAILED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=bs_ids,
                            pdf_page_index=bs_page,
                            message=msg,
                            exception_type=ExceptionType.EQUATION_FAIL,
                            exception_id=exc_id,
                        )
                    )
        elif is_primary_slot or len(present_bs) > 0 or report_attempted_bs:
            # Never convert missing/quarantined Balance Sheet inputs into an assumed pass!
            bs_page = _first_valid_page_index(present_bs)
            msg = _build_incomplete_equation_message(
                equation_label="Balance-sheet equation",
                scope_str=scope_str,
                fy_int=fy_int,
                slot_period_end=slot_ped,
                present_facts=present_bs,
                missing_codes=missing_bs,
                unavailable_by_slot_metric=unavailable_by_slot_metric,
                metric_defs_by_code=metric_defs_by_code,
            )
            exc_id = _upsert_stage6_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=bs_page,
                exception_type=ExceptionType.EQUATION_FAIL,
                check_code="BALANCE_SHEET_EQUATION_INCOMPLETE",
                anchor_key=f"BS_INC|{scope_str}|{fy_int}",
                message=msg,
                created_ids=new_exception_ids,
                active_stage6_ids=active_stage6_ids,
            )
            findings.append(
                ValidationFinding(
                    category=ValidationCheckCategory.BALANCE_SHEET_EQUATION,
                    check_code="BALANCE_SHEET_EQUATION_INCOMPLETE",
                    status=CheckStatus.INCOMPLETE,
                    reporting_scope=scope_str,
                    fiscal_year=fy_int,
                    fact_ids=tuple(f.fact_id for f in present_bs),
                    pdf_page_index=bs_page,
                    message=msg,
                    exception_type=ExceptionType.EQUATION_FAIL,
                    exception_id=exc_id,
                )
            )

        # 2. Income Statement Consistency: PBT - Income Tax Expense ≈ Total PAT (<= 0.1%)
        pl_codes = ("COMMON_PBT", "COMMON_INCOME_TAX", "COMMON_PAT_TOTAL")
        present_pl = [slot_facts[c] for c in pl_codes if c in slot_facts]
        missing_pl = [c for c in pl_codes if c not in slot_facts]
        report_attempted_pl = slot_was_touched_by_report and any(
            (scope_str, fy_int, c) in report_all_slot_metrics for c in pl_codes
        )

        if len(present_pl) == 3:
            f_pbt = slot_facts["COMMON_PBT"]
            f_tax = slot_facts["COMMON_INCOME_TAX"]
            f_pat = slot_facts["COMMON_PAT_TOTAL"]
            if (
                f_pbt.normalized_value is not None
                and f_tax.normalized_value is not None
                and f_pat.normalized_value is not None
            ):
                tax_ctx = _extract_tax_row_context(f_tax)
                pl_eval = evaluate_income_statement_identity(
                    pbt=f_pbt.normalized_value,
                    income_tax=f_tax.normalized_value,
                    pat_total=f_pat.normalized_value,
                    tax_sign_representation=f_tax.sign_representation,
                    tax_row_context=tax_ctx,
                )
                pl_ids = (f_pbt.fact_id, f_tax.fact_id, f_pat.fact_id)
                pl_page = _first_valid_page_index([f_pbt, f_tax, f_pat])
                if pl_eval.passed:
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.INCOME_STATEMENT_EQUATION,
                            check_code="INCOME_STATEMENT_IDENTITY_OK",
                            status=CheckStatus.PASSED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=pl_ids,
                            pdf_page_index=pl_page,
                            message=f"({scope_str}, FY{fy_int}) {pl_eval.detail}",
                        )
                    )
                else:
                    fail_code = (
                        "AMBIGUOUS_INCOME_TAX_DESCRIPTION"
                        if pl_eval.is_ambiguous_tax
                        else "INCOME_STATEMENT_EQUATION_FAIL"
                    )
                    anchor_prefix = "PL_TAX_AMB" if pl_eval.is_ambiguous_tax else "PL_EQ"
                    pl_pages = _format_printed_pages_list([f_pbt, f_tax, f_pat])
                    msg = (
                        f"Income-statement consistency failed on "
                        f"({scope_str}, FY{fy_int}, period_end={slot_ped}): "
                        f"{pl_eval.detail} Source facts: {list(pl_ids)}. "
                        f"Printed pages: {pl_pages}."
                    )
                    exc_id = _upsert_stage6_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=pl_page,
                        exception_type=ExceptionType.EQUATION_FAIL,
                        check_code=fail_code,
                        anchor_key=f"{anchor_prefix}|{scope_str}|{fy_int}",
                        message=msg,
                        created_ids=new_exception_ids,
                        active_stage6_ids=active_stage6_ids,
                    )
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.INCOME_STATEMENT_EQUATION,
                            check_code=fail_code,
                            status=CheckStatus.FAILED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=pl_ids,
                            pdf_page_index=pl_page,
                            message=msg,
                            exception_type=ExceptionType.EQUATION_FAIL,
                            exception_id=exc_id,
                        )
                    )
        elif is_primary_slot or len(present_pl) > 0 or report_attempted_pl:
            pl_page = _first_valid_page_index(present_pl)
            msg = _build_incomplete_equation_message(
                equation_label="Income-statement consistency",
                scope_str=scope_str,
                fy_int=fy_int,
                slot_period_end=slot_ped,
                present_facts=present_pl,
                missing_codes=missing_pl,
                unavailable_by_slot_metric=unavailable_by_slot_metric,
                metric_defs_by_code=metric_defs_by_code,
            )
            exc_id = _upsert_stage6_exception(
                session,
                report_id=report.report_id,
                pdf_page_index=pl_page,
                exception_type=ExceptionType.EQUATION_FAIL,
                check_code="INCOME_STATEMENT_EQUATION_INCOMPLETE",
                anchor_key=f"PL_INC|{scope_str}|{fy_int}",
                message=msg,
                created_ids=new_exception_ids,
                active_stage6_ids=active_stage6_ids,
            )
            findings.append(
                ValidationFinding(
                    category=ValidationCheckCategory.INCOME_STATEMENT_EQUATION,
                    check_code="INCOME_STATEMENT_EQUATION_INCOMPLETE",
                    status=CheckStatus.INCOMPLETE,
                    reporting_scope=scope_str,
                    fiscal_year=fy_int,
                    fact_ids=tuple(f.fact_id for f in present_pl),
                    pdf_page_index=pl_page,
                    message=msg,
                    exception_type=ExceptionType.EQUATION_FAIL,
                    exception_id=exc_id,
                )
            )

        # 3. Cross-metric Basel III Capital Adequacy Check: BANK_TOTAL_CAR >= BANK_TIER1_CAR
        if "BANK_TOTAL_CAR" in slot_facts and "BANK_TIER1_CAR" in slot_facts:
            f_tot_car = slot_facts["BANK_TOTAL_CAR"]
            f_t1_car = slot_facts["BANK_TIER1_CAR"]
            if f_tot_car.normalized_value is not None and f_t1_car.normalized_value is not None:
                car_ids = (f_tot_car.fact_id, f_t1_car.fact_id)
                car_page = _first_valid_page_index([f_tot_car, f_t1_car])
                if f_tot_car.normalized_value >= f_t1_car.normalized_value:
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.DOMAIN_AND_RATIO_BOUNDS,
                            check_code="BANK_CAR_HIERARCHY_OK",
                            status=CheckStatus.PASSED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=car_ids,
                            pdf_page_index=car_page,
                            message=(
                                f"({scope_str}, FY{fy_int}) BANK_TOTAL_CAR "
                                f"({f_tot_car.normalized_value}%) >= BANK_TIER1_CAR "
                                f"({f_t1_car.normalized_value}%)."
                            ),
                        )
                    )
                else:
                    car_pages = _format_printed_pages_list([f_tot_car, f_t1_car])
                    msg = (
                        f"Basel III CAR hierarchy violated on ({scope_str}, FY{fy_int}): "
                        f"BANK_TOTAL_CAR ({f_tot_car.normalized_value}%) < BANK_TIER1_CAR "
                        f"({f_t1_car.normalized_value}%). Source facts: {list(car_ids)}. "
                        f"Printed pages: {car_pages}."
                    )
                    exc_id = _upsert_stage6_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=car_page,
                        exception_type=ExceptionType.EQUATION_FAIL,
                        check_code="BANK_CAR_HIERARCHY_FAIL",
                        anchor_key=f"CAR_HIER|{scope_str}|{fy_int}",
                        message=msg,
                        created_ids=new_exception_ids,
                        active_stage6_ids=active_stage6_ids,
                    )
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.DOMAIN_AND_RATIO_BOUNDS,
                            check_code="BANK_CAR_HIERARCHY_FAIL",
                            status=CheckStatus.FAILED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=car_ids,
                            pdf_page_index=car_page,
                            message=msg,
                            exception_type=ExceptionType.EQUATION_FAIL,
                            exception_id=exc_id,
                        )
                    )

        # 4. Cross-metric Deposit Subset Check: BANK_CASA_DEPOSITS <= BANK_TOTAL_DEPOSITS
        if "BANK_CASA_DEPOSITS" in slot_facts and "BANK_TOTAL_DEPOSITS" in slot_facts:
            f_casa_dep = slot_facts["BANK_CASA_DEPOSITS"]
            f_tot_dep = slot_facts["BANK_TOTAL_DEPOSITS"]
            if f_casa_dep.normalized_value is not None and f_tot_dep.normalized_value is not None:
                dep_ids = (f_casa_dep.fact_id, f_tot_dep.fact_id)
                dep_page = _first_valid_page_index([f_casa_dep, f_tot_dep])
                if f_casa_dep.normalized_value <= f_tot_dep.normalized_value:
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.DOMAIN_AND_RATIO_BOUNDS,
                            check_code="BANK_CASA_SUBSET_OK",
                            status=CheckStatus.PASSED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=dep_ids,
                            pdf_page_index=dep_page,
                            message=(
                                f"({scope_str}, FY{fy_int}) BANK_CASA_DEPOSITS "
                                f"({f_casa_dep.normalized_value}) <= BANK_TOTAL_DEPOSITS "
                                f"({f_tot_dep.normalized_value})."
                            ),
                        )
                    )
                else:
                    dep_pages = _format_printed_pages_list([f_casa_dep, f_tot_dep])
                    msg = (
                        f"CASA deposit subset violated on ({scope_str}, FY{fy_int}): "
                        f"BANK_CASA_DEPOSITS ({f_casa_dep.normalized_value}) > "
                        f"BANK_TOTAL_DEPOSITS ({f_tot_dep.normalized_value}). "
                        f"Source facts: {list(dep_ids)}. Printed pages: {dep_pages}."
                    )
                    exc_id = _upsert_stage6_exception(
                        session,
                        report_id=report.report_id,
                        pdf_page_index=dep_page,
                        exception_type=ExceptionType.EQUATION_FAIL,
                        check_code="BANK_CASA_SUBSET_FAIL",
                        anchor_key=f"CASA_SUB|{scope_str}|{fy_int}",
                        message=msg,
                        created_ids=new_exception_ids,
                        active_stage6_ids=active_stage6_ids,
                    )
                    findings.append(
                        ValidationFinding(
                            category=ValidationCheckCategory.DOMAIN_AND_RATIO_BOUNDS,
                            check_code="BANK_CASA_SUBSET_FAIL",
                            status=CheckStatus.FAILED,
                            reporting_scope=scope_str,
                            fiscal_year=fy_int,
                            fact_ids=dep_ids,
                            pdf_page_index=dep_page,
                            message=msg,
                            exception_type=ExceptionType.EQUATION_FAIL,
                            exception_id=exc_id,
                        )
                    )

    # On --force reruns, clean up any prior OPEN Stage 6 exceptions that no longer fail
    # while preserving all upstream Stage 2-5 exceptions and human-resolved records untouched.
    for old_s6_exc in prior_stage6_open_excs:
        if old_s6_exc.exception_id not in active_stage6_ids:
            session.delete(old_s6_exc)
    session.flush()

    total_open_count = len(preexisting_upstream_open_ids) + len(active_stage6_ids)
    passed_cnt = sum(1 for f in findings if f.status == CheckStatus.PASSED)
    failed_cnt = sum(1 for f in findings if f.status == CheckStatus.FAILED)
    incomplete_cnt = sum(1 for f in findings if f.status == CheckStatus.INCOMPLETE)

    outcome = (
        Stage6Outcome.PASSED_CLEAN
        if (failed_cnt == 0 and incomplete_cnt == 0 and total_open_count == 0)
        else Stage6Outcome.HALTED_WITH_EXCEPTIONS
    )

    report.lifecycle_state = ReportLifecycleState.VERIFICATION_REQUIRED.value
    session.commit()

    elapsed = Decimal(str(time.monotonic() - started_at)).quantize(
        _ELAPSED_QUANT,
        rounding=ROUND_HALF_UP,
    )
    return Stage6RunResult(
        outcome=outcome,
        report_id=report.report_id,
        ticker=report.ticker,
        fiscal_year=report.fiscal_year,
        lifecycle_state=report.lifecycle_state,
        passed_check_count=passed_cnt,
        failed_check_count=failed_cnt,
        incomplete_check_count=incomplete_cnt,
        new_exception_ids=tuple(new_exception_ids),
        preexisting_open_exception_ids=tuple(preexisting_upstream_open_ids),
        total_open_exception_count=total_open_count,
        findings=tuple(findings),
        elapsed_seconds=elapsed,
    )


def validate_extracted_reports_sequentially(
    session: Session,
    *,
    ticker: str | None = None,
    limit: int | None = None,
    force_revalidate: bool = False,
) -> list[Stage6RunResult]:
    """Run Stage 6 validation sequentially in ``(ticker, fiscal_year, version)`` order."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1 when provided.")

    target_states = [ReportLifecycleState.EXTRACTED.value]
    if force_revalidate:
        target_states.append(ReportLifecycleState.VERIFICATION_REQUIRED.value)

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
    results: list[Stage6RunResult] = []
    for rep_id in report_ids:
        results.append(
            validate_extracted_report(
                session,
                rep_id,
                force_revalidate=force_revalidate,
            )
        )
    return results
