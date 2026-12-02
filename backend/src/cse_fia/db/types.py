"""Exact fixed-point ``Decimal`` SQLAlchemy column types (ADR-002, coding-conventions.md).

Non-negotiable rule:
  * Zero IEEE-754 floating-point storage (``FLOAT`` / ``REAL``) anywhere in the schema.
  * On SQLite, ``ExactDecimal`` compiles to ``TEXT`` storing canonical fixed-point
    decimal strings quantized with ``ROUND_HALF_UP`` (never binary floats).
  * On PostgreSQL (and other SQL dialects supporting exact fixed-point ``NUMERIC``),
    ``ExactDecimal`` compiles to ``NUMERIC(precision, scale, asdecimal=True)``.
  * Python ``float`` values are explicitly rejected at bind time to prevent
    accidental binary floating-point contamination before persistence.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Numeric, String
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator, TypeEngine


class ExactDecimal(TypeDecorator[Decimal]):
    """Portable exact fixed-point ``Decimal`` adapter for SQLite and PostgreSQL."""

    impl = String
    cache_ok = True

    def __init__(self, precision: int = 20, scale: int = 4) -> None:
        if precision <= 0 or scale < 0 or scale >= precision:
            msg = f"Invalid precision/scale ({precision}, {scale}) for ExactDecimal"
            raise ValueError(msg)
        super().__init__()
        self.precision = precision
        self.scale = scale
        self._quantizer = Decimal(10) ** (-scale)
        self._max_integer_digits = precision - scale

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "sqlite":
            # Store exact base-10 string representation; never SQLite REAL/NUMERIC affinity.
            return dialect.type_descriptor(String(self.precision + 8))
        return dialect.type_descriptor(
            Numeric(precision=self.precision, scale=self.scale, asdecimal=True)
        )

    def _normalize(self, value: Decimal | str | int) -> Decimal:
        if isinstance(value, bool):
            raise TypeError("Boolean is not a valid ExactDecimal value; pass Decimal, int, or str.")
        if isinstance(value, float):
            raise TypeError(
                "Float values are forbidden in CSE-FIA financial columns; use decimal.Decimal."
            )
        if isinstance(value, int):
            dec = Decimal(value)
        elif isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("Empty string is not a valid ExactDecimal value.")
            try:
                dec = Decimal(stripped)
            except InvalidOperation as exc:
                raise ValueError(f"Invalid decimal string {value!r}") from exc
        elif isinstance(value, Decimal):
            dec = value
        else:
            raise TypeError(
                f"Unsupported type {type(value).__name__} for ExactDecimal; use decimal.Decimal."
            )

        if not dec.is_finite():
            raise ValueError(f"Non-finite Decimal {dec!r} is not allowed in financial columns.")

        quantized = dec.quantize(self._quantizer, rounding=ROUND_HALF_UP)
        sign, digits, exponent = quantized.as_tuple()
        _ = sign
        int_digits = len(digits) + int(exponent)
        if int_digits > self._max_integer_digits:
            raise ValueError(
                f"Decimal {quantized} exceeds precision({self.precision}, {self.scale})"
            )
        # Normalize -0.0000 to 0.0000 for canonical storage
        if quantized.is_zero():
            quantized = Decimal(0).quantize(self._quantizer)
        return quantized

    def process_bind_param(
        self, value: Decimal | str | int | None, dialect: Dialect
    ) -> Decimal | str | None:
        if value is None:
            return None
        quantized = self._normalize(value)
        if dialect.name == "sqlite":
            return format(quantized, f".{self.scale}f")
        return quantized

    def process_result_value(self, value: Any, dialect: Dialect) -> Decimal | None:
        _ = dialect
        if value is None:
            return None
        if isinstance(value, float):
            raise TypeError(
                "Database driver returned IEEE-754 float for an ExactDecimal column; "
                "check column DDL and dialect configuration."
            )
        if isinstance(value, Decimal):
            return value.quantize(self._quantizer, rounding=ROUND_HALF_UP)
        if isinstance(value, (str, int)):
            return Decimal(str(value)).quantize(self._quantizer, rounding=ROUND_HALF_UP)
        raise TypeError(f"Unexpected database value type {type(value).__name__} for ExactDecimal.")


class MonetaryDecimal(ExactDecimal):
    """Exact Decimal for monetary values normalized to ``LKR_MN`` (24, 4)."""

    cache_ok = True

    def __init__(self) -> None:
        super().__init__(precision=24, scale=4)


class MetricDecimal(ExactDecimal):
    """Exact Decimal for ratios, percentages, and per-share values (24, 6)."""

    cache_ok = True

    def __init__(self) -> None:
        super().__init__(precision=24, scale=6)


class ConfidenceDecimal(ExactDecimal):
    """Exact Decimal for parser confidence scores ``0.0000`` to ``1.0000`` (5, 4)."""

    cache_ok = True

    def __init__(self) -> None:
        super().__init__(precision=5, scale=4)
