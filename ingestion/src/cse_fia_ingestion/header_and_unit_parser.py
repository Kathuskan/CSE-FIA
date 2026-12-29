"""Multi-row CSE financial table header flattener and unit detector (T-007).

Implements:
  * **DI-001 & DI-006:** Separates ``GROUP`` (Consolidated / ``Group`` / ``The Group``)
    from ``COMPANY`` (Standalone ``Company`` / ``The Company`` / ``Bank`` / ``The Bank``)
    without positional assumptions — handling both ``Group | Company`` (e.g. ``ACL``,
    ``JKH``) and ``Bank | Group`` (e.g. ``HNB``) layouts, Docling repeated spans, and
    ``pdfplumber`` left-aligned spans. Ambiguous multi-column headers fail closed.
  * **DI-002:** Detects per-row, per-column, table-title, and page-prose units
    (``LKR_000``, ``LKR_MN``, ``LKR``, ``PERCENT``, ``RATIO``, ``LKR_PER_SHARE``),
    including CSE variants like ``Rs. '000``, ``Rs 000``, ``In Rs.'000s``,
    curly-apostrophe ``LKR '000``, ``Rs.million``, ``Rs Mn``, and
    ``(all amounts in Sri Lanka Rupees thousands)``. Conflicting table scales fail
    closed as ``UNIT_AMBIGUOUS``.
  * **DI-005:** Resolves ``fiscal_year`` (including split-year ``2024/25`` -> ``2025``)
    and exact ``period_end_date`` (``12-31`` vs. ``03-31``) while rejecting interim
    quarterly columns (``Q1``..``Q4``, ``30 June``, ``30 September``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from cse_fia.db.enums import FiscalYearEndMMDD, OriginalUnit, ReportingScope

_APOSTROPHES = "'\u2018\u2019\u02bc`"

# --- Monetary & Ratio Unit Regexes (DI-002) ----------------------------------
_UNIT_LKR_000_RE = re.compile(
    rf"(?:"
    rf"(?:in\s+)?(?:lkr|slr|rs\.?|rupees)\s*[{_APOSTROPHES}]?\s*000s?\b"
    rf"|(?:lkr|slr|rs\.?|rupees)\s+in\s+thousands\b"
    rf"|(?:sri\s+lanka(?:n)?\s+)?rupees\s+thousands\b"
    rf"|\bin\s+rupees\s+thousands\b"
    rf"|\blkr\s+thousands\b"
    rf"|\b[{_APOSTROPHES}]000\b"
    rf")",
    re.IGNORECASE,
)

_UNIT_LKR_MN_RE = re.compile(
    r"(?:"
    r"(?:in\s+)?(?:lkr|slr|rs\.?|rupees)\s*(?:mn\.?|millions?|m)\b"
    r"|(?:lkr|slr|rs\.?|rupees)\s+in\s+millions?\b"
    r"|(?:sri\s+lanka(?:n)?\s+)?rupees\s+millions?\b"
    r"|\bin\s+rupees\s+millions?\b"
    r")",
    re.IGNORECASE,
)

_UNIT_PER_SHARE_RE = re.compile(
    r"(?:"
    r"(?:lkr|slr|rs\.?|rupees)\s*(?:/|per)\s*share\b"
    r"|\bper\s+(?:ordinary\s+)?share\s*\(\s*(?:lkr|slr|rs\.?)\s*\)"
    r")",
    re.IGNORECASE,
)

_UNIT_EXPLICIT_LKR_RE = re.compile(
    r"(?:"
    r"\(\s*(?:in\s+)?(?:lkr|slr|rs\.?|sri\s+lanka(?:n)?\s+rupees)\s*\)"
    r"|^(?:in\s+)?(?:lkr|slr|rs\.?|rupees)$"
    r"|\ball\s+amounts\s+(?:are\s+)?in\s+(?:sri\s+lanka(?:n)?\s+)?rupees\s*(?:\.|\)|$)"
    r")",
    re.IGNORECASE,
)

_UNIT_PERCENT_CELL_RE = re.compile(
    r"^(?:%|percent(?:age)?|\(%\))$",
    re.IGNORECASE,
)

_UNIT_RATIO_CELL_RE = re.compile(
    r"^(?:times|x|\(x\)|multiple|ratio)$",
    re.IGNORECASE,
)

# --- Scope, Period, Role & Restatement Regexes -------------------------------
_GROUP_SCOPE_RE = re.compile(
    r"\b(?:the\s+group|group|consolidated)\b",
    re.IGNORECASE,
)
_COMPANY_SCOPE_RE = re.compile(
    r"\b(?:the\s+company|company|the\s+bank|bank|standalone)\b",
    re.IGNORECASE,
)

# Exclude phrases like "Central Bank", "Bank overdrafts", "Company registration", statutory
# Sri Lankan bank names ("Bank of Ceylon", "Bank of Sri Lanka"), and corporate legal entity
# names ending in PLC / LIMITED / LTD (FINAL-AUDIT-03 & NEW-DEFECT-03: including intermediate
# corporate descriptors like "MERCHANT BANK OF SRI LANKA & FINANCE PLC",
# "ABC GROUP HOLDINGS PLC", and "CEYLON COMPANY HOLDINGS PLC").
_LEGAL_ENTITY_STOPWORDS_PAT = (
    r"statements?|balance|sheets?|income|profit|loss|cash|flows?|position|"
    r"comprehensive|consolidated|standalone|separate|restated|reclassified|adjusted|20\d{2}"
)
_LEGAL_ENTITY_SCOPE_WORD_RE = re.compile(
    rf"\b(?:the\s+)?(?:company|bank|group)"
    rf"(?:"
    rf"\s+(?!{_LEGAL_ENTITY_STOPWORDS_PAT}\b)"
    rf"(?:"
    rf"&|and|of|[a-z][a-z'.]{{1,24}}"
    rf"|\(\s*(?!(?:the\s+)?(?:group|company|bank|consolidated|standalone|separate)\b)"
    rf"[a-z.\s]{{2,25}}\s*\)"
    rf")"
    rf"){{0,6}}"
    rf"\s+(?:plc|limited|ltd\.?)(?=\b|\s|$|[.,;:)\]])",
    re.IGNORECASE,
)
_FALSE_SCOPE_CONTEXT_RE = re.compile(
    r"\b(?:"
    r"central\s+bank|world\s+bank|commercial\s+bank\s+of\s+ceylon|bank\s+of\s+ceylon"
    r"|bank\s+of\s+sri\s+lanka|people['\u2019]?s\s+bank|national\s+savings\s+bank"
    r"|hatton\s+national\s+bank|sampath\s+bank|bank\s+overdrafts?"
    r"|bank\s+borrowings?|bank\s+balances?|cash\s+at\s+bank"
    r"|company\s+secretary|company\s+registration|inter-?company"
    r"|group\s+chief|industry\s+group|peer\s+group"
    r")\b",
    re.IGNORECASE,
)
_SEPARATE_DUAL_SCOPE_RE = re.compile(
    r"\b(?:"
    r"(?:consolidated|group)\s*(?:and|&|/|\|)\s*separate"
    r"|separate\s*(?:and|&|/|\|)\s*(?:consolidated|group)"
    r")\b",
    re.IGNORECASE,
)
_PAGE_TOC_HEADING_RE = re.compile(
    r"(?m)^\s*(?:table\s+of\s+contents|contents|financial\s+contents)\s*$",
    re.IGNORECASE,
)
_PAGE_TOC_LEADER_RE = re.compile(r"(?:[.\u2026]\s*){2,}|-{3,}")
_PAGE_EQUITY_CHANGES_RE = re.compile(
    r"\bstatements?\s+of\s+changes\s+in\s+equity\b",
    re.IGNORECASE,
)
_CAPTION_PREFIX_RE = re.compile(
    r"^\s*(?:figure|fig\.?|table|chart|graph|exhibit|illustration|diagram|note)\b",
    re.IGNORECASE,
)
_LEADING_LEGAL_ENTITY_PREFIX_RE = re.compile(
    r"^(?!\s*(?:figure|fig\.?|table|chart|graph|exhibit|illustration|diagram|note)\b)"
    r"[a-z0-9&.,'()\s]{2,90}\b(?:plc|limited|ltd\.?)"
    r"(?:\s*\([a-z0-9.\s]{2,25}\))?\s*(?:[-\u2013\u2014:/|]\s*)",
    re.IGNORECASE,
)
_SCOPE_BANNER_WORD_REGEX = r"(?:the\s+)?(?:consolidated|group|company|bank|standalone)"
_SCOPE_PAIR_OR_SINGLE_REGEX = (
    rf"{_SCOPE_BANNER_WORD_REGEX}"
    rf"(?:\s*(?:and|&|/|\||,|\s)\s*(?:{_SCOPE_BANNER_WORD_REGEX}|separate))*"
)
_EXPLICIT_SCOPE_BANNER_LINE_RE = re.compile(
    rf"^(?:"
    rf"\(?\s*{_SCOPE_PAIR_OR_SINGLE_REGEX}"
    rf"(?:\s+20\d{{2}}(?:\s*[/\-]\s*\d{{2,4}})?)*"
    rf"(?:\s*\((?:all\s+amounts\s+in\s+[^)]+|in\s+[^)]+|rs\.?[^)]*|lkr[^)]*)\))?"
    rf"\s*\)?:?"
    rf"|{_SCOPE_PAIR_OR_SINGLE_REGEX}\s+financial\s+statements?"
    rf"(?:\s*\((?:all\s+amounts\s+in\s+[^)]+|in\s+[^)]+|rs\.?[^)]*|lkr[^)]*)\))?"
    rf"|financial\s+statements?\s*(?:[-\u2013\u2014:/|]\s*|\(){_SCOPE_PAIR_OR_SINGLE_REGEX}\)?"
    rf"|(?!\s*(?:figure|fig\.?|table|chart|graph|exhibit|illustration|diagram|note)\b)"
    rf"[a-z0-9&.,'()\s/-]{{2,90}}\b(?:plc|limited|ltd\.?)\s*"
    rf"(?:[-\u2013\u2014:/|]\s*|\(){_SCOPE_PAIR_OR_SINGLE_REGEX}\)?"
    rf")$",
    re.IGNORECASE,
)
_PAGE_PRIMARY_HEADING_LINE_RE = re.compile(
    rf"^(?:{_SCOPE_PAIR_OR_SINGLE_REGEX}\s+)?"
    r"(?:"
    r"statements?\s+of\s+financial\s+position|balance\s+sheets?"
    r"|statements?\s+of\s+profit\s+or\s+loss"
    r"(?:\s+and\s+other\s+comprehensive\s+income)?"
    r"|income\s+statements?"
    r"|statements?\s+of\s+comprehensive\s+income"
    r"|statements?\s+of\s+cash\s+flows?|cash\s+flow\s+statements?"
    r")"
    rf"(?:\s*(?:[-\u2013\u2014:/|]\s*|\(){_SCOPE_PAIR_OR_SINGLE_REGEX}\)?)*"
    r"(?:\s*(?:[-\u2013\u2014:/|]\s*)?\(?\s*(?:continued|contd\.?)\s*\)?)?"
    r"(?:\s+(?:as\s+at|for\s+the\s+year\s+ended)\s+"
    r"(?:\d{1,2}(?:st|nd|rd|th)?\s+[a-z]+|[a-z]+\s+\d{1,2})(?:,?\s+20\d{2})?)?"
    r"(?:\s*\((?:all\s+amounts\s+in\s+[^)]+|in\s+[^)]+|rs\.?[^)]*|lkr[^)]*)\))?"
    r"$",
    re.IGNORECASE,
)
_STRUCTURED_FINANCIAL_TITLE_RE = re.compile(
    rf"^(?:{_SCOPE_PAIR_OR_SINGLE_REGEX}\s+)?"
    r"(?:"
    r"financial\s+(?:highlights|summary|ratios|indicators|review)"
    r"|performance\s+highlights|highlights"
    r"|key\s+(?:financial\s+)?(?:ratios|indicators|figures)"
    r"|(?:ten|five|decade)\s*[-\s]?(?:year\s+summary|at\s+a\s+glance)"
    r"|capital\s+adequacy(?:\s+ratios?)?"
    r"|(?:as\s+at|for\s+the\s+year\s+ended)\b[a-z0-9,\s./'-]{0,45}"
    r")"
    rf"(?:\s*(?:[-\u2013\u2014:/|]\s*|\(){_SCOPE_PAIR_OR_SINGLE_REGEX}\)?)*"
    r"(?:\s*\((?:all\s+amounts\s+in\s+[^)]+|in\s+[^)]+|rs\.?[^)]*|lkr[^)]*|%)\))?"
    r"$",
    re.IGNORECASE,
)
_WRAPPED_PROSE_PREV_END_RE = re.compile(
    r"(?:[,-]\s*$|\b(?:"
    r"the|a|an|this|that|these|those|its|our|their"
    r"|of|by|for|in|on|at|to|from|with|within|without|across|throughout"
    r"|outside|inside|beyond|around|above|below|near|per|via"
    r"|into|onto|under|over|between|among|through|during|before|after|since|until"
    r"|and|or|but|nor|as|than|which|who|whose|where|when|while|whereas|although|because|if"
    r"|is|are|was|were|be|been|being|has|have|had|will|would|shall|should|can|could|may|might|must"
    r")\s*$)",
    re.IGNORECASE,
)
_HEADER_SUBTITLE_OR_ENTITY_LINE_RE = re.compile(
    r"^(?:"
    r"(?:as\s+at|for\s+the\s+year\s+ended)\b.*"
    r"|\((?:all\s+amounts\s+in|amounts\s+in|in\s+(?:rs|lkr|slr|rupees)|rs\.?|lkr)\b[^)]*\)"
    r"|[a-z0-9&.,'()\s/-]{2,95}\b(?:plc|limited|ltd\.?)(?:\s*\([a-z0-9.\s]{2,25}\))?"
    r")$",
    re.IGNORECASE,
)

_NOTE_COL_RE = re.compile(r"^(?:notes?|note\s*no\.?|note\s*ref\.?|ref\.?)$", re.IGNORECASE)
_CHANGE_COL_RE = re.compile(
    r"^(?:change\s*%?|%\s*change|variance\s*%?|growth\s*%?|yoy\s*%?|inc\.?\s*/\s*\(dec\.?\).*)$",
    re.IGNORECASE,
)
_RESTATED_MARKER_RE = re.compile(
    r"\b(?:restated|reclassified|as\s+restated|adjusted)\b",
    re.IGNORECASE,
)

_QUARTERLY_OR_INTERIM_RE = re.compile(
    r"\b(?:"
    r"(?:1st|2nd|3rd|4th|first|second|third|fourth)\s+quarter"
    r"|q[1-4]\s+20\d{2}"
    r"|(?:three|six|nine)\s+months\s+ended"
    r"|interim\s+financial\s+statements"
    r")\b",
    re.IGNORECASE,
)

# Split year e.g. "2024/25", "2024/2025", "2024-25", "FY 2024/25"
_SPLIT_YEAR_RE = re.compile(r"\b(20\d{2})\s*[/\-]\s*(\d{2}|\d{4})\b")

# Explicit date e.g. "31 March 2025", "31st December 2024", "30 June 2024"
_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_TEXT_DATE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"[\s,]+(20\d{2})\b",
    re.IGNORECASE,
)
_DOTTED_OR_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b")
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_BARE_YEAR_RE = re.compile(r"\b(199\d|20[0-3]\d)\b")

# Non-year accounting data cell check (used to find where header rows end)
_DATA_NUMBER_RE = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{3})+|\d+\.\d+)\)?%?$")


class ColumnRole(StrEnum):
    """Semantic classification of each column in a CSE table."""

    LABEL = "LABEL"
    NOTE_REF = "NOTE_REF"
    CHANGE_OR_PCT_SHARE = "CHANGE_OR_PCT_SHARE"
    DATA_VALUE = "DATA_VALUE"
    IGNORED = "IGNORED"


class UnitResolutionStatus(StrEnum):
    """Status of resolving monetary/metric units on a table."""

    RESOLVED = "RESOLVED"
    NOT_FOUND = "NOT_FOUND"
    AMBIGUOUS = "AMBIGUOUS"


@dataclass(frozen=True, slots=True)
class UnitDetectionResult:
    """Outcome of scanning a text context for a CSE unit declaration."""

    status: UnitResolutionStatus
    unit: OriginalUnit | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class FlattenedColumnSpec:
    """Resolved metadata for one column of a flattened multi-row CSE table header."""

    col_index: int
    role: ColumnRole
    header_label: str
    reporting_scope: ReportingScope | None = None
    fiscal_year: int | None = None
    period_end_date: date | None = None
    is_comparative_column: bool = False
    is_restated_column: bool = False
    column_unit: OriginalUnit | None = None


@dataclass(frozen=True, slots=True)
class FlattenedTableHeaders:
    """Complete flattened header and unit analysis for one ``ResolvedTableArtifact``."""

    header_row_count: int
    columns: tuple[FlattenedColumnSpec, ...]
    table_unit: OriginalUnit | None
    unit_status: UnitResolutionStatus
    is_quarterly_or_interim: bool
    ambiguity_reasons: tuple[str, ...]
    context_scope: ReportingScope | None = None

    @property
    def data_columns(self) -> tuple[FlattenedColumnSpec, ...]:
        return tuple(c for c in self.columns if c.role == ColumnRole.DATA_VALUE)

    @property
    def is_valid_annual_grid(self) -> bool:
        return (
            not self.is_quarterly_or_interim
            and not self.ambiguity_reasons
            and len(self.data_columns) >= 1
        )


def fye_month_day(fye: FiscalYearEndMMDD | str) -> tuple[int, int]:
    """Return ``(month, day)`` integer tuple for ``12-31`` or ``03-31``."""
    val = fye.value if isinstance(fye, FiscalYearEndMMDD) else str(fye).strip()
    if val == FiscalYearEndMMDD.DEC_31.value:
        return (12, 31)
    if val == FiscalYearEndMMDD.MAR_31.value:
        return (3, 31)
    raise ValueError(f"Unsupported fiscal_year_end_mmdd: {fye!r}")


def detect_monetary_or_metric_unit(text: str) -> UnitDetectionResult:
    """Detect CSE unit scale in ``text``, flagging conflicting monetary scales."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return UnitDetectionResult(status=UnitResolutionStatus.NOT_FOUND)

    if _UNIT_PER_SHARE_RE.search(cleaned):
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.LKR_PER_SHARE,
        )

    has_000 = bool(_UNIT_LKR_000_RE.search(cleaned))
    has_mn = bool(_UNIT_LKR_MN_RE.search(cleaned))

    if has_000 and has_mn:
        return UnitDetectionResult(
            status=UnitResolutionStatus.AMBIGUOUS,
            detail=(
                f"Conflicting monetary scales (both thousands and millions) detected "
                f"in context: {cleaned[:160]!r}"
            ),
        )
    if has_000:
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.LKR_000,
        )
    if has_mn:
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.LKR_MN,
        )
    if _UNIT_EXPLICIT_LKR_RE.search(cleaned):
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.LKR,
        )
    if _UNIT_PERCENT_CELL_RE.match(cleaned):
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.PERCENT,
        )
    if _UNIT_RATIO_CELL_RE.match(cleaned):
        return UnitDetectionResult(
            status=UnitResolutionStatus.RESOLVED,
            unit=OriginalUnit.RATIO,
        )
    return UnitDetectionResult(status=UnitResolutionStatus.NOT_FOUND)


def detect_row_unit_override(row_label: str) -> OriginalUnit | None:
    """Detect row-specific unit override (e.g., ``Basic EPS (Rs.)`` inside an ``Rs. '000`` P&L)."""
    cleaned = " ".join(row_label.split())
    if not cleaned:
        return None
    low = cleaned.lower()

    is_per_share_row = any(
        kw in low
        for kw in (
            "per share",
            "per ordinary share",
            "earnings per",
            "dividend per",
            "net assets per",
            "net asset value per",
            "basic eps",
            "diluted eps",
        )
    )
    if is_per_share_row:
        if _UNIT_PER_SHARE_RE.search(cleaned) or re.search(
            r"\(\s*(?:lkr|slr|rs\.?)\s*\)|\b(?:in\s+)?(?:lkr|rs\.?)\b",
            cleaned,
            re.IGNORECASE,
        ):
            return OriginalUnit.LKR_PER_SHARE
        # Even without "(Rs.)", EPS/DPS/NAV per share in CSE statements are per-share LKR
        if not _UNIT_PERCENT_CELL_RE.search(cleaned):
            return OriginalUnit.LKR_PER_SHARE

    if re.search(r"\(\s*%\s*\)|%\s*$", cleaned):
        return OriginalUnit.PERCENT
    if re.search(r"\(\s*(?:times|x)\s*\)", cleaned, re.IGNORECASE):
        return OriginalUnit.RATIO

    unit_det = detect_monetary_or_metric_unit(cleaned)
    if unit_det.status == UnitResolutionStatus.RESOLVED:
        return unit_det.unit
    return None


def _extract_scope_set(text: str) -> frozenset[ReportingScope]:
    """Return all distinct ``ReportingScope`` tokens in ``text`` after entity-name stripping."""
    without_entities = _LEGAL_ENTITY_SCOPE_WORD_RE.sub(" ", " ".join(text.split()))
    cleaned = _FALSE_SCOPE_CONTEXT_RE.sub(" ", without_entities)
    found: set[ReportingScope] = set()
    if _SEPARATE_DUAL_SCOPE_RE.search(cleaned):
        found.update({ReportingScope.GROUP, ReportingScope.COMPANY})
    if _GROUP_SCOPE_RE.search(cleaned):
        found.add(ReportingScope.GROUP)
    if _COMPANY_SCOPE_RE.search(cleaned):
        found.add(ReportingScope.COMPANY)
    return frozenset(found)


def _extract_scope_token(text: str) -> ReportingScope | None:
    scopes = _extract_scope_set(text)
    if len(scopes) == 1:
        return next(iter(scopes))
    return None


def _first_alpha_is_upper(text: str) -> bool:
    first_alpha = next((ch for ch in text if ch.isalpha()), None)
    return first_alpha is not None and first_alpha.isupper()


def _is_non_sentence_heading_candidate_line(line: str, *, max_len: int = 120) -> bool:
    if (
        not line
        or len(line) > max_len
        or line.endswith(";")
        or _CAPTION_PREFIX_RE.match(line)
        or _PAGE_TOC_LEADER_RE.search(line)
        or _QUARTERLY_OR_INTERIM_RE.search(line)
        or _PAGE_EQUITY_CHANGES_RE.search(line)
    ):
        return False
    if line.endswith("."):
        low = line.lower()
        if not low.endswith(("ltd.", "contd.", "rs.", "mn.")):
            return False
    return True


def _is_wrapped_prose_neighbor_for_banner(clean_lines: Sequence[str], idx: int) -> bool:
    """Return ``True`` when ``clean_lines[idx]`` is a wrapped continuation of narrative prose."""
    cur = clean_lines[idx]
    if not _first_alpha_is_upper(cur):
        return True

    if idx + 1 < len(clean_lines):
        next_ln = clean_lines[idx + 1]
        next_first = next((ch for ch in next_ln if ch.isalpha()), None)
        if next_first is not None and next_first.islower():
            return True

    if idx > 0:
        prev_ln = clean_lines[idx - 1]
        if _WRAPPED_PROSE_PREV_END_RE.search(prev_ln):
            return True
        if (
            len(prev_ln.split()) >= 5
            and any(ch.islower() for ch in prev_ln)
            and not prev_ln.endswith(".")
            and not _PAGE_PRIMARY_HEADING_LINE_RE.match(prev_ln)
            and not _EXPLICIT_SCOPE_BANNER_LINE_RE.match(prev_ln)
            and not _HEADER_SUBTITLE_OR_ENTITY_LINE_RE.match(prev_ln)
        ):
            return True

    return False


def extract_positive_title_or_banner_scopes(text: str) -> frozenset[ReportingScope]:
    """Extract scope(s) strictly from positive titles/banners while preserving conflicts.

    Rejects captions (``Figure ...``, ``Table ...``), narrative sentences, and footer sign-offs
    (``NEW-DEFECT-01``), while preserving ``{GROUP, COMPANY}`` conflict sets whenever both
    scopes appear together (``NEW-DEFECT-02``).
    """
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        return frozenset()

    raw_scopes = _extract_scope_set(cleaned)
    if len(raw_scopes) >= 2:
        return raw_scopes

    if not _is_non_sentence_heading_candidate_line(cleaned, max_len=160):
        return frozenset()
    if not _first_alpha_is_upper(cleaned):
        return frozenset()

    stripped_entity_prefix = _LEADING_LEGAL_ENTITY_PREFIX_RE.sub("", cleaned).strip()
    candidates = (
        (cleaned, stripped_entity_prefix)
        if stripped_entity_prefix and stripped_entity_prefix != cleaned
        else (cleaned,)
    )
    for cand in candidates:
        if (
            _PAGE_PRIMARY_HEADING_LINE_RE.match(cand)
            or _EXPLICIT_SCOPE_BANNER_LINE_RE.match(cand)
            or _STRUCTURED_FINANCIAL_TITLE_RE.match(cand)
        ):
            return _extract_scope_set(cand)

    return frozenset()


def extract_explicit_banner_scope_from_lines(lines: Sequence[str]) -> ReportingScope | None:
    """Resolve unambiguous scope strictly from explicit scope-banner lines (FINAL-AUDIT-01)."""
    clean_lines = [" ".join(raw_ln.split()).strip() for raw_ln in lines if raw_ln.strip()]
    detected: set[ReportingScope] = set()
    for idx, clean_ln in enumerate(clean_lines):
        if not _is_non_sentence_heading_candidate_line(clean_ln, max_len=110):
            continue
        if _is_wrapped_prose_neighbor_for_banner(clean_lines, idx):
            continue
        if _EXPLICIT_SCOPE_BANNER_LINE_RE.match(clean_ln):
            detected.update(_extract_scope_set(clean_ln))
    if len(detected) == 1:
        return next(iter(detected))
    return None


def extract_unambiguous_page_prose_scope(page_prose: str) -> ReportingScope | None:
    """Resolve page-level ``ReportingScope`` strictly via positive heading/banner recognition.

    Fails closed (returns ``None``) when:
      * Only narrative prose, wrapped paragraphs, captions, or TOC entries mention a scope word
        (``FINAL-AUDIT-01`` & ``NEW-DEFECT-01``).
      * Conflicting ``GROUP`` and ``COMPANY`` headings/banners appear anywhere on the page,
        including same-line or detached dual-scope spanners (``AUDIT-PR1-A`` & ``NEW-DEFECT-02``).
      * Two or more standalone primary-statement headings appear on the same page.
    """
    if not page_prose:
        return None

    top_chunk = "\n".join(page_prose.splitlines()[:10])
    if _PAGE_TOC_HEADING_RE.search(top_chunk):
        return None
    if sum(1 for ln in page_prose.splitlines() if _PAGE_TOC_LEADER_RE.search(ln)) >= 2:
        return None

    clean_lines = [
        " ".join(raw_ln.split()).strip()
        for raw_ln in page_prose.splitlines()
        if " ".join(raw_ln.split()).strip()
    ]
    if not clean_lines:
        return None

    heading_count = 0
    detected_scopes: set[ReportingScope] = set()
    idx = 0
    total = len(clean_lines)
    while idx < total:
        cur = clean_lines[idx]
        if not _is_non_sentence_heading_candidate_line(cur, max_len=140):
            idx += 1
            continue

        matched_span = False
        for span_len in (3, 2, 1):
            if idx + span_len > total:
                continue
            window = clean_lines[idx : idx + span_len]
            max_line_len = 140 if span_len == 1 else 120
            if not all(
                _is_non_sentence_heading_candidate_line(w, max_len=max_line_len) for w in window
            ):
                continue
            if not _first_alpha_is_upper(window[0]):
                continue
            joined_window = " ".join(window)
            if len(joined_window) <= 160 and _PAGE_PRIMARY_HEADING_LINE_RE.match(joined_window):
                heading_count += 1
                detected_scopes.update(_extract_scope_set(joined_window))
                idx += span_len
                matched_span = True
                break
        if matched_span:
            continue

        if (
            len(cur) <= 110
            and not _is_wrapped_prose_neighbor_for_banner(clean_lines, idx)
            and _EXPLICIT_SCOPE_BANNER_LINE_RE.match(cur)
        ):
            detected_scopes.update(_extract_scope_set(cur))

        idx += 1

    if heading_count >= 2 or len(detected_scopes) != 1:
        return None

    return next(iter(detected_scopes))


def _parse_year_and_date_from_header(
    header_text: str,
    *,
    company_fye: FiscalYearEndMMDD | str,
) -> tuple[int | None, date | None, str | None]:
    """Parse ``(fiscal_year, period_end_date, calendar_conflict_error)`` from column header."""
    cleaned = " ".join(header_text.split())
    if not cleaned:
        return (None, None, None)

    exp_month, exp_day = fye_month_day(company_fye)

    # 1. Explicit ISO date YYYY-MM-DD
    iso_m = _ISO_DATE_RE.search(cleaned)
    if iso_m is not None:
        yr, mo, dy = int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3))
        if (mo, dy) != (exp_month, exp_day):
            return (
                yr,
                None,
                (
                    f"Header date {iso_m.group(0)} does not match company FYE "
                    f"{exp_month:02d}-{exp_day:02d}."
                ),
            )
        return (yr, date(yr, mo, dy), None)

    # 2. Explicit textual date e.g. "31 March 2025" or "30 June 2024"
    txt_m = _TEXT_DATE_RE.search(cleaned)
    if txt_m is not None:
        dy = int(txt_m.group(1))
        mo = _MONTH_MAP[txt_m.group(2).lower()]
        yr = int(txt_m.group(3))
        if (mo, dy) != (exp_month, exp_day):
            return (
                yr,
                None,
                f"Header date '{txt_m.group(0)}' does not match company FYE "
                f"{exp_month:02d}-{exp_day:02d} (likely interim period).",
            )
        return (yr, date(yr, mo, dy), None)

    # 3. Dotted/slashed DD.MM.YYYY
    dot_m = _DOTTED_OR_SLASH_DATE_RE.search(cleaned)
    if dot_m is not None:
        dy, mo, yr = int(dot_m.group(1)), int(dot_m.group(2)), int(dot_m.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            if (mo, dy) != (exp_month, exp_day):
                return (
                    yr,
                    None,
                    f"Header date '{dot_m.group(0)}' does not match company FYE "
                    f"{exp_month:02d}-{exp_day:02d}.",
                )
            return (yr, date(yr, mo, dy), None)

    # 4. Split fiscal year e.g. "2024/25" or "2024/2025" -> closing calendar year 2025
    split_m = _SPLIT_YEAR_RE.search(cleaned)
    if split_m is not None:
        start_yr = int(split_m.group(1))
        end_part = split_m.group(2)
        end_yr = int(end_part) if len(end_part) == 4 else (start_yr // 100) * 100 + int(end_part)
        if end_yr == start_yr + 1:
            return (end_yr, date(end_yr, exp_month, exp_day), None)

    # 5. Bare 4-digit year e.g. "2025", "2024" (ignoring "000" unit tokens)
    without_units = _UNIT_LKR_000_RE.sub(" ", cleaned)
    years = [int(m.group(1)) for m in _BARE_YEAR_RE.finditer(without_units)]
    unique_years = list(dict.fromkeys(years))
    if len(unique_years) == 1:
        yr = unique_years[0]
        return (yr, date(yr, exp_month, exp_day), None)

    return (None, None, None)


def _is_header_row_candidate(row: Sequence[str], row_idx: int) -> bool:
    """Return ``True`` if ``row`` belongs to the multi-row column header block."""
    cells = [" ".join(c.split()) for c in row]
    non_empty = [c for c in cells if c]
    if not non_empty:
        return False

    first = cells[0]
    right_cells = [c for c in cells[1:] if c]

    # If right-hand cells contain large comma-grouped or decimal accounting figures
    # (not 4-digit years 1990..2039) alongside an alphabetic line-item label in col 0,
    # this row is already a body data row.
    data_num_count = 0
    for c in right_cells:
        if _BARE_YEAR_RE.fullmatch(c) or _SPLIT_YEAR_RE.fullmatch(c):
            continue
        if _UNIT_LKR_000_RE.search(c) or _UNIT_LKR_MN_RE.search(c):
            continue
        if _DATA_NUMBER_RE.match(c) or c in {"-", "\u2013", "\u2014"}:
            data_num_count += 1

    if first and any(ch.isalpha() for ch in first) and data_num_count >= 1:
        low_first = first.lower()
        if not low_first.startswith(("for the year", "as at", "year ended", "in rs", "in lkr")):
            return False

    joined = " | ".join(non_empty)
    has_header_signal = bool(
        _extract_scope_token(joined) is not None
        or _SPLIT_YEAR_RE.search(joined)
        or _BARE_YEAR_RE.search(joined)
        or _TEXT_DATE_RE.search(joined)
        or _UNIT_LKR_000_RE.search(joined)
        or _UNIT_LKR_MN_RE.search(joined)
        or _RESTATED_MARKER_RE.search(joined)
        or any(_NOTE_COL_RE.match(c) or _CHANGE_COL_RE.match(c) for c in non_empty)
        or any(_UNIT_PERCENT_CELL_RE.match(c) for c in non_empty)
    )
    if has_header_signal:
        return True

    # Row 0 title/banner row with blank col 0 or short column headings
    return row_idx == 0 and data_num_count == 0 and len(right_cells) >= 1


def detect_header_row_count(rows: Sequence[Sequence[str]], *, max_header_rows: int = 4) -> int:
    """Determine how many leading rows (``1..max_header_rows``) form the table header."""
    if not rows:
        return 0
    limit = min(len(rows), max_header_rows)
    count = 0
    for idx in range(limit):
        if _is_header_row_candidate(rows[idx], idx):
            count = idx + 1
        else:
            break
    return count


def _resolve_scope_by_column(
    header_rows: Sequence[Sequence[str]],
    num_cols: int,
) -> list[ReportingScope | None]:
    """Resolve ``ReportingScope`` per column, supporting both repeated and left-aligned spans."""
    col_scopes: list[ReportingScope | None] = [None] * num_cols

    for row in header_rows:
        padded = [" ".join(row[c].split()) if c < len(row) else "" for c in range(num_cols)]
        direct: list[ReportingScope | None] = [_extract_scope_token(cell) for cell in padded]
        if not any(s is not None for s in direct):
            continue

        # Check if this row is a dedicated scope-spanner row (cells without scope tokens
        # after the first scope column are blank "" so left-aligned span can propagate).
        first_scope_col = next(i for i, s in enumerate(direct) if s is not None)
        can_propagate_span = all(
            (direct[c] is not None or padded[c] == "") for c in range(first_scope_col, num_cols)
        )

        active_scope: ReportingScope | None = None
        for c in range(first_scope_col, num_cols):
            if direct[c] is not None:
                active_scope = direct[c]
                col_scopes[c] = active_scope
            elif can_propagate_span and padded[c] == "" and active_scope is not None:
                col_scopes[c] = active_scope

    return col_scopes


def flatten_table_headers(
    rows: Sequence[Sequence[str]],
    *,
    report_fiscal_year: int,
    company_fye: FiscalYearEndMMDD | str,
    table_title: str | None = None,
    page_prose: str = "",
    default_single_scope: ReportingScope | None = None,
    allow_page_prose_scope: bool = True,
) -> FlattenedTableHeaders:
    """Flatten multi-row CSE financial headers and resolve table/column units."""
    if not rows:
        return FlattenedTableHeaders(
            header_row_count=0,
            columns=(),
            table_unit=None,
            unit_status=UnitResolutionStatus.NOT_FOUND,
            is_quarterly_or_interim=False,
            ambiguity_reasons=("EMPTY_TABLE",),
        )

    num_cols = max((len(r) for r in rows), default=0)
    hdr_count = detect_header_row_count(rows)
    header_rows = rows[:hdr_count] if hdr_count > 0 else ()

    header_blob = " ".join(" ".join(r) for r in header_rows)
    title_and_headers = f"{table_title or ''}\n{header_blob}"

    is_quarterly = bool(_QUARTERLY_OR_INTERIM_RE.search(title_and_headers))

    # Resolve table-level unit: check title + header rows first, then page prose header lines
    table_unit_det = detect_monetary_or_metric_unit(title_and_headers)
    if table_unit_det.status == UnitResolutionStatus.NOT_FOUND and page_prose:
        # Inspect top lines of page prose for "(all amounts in Sri Lanka Rupees thousands)"
        top_prose = "\n".join(page_prose.splitlines()[:14])
        table_unit_det = detect_monetary_or_metric_unit(top_prose)

    # Resolve column scopes strictly across columns 1..N first so a banner in top-left
    # label column 0 does not block column-level scope checks or overwrite data columns.
    col_scopes = _resolve_scope_by_column(
        [r[1:] if len(r) > 1 else () for r in header_rows],
        max(num_cols - 1, 0),
    )
    col_scopes = [None, *col_scopes] if num_cols >= 1 else []

    # Fallback table-level scope from positive title, top-left header banner (col 0), or
    # unambiguous page headings strictly when data columns do not carry per-column scope labels.
    # Conflicting dual-scope signals halt fallback and fail closed (NEW-DEFECT-01 & NEW-DEFECT-02).
    has_any_col_scope = any(s is not None for s in col_scopes[1:])
    title_scopes = extract_positive_title_or_banner_scopes(table_title or "")
    has_context_conflict = len(title_scopes) >= 2
    context_scope: ReportingScope | None = (
        next(iter(title_scopes)) if len(title_scopes) == 1 else None
    )
    if (
        context_scope is None
        and not has_context_conflict
        and num_cols >= 1
        and not has_any_col_scope
    ):
        col0_cells = [
            " ".join(header_rows[r][0].split())
            for r in range(len(header_rows))
            if len(header_rows[r]) >= 1 and " ".join(header_rows[r][0].split())
        ]
        col0_scopes: set[ReportingScope] = set()
        for cell_txt in col0_cells:
            col0_scopes.update(extract_positive_title_or_banner_scopes(cell_txt))
        if not col0_scopes and col0_cells:
            col0_scopes.update(extract_positive_title_or_banner_scopes(" ".join(col0_cells)))
        if len(col0_scopes) >= 2:
            has_context_conflict = True
        elif len(col0_scopes) == 1:
            context_scope = next(iter(col0_scopes))
    if (
        context_scope is None
        and not has_context_conflict
        and page_prose
        and allow_page_prose_scope
        and not has_any_col_scope
    ):
        context_scope = extract_unambiguous_page_prose_scope(page_prose)
    if context_scope is None and not has_context_conflict and not has_any_col_scope:
        context_scope = default_single_scope

    ambiguity_reasons: list[str] = []
    if table_unit_det.status == UnitResolutionStatus.AMBIGUOUS and table_unit_det.detail:
        ambiguity_reasons.append(table_unit_det.detail)

    raw_col_tokens: list[list[str]] = []
    for c in range(num_cols):
        toks = [
            " ".join(header_rows[r][c].split())
            for r in range(len(header_rows))
            if c < len(header_rows[r]) and " ".join(header_rows[r][c].split())
        ]
        raw_col_tokens.append(toks)

    provisional_specs: list[FlattenedColumnSpec] = []
    for c in range(num_cols):
        toks = raw_col_tokens[c]
        joined_col = " ".join(toks)

        if c == 0 and not _BARE_YEAR_RE.fullmatch(joined_col):
            # Leftmost column is the line-item description column unless col 0 has a year
            yr_check, _, _ = _parse_year_and_date_from_header(joined_col, company_fye=company_fye)
            if yr_check is None:
                provisional_specs.append(
                    FlattenedColumnSpec(
                        col_index=c,
                        role=ColumnRole.LABEL,
                        header_label=joined_col or "Line Item",
                    )
                )
                continue

        if any(_NOTE_COL_RE.match(t) for t in toks):
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.NOTE_REF,
                    header_label=joined_col,
                )
            )
            continue

        if any(_CHANGE_COL_RE.match(t) for t in toks):
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.CHANGE_OR_PCT_SHARE,
                    header_label=joined_col,
                )
            )
            continue

        # Detect vertical-analysis standalone "%" share column sitting next to Rs Mn / Rs '000
        if toks and all(_UNIT_PERCENT_CELL_RE.match(t) for t in toks):
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.CHANGE_OR_PCT_SHARE,
                    header_label=joined_col,
                )
            )
            continue

        # Detect per-column unit override
        col_unit: OriginalUnit | None = None
        for t in reversed(toks):
            u_det = detect_monetary_or_metric_unit(t)
            if u_det.status == UnitResolutionStatus.RESOLVED:
                col_unit = u_det.unit
                break
        if col_unit is None:
            u_joined = detect_monetary_or_metric_unit(joined_col)
            if u_joined.status == UnitResolutionStatus.RESOLVED:
                col_unit = u_joined.unit

        fy, ped, cal_err = _parse_year_and_date_from_header(
            joined_col,
            company_fye=company_fye,
        )
        if cal_err is not None:
            is_quarterly = True
            ambiguity_reasons.append(f"Column {c} ({joined_col!r}): {cal_err}")
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.IGNORED,
                    header_label=joined_col,
                )
            )
            continue

        if fy is None:
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.LABEL if c <= 1 and not toks else ColumnRole.IGNORED,
                    header_label=joined_col,
                )
            )
            continue

        if fy > report_fiscal_year:
            # Future projection / target column -> never ingest as historical reported fact
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.IGNORED,
                    header_label=joined_col,
                )
            )
            continue

        # Vertical-analysis check: if a column has a repeated year AND unit PERCENT while an
        # earlier column already has that same year in LKR_000 / LKR_MN (e.g. "2024 Rs Mn | 2024 %")
        if col_unit == OriginalUnit.PERCENT and any(
            prev.role == ColumnRole.DATA_VALUE
            and prev.fiscal_year == fy
            and prev.reporting_scope == (col_scopes[c] or context_scope)
            and prev.column_unit in {OriginalUnit.LKR_000, OriginalUnit.LKR_MN, OriginalUnit.LKR}
            for prev in provisional_specs
        ):
            provisional_specs.append(
                FlattenedColumnSpec(
                    col_index=c,
                    role=ColumnRole.CHANGE_OR_PCT_SHARE,
                    header_label=joined_col,
                )
            )
            continue

        eff_scope = col_scopes[c] if col_scopes[c] is not None else context_scope
        eff_unit = col_unit if col_unit is not None else table_unit_det.unit
        is_comp = fy < report_fiscal_year
        is_rest = bool(_RESTATED_MARKER_RE.search(joined_col))

        provisional_specs.append(
            FlattenedColumnSpec(
                col_index=c,
                role=ColumnRole.DATA_VALUE,
                header_label=joined_col,
                reporting_scope=eff_scope,
                fiscal_year=fy,
                period_end_date=ped,
                is_comparative_column=is_comp,
                is_restated_column=is_rest,
                column_unit=eff_unit,
            )
        )

    # Validate DI-001 / DI-006 scope unambiguousness across all DATA_VALUE columns
    data_cols = [c for c in provisional_specs if c.role == ColumnRole.DATA_VALUE]
    seen_scope_years: set[tuple[ReportingScope, int]] = set()
    for dc in data_cols:
        if dc.reporting_scope is None or dc.fiscal_year is None:
            ambiguity_reasons.append(
                f"[AMBIGUOUS_COLUMN_SCOPE] Column {dc.col_index} ({dc.header_label!r}, "
                f"FY {dc.fiscal_year}) has no resolvable GROUP/COMPANY scope."
            )
            continue
        pair = (dc.reporting_scope, dc.fiscal_year)
        if pair in seen_scope_years:
            ambiguity_reasons.append(
                f"[DUPLICATE_SCOPE_YEAR_COLUMN] Multiple data columns resolved to "
                f"({dc.reporting_scope.value}, FY {dc.fiscal_year}) in same table."
            )
        seen_scope_years.add(pair)

    return FlattenedTableHeaders(
        header_row_count=hdr_count,
        columns=tuple(provisional_specs),
        table_unit=table_unit_det.unit,
        unit_status=table_unit_det.status,
        is_quarterly_or_interim=is_quarterly,
        ambiguity_reasons=tuple(ambiguity_reasons),
        context_scope=context_scope,
    )


def extract_scope_set(text: str) -> frozenset[ReportingScope]:
    """Public wrapper returning all distinct ``ReportingScope`` tokens in ``text``."""
    return _extract_scope_set(text)


def extract_scope_token(text: str) -> ReportingScope | None:
    """Public wrapper exposing GROUP/COMPANY scope token detection for statement headings."""
    return _extract_scope_token(text)
