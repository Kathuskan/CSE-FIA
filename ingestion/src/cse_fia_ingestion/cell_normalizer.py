"""Deterministic CSE cell parser, exact ``Decimal`` unit scaler, and ``M-01`` guard (T-007).

Implements:
  * **DI-002:** Lossless fixed-point ``decimal.Decimal`` unit scaling to canonical
    ``NormalizedUnit`` (``LKR_MN``, ``PERCENT``, ``RATIO``, ``LKR_PER_SHARE``) while
    preserving exact ``original_value`` and ``original_unit`` verbatim. Zero ``float``
    values or arithmetic anywhere.
  * **DI-003 & G.2 (DEC-010):** Verbatim accounting sign parsing — ``(1,250)`` ->
    ``Decimal("-1250")`` (``NEGATIVE_PARENTHESES``), ``-1,250`` -> ``Decimal("-1250")``
    (``NEGATIVE_MINUS``), ``0`` / ``-`` / ``nil`` -> ``Decimal("0")`` (``ZERO``), and
    unsigned figures -> positive ``Decimal`` (``POSITIVE``). Never strips parentheses
    into positive numbers and never alters printed signs.
  * **DI-008 & T-006 Finding M-01:** Multi-number collapsed cells (such as
    ``"5,394,658 7,261,728"``) are strictly detected and rejected as
    ``CellParseStatus.MULTI_NUMBER_ERROR`` preserving the raw cell text verbatim —
    never selecting the first number or guessing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum

from cse_fia.db.enums import NormalizedUnit, OriginalUnit, SignRepresentation

_NORMALIZED_QUANT = Decimal("0.000001")
_LKR_PER_THOUSAND = Decimal("1000")
_LKR_PER_MILLION = Decimal("1000000")

# Tokens representing empty or non-disclosed cells (never coerced to zero)
_EMPTY_OR_NA_TOKENS: frozenset[str] = frozenset(
    {
        "",
        "n/a",
        "na",
        "n.a.",
        "n.a",
        "not applicable",
        "not available",
        "not disclosed",
        "undisclosed",
        "*",
        "**",
    }
)

# Tokens representing explicit accounting nil / dash zero
_DASH_OR_NIL_TOKENS: frozenset[str] = frozenset(
    {
        "-",
        "\u2013",  # en-dash
        "\u2014",  # em-dash
        "\u2212",  # unicode minus standalone
        "--",
        "- -",
        "- - -",
        "nil",
        "none",
    }
)

# Detects numeric tokens inside a cell for M-01 multi-number scanning.
# Matches accounting numbers with optional parentheses/sign/commas/decimals/suffix.
_NUMERIC_TOKEN_SCAN_RE = re.compile(
    r"\(\s*[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*\)"
    r"|\(\s*[+-]?\d+(?:\.\d+)?\s*\)"
    r"|[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?"
    r"|[+-]?\d+(?:\.\d+)?"
)

# Strip leading currency prefix when printed inside per-share or summary cells
# e.g. "Rs. 12.50", "LKR (4.25)"
_LEADING_CURRENCY_PREFIX_RE = re.compile(
    r"^(?:lkr|slr|rs\.?)\s+",
    re.IGNORECASE,
)

# Valid numeric body after sign/parentheses extraction:
# either properly comma-grouped (1,234 or 12,345,678.90) or ungrouped digits (12345.67)
_VALID_NUMBER_BODY_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?$")


class UnitCompatibilityError(ValueError):
    """Raised when ``OriginalUnit`` is incompatible with target ``NormalizedUnit``."""


class CellParseStatus(StrEnum):
    """Deterministic classification of a raw extracted table cell."""

    PARSED = "PARSED"
    EMPTY_OR_NA = "EMPTY_OR_NA"
    MULTI_NUMBER_ERROR = "MULTI_NUMBER_ERROR"
    UNIT_MISMATCH_ERROR = "UNIT_MISMATCH_ERROR"
    UNPARSEABLE_ERROR = "UNPARSEABLE_ERROR"


@dataclass(frozen=True, slots=True)
class ParsedCellValue:
    """Result of parsing a single raw table cell string."""

    status: CellParseStatus
    raw_text: str
    original_value: Decimal | None = None
    sign_representation: SignRepresentation | None = None
    inline_unit_hint: OriginalUnit | None = None
    decimal_places: int = 0
    is_dash_or_nil: bool = False
    error_detail: str | None = None


def _reject_float(value: object, name: str = "value") -> None:
    if isinstance(value, (float, bool)):
        raise TypeError(
            f"IEEE-754 float/bool {name}={value!r} is forbidden in CSE-FIA normalization; "
            "use decimal.Decimal."
        )


def has_multiple_numeric_values(raw_text: str) -> bool:
    """Return ``True`` when ``raw_text`` contains 2+ separate numeric values (M-01).

    Examples returning ``True``:
      * ``"5,394,658 7,261,728"``
      * ``"7,633,711 43,653,798"``
      * ``"(1,250) (980)"``
      * ``"108,450 94,210"``

    Single tokens without whitespace containing malformed comma grouping (such as
    ``"19,11"``) return ``False`` here and are rejected downstream as
    ``CellParseStatus.UNPARSEABLE_ERROR``.
    """
    cleaned = " ".join(raw_text.replace("\u2212", "-").split())
    if not cleaned:
        return False
    stripped = _LEADING_CURRENCY_PREFIX_RE.sub("", cleaned).strip()
    # Split on whitespace or back-to-back accounting parentheses ")(", preserving single tokens
    parts = [p for p in re.split(r"\s+|(?<=\))(?=\()", stripped) if p]
    if len(parts) < 2:
        return False
    numeric_parts = [p for p in parts if _NUMERIC_TOKEN_SCAN_RE.search(p) is not None]
    return len(numeric_parts) >= 2


def parse_accounting_cell(raw_cell: str) -> ParsedCellValue:
    """Deterministically parse one raw CSE table cell without guessing (DI-003, M-01)."""
    _reject_float(raw_cell, "raw_cell")
    if not isinstance(raw_cell, str):
        raise TypeError(f"Expected raw_cell as str, got {type(raw_cell).__name__}")

    preserved_raw = raw_cell
    normalized_ws = " ".join(raw_cell.split())
    lowered = normalized_ws.lower()

    if lowered in _EMPTY_OR_NA_TOKENS:
        return ParsedCellValue(
            status=CellParseStatus.EMPTY_OR_NA,
            raw_text=preserved_raw,
        )

    if lowered in _DASH_OR_NIL_TOKENS:
        return ParsedCellValue(
            status=CellParseStatus.PARSED,
            raw_text=preserved_raw,
            original_value=Decimal("0"),
            sign_representation=SignRepresentation.ZERO,
            decimal_places=0,
            is_dash_or_nil=True,
        )

    # M-01 Mandatory Gate: reject any cell containing 2+ whitespace-separated numbers
    if has_multiple_numeric_values(normalized_ws):
        return ParsedCellValue(
            status=CellParseStatus.MULTI_NUMBER_ERROR,
            raw_text=preserved_raw,
            error_detail=(
                f"[M-01_MULTI_NUMBER_CELL] Cell contains multiple distinct numbers "
                f"({normalized_ws!r}); preserved raw text and refused to guess."
            ),
        )

    working = _LEADING_CURRENCY_PREFIX_RE.sub("", normalized_ws).strip()
    currency_prefixed = working != normalized_ws
    working = working.replace("\u2212", "-")

    inline_unit: OriginalUnit | None = None
    # Detect trailing % or x (e.g. "4.12%", "(14.4)%", "(14.4%)", "1.85x")
    if working.endswith("%"):
        inline_unit = OriginalUnit.PERCENT
        working = working[:-1].strip()
    elif (
        len(working) >= 2
        and working[-1] in {"x", "X"}
        and (working[-2].isdigit() or working[-2] == ")")
    ):
        inline_unit = OriginalUnit.RATIO
        working = working[:-1].strip()

    is_parenthesized = False
    if working.startswith("(") or working.endswith(")"):
        if not (working.startswith("(") and working.endswith(")")):
            return ParsedCellValue(
                status=CellParseStatus.UNPARSEABLE_ERROR,
                raw_text=preserved_raw,
                error_detail=(f"Unbalanced accounting parentheses in cell {normalized_ws!r}."),
            )
        is_parenthesized = True
        working = working[1:-1].strip()
        if working.endswith("%") and inline_unit is None:
            inline_unit = OriginalUnit.PERCENT
            working = working[:-1].strip()
        elif (
            len(working) >= 2
            and working[-1] in {"x", "X"}
            and working[-2].isdigit()
            and inline_unit is None
        ):
            inline_unit = OriginalUnit.RATIO
            working = working[:-1].strip()

    if not working:
        return ParsedCellValue(
            status=CellParseStatus.UNPARSEABLE_ERROR,
            raw_text=preserved_raw,
            error_detail=f"Empty numeric body in cell {normalized_ws!r}.",
        )

    has_minus = False
    if working.startswith("-"):
        if is_parenthesized:
            return ParsedCellValue(
                status=CellParseStatus.UNPARSEABLE_ERROR,
                raw_text=preserved_raw,
                error_detail=(
                    f"Ambiguous double-negative notation '(-...)' in cell {normalized_ws!r}."
                ),
            )
        has_minus = True
        working = working[1:].strip()
    elif working.startswith("+"):
        if is_parenthesized:
            return ParsedCellValue(
                status=CellParseStatus.UNPARSEABLE_ERROR,
                raw_text=preserved_raw,
                error_detail=(f"Ambiguous signed parentheses '(+...)' in cell {normalized_ws!r}."),
            )
        working = working[1:].strip()

    body_match = _VALID_NUMBER_BODY_RE.match(working)
    if body_match is None:
        return ParsedCellValue(
            status=CellParseStatus.UNPARSEABLE_ERROR,
            raw_text=preserved_raw,
            error_detail=f"Malformed or non-numeric cell text {normalized_ws!r}.",
        )

    frac_part = body_match.group(1) or ""
    dec_places = len(frac_part)
    digits_only = working.replace(",", "")

    try:
        magnitude = Decimal(digits_only)
    except InvalidOperation:
        return ParsedCellValue(
            status=CellParseStatus.UNPARSEABLE_ERROR,
            raw_text=preserved_raw,
            error_detail=f"Invalid Decimal literal in cell {normalized_ws!r}.",
        )

    if currency_prefixed and inline_unit is None:
        inline_unit = OriginalUnit.LKR

    if magnitude.is_zero():
        return ParsedCellValue(
            status=CellParseStatus.PARSED,
            raw_text=preserved_raw,
            original_value=Decimal("0") if dec_places == 0 else magnitude,
            sign_representation=SignRepresentation.ZERO,
            inline_unit_hint=inline_unit,
            decimal_places=dec_places,
            is_dash_or_nil=False,
        )

    if is_parenthesized:
        signed_val = -magnitude
        sign_rep = SignRepresentation.NEGATIVE_PARENTHESES
    elif has_minus:
        signed_val = -magnitude
        sign_rep = SignRepresentation.NEGATIVE_MINUS
    else:
        signed_val = magnitude
        sign_rep = SignRepresentation.POSITIVE

    return ParsedCellValue(
        status=CellParseStatus.PARSED,
        raw_text=preserved_raw,
        original_value=signed_val,
        sign_representation=sign_rep,
        inline_unit_hint=inline_unit,
        decimal_places=dec_places,
        is_dash_or_nil=False,
    )


def resolve_effective_original_unit(
    *,
    resolved_unit: OriginalUnit | None,
    inline_unit_hint: OriginalUnit | None,
    canonical_unit: NormalizedUnit,
) -> OriginalUnit:
    """Validate and resolve the final ``OriginalUnit`` for a parsed cell (DI-002)."""
    if inline_unit_hint in {OriginalUnit.PERCENT, OriginalUnit.RATIO}:
        if canonical_unit == NormalizedUnit.PERCENT and inline_unit_hint == OriginalUnit.PERCENT:
            return OriginalUnit.PERCENT
        if canonical_unit == NormalizedUnit.RATIO and inline_unit_hint == OriginalUnit.RATIO:
            return OriginalUnit.RATIO
        raise UnitCompatibilityError(
            f"Inline cell unit '{inline_unit_hint.value}' conflicts with metric "
            f"canonical_unit '{canonical_unit.value}'."
        )

    if canonical_unit == NormalizedUnit.LKR_PER_SHARE:
        if resolved_unit in {OriginalUnit.LKR_PER_SHARE, OriginalUnit.LKR} or (
            resolved_unit is None and inline_unit_hint == OriginalUnit.LKR
        ):
            return OriginalUnit.LKR_PER_SHARE
        if resolved_unit in {OriginalUnit.LKR_000, OriginalUnit.LKR_MN}:
            # When an EPS/DPS row sits inside an Rs. '000 / Rs. Mn statement without an
            # explicit "(Rs.)" row tag, only accept if row/column explicitly resolved per-share;
            # otherwise reject rather than dividing EPS by 1,000.
            raise UnitCompatibilityError(
                f"Per-share metric requires LKR_PER_SHARE/Rs. unit, got '{resolved_unit.value}'."
            )
        if resolved_unit is None:
            raise UnitCompatibilityError("Missing explicit unit for LKR_PER_SHARE metric.")
        raise UnitCompatibilityError(
            f"Unit '{resolved_unit.value}' is incompatible with LKR_PER_SHARE."
        )

    if canonical_unit == NormalizedUnit.PERCENT:
        if resolved_unit == OriginalUnit.PERCENT:
            return OriginalUnit.PERCENT
        raise UnitCompatibilityError(
            f"Percentage metric requires PERCENT unit, got "
            f"'{resolved_unit.value if resolved_unit else 'NONE'}'."
        )

    if canonical_unit == NormalizedUnit.RATIO:
        if resolved_unit == OriginalUnit.RATIO:
            return OriginalUnit.RATIO
        raise UnitCompatibilityError(
            f"Ratio metric requires RATIO unit, got "
            f"'{resolved_unit.value if resolved_unit else 'NONE'}'."
        )

    # canonical_unit == NormalizedUnit.LKR_MN
    if resolved_unit in {OriginalUnit.LKR, OriginalUnit.LKR_000, OriginalUnit.LKR_MN}:
        return resolved_unit
    raise UnitCompatibilityError(
        f"Monetary metric (LKR_MN) requires LKR, LKR_000, or LKR_MN unit, got "
        f"'{resolved_unit.value if resolved_unit else 'NONE'}'."
    )


def scale_to_canonical_unit(
    original_value: Decimal,
    original_unit: OriginalUnit,
    canonical_unit: NormalizedUnit,
) -> Decimal:
    """Scale ``original_value`` in ``original_unit`` to ``canonical_unit`` using ``Decimal``."""
    _reject_float(original_value, "original_value")
    if not isinstance(original_value, Decimal):
        raise TypeError(f"original_value must be Decimal, got {type(original_value).__name__}")
    if not original_value.is_finite():
        raise ValueError(f"original_value must be finite Decimal, got {original_value!r}")

    if canonical_unit == NormalizedUnit.LKR_MN:
        if original_unit == OriginalUnit.LKR_MN:
            scaled = original_value
        elif original_unit == OriginalUnit.LKR_000:
            scaled = original_value / _LKR_PER_THOUSAND
        elif original_unit == OriginalUnit.LKR:
            scaled = original_value / _LKR_PER_MILLION
        else:
            raise UnitCompatibilityError(
                f"Cannot scale '{original_unit.value}' to '{canonical_unit.value}'."
            )
    elif canonical_unit == NormalizedUnit.PERCENT:
        if original_unit != OriginalUnit.PERCENT:
            raise UnitCompatibilityError(
                f"Cannot scale '{original_unit.value}' to '{canonical_unit.value}'."
            )
        scaled = original_value
    elif canonical_unit == NormalizedUnit.RATIO:
        if original_unit != OriginalUnit.RATIO:
            raise UnitCompatibilityError(
                f"Cannot scale '{original_unit.value}' to '{canonical_unit.value}'."
            )
        scaled = original_value
    elif canonical_unit == NormalizedUnit.LKR_PER_SHARE:
        if original_unit not in {OriginalUnit.LKR_PER_SHARE, OriginalUnit.LKR}:
            raise UnitCompatibilityError(
                f"Cannot scale '{original_unit.value}' to '{canonical_unit.value}'."
            )
        scaled = original_value
    else:
        raise UnitCompatibilityError(f"Unsupported canonical_unit '{canonical_unit}'.")

    quantized = scaled.quantize(_NORMALIZED_QUANT, rounding=ROUND_HALF_UP)
    if quantized.is_zero():
        return Decimal("0").quantize(_NORMALIZED_QUANT)
    return quantized


def display_scale_ulp_in_lkr_mn(
    original_unit: OriginalUnit,
    decimal_places: int,
) -> Decimal:
    """Return 1 unit-of-least-precision (ULP) of a printed monetary cell expressed in ``LKR_MN``.

    Used by ``G.4`` (``DEC-012``) comparative display-rounding tolerance:
      * Integer ``LKR_MN`` (0 decimal places) -> ``1 LKR_MN`` (half-ULP = ``0.5 LKR_MN``).
      * 2-decimal ``LKR_MN`` (e.g. ``29,196.33``) -> ``0.01 LKR_MN`` (half-ULP = ``0.005 LKR_MN``).
      * Integer ``LKR_000`` -> ``0.001 LKR_MN`` (half-ULP = ``0.0005 LKR_MN``).
      * Integer ``LKR`` -> ``0.000001 LKR_MN``.
    """
    if decimal_places < 0:
        raise ValueError("decimal_places must be >= 0")
    raw_ulp = Decimal(10) ** (-decimal_places)
    if original_unit == OriginalUnit.LKR_MN:
        return raw_ulp
    if original_unit == OriginalUnit.LKR_000:
        return raw_ulp / _LKR_PER_THOUSAND
    if original_unit == OriginalUnit.LKR:
        return raw_ulp / _LKR_PER_MILLION
    return raw_ulp
