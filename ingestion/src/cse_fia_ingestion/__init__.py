"""CSE-FIA offline ingestion CLI package (Stages 1-2 implemented in T-005)."""

from cse_fia_ingestion.pdf_validator import (
    SCANNED_PAGE_CHAR_THRESHOLD,
    LowDensityPage,
    PdfFailureCode,
    PdfValidationProbe,
    compute_file_sha256,
    count_extractable_chars,
    inspect_pdf_integrity_and_density,
)
from cse_fia_ingestion.stage1_2 import (
    IngestionError,
    IngestionOutcome,
    IngestionRunResult,
    InvalidLifecycleTransitionError,
    PdfIngestionRequest,
    Stage1Result,
    Stage2Result,
    ingest_and_validate_pdf,
    ingest_manifest_sequentially,
    load_requests_from_manifest,
    stage_document_ingestion,
    validate_staged_document,
)

__version__ = "0.1.0"

__all__ = [
    "SCANNED_PAGE_CHAR_THRESHOLD",
    "IngestionError",
    "IngestionOutcome",
    "IngestionRunResult",
    "InvalidLifecycleTransitionError",
    "LowDensityPage",
    "PdfFailureCode",
    "PdfIngestionRequest",
    "PdfValidationProbe",
    "Stage1Result",
    "Stage2Result",
    "__version__",
    "compute_file_sha256",
    "count_extractable_chars",
    "ingest_and_validate_pdf",
    "ingest_manifest_sequentially",
    "inspect_pdf_integrity_and_density",
    "load_requests_from_manifest",
    "stage_document_ingestion",
    "validate_staged_document",
]
