"""T-001 toolchain smoke test: the ingestion package is importable."""

import cse_fia_ingestion


def test_ingestion_package_importable() -> None:
    assert isinstance(cse_fia_ingestion.__version__, str)
