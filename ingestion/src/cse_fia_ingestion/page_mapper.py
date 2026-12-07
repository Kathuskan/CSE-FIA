"""Stage 3 printed page label to 1-based physical PDF page mapper (T-006, DI-007).

Connects as-printed page numbers in Colombo Stock Exchange (CSE) annual reports
to 1-based physical ``pdf_page_index`` integers without guessing:

  * **Arabic numbering:** ``"1"``, ``"2"``, ..., ``"558"``.
  * **Roman numeral front matter:** ``"i"``, ``"ii"``, ..., ``"xxiv"`` (preserving
    printed lowercase/uppercase case).
  * **Unnumbered cover & preliminary/divider pages:** ``printed_page_label=None``
    with explicit non-fabricated display markers (``"Unnumbered — Cover"`` on
    physical page 1, ``"Unnumbered"`` on interior pages).
  * **Ambiguities & discontinuities:** Conflicting margin candidates on a single
    page are marked ``AMBIGUOUS`` with ``printed_page_label=None`` (never guessed)
    and logged as ``AMBIGUOUS_PAGE_LABEL``. Unexpected jumps or regressions across
    numbered pages are logged as ``NUMBERING_DISCONTINUITY`` without interpolating
    labels onto unnumbered pages.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import pdfplumber
from pdfminer.pdftypes import resolve1

_ROMAN_CANONICAL_RE = re.compile(
    r"^M{0,1}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$",
    re.IGNORECASE,
)
_ROMAN_VALUES: dict[str, int] = {
    "I": 1,
    "V": 5,
    "X": 10,
    "L": 50,
    "C": 100,
    "D": 500,
    "M": 1000,
}

# Explicit page prefix e.g. "Page 14", "p. xii", "Pg 8"
_EXPLICIT_PAGE_RE = re.compile(
    r"^(?:page|pg\.?|p\.)\s*([0-9]{1,4}|[ivxlcdmIVXLCDM]{1,8})$",
    re.IGNORECASE,
)

# Running header/footer year & date phrases in CSE reports that must not be
# mistaken for printed page numbers (e.g. "Annual Report 2024/25 | 87").
_REPORT_YEAR_PHRASE_RE = re.compile(
    r"\b(?:"
    r"annual\s+report\s+20\d{2}(?:\s*[/\-]\s*\d{2,4})?"
    r"|integrated\s+report\s+20\d{2}(?:\s*[/\-]\s*\d{2,4})?"
    r"|financial\s+year\s+20\d{2}(?:\s*[/\-]\s*\d{2,4})?"
    r"|fy\s*20\d{2}(?:\s*[/\-]\s*\d{2,4})?"
    r"|20\d{2}\s*[/\-]\s*(?:20)?\d{2}"
    r"|(?:31(?:st)?|30(?:th)?)\s+(?:march|december)\s+20\d{2}"
    r")\b",
    re.IGNORECASE,
)

_DELIMITER_SPLIT_RE = re.compile(r"\s*(?:\||\u2022|\u00b7|\u2014|\u2013|/)\s*")

# Single-character uppercase tokens like "C", "D", "M", "L", "V" frequently appear
# as company initials or footnote markers; single "I"/"i"/"v"/"x" are valid Roman
# page labels when standalone in margins within reasonable front-matter bounds.
_MAX_ROMAN_FRONT_MATTER = 100
_MARGIN_BAND_FRACTION = 0.08
_MAX_HEADER_FOOTER_LINE_CHARS = 140


class PageLabelKind(StrEnum):
    """Classification of a resolved page label."""

    ARABIC = "ARABIC"
    ROMAN = "ROMAN"
    PREFIXED = "PREFIXED"
    UNNUMBERED = "UNNUMBERED"
    AMBIGUOUS = "AMBIGUOUS"


class PageLabelSource(StrEnum):
    """Provenance signal that established a page's label status."""

    HEADER_FOOTER = "HEADER_FOOTER"
    PDF_PAGE_LABELS = "PDF_PAGE_LABELS"
    UNNUMBERED_COVER = "UNNUMBERED_COVER"
    UNNUMBERED_PAGE = "UNNUMBERED_PAGE"
    AMBIGUOUS_CONFLICT = "AMBIGUOUS_CONFLICT"


class PageMappingIssueType(StrEnum):
    """Non-guessed page-numbering anomaly recorded during Stage 3 mapping."""

    AMBIGUOUS_PAGE_LABEL = "AMBIGUOUS_PAGE_LABEL"
    NUMBERING_DISCONTINUITY = "NUMBERING_DISCONTINUITY"


@dataclass(frozen=True, slots=True)
class PageMappingIssue:
    """Audit record when a page has conflicting labels or a numbering jump."""

    pdf_page_index: int
    issue_type: PageMappingIssueType
    details: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pdf_page_index": self.pdf_page_index,
            "issue_type": self.issue_type.value,
            "details": self.details,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PageMappingIssue:
        return cls(
            pdf_page_index=int(payload["pdf_page_index"]),
            issue_type=PageMappingIssueType(str(payload["issue_type"])),
            details=str(payload["details"]),
        )


@dataclass(frozen=True, slots=True)
class PageLabelEntry:
    """Resolved mapping between 1-based ``pdf_page_index`` and printed page label."""

    pdf_page_index: int
    printed_page_label: str | None
    display_page_label: str
    label_kind: PageLabelKind
    label_source: PageLabelSource
    numeric_value: int | None = None

    def __post_init__(self) -> None:
        if self.pdf_page_index < 1:
            raise ValueError(f"pdf_page_index must be >= 1, got {self.pdf_page_index}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "pdf_page_index": self.pdf_page_index,
            "printed_page_label": self.printed_page_label,
            "display_page_label": self.display_page_label,
            "label_kind": self.label_kind.value,
            "label_source": self.label_source.value,
            "numeric_value": self.numeric_value,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PageLabelEntry:
        raw_printed = payload.get("printed_page_label")
        raw_num = payload.get("numeric_value")
        return cls(
            pdf_page_index=int(payload["pdf_page_index"]),
            printed_page_label=str(raw_printed) if raw_printed is not None else None,
            display_page_label=str(payload["display_page_label"]),
            label_kind=PageLabelKind(str(payload["label_kind"])),
            label_source=PageLabelSource(str(payload["label_source"])),
            numeric_value=int(raw_num) if raw_num is not None else None,
        )


@dataclass(frozen=True, slots=True)
class PdfCatalogLabelSpec:
    """Decoded PDF ``/PageLabels`` catalog entry for a 1-based physical page."""

    pdf_page_index: int
    label: str | None
    kind: PageLabelKind
    numeric_value: int | None


@dataclass(frozen=True, slots=True)
class PageMarginSignals:
    """Raw top/bottom margin lines observed on one 1-based physical PDF page."""

    pdf_page_index: int
    header_lines: tuple[str, ...] = ()
    footer_lines: tuple[str, ...] = ()
    has_body_content: bool = False


@dataclass(frozen=True, slots=True)
class DocumentPageMap:
    """Complete 1-based page map for one annual report PDF."""

    page_count: int
    entries: tuple[PageLabelEntry, ...]
    issues: tuple[PageMappingIssue, ...] = ()

    def __post_init__(self) -> None:
        if self.page_count < 1:
            raise ValueError("page_count must be >= 1")
        if len(self.entries) != self.page_count:
            raise ValueError(
                f"Expected {self.page_count} PageLabelEntry items, got {len(self.entries)}"
            )

    def entry_for_pdf_page(self, pdf_page_index: int) -> PageLabelEntry:
        """Return the ``PageLabelEntry`` for 1-based ``pdf_page_index``."""
        if pdf_page_index < 1 or pdf_page_index > self.page_count:
            raise IndexError(
                f"1-based pdf_page_index {pdf_page_index} out of range 1..{self.page_count}"
            )
        return self.entries[pdf_page_index - 1]

    def printed_label_for_pdf_page(self, pdf_page_index: int) -> str | None:
        """Return the exact printed label (or ``None`` if unnumbered/ambiguous)."""
        return self.entry_for_pdf_page(pdf_page_index).printed_page_label

    def display_label_for_pdf_page(self, pdf_page_index: int) -> str:
        """Return ``printed_page_label`` when known or explicit unnumbered/ambiguous marker."""
        return self.entry_for_pdf_page(pdf_page_index).display_page_label

    def pdf_pages_for_printed_label(self, printed_page_label: str) -> tuple[int, ...]:
        """Return all 1-based ``pdf_page_index`` values matching ``printed_page_label``.

        Never guesses when multiple sections reuse a label or when a label is absent.
        """
        target = printed_page_label.strip()
        if not target:
            return ()
        exact = tuple(e.pdf_page_index for e in self.entries if e.printed_page_label == target)
        if exact:
            return exact
        # Case-insensitive fallback strictly for Roman numerals (e.g. "XII" vs "xii")
        target_low = target.lower()
        return tuple(
            e.pdf_page_index
            for e in self.entries
            if e.label_kind == PageLabelKind.ROMAN
            and e.printed_page_label is not None
            and e.printed_page_label.lower() == target_low
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_count": self.page_count,
            "entries": [e.to_dict() for e in self.entries],
            "issues": [i.to_dict() for i in self.issues],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> DocumentPageMap:
        return cls(
            page_count=int(payload["page_count"]),
            entries=tuple(PageLabelEntry.from_dict(x) for x in payload["entries"]),
            issues=tuple(PageMappingIssue.from_dict(x) for x in payload.get("issues", [])),
        )


def int_to_roman(value: int, *, lowercase: bool = True) -> str:
    """Convert positive integer ``1..3999`` to canonical Roman numeral string."""
    if value < 1 or value > 3999:
        raise ValueError(f"Roman numeral out of range 1..3999: {value}")
    pairs = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    out: list[str] = []
    rem = value
    for arabic, token in pairs:
        while rem >= arabic:
            out.append(token)
            rem -= arabic
    joined = "".join(out)
    return joined.lower() if lowercase else joined


def roman_to_int(token: str) -> int | None:
    """Parse canonical Roman numeral string to ``int`` or ``None`` if invalid."""
    cleaned = token.strip()
    if not cleaned or not _ROMAN_CANONICAL_RE.match(cleaned):
        return None
    if cleaned != cleaned.lower() and cleaned != cleaned.upper():
        # Reject mixed-case words like "Iv" or "Xi"
        return None

    upper = cleaned.upper()
    total = 0
    prev = 0
    for ch in reversed(upper):
        val = _ROMAN_VALUES.get(ch)
        if val is None:
            return None
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    if total < 1 or total > 3999:
        return None
    if int_to_roman(total, lowercase=False) != upper:
        return None
    return total


@dataclass(frozen=True, slots=True)
class _ParsedToken:
    label: str
    kind: PageLabelKind
    numeric_value: int


def _parse_candidate_token(
    raw_token: str,
    *,
    max_arabic_value: int,
    allow_single_upper_roman: bool,
) -> _ParsedToken | None:
    token = raw_token.strip()
    if not token:
        return None

    explicit_match = _EXPLICIT_PAGE_RE.match(token)
    if explicit_match is not None:
        inner = explicit_match.group(1)
        return _parse_candidate_token(
            inner,
            max_arabic_value=max_arabic_value,
            allow_single_upper_roman=True,
        )

    if token.isdigit():
        # Reject zero-padded identifiers like "0012" except single "0" (invalid page anyway)
        if len(token) > 1 and token.startswith("0"):
            return None
        val = int(token)
        if val < 1 or val > max_arabic_value:
            return None
        # Guard against bare 4-digit report years (e.g. 2023, 2024, 2025) in running headers
        if 1990 <= val <= 2099 and max_arabic_value < 1900:
            return None
        return _ParsedToken(label=str(val), kind=PageLabelKind.ARABIC, numeric_value=val)

    roman_val = roman_to_int(token)
    if roman_val is not None and roman_val <= _MAX_ROMAN_FRONT_MATTER:
        if len(token) == 1 and token.isupper() and not allow_single_upper_roman:
            # Single uppercase "C", "D", "L", "V", "X", "I" inside running headers
            # is ambiguous with initials unless explicitly prefixed or lowercase.
            if token not in {"I", "V", "X"}:
                return None
            return None
        return _ParsedToken(label=token, kind=PageLabelKind.ROMAN, numeric_value=roman_val)

    return None


def _extract_candidates_from_margin_line(
    line: str,
    *,
    max_arabic_value: int,
) -> list[_ParsedToken]:
    stripped = " ".join(line.split())
    if not stripped or len(stripped) > _MAX_HEADER_FOOTER_LINE_CHARS:
        return []

    # 1. Entire margin line is a standalone page number or "Page N"
    whole = _parse_candidate_token(
        stripped,
        max_arabic_value=max_arabic_value,
        allow_single_upper_roman=True,
    )
    if whole is not None:
        return [whole]

    # Strip report-year phrases (e.g. "Annual Report 2024/25") before edge scanning
    cleaned = _REPORT_YEAR_PHRASE_RE.sub(" ", stripped)
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return []

    whole_after_strip = _parse_candidate_token(
        cleaned,
        max_arabic_value=max_arabic_value,
        allow_single_upper_roman=False,
    )
    if whole_after_strip is not None:
        return [whole_after_strip]

    # 2. Pipe / bullet / dash delimited header/footer segments (first & last segment)
    parts = [p.strip() for p in _DELIMITER_SPLIT_RE.split(cleaned) if p.strip()]
    found: list[_ParsedToken] = []
    if len(parts) >= 2:
        for edge_part in (parts[0], parts[-1]):
            parsed = _parse_candidate_token(
                edge_part,
                max_arabic_value=max_arabic_value,
                allow_single_upper_roman=False,
            )
            if parsed is not None:
                found.append(parsed)
        if found:
            return found

    # 3. Leading or trailing corner number separated from alphabetic running title
    #    e.g. "114 Commercial Bank of Ceylon PLC" or "ACL Cables PLC 87"
    words = cleaned.split(" ")
    if len(words) >= 2:
        has_alpha_title = any(any(ch.isalpha() for ch in w) and len(w) >= 3 for w in words)
        if has_alpha_title:
            first_tok = _parse_candidate_token(
                words[0],
                max_arabic_value=max_arabic_value,
                allow_single_upper_roman=False,
            )
            last_tok = _parse_candidate_token(
                words[-1],
                max_arabic_value=max_arabic_value,
                allow_single_upper_roman=False,
            )
            if first_tok is not None:
                found.append(first_tok)
            if last_tok is not None and (first_tok is None or last_tok.label != first_tok.label):
                found.append(last_tok)

    return found


def _decode_pdf_name_or_str(raw: Any) -> str:
    resolved = resolve1(raw)
    if resolved is None:
        return ""
    if isinstance(resolved, bytes):
        return resolved.decode("utf-8", errors="ignore")
    name_attr = getattr(resolved, "name", None)
    if isinstance(name_attr, str):
        return name_attr
    return str(resolved)


def _extract_number_tree_nums(node: Any) -> list[tuple[int, dict[str, Any]]]:
    resolved = resolve1(node)
    if not isinstance(resolved, dict):
        return []
    out: list[tuple[int, dict[str, Any]]] = []
    raw_nums = resolve1(resolved.get("Nums"))
    if isinstance(raw_nums, list):
        idx = 0
        while idx + 1 < len(raw_nums):
            key_obj = resolve1(raw_nums[idx])
            val_obj = resolve1(raw_nums[idx + 1])
            if isinstance(key_obj, int) and isinstance(val_obj, dict):
                out.append((key_obj, val_obj))
            idx += 2
    raw_kids = resolve1(resolved.get("Kids"))
    if isinstance(raw_kids, list):
        for kid in raw_kids:
            out.extend(_extract_number_tree_nums(kid))
    return out


def read_pdf_catalog_page_labels(
    catalog: dict[str, Any],
    page_count: int,
) -> tuple[tuple[PdfCatalogLabelSpec, ...], bool]:
    """Decode ISO 32000-1 ``/PageLabels`` catalog tree if present.

    Returns ``(specs, is_structured)`` where ``is_structured`` is ``False`` when
    ``/PageLabels`` is absent or is merely a trivial ``1..page_count`` default.
    """
    raw_page_labels = catalog.get("PageLabels")
    if raw_page_labels is None:
        return (), False

    ranges = sorted(_extract_number_tree_nums(raw_page_labels), key=lambda item: item[0])
    if not ranges:
        return (), False

    # Detect trivial single-range [0 << /S /D /St 1 >>] auto-emitted by PDF writers
    if len(ranges) == 1:
        start_zero, rdict = ranges[0]
        style = _decode_pdf_name_or_str(rdict.get("S"))
        prefix = _decode_pdf_name_or_str(rdict.get("P"))
        start_num_raw = resolve1(rdict.get("St"))
        start_num = int(start_num_raw) if isinstance(start_num_raw, int) else 1
        if start_zero == 0 and style == "D" and not prefix and start_num == 1:
            return (), False

    specs: list[PdfCatalogLabelSpec] = []
    range_pos = 0
    for zero_page in range(page_count):
        while range_pos + 1 < len(ranges) and ranges[range_pos + 1][0] <= zero_page:
            range_pos += 1
        range_start_zero, rdict = ranges[range_pos]
        if zero_page < range_start_zero:
            specs.append(
                PdfCatalogLabelSpec(
                    pdf_page_index=zero_page + 1,
                    label=None,
                    kind=PageLabelKind.UNNUMBERED,
                    numeric_value=None,
                )
            )
            continue

        style = _decode_pdf_name_or_str(rdict.get("S"))
        prefix = _decode_pdf_name_or_str(rdict.get("P")).strip()
        start_raw = resolve1(rdict.get("St"))
        start_val = int(start_raw) if isinstance(start_raw, int) and start_raw >= 1 else 1
        seq_val = start_val + (zero_page - range_start_zero)

        if style == "D":
            label_str = f"{prefix}{seq_val}"
            kind = PageLabelKind.PREFIXED if prefix else PageLabelKind.ARABIC
            specs.append(
                PdfCatalogLabelSpec(
                    pdf_page_index=zero_page + 1,
                    label=label_str,
                    kind=kind,
                    numeric_value=None if prefix else seq_val,
                )
            )
        elif style in {"r", "R"}:
            roman = int_to_roman(seq_val, lowercase=(style == "r"))
            label_str = f"{prefix}{roman}"
            kind = PageLabelKind.PREFIXED if prefix else PageLabelKind.ROMAN
            specs.append(
                PdfCatalogLabelSpec(
                    pdf_page_index=zero_page + 1,
                    label=label_str,
                    kind=kind,
                    numeric_value=None if prefix else seq_val,
                )
            )
        else:
            # Style omitted (e.g. unnumbered cover or prefix-only label)
            if not prefix or prefix.lower() in {"cover", "unnumbered", "-"}:
                specs.append(
                    PdfCatalogLabelSpec(
                        pdf_page_index=zero_page + 1,
                        label=None,
                        kind=PageLabelKind.UNNUMBERED,
                        numeric_value=None,
                    )
                )
            else:
                specs.append(
                    PdfCatalogLabelSpec(
                        pdf_page_index=zero_page + 1,
                        label=prefix,
                        kind=PageLabelKind.PREFIXED,
                        numeric_value=None,
                    )
                )

    return tuple(specs), True


def build_page_map_from_signals(
    margin_signals: Sequence[PageMarginSignals],
    *,
    catalog_specs: Sequence[PdfCatalogLabelSpec] = (),
    catalog_is_structured: bool = False,
) -> DocumentPageMap:
    """Resolve 1-based ``DocumentPageMap`` deterministically from page signals.

    Pure function suitable for both live PDFs and deterministic unit testing.
    Never guesses missing or conflicting labels.
    """
    page_count = len(margin_signals)
    if page_count < 1:
        raise ValueError("margin_signals must contain at least 1 page.")

    max_arabic = max(page_count + 100, 999)
    catalog_by_idx = (
        {spec.pdf_page_index: spec for spec in catalog_specs} if catalog_is_structured else {}
    )

    entries: list[PageLabelEntry] = []
    issues: list[PageMappingIssue] = []

    for expected_idx, sig in enumerate(margin_signals, start=1):
        if sig.pdf_page_index != expected_idx:
            raise ValueError(
                f"margin_signals must be contiguous 1..{page_count}; "
                f"expected {expected_idx}, got {sig.pdf_page_index}"
            )

        candidates: list[_ParsedToken] = []
        outer_margin_lines: list[str] = []
        if sig.header_lines:
            outer_margin_lines.append(sig.header_lines[0])
        if sig.footer_lines:
            outer_margin_lines.append(sig.footer_lines[-1])
        for line in outer_margin_lines:
            candidates.extend(
                _extract_candidates_from_margin_line(line, max_arabic_value=max_arabic)
            )

        # Deduplicate identical tokens (e.g. same page number repeated in header & footer)
        unique_by_key: dict[tuple[PageLabelKind, str], _ParsedToken] = {}
        for cand in candidates:
            key = (
                cand.kind,
                cand.label.lower() if cand.kind == PageLabelKind.ROMAN else cand.label,
            )
            unique_by_key.setdefault(key, cand)

        distinct = list(unique_by_key.values())

        if len(distinct) > 1:
            conflict_labels = ", ".join(repr(c.label) for c in distinct)
            issues.append(
                PageMappingIssue(
                    pdf_page_index=expected_idx,
                    issue_type=PageMappingIssueType.AMBIGUOUS_PAGE_LABEL,
                    details=(
                        f"Physical PDF page {expected_idx} contains conflicting printed "
                        f"page label candidates ({conflict_labels}); left unmapped "
                        "(None) rather than guessing."
                    ),
                )
            )
            entries.append(
                PageLabelEntry(
                    pdf_page_index=expected_idx,
                    printed_page_label=None,
                    display_page_label="Ambiguous",
                    label_kind=PageLabelKind.AMBIGUOUS,
                    label_source=PageLabelSource.AMBIGUOUS_CONFLICT,
                    numeric_value=None,
                )
            )
            continue

        if len(distinct) == 1:
            chosen = distinct[0]
            entries.append(
                PageLabelEntry(
                    pdf_page_index=expected_idx,
                    printed_page_label=chosen.label,
                    display_page_label=chosen.label,
                    label_kind=chosen.kind,
                    label_source=PageLabelSource.HEADER_FOOTER,
                    numeric_value=chosen.numeric_value,
                )
            )
            continue

        # Zero margin candidates: consult structured PDF /PageLabels if available
        cat_spec = catalog_by_idx.get(expected_idx)
        if cat_spec is not None and cat_spec.label is not None:
            entries.append(
                PageLabelEntry(
                    pdf_page_index=expected_idx,
                    printed_page_label=cat_spec.label,
                    display_page_label=cat_spec.label,
                    label_kind=cat_spec.kind,
                    label_source=PageLabelSource.PDF_PAGE_LABELS,
                    numeric_value=cat_spec.numeric_value,
                )
            )
            continue

        is_cover = expected_idx == 1
        entries.append(
            PageLabelEntry(
                pdf_page_index=expected_idx,
                printed_page_label=None,
                display_page_label="Unnumbered — Cover" if is_cover else "Unnumbered",
                label_kind=PageLabelKind.UNNUMBERED,
                label_source=(
                    PageLabelSource.UNNUMBERED_COVER
                    if is_cover
                    else PageLabelSource.UNNUMBERED_PAGE
                ),
                numeric_value=None,
            )
        )

    # Audit numbering continuity across consecutive numbered pages (without altering labels)
    issues.extend(_detect_numbering_discontinuities(entries))

    return DocumentPageMap(
        page_count=page_count,
        entries=tuple(entries),
        issues=tuple(issues),
    )


def _detect_numbering_discontinuities(
    entries: Sequence[PageLabelEntry],
) -> list[PageMappingIssue]:
    issues: list[PageMappingIssue] = []
    prev_numbered: PageLabelEntry | None = None

    for entry in entries:
        if entry.numeric_value is None or entry.label_kind not in {
            PageLabelKind.ARABIC,
            PageLabelKind.ROMAN,
        }:
            continue

        if prev_numbered is not None and prev_numbered.numeric_value is not None:
            same_kind = entry.label_kind == prev_numbered.label_kind
            if same_kind:
                physical_delta = entry.pdf_page_index - prev_numbered.pdf_page_index
                printed_delta = entry.numeric_value - prev_numbered.numeric_value
                # Valid continuations:
                #   * Adjacent pages advance by +1 (printed_delta == 1)
                #   * Intervening unnumbered divider pages either advance pagination
                #     1-for-1 (printed_delta == physical_delta) or pause pagination
                #     (printed_delta == 1).
                valid_deltas = {1, physical_delta}
                if printed_delta not in valid_deltas:
                    issues.append(
                        PageMappingIssue(
                            pdf_page_index=entry.pdf_page_index,
                            issue_type=PageMappingIssueType.NUMBERING_DISCONTINUITY,
                            details=(
                                f"Printed {entry.label_kind.value} page numbering jumped "
                                f"from {prev_numbered.printed_page_label!r} (PDF page "
                                f"{prev_numbered.pdf_page_index}) to "
                                f"{entry.printed_page_label!r} (PDF page "
                                f"{entry.pdf_page_index})."
                            ),
                        )
                    )
            else:
                # Roman -> Arabic section transition is standard in CSE reports;
                # Arabic -> Roman transition mid-report or unexpected start is flagged
                # if Arabic returns to Roman.
                if (
                    prev_numbered.label_kind == PageLabelKind.ARABIC
                    and entry.label_kind == PageLabelKind.ROMAN
                ):
                    issues.append(
                        PageMappingIssue(
                            pdf_page_index=entry.pdf_page_index,
                            issue_type=PageMappingIssueType.NUMBERING_DISCONTINUITY,
                            details=(
                                f"Unexpected transition from ARABIC page "
                                f"{prev_numbered.printed_page_label!r} (PDF page "
                                f"{prev_numbered.pdf_page_index}) back to ROMAN page "
                                f"{entry.printed_page_label!r} (PDF page "
                                f"{entry.pdf_page_index})."
                            ),
                        )
                    )

        prev_numbered = entry

    return issues


def _group_words_into_lines(words: list[dict[str, Any]], tolerance: float = 3.5) -> list[str]:
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (float(w["top"]), float(w["x0"])))
    lines: list[list[dict[str, Any]]] = []
    current_group: list[dict[str, Any]] = [sorted_words[0]]
    current_top = float(sorted_words[0]["top"])

    for word in sorted_words[1:]:
        w_top = float(word["top"])
        if abs(w_top - current_top) <= tolerance:
            current_group.append(word)
        else:
            lines.append(sorted(current_group, key=lambda w: float(w["x0"])))
            current_group = [word]
            current_top = w_top
    lines.append(sorted(current_group, key=lambda w: float(w["x0"])))

    return [" ".join(str(w["text"]) for w in grp).strip() for grp in lines if grp]


def map_pdf_page_labels(
    pdf_path: Path,
    *,
    page_range: tuple[int, int] | None = None,
) -> DocumentPageMap:
    """Extract 1-based physical-to-printed page map sequentially from ``pdf_path``.

    Flushes every ``pdfplumber`` page cache immediately after reading its margins
    to keep MacBook Air M3 memory flat across 500+ page reports.
    """
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    with pdfplumber.open(str(pdf_path)) as pdf:
        total_pages = len(pdf.pages)
        if total_pages < 1:
            raise ValueError(f"PDF contains 0 pages: {pdf_path}")

        start_idx = 1
        end_idx = total_pages
        if page_range is not None:
            start_idx, end_idx = page_range
            if start_idx < 1 or end_idx < start_idx or end_idx > total_pages:
                raise ValueError(
                    f"Invalid 1-based page_range={page_range} for {total_pages}-page PDF."
                )

        catalog = getattr(pdf.doc, "catalog", {}) or {}
        cat_specs, cat_is_structured = read_pdf_catalog_page_labels(catalog, total_pages)

        signals: list[PageMarginSignals] = []
        for idx in range(1, total_pages + 1):
            if idx < start_idx or idx > end_idx:
                signals.append(PageMarginSignals(pdf_page_index=idx))
                continue

            page = pdf.pages[idx - 1]
            try:
                height = float(page.height or 792.0)
                header_cutoff = height * _MARGIN_BAND_FRACTION
                footer_cutoff = height * (1.0 - _MARGIN_BAND_FRACTION)

                words = page.extract_words(keep_blank_chars=False)
                header_words = [w for w in words if float(w["top"]) <= header_cutoff]
                footer_words = [w for w in words if float(w["bottom"]) >= footer_cutoff]
                body_words = [
                    w
                    for w in words
                    if float(w["top"]) > header_cutoff and float(w["bottom"]) < footer_cutoff
                ]

                signals.append(
                    PageMarginSignals(
                        pdf_page_index=idx,
                        header_lines=tuple(_group_words_into_lines(header_words)),
                        footer_lines=tuple(_group_words_into_lines(footer_words)),
                        has_body_content=bool(body_words),
                    )
                )
            finally:
                page.flush_cache()

    return build_page_map_from_signals(
        signals,
        catalog_specs=cat_specs,
        catalog_is_structured=cat_is_structured,
    )
