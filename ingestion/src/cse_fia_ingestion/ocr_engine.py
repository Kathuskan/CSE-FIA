"""Targeted Stage 3 OCR engine for T-005 flagged scanned pages (T-006, DI-008).

Approved OCR configuration:
  * **Scope:** Strictly pages flagged ``SCANNED_PAGE`` in ``INGESTION_EXCEPTION``
    by Stage 2 (``T-005``). Never runs on unflagged digital pages.
  * **Primary engine:** macOS Vision via ``ocrmac`` (``OCRMAC_VISION``).
  * **Fallback engine:** ``RapidOCR`` with ONNX Runtime (``RAPIDOCR_ONNX``).
  * **Failure preservation:** Every flagged page retains its 1-based
    ``pdf_page_index`` and ``printed_page_label``; if both OCR backends fail,
    ``OcrStatus.FAILED`` is returned so Stage 3 logs an explicit
    ``INGESTION_EXCEPTION`` rather than silently dropping content.
"""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import pypdfium2 as pdfium
from PIL import Image

from cse_fia_ingestion.page_mapper import DocumentPageMap

_CONFIDENCE_QUANT = Decimal("0.0001")
DEFAULT_OCR_RENDER_SCALE = 2.0


class OcrEngineName(StrEnum):
    """Canonical OCR backend identifiers."""

    OCRMAC_VISION = "OCRMAC_VISION"
    RAPIDOCR_ONNX = "RAPIDOCR_ONNX"
    NONE = "NONE"


class OcrStatus(StrEnum):
    """Outcome of targeted OCR on a single flagged ``SCANNED_PAGE``."""

    SUCCESS = "SUCCESS"
    NO_TEXT_DETECTED = "NO_TEXT_DETECTED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class OcrRecognitionLine:
    """Single recognized text span and exact ``Decimal`` confidence."""

    text: str
    confidence: Decimal


class OcrBackendProtocol(Protocol):
    """Pluggable OCR backend protocol (production Vision / RapidOCR or test doubles)."""

    @property
    def engine_name(self) -> OcrEngineName: ...

    def is_available(self) -> bool: ...

    def recognize_image(self, image: Image.Image) -> tuple[OcrRecognitionLine, ...]: ...


@dataclass(frozen=True, slots=True)
class OcrPageResult:
    """Targeted OCR result preserving 1-based page index and printed page label."""

    pdf_page_index: int
    printed_page_label: str | None
    display_page_label: str
    status: OcrStatus
    engine_used: OcrEngineName
    fallback_used: bool
    extracted_text: str
    line_count: int
    mean_confidence: Decimal | None
    primary_error: str | None = None
    fallback_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pdf_page_index": self.pdf_page_index,
            "printed_page_label": self.printed_page_label,
            "display_page_label": self.display_page_label,
            "status": self.status.value,
            "engine_used": self.engine_used.value,
            "fallback_used": self.fallback_used,
            "extracted_text": self.extracted_text,
            "line_count": self.line_count,
            "mean_confidence": (
                str(self.mean_confidence) if self.mean_confidence is not None else None
            ),
            "primary_error": self.primary_error,
            "fallback_error": self.fallback_error,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> OcrPageResult:
        raw_conf = payload.get("mean_confidence")
        raw_printed = payload.get("printed_page_label")
        raw_prim_err = payload.get("primary_error")
        raw_fb_err = payload.get("fallback_error")
        return cls(
            pdf_page_index=int(payload["pdf_page_index"]),
            printed_page_label=str(raw_printed) if raw_printed is not None else None,
            display_page_label=str(payload["display_page_label"]),
            status=OcrStatus(str(payload["status"])),
            engine_used=OcrEngineName(str(payload["engine_used"])),
            fallback_used=bool(payload["fallback_used"]),
            extracted_text=str(payload["extracted_text"]),
            line_count=int(payload["line_count"]),
            mean_confidence=Decimal(str(raw_conf)) if raw_conf is not None else None,
            primary_error=str(raw_prim_err) if raw_prim_err is not None else None,
            fallback_error=str(raw_fb_err) if raw_fb_err is not None else None,
        )


def _quantize_confidence(raw_score: str | int | Decimal) -> Decimal:
    dec = Decimal(str(raw_score))
    clamped = min(Decimal("1"), max(Decimal("0"), dec))
    return clamped.quantize(_CONFIDENCE_QUANT, rounding=ROUND_HALF_UP)


def _compute_mean_confidence(lines: Sequence[OcrRecognitionLine]) -> Decimal | None:
    if not lines:
        return None
    total = sum((ln.confidence for ln in lines), start=Decimal("0"))
    mean = total / Decimal(len(lines))
    return mean.quantize(_CONFIDENCE_QUANT, rounding=ROUND_HALF_UP)


class OcrmacVisionBackend:
    """Primary macOS Vision OCR backend via ``ocrmac``."""

    @property
    def engine_name(self) -> OcrEngineName:
        return OcrEngineName.OCRMAC_VISION

    def is_available(self) -> bool:
        if platform.system().lower() != "darwin":
            return False
        try:
            import ocrmac.ocrmac  # noqa: F401

            return True
        except Exception:
            return False

    def recognize_image(self, image: Image.Image) -> tuple[OcrRecognitionLine, ...]:
        if platform.system().lower() != "darwin":
            raise RuntimeError("ocrmac Vision OCR is only supported on macOS (darwin).")

        from ocrmac import ocrmac

        rgb_image = image.convert("RGB")
        annotations = ocrmac.OCR(
            rgb_image,
            framework="vision",
            recognition_level="accurate",
        ).recognize()

        lines: list[OcrRecognitionLine] = []
        for item in annotations or []:
            raw_text = str(item[0]).strip()
            if not raw_text:
                continue
            conf = _quantize_confidence(str(item[1]))
            lines.append(OcrRecognitionLine(text=raw_text, confidence=conf))
        return tuple(lines)


class RapidOcrOnnxBackend:
    """Fallback ONNX Runtime OCR backend via ``rapidocr``."""

    def __init__(self) -> None:
        self._engine: Any | None = None

    @property
    def engine_name(self) -> OcrEngineName:
        return OcrEngineName.RAPIDOCR_ONNX

    def is_available(self) -> bool:
        try:
            import rapidocr  # noqa: F401

            return True
        except Exception:
            return False

    def _get_engine(self) -> Any:
        if self._engine is None:
            from rapidocr import RapidOCR

            self._engine = RapidOCR()
        return self._engine

    def recognize_image(self, image: Image.Image) -> tuple[OcrRecognitionLine, ...]:
        engine = self._get_engine()
        rgb_image = image.convert("RGB")
        output = engine(rgb_image)
        txts = getattr(output, "txts", None) or ()
        scores = getattr(output, "scores", None) or ()

        lines: list[OcrRecognitionLine] = []
        for idx, raw_txt in enumerate(txts):
            cleaned = str(raw_txt).strip()
            if not cleaned:
                continue
            raw_score = scores[idx] if idx < len(scores) else "0"
            conf = _quantize_confidence(str(raw_score))
            lines.append(OcrRecognitionLine(text=cleaned, confidence=conf))
        return tuple(lines)


def render_pdf_page_rgb(
    pdf_path: Path,
    pdf_page_index: int,
    *,
    render_scale: float = DEFAULT_OCR_RENDER_SCALE,
) -> Image.Image:
    """Render a single 1-based PDF page to an RGB ``PIL.Image`` and close handles."""
    if pdf_page_index < 1:
        raise ValueError(f"pdf_page_index must be >= 1, got {pdf_page_index}")

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        page_count = len(doc)
        if pdf_page_index > page_count:
            raise IndexError(f"pdf_page_index {pdf_page_index} exceeds PDF page_count {page_count}")
        page = doc[pdf_page_index - 1]
        bitmap = None
        try:
            bitmap = page.render(scale=render_scale)
            raw_pil: Image.Image = bitmap.to_pil()
            return raw_pil.convert("RGB")
        finally:
            if bitmap is not None and hasattr(bitmap, "close"):
                bitmap.close()
            page.close()
    finally:
        doc.close()


def run_targeted_ocr_on_flagged_pages(
    pdf_path: Path,
    *,
    flagged_scanned_pages: Sequence[int],
    page_map: DocumentPageMap,
    primary_backend: OcrBackendProtocol | None = None,
    fallback_backend: OcrBackendProtocol | None = None,
    page_renderer: Callable[[Path, int], Image.Image] | None = None,
    deadline_check: Callable[[], None] | None = None,
) -> tuple[OcrPageResult, ...]:
    """Run targeted OCR exclusively on T-005 ``SCANNED_PAGE`` indices (1 page at a time).

    Pages not present in ``flagged_scanned_pages`` are never rendered or passed to OCR.
    """
    unique_sorted_pages = sorted({int(p) for p in flagged_scanned_pages})
    if not unique_sorted_pages:
        return ()

    primary = primary_backend if primary_backend is not None else OcrmacVisionBackend()
    fallback = fallback_backend if fallback_backend is not None else RapidOcrOnnxBackend()
    renderer = (
        page_renderer if page_renderer is not None else (lambda p, idx: render_pdf_page_rgb(p, idx))
    )

    results: list[OcrPageResult] = []

    for page_idx in unique_sorted_pages:
        if deadline_check is not None:
            deadline_check()

        entry = page_map.entry_for_pdf_page(page_idx)
        printed_lbl = entry.printed_page_label
        display_lbl = entry.display_page_label

        try:
            pil_img = renderer(pdf_path, page_idx)
        except Exception as render_exc:
            results.append(
                OcrPageResult(
                    pdf_page_index=page_idx,
                    printed_page_label=printed_lbl,
                    display_page_label=display_lbl,
                    status=OcrStatus.FAILED,
                    engine_used=OcrEngineName.NONE,
                    fallback_used=False,
                    extracted_text="",
                    line_count=0,
                    mean_confidence=None,
                    primary_error=f"Page render failed: {render_exc}",
                )
            )
            continue

        try:
            primary_error: str | None = None
            primary_lines: tuple[OcrRecognitionLine, ...] = ()
            primary_ran_cleanly = False

            if primary.is_available():
                try:
                    primary_lines = primary.recognize_image(pil_img)
                    primary_ran_cleanly = True
                except Exception as exc:
                    primary_error = f"{primary.engine_name.value} error: {exc}"
            else:
                primary_error = (
                    f"{primary.engine_name.value} unavailable on platform {sys.platform}"
                )

            if primary_ran_cleanly and primary_lines:
                results.append(
                    OcrPageResult(
                        pdf_page_index=page_idx,
                        printed_page_label=printed_lbl,
                        display_page_label=display_lbl,
                        status=OcrStatus.SUCCESS,
                        engine_used=primary.engine_name,
                        fallback_used=False,
                        extracted_text="\n".join(ln.text for ln in primary_lines),
                        line_count=len(primary_lines),
                        mean_confidence=_compute_mean_confidence(primary_lines),
                    )
                )
                continue

            if deadline_check is not None:
                deadline_check()

            # Try RapidOCR/ONNX fallback when primary failed, was unavailable,
            # or returned zero lines on a flagged scanned page.
            fallback_error: str | None = None
            fallback_lines: tuple[OcrRecognitionLine, ...] = ()
            fallback_ran_cleanly = False

            if fallback.is_available():
                try:
                    fallback_lines = fallback.recognize_image(pil_img)
                    fallback_ran_cleanly = True
                except Exception as exc:
                    fallback_error = f"{fallback.engine_name.value} error: {exc}"
            else:
                fallback_error = f"{fallback.engine_name.value} unavailable"

            if fallback_ran_cleanly and fallback_lines:
                results.append(
                    OcrPageResult(
                        pdf_page_index=page_idx,
                        printed_page_label=printed_lbl,
                        display_page_label=display_lbl,
                        status=OcrStatus.SUCCESS,
                        engine_used=fallback.engine_name,
                        fallback_used=True,
                        extracted_text="\n".join(ln.text for ln in fallback_lines),
                        line_count=len(fallback_lines),
                        mean_confidence=_compute_mean_confidence(fallback_lines),
                        primary_error=primary_error if not primary_ran_cleanly else None,
                    )
                )
                continue

            if primary_ran_cleanly or fallback_ran_cleanly:
                chosen_engine = primary.engine_name if primary_ran_cleanly else fallback.engine_name
                results.append(
                    OcrPageResult(
                        pdf_page_index=page_idx,
                        printed_page_label=printed_lbl,
                        display_page_label=display_lbl,
                        status=OcrStatus.NO_TEXT_DETECTED,
                        engine_used=chosen_engine,
                        fallback_used=not primary_ran_cleanly,
                        extracted_text="",
                        line_count=0,
                        mean_confidence=None,
                        primary_error=primary_error if not primary_ran_cleanly else None,
                        fallback_error=fallback_error if not fallback_ran_cleanly else None,
                    )
                )
            else:
                results.append(
                    OcrPageResult(
                        pdf_page_index=page_idx,
                        printed_page_label=printed_lbl,
                        display_page_label=display_lbl,
                        status=OcrStatus.FAILED,
                        engine_used=OcrEngineName.NONE,
                        fallback_used=True,
                        extracted_text="",
                        line_count=0,
                        mean_confidence=None,
                        primary_error=primary_error,
                        fallback_error=fallback_error,
                    )
                )
        finally:
            pil_img.close()

    return tuple(results)
