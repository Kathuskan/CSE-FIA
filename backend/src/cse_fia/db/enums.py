"""Canonical domain enumerations for the CSE-FIA relational schema (ADR-002).

All enum values match the exact uppercase tokens specified in ``docs/03-data/``
and Approved Technical Architecture Proposal v1.1 (Section 8.4).
"""

from __future__ import annotations

from enum import StrEnum


class SectorSchema(StrEnum):
    """Company sector classification determining which 8 sector metrics apply."""

    BANK = "BANK"
    CORPORATE = "CORPORATE"


class ApplicableSchema(StrEnum):
    """Metric applicability across company sector schemas."""

    BANK = "BANK"
    CORPORATE = "CORPORATE"
    BOTH = "BOTH"


class FiscalYearEndMMDD(StrEnum):
    """Supported Colombo Stock Exchange fiscal year-end calendar dates (DI-005)."""

    DEC_31 = "12-31"
    MAR_31 = "03-31"


class ReportLifecycleState(StrEnum):
    """Annual report 9-stage ingestion and publication lifecycle state."""

    STAGED = "STAGED"
    PROCESSING = "PROCESSING"
    EXTRACTED = "EXTRACTED"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"
    VERIFIED = "VERIFIED"
    PUBLISHED = "PUBLISHED"
    REJECTED = "REJECTED"


class DefaultValueOrigin(StrEnum):
    """Canonical origin category in ``METRIC_DEFINITION``."""

    REPORTED = "REPORTED"
    DERIVED = "DERIVED"


class ReportingScope(StrEnum):
    """Entity consolidation scope for ``FINANCIAL_FACT`` (DI-001, DI-006)."""

    GROUP = "GROUP"
    COMPANY = "COMPANY"


class NarrativeScope(StrEnum):
    """Entity scope tag for ``NARRATIVE_CHUNK`` passages."""

    GROUP = "GROUP"
    COMPANY = "COMPANY"
    GENERAL = "GENERAL"


class StatementSection(StrEnum):
    """Source financial statement or disclosure section in an annual report."""

    INCOME_STMT = "INCOME_STMT"
    BALANCE_SHEET = "BALANCE_SHEET"
    CASH_FLOW = "CASH_FLOW"
    RATIOS = "RATIOS"
    NOTES = "NOTES"
    SHARE_INFO = "SHARE_INFO"


class OriginalUnit(StrEnum):
    """As-printed unit in the source annual report table or note (DI-002)."""

    LKR = "LKR"
    LKR_000 = "LKR_000"
    LKR_MN = "LKR_MN"
    PERCENT = "PERCENT"
    RATIO = "RATIO"
    LKR_PER_SHARE = "LKR_PER_SHARE"


class NormalizedUnit(StrEnum):
    """Canonical normalized unit stored for deterministic calculations."""

    LKR_MN = "LKR_MN"
    PERCENT = "PERCENT"
    RATIO = "RATIO"
    LKR_PER_SHARE = "LKR_PER_SHARE"


class SignRepresentation(StrEnum):
    """As-printed sign notation in CSE statements (DI-003)."""

    POSITIVE = "POSITIVE"
    NEGATIVE_PARENTHESES = "NEGATIVE_PARENTHESES"
    NEGATIVE_MINUS = "NEGATIVE_MINUS"
    ZERO = "ZERO"


class ValueStatus(StrEnum):
    """Explicit epistemic status of every financial fact (FR-016)."""

    REPORTED = "REPORTED"
    DERIVED = "DERIVED"
    UNAVAILABLE = "UNAVAILABLE"


class ExtractionMethod(StrEnum):
    """Provenance method that produced a ``FINANCIAL_FACT`` record."""

    DOCLING = "DOCLING"
    PDFPLUMBER = "PDFPLUMBER"
    MANUAL_VERIFIED = "MANUAL_VERIFIED"
    PYTHON_CALC = "PYTHON_CALC"


class RestatementStatus(StrEnum):
    """Non-destructive comparative restatement classification (DI-004)."""

    ORIGINAL = "ORIGINAL"
    RESTATED = "RESTATED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class NarrativeSectionType(StrEnum):
    """Section classification for hybrid-indexed narrative chunks."""

    CHAIRMAN = "CHAIRMAN"
    RISK = "RISK"
    FOOTNOTE = "FOOTNOTE"
    SEGMENT = "SEGMENT"
    POLICY = "POLICY"


class ChunkIndexState(StrEnum):
    """Two-phase Qdrant publication state for ``NARRATIVE_CHUNK`` (ADR-004)."""

    STAGED = "STAGED"
    PUBLISHED = "PUBLISHED"
    RETIRED = "RETIRED"


class ProfileItemType(StrEnum):
    """Layer 1 & 2 structured company profile item categories (FR-003, FR-005, FR-007)."""

    OVERVIEW = "OVERVIEW"
    SEGMENT = "SEGMENT"
    RISK = "RISK"
    SHARE_INFO = "SHARE_INFO"


class ExceptionType(StrEnum):
    """Offline ingestion exception classification blocking verification/publication."""

    SCANNED_PAGE = "SCANNED_PAGE"
    EQUATION_FAIL = "EQUATION_FAIL"
    UNIT_AMBIGUOUS = "UNIT_AMBIGUOUS"
    DUPLICATE = "DUPLICATE"
    PARSER_ERROR = "PARSER_ERROR"


class ExceptionResolutionStatus(StrEnum):
    """Human review resolution state for ``INGESTION_EXCEPTION``."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    ACCEPTED_UNAVAILABLE = "ACCEPTED_UNAVAILABLE"


class GroupStatementAvailability(StrEnum):
    """Explicit report-level GROUP primary-statement availability (PO-DEC-14, PO-DEC-15)."""

    DETECTED = "DETECTED"
    NOT_DETECTED = "NOT_DETECTED"
    INDETERMINATE = "INDETERMINATE"


class StatementGroupDetectionState(StrEnum):
    """Per-statement GROUP/COMPANY scope detection state persisted in Stage 5."""

    GROUP_DETECTED = "GROUP_DETECTED"
    COMPANY_ONLY = "COMPANY_ONLY"
    INDETERMINATE = "INDETERMINATE"
    GENUINELY_ABSENT = "GENUINELY_ABSENT"
