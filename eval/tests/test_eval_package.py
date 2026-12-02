"""T-001 toolchain smoke test: the eval package is importable."""

import cse_fia_eval


def test_eval_package_importable() -> None:
    assert isinstance(cse_fia_eval.__version__, str)
