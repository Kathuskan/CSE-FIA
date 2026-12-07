"""Stage 4 financial-table confidence scorer and ``pdfplumber`` surgical fallback.

Implements ``ADR-003`` and ``DI-008``:
  * Evaluates structural confidence (exact ``Decimal``, ``0.0000``..``1.0000``)
    for every extracted table without modifying, inferring, or repairing any
    cell values.
  * Invokes ``pdfplumber`` selectively on pages whose Docling tables fall below
    the confidence threshold or on financial-statement pages where Docling
    missed a vector table grid.
  * Flags unreadable or structurally ambiguous tables so Stage 4 logs an
    ``OPEN`` ``INGESTION_EXCEPTION`` rather than silently guessing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pdfplumber

from cse_fia.db.enums import ExtractionMethod
from cse_fia_ingestion.page_mapper import DocumentPageMap

DEFAULT_TABLE_FALLBACK_THRESHOLD = Decimal("0.7500")
DEFAULT_MIN_ACCEPTABLE_CONFIDENCE = Decimal("0.5500")
_CONF_QUANT = Decimal("0.0001")

_FINANCIAL_STATEMENT_RE = re.compile(
    r"\b(?:"
    r"statement\s+of\s+profit\s+or\s+loss"
    r"|income\s+statement"
    r"|statement\s+of\s+comprehensive\s+income"
    r"|statement\s+of\s+financial\s+position"
    r"|balance\s+sheet"
    r"|statement\s+of\s+cash\s+flows?"
    r"|statement\s+of\s+changes\s+in\s+equity"
    r"|financial\s+highlights"
    r"|ten\s+year\s+summary"
    r"|decade\s+at\s+a\s+glance"
    r"|investor\s+information"
    r"|share\s+information"
    r")\b",
    re.IGNORECASE,
)

_FINANCIAL_UNIT_RE = re.compile(
    r"(?:rs\.?\s*'?\s*000|lkr\s*'?\s*000|rs\.?\s*mn|lkr\s*mn|rupees\s+in\s+(?:thousands|millions))",
    re.IGNORECASE,
)

# Matches single accounting figure cell e.g. "12,345", "(1,250.50)", "-4.12%", "14.5"
_NUMERIC_CELL_RE = re.compile(
    r"^\(?-?\d{1,3}(?:,\d{3})*(?:\.\d+)?\)?%?$"
    r"|^\(?-?\d+(?:\.\d+)?\)?%?$"
)

# Matches quantitative range cells in note schedules e.g. "25 - 40", "8.5% - 11.0%"
_NUMERIC_RANGE_CELL_RE = re.compile(r"^\d+(?:\.\d+)?%?\s*[\-\u2013\u2014]\s*\d+(?:\.\d+)?%?$")

# Matches standalone 4-digit calendar year header cells e.g. "2024", "2025"
_YEAR_ONLY_CELL_RE = re.compile(r"^(?:19|20)\d{2}$")

# Detects multiple separate numbers jammed into one collapsed cell e.g. "12,450 11,320 9,800"
_COLLAPSED_MULTI_NUM_RE = re.compile(
    r"\(?-?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?\s+\(?-?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?"
)

# Uppercase fragment ending in a stray 1-char shard e.g. "OF F", "INVESTMENT IN S", "O"
_UPPER_TRAILING_SHARD_RE = re.compile(r"^(?:[A-Z][A-Z\s]*\s)?[A-Z]$")


@dataclass(frozen=True, slots=True)
class RawExtractedTable:
    """Raw 2D cell grid produced by Docling or ``pdfplumber`` (as-printed strings)."""

    pdf_page_index: int
    table_index_on_page: int
    title: str | None
    rows: tuple[tuple[str, ...], ...]
    extraction_method: ExtractionMethod


@dataclass(frozen=True, slots=True)
class TableScoreBreakdown:
    """Deterministic structural confidence breakdown (exact ``Decimal``)."""

    confidence: Decimal
    num_rows: int
    num_cols: int
    non_empty_ratio: Decimal
    numeric_cell_count: int
    collapsed_cell_count: int
    has_replacement_chars: bool
    is_financial_candidate: bool
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedTableArtifact:
    """Final Stage 4 table record preserving page provenance, method, and confidence."""

    table_id: str
    pdf_page_index: int
    printed_page_label: str | None
    display_page_label: str
    table_index_on_page: int
    title: str | None
    extraction_method: str
    confidence: Decimal
    is_financial_candidate: bool
    fallback_triggered: bool
    fallback_reason: str | None
    is_ambiguous: bool
    issues: tuple[str, ...]
    num_rows: int
    num_cols: int
    rows: tuple[tuple[str, ...], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "table_id": self.table_id,
            "pdf_page_index": self.pdf_page_index,
            "printed_page_label": self.printed_page_label,
            "display_page_label": self.display_page_label,
            "table_index_on_page": self.table_index_on_page,
            "title": self.title,
            "extraction_method": self.extraction_method,
            "confidence": str(self.confidence),
            "is_financial_candidate": self.is_financial_candidate,
            "fallback_triggered": self.fallback_triggered,
            "fallback_reason": self.fallback_reason,
            "is_ambiguous": self.is_ambiguous,
            "issues": list(self.issues),
            "num_rows": self.num_rows,
            "num_cols": self.num_cols,
            "rows": [list(r) for r in self.rows],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ResolvedTableArtifact:
        raw_printed = payload.get("printed_page_label")
        raw_title = payload.get("title")
        raw_fb_reason = payload.get("fallback_reason")
        return cls(
            table_id=str(payload["table_id"]),
            pdf_page_index=int(payload["pdf_page_index"]),
            printed_page_label=str(raw_printed) if raw_printed is not None else None,
            display_page_label=str(payload["display_page_label"]),
            table_index_on_page=int(payload["table_index_on_page"]),
            title=str(raw_title) if raw_title is not None else None,
            extraction_method=str(payload["extraction_method"]),
            confidence=Decimal(str(payload["confidence"])),
            is_financial_candidate=bool(payload["is_financial_candidate"]),
            fallback_triggered=bool(payload["fallback_triggered"]),
            fallback_reason=str(raw_fb_reason) if raw_fb_reason is not None else None,
            is_ambiguous=bool(payload["is_ambiguous"]),
            issues=tuple(str(x) for x in payload.get("issues", [])),
            num_rows=int(payload["num_rows"]),
            num_cols=int(payload["num_cols"]),
            rows=tuple(tuple(str(c) for c in row) for row in payload["rows"]),
        )


def is_financial_statement_page(page_text: str) -> bool:
    """Return ``True`` when page prose indicates a financial statement or summary table."""
    if not page_text:
        return False
    return bool(_FINANCIAL_STATEMENT_RE.search(page_text))


def _is_adjacent_word_split(left: str, right: str) -> bool:
    """Return ``True`` when two adjacent cells split a word or prose clause across a gutter."""
    if not left or not right:
        return False
    if left[-1].isalpha() and right[0].islower():
        return True
    if (
        left[-1].isalpha()
        and len(right) >= 2
        and right[0] in {",", ";", "."}
        and (right[1] == " " or right[1].isalpha())
    ):
        return True
    return bool(_UPPER_TRAILING_SHARD_RE.match(left) and right[0].isupper())


def _count_word_split_signals(rows: Sequence[Sequence[str]]) -> tuple[int, int]:
    """Return ``(split_pair_count, rows_with_splits)`` across adjacent columns."""
    pair_count = 0
    split_rows = 0
    for row in rows:
        row_splits = 0
        for col_idx in range(len(row) - 1):
            left = " ".join(row[col_idx].split())
            right = " ".join(row[col_idx + 1].split())
            if _is_adjacent_word_split(left, right):
                pair_count += 1
                row_splits += 1
        if row_splits > 0:
            split_rows += 1
    return pair_count, split_rows


def _is_multi_column_prose_grid(
    rows: Sequence[Sequence[str]],
    *,
    non_empty_cells: int,
    numeric_cells: int,
) -> bool:
    """Detect multi-column narrative prose falsely sliced into a table grid."""
    num_rows = len(rows)
    num_cols = max((len(r) for r in rows), default=0)
    if num_rows < 4 or num_cols < 2 or non_empty_cells == 0:
        return False

    # Genuine financial/schedule tables carry meaningful numeric density
    if Decimal(numeric_cells) / Decimal(non_empty_cells) >= Decimal("0.12"):
        return False

    prose_cols = 0
    for col_idx in range(num_cols):
        col_non_empty = 0
        col_prose_cells = 0
        for row in rows:
            cell = " ".join(row[col_idx].split()) if col_idx < len(row) else ""
            if not cell:
                continue
            col_non_empty += 1
            words = cell.split(" ")
            alpha_words = sum(1 for w in words if any(ch.isalpha() for ch in w))
            has_lower = any(ch.islower() for ch in cell)
            if has_lower and (alpha_words >= 4 or (alpha_words >= 3 and len(cell) >= 22)):
                col_prose_cells += 1
        if col_non_empty >= 3 and col_prose_cells * 5 >= col_non_empty * 2:
            prose_cols += 1

    return prose_cols >= 2


def _is_header_only_stub(
    rows: Sequence[Sequence[str]],
    *,
    numeric_cells: int,
    non_year_numeric_cells: int,
) -> bool:
    """Return ``True`` for 2-3 row ruled header boxes lacking data rows."""
    if len(rows) < 2 or len(rows) > 3:
        return False
    return numeric_cells == 0 or non_year_numeric_cells == 0


def _count_labeled_rows(rows: Sequence[Sequence[str]]) -> int:
    """Count rows containing at least one alphabetic descriptor cell."""
    labeled = 0
    for row in rows:
        has_label = False
        for raw_cell in row:
            cell = " ".join(raw_cell.split())
            if not cell or _NUMERIC_CELL_RE.match(cell) or _NUMERIC_RANGE_CELL_RE.match(cell):
                continue
            if _FINANCIAL_UNIT_RE.fullmatch(cell):
                continue
            if any(ch.isalpha() for ch in cell):
                has_label = True
                break
        if has_label:
            labeled += 1
    return labeled


def score_table_structure(
    rows: Sequence[Sequence[str]],
    *,
    page_text: str = "",
    title: str | None = None,
    is_text_alignment_grid: bool = False,
) -> TableScoreBreakdown:
    """Compute deterministic ``Decimal`` structural confidence without altering cells."""
    combined_context = f"{title or ''}\n{page_text}"
    fin_candidate = is_financial_statement_page(combined_context)

    num_rows = len(rows)
    num_cols = max((len(r) for r in rows), default=0)
    issues: list[str] = []

    if num_rows == 0 or num_cols == 0:
        return TableScoreBreakdown(
            confidence=Decimal("0.0000"),
            num_rows=num_rows,
            num_cols=num_cols,
            non_empty_ratio=Decimal("0.0000"),
            numeric_cell_count=0,
            collapsed_cell_count=0,
            has_replacement_chars=False,
            is_financial_candidate=fin_candidate,
            issues=("EMPTY_TABLE_GRID",),
        )

    total_cells = num_rows * num_cols
    non_empty_cells = 0
    numeric_cells = 0
    non_year_numeric_cells = 0
    collapsed_cells = 0
    has_replacement = False

    for row in rows:
        for raw_cell in row:
            cell = " ".join(raw_cell.split())
            if not cell:
                continue
            non_empty_cells += 1
            if "\ufffd" in cell:
                has_replacement = True
            if _NUMERIC_CELL_RE.match(cell) or _NUMERIC_RANGE_CELL_RE.match(cell):
                numeric_cells += 1
                if not _YEAR_ONLY_CELL_RE.match(cell):
                    non_year_numeric_cells += 1
            elif _COLLAPSED_MULTI_NUM_RE.search(cell):
                collapsed_cells += 1

    non_empty_ratio = (Decimal(non_empty_cells) / Decimal(total_cells)).quantize(
        _CONF_QUANT, rounding=ROUND_HALF_UP
    )

    score = Decimal("1.0000")

    if num_rows < 2:
        score -= Decimal("0.5500")
        issues.append("SINGLE_ROW_TABLE")

    if num_cols < 2:
        score -= Decimal("0.6000")
        issues.append("SINGLE_COLUMN_COLLAPSED_GRID")

    if non_empty_ratio < Decimal("0.2000"):
        score -= Decimal("0.3500")
        issues.append(f"SPARSE_GRID_FILL({non_empty_ratio})")
    elif non_empty_ratio < Decimal("0.3500"):
        score -= Decimal("0.1500")

    if collapsed_cells > 0:
        penalty = min(Decimal("0.4500"), Decimal("0.1500") * Decimal(collapsed_cells))
        score -= penalty
        issues.append(f"COLLAPSED_NUMERIC_COLUMNS({collapsed_cells})")

    if has_replacement:
        score -= Decimal("0.3000")
        issues.append("UNICODE_REPLACEMENT_GARBLED_TEXT")

    if fin_candidate and num_rows >= 3 and numeric_cells == 0:
        score -= Decimal("0.3500")
        issues.append("FINANCIAL_TABLE_ZERO_NUMERIC_CELLS")

    if fin_candidate and _is_header_only_stub(
        rows,
        numeric_cells=numeric_cells,
        non_year_numeric_cells=non_year_numeric_cells,
    ):
        score -= Decimal("0.5000")
        issues.append("HEADER_ONLY_TABLE_STUB")

    split_pairs, split_rows = _count_word_split_signals(rows)
    if num_cols >= 3 and split_pairs >= 5 and split_rows >= 3:
        score -= Decimal("0.6500")
        issues.append(f"WORD_SLICED_TEXT_COLUMNS({split_pairs})")

    if is_text_alignment_grid and _is_multi_column_prose_grid(
        rows,
        non_empty_cells=non_empty_cells,
        numeric_cells=numeric_cells,
    ):
        score -= Decimal("0.6500")
        issues.append("NARRATIVE_PROSE_PSEUDO_TABLE")

    clamped = min(Decimal("1.0000"), max(Decimal("0.0000"), score)).quantize(
        _CONF_QUANT, rounding=ROUND_HALF_UP
    )

    return TableScoreBreakdown(
        confidence=clamped,
        num_rows=num_rows,
        num_cols=num_cols,
        non_empty_ratio=non_empty_ratio,
        numeric_cell_count=numeric_cells,
        collapsed_cell_count=collapsed_cells,
        has_replacement_chars=has_replacement,
        is_financial_candidate=fin_candidate,
        issues=tuple(issues),
    )


def _normalize_raw_grid(raw_table: Sequence[Sequence[str | None]]) -> tuple[tuple[str, ...], ...]:
    """Preserve exact printed strings (whitespace-trimmed only; zero value alteration)."""
    cleaned_rows: list[tuple[str, ...]] = []
    max_width = max((len(r) for r in raw_table), default=0)
    if max_width == 0:
        return ()

    for row in raw_table:
        padded = [" ".join(str(cell).split()) if cell is not None else "" for cell in row]
        if len(padded) < max_width:
            padded.extend([""] * (max_width - len(padded)))
        if any(padded):
            cleaned_rows.append(tuple(padded))

    return tuple(cleaned_rows)


def _has_prose_or_slicing_issue(score: TableScoreBreakdown) -> bool:
    return any(
        iss == "NARRATIVE_PROSE_PSEUDO_TABLE" or iss.startswith("WORD_SLICED_TEXT_COLUMNS(")
        for iss in score.issues
    )


def _is_viable_fallback_replacement(
    doc_tbl: RawExtractedTable,
    doc_score: TableScoreBreakdown,
    fb_tbl: RawExtractedTable,
    fb_score: TableScoreBreakdown,
) -> bool:
    """Return ``True`` only when ``fb_tbl`` improves structure without truncating data."""
    if fb_score.confidence <= doc_score.confidence:
        return False
    if _has_prose_or_slicing_issue(fb_score) or "HEADER_ONLY_TABLE_STUB" in fb_score.issues:
        return False
    if fb_score.collapsed_cell_count > doc_score.collapsed_cell_count:
        return False

    # Prevent replacing a multi-row financial table with a 2-row header box or stub
    if doc_score.num_rows >= 4:
        if fb_score.num_rows * 4 < doc_score.num_rows * 3:
            return False
    elif fb_score.num_rows < doc_score.num_rows:
        return False

    # When Docling already separated >= 2 columns, do not drop comparative columns or numbers
    if doc_score.num_cols >= 2:
        if fb_score.num_cols < doc_score.num_cols - 1:
            return False
        if (
            fb_score.num_cols < doc_score.num_cols
            and fb_score.numeric_cell_count < doc_score.numeric_cell_count
        ):
            return False
        if (
            doc_score.numeric_cell_count >= 4
            and fb_score.numeric_cell_count * 4 < doc_score.numeric_cell_count * 3
        ):
            return False
    elif fb_score.num_cols < 2:
        return False

    # Preserve alphabetic line-item label coverage (reject label-less numeric sub-boxes)
    doc_labeled_rows = _count_labeled_rows(doc_tbl.rows)
    if doc_labeled_rows >= 3:
        fb_labeled_rows = _count_labeled_rows(fb_tbl.rows)
        if fb_labeled_rows * 2 < doc_labeled_rows:
            return False

    return True


def extract_page_tables_with_pdfplumber(
    pdf_path: Path,
    pdf_page_index: int,
) -> tuple[RawExtractedTable, ...]:
    """Surgically extract tables from a single 1-based page via ``pdfplumber``."""
    if pdf_page_index < 1:
        raise ValueError(f"pdf_page_index must be >= 1, got {pdf_page_index}")

    with pdfplumber.open(str(pdf_path)) as pdf:
        if pdf_page_index > len(pdf.pages):
            raise IndexError(
                f"pdf_page_index {pdf_page_index} exceeds PDF page count {len(pdf.pages)}"
            )
        page = pdf.pages[pdf_page_index - 1]
        try:
            # 1. Ruled vector-line extraction first (filtering header-only stubs)
            line_tables = page.extract_tables(
                table_settings={
                    "vertical_strategy": "lines",
                    "horizontal_strategy": "lines",
                    "snap_tolerance": 3,
                }
            )
            candidates: list[tuple[tuple[str, ...], ...]] = []
            for raw in line_tables or []:
                grid = _normalize_raw_grid(raw)
                if len(grid) < 2 or len(grid[0]) < 2:
                    continue
                grid_score = score_table_structure(grid, page_text="Statement of Profit or Loss")
                if "HEADER_ONLY_TABLE_STUB" in grid_score.issues or _has_prose_or_slicing_issue(
                    grid_score
                ):
                    continue
                candidates.append(grid)

            # 2. Coordinate text-alignment strategy for borderless CSE financial statements
            #    (also attempted when ruled lines captured no complete multi-row body grid,
            #    while rejecting word-sliced or narrative-prose pseudo-tables).
            has_labeled_line_grid = any(_count_labeled_rows(g) >= 2 for g in candidates)
            if not candidates or not has_labeled_line_grid:
                text_tables = page.extract_tables(
                    table_settings={
                        "vertical_strategy": "text",
                        "horizontal_strategy": "text",
                        "snap_y_tolerance": 4,
                        "intersection_x_tolerance": 8,
                    }
                )
                for raw in text_tables or []:
                    grid = _normalize_raw_grid(raw)
                    if len(grid) < 2 or len(grid[0]) < 2:
                        continue
                    grid_score = score_table_structure(
                        grid,
                        page_text="Statement of Profit or Loss",
                        is_text_alignment_grid=True,
                    )
                    if "HEADER_ONLY_TABLE_STUB" in grid_score.issues or _has_prose_or_slicing_issue(
                        grid_score
                    ):
                        continue
                    candidates.append(grid)

            return tuple(
                RawExtractedTable(
                    pdf_page_index=pdf_page_index,
                    table_index_on_page=idx,
                    title=None,
                    rows=grid,
                    extraction_method=ExtractionMethod.PDFPLUMBER,
                )
                for idx, grid in enumerate(candidates, start=1)
            )
        finally:
            page.flush_cache()


def resolve_document_tables(
    pdf_path: Path,
    *,
    report_id: str,
    page_map: DocumentPageMap,
    page_prose_by_index: dict[int, str],
    docling_tables: Sequence[RawExtractedTable],
    fallback_threshold: Decimal = DEFAULT_TABLE_FALLBACK_THRESHOLD,
    min_acceptable_confidence: Decimal = DEFAULT_MIN_ACCEPTABLE_CONFIDENCE,
    pdfplumber_extractor: Callable[[Path, int], tuple[RawExtractedTable, ...]] | None = None,
    deadline_check: Callable[[], None] | None = None,
) -> tuple[tuple[ResolvedTableArtifact, ...], tuple[tuple[int, str], ...]]:
    """Score Docling tables, apply targeted ``pdfplumber`` fallback, and flag ambiguities.

    Returns ``(resolved_tables, table_exception_records)`` where each exception tuple
    is ``(pdf_page_index, details)``.
    """
    plumber_fn = (
        pdfplumber_extractor
        if pdfplumber_extractor is not None
        else extract_page_tables_with_pdfplumber
    )

    docling_by_page: dict[int, list[RawExtractedTable]] = {}
    for tbl in docling_tables:
        docling_by_page.setdefault(tbl.pdf_page_index, []).append(tbl)

    candidate_pages = sorted(
        set(docling_by_page.keys())
        | {
            idx
            for idx, txt in page_prose_by_index.items()
            if is_financial_statement_page(txt) and bool(_FINANCIAL_UNIT_RE.search(txt))
        }
    )

    resolved_all: list[ResolvedTableArtifact] = []
    exceptions: list[tuple[int, str]] = []

    for page_idx in candidate_pages:
        if deadline_check is not None:
            deadline_check()

        entry = page_map.entry_for_pdf_page(page_idx)
        page_text = page_prose_by_index.get(page_idx, "")
        page_docling = docling_by_page.get(page_idx, [])

        # Case A: Financial statement page with unit markers where Docling found 0 tables
        if not page_docling:
            try:
                fb_tables = plumber_fn(pdf_path, page_idx)
            except Exception as exc:
                exceptions.append(
                    (
                        page_idx,
                        f"[TABLE_FALLBACK_ERROR] Page {page_idx} (printed "
                        f"{entry.display_page_label!r}): Docling extracted 0 tables on "
                        f"financial-statement page and pdfplumber fallback failed: {exc}",
                    )
                )
                continue

            if not fb_tables:
                continue

            for fb_tbl in fb_tables:
                fb_score = score_table_structure(
                    fb_tbl.rows, page_text=page_text, title=fb_tbl.title
                )
                if "HEADER_ONLY_TABLE_STUB" in fb_score.issues or _has_prose_or_slicing_issue(
                    fb_score
                ):
                    continue
                is_ambig = fb_score.confidence < min_acceptable_confidence
                tbl_id = f"TBL_{report_id}_P{page_idx:04d}_{fb_tbl.table_index_on_page:02d}"
                resolved_all.append(
                    ResolvedTableArtifact(
                        table_id=tbl_id,
                        pdf_page_index=page_idx,
                        printed_page_label=entry.printed_page_label,
                        display_page_label=entry.display_page_label,
                        table_index_on_page=fb_tbl.table_index_on_page,
                        title=fb_tbl.title,
                        extraction_method=ExtractionMethod.PDFPLUMBER.value,
                        confidence=fb_score.confidence,
                        is_financial_candidate=True,
                        fallback_triggered=True,
                        fallback_reason="DOCLING_MISSED_FINANCIAL_TABLE",
                        is_ambiguous=is_ambig,
                        issues=fb_score.issues,
                        num_rows=fb_score.num_rows,
                        num_cols=fb_score.num_cols,
                        rows=fb_tbl.rows,
                    )
                )
                if is_ambig:
                    exceptions.append(
                        (
                            page_idx,
                            f"[TABLE_AMBIGUOUS] Table {tbl_id} on PDF page {page_idx} "
                            f"(printed {entry.display_page_label!r}) extracted via "
                            f"PDFPLUMBER fallback has low confidence {fb_score.confidence} "
                            f"(< {min_acceptable_confidence}): {', '.join(fb_score.issues)}",
                        )
                    )
            continue

        # Case B: Score each Docling table on this page; invoke pdfplumber only if needed
        scored_docling = [
            (
                tbl,
                score_table_structure(tbl.rows, page_text=page_text, title=tbl.title),
            )
            for tbl in page_docling
        ]
        needs_fallback = any(sc.confidence < fallback_threshold for _, sc in scored_docling)

        fb_tables_for_page: tuple[RawExtractedTable, ...] = ()
        plumber_error: str | None = None
        if needs_fallback:
            try:
                fb_tables_for_page = plumber_fn(pdf_path, page_idx)
            except Exception as exc:
                plumber_error = str(exc)

        for pos, (doc_tbl, doc_score) in enumerate(scored_docling):
            chosen_tbl = doc_tbl
            chosen_score = doc_score
            fb_triggered = False
            fb_reason: str | None = None

            if doc_score.confidence < fallback_threshold:
                fb_triggered = True
                reason_tokens = ", ".join(doc_score.issues) or "LOW_CONFIDENCE"
                fb_reason = f"DOCLING_LOW_CONFIDENCE({doc_score.confidence}:{reason_tokens})"

                # Score fallback grids under the same title/financial context as doc_tbl
                viable_fb: list[tuple[int, RawExtractedTable, TableScoreBreakdown]] = []
                for fb_idx, ft in enumerate(fb_tables_for_page):
                    ft_score = score_table_structure(
                        ft.rows,
                        page_text=page_text,
                        title=ft.title or doc_tbl.title,
                    )
                    if _is_viable_fallback_replacement(doc_tbl, doc_score, ft, ft_score):
                        viable_fb.append((fb_idx, ft, ft_score))

                if viable_fb:
                    same_pos = [item for item in viable_fb if item[0] == pos]
                    best_item = (
                        same_pos[0]
                        if same_pos
                        else max(
                            viable_fb,
                            key=lambda item: (
                                item[2].confidence,
                                item[2].numeric_cell_count,
                                item[2].num_rows,
                            ),
                        )
                    )
                    chosen_tbl, chosen_score = best_item[1], best_item[2]

            is_ambig = chosen_score.confidence < min_acceptable_confidence
            tbl_id = f"TBL_{report_id}_P{page_idx:04d}_{pos + 1:02d}"
            issue_list = list(chosen_score.issues)
            if plumber_error is not None:
                issue_list.append(f"PDFPLUMBER_FALLBACK_ERROR({plumber_error})")

            resolved_all.append(
                ResolvedTableArtifact(
                    table_id=tbl_id,
                    pdf_page_index=page_idx,
                    printed_page_label=entry.printed_page_label,
                    display_page_label=entry.display_page_label,
                    table_index_on_page=pos + 1,
                    title=doc_tbl.title or chosen_tbl.title,
                    extraction_method=chosen_tbl.extraction_method.value,
                    confidence=chosen_score.confidence,
                    is_financial_candidate=chosen_score.is_financial_candidate,
                    fallback_triggered=fb_triggered,
                    fallback_reason=fb_reason,
                    is_ambiguous=is_ambig,
                    issues=tuple(issue_list),
                    num_rows=chosen_score.num_rows,
                    num_cols=chosen_score.num_cols,
                    rows=chosen_tbl.rows,
                )
            )

            if is_ambig:
                exceptions.append(
                    (
                        page_idx,
                        f"[TABLE_AMBIGUOUS] Table {tbl_id} on PDF page {page_idx} "
                        f"(printed {entry.display_page_label!r}) remains ambiguous/unreadable "
                        f"after {chosen_tbl.extraction_method.value} (confidence="
                        f"{chosen_score.confidence} < {min_acceptable_confidence}; "
                        f"issues={', '.join(issue_list) or 'LOW_CONFIDENCE'}).",
                    )
                )

    return tuple(resolved_all), tuple(exceptions)
