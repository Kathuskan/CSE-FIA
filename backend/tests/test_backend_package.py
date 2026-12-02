"""T-001 toolchain smoke test: the backend package is importable."""

import cse_fia


def test_backend_package_importable() -> None:
    assert isinstance(cse_fia.__version__, str)
