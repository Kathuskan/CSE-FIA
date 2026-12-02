#!/usr/bin/env bash
# CSE-FIA — run every T-001 quality gate locally (same steps as CI).
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Repository safety check"
uv run --all-packages --frozen python scripts/check_repo_safety.py

echo "==> Python: ruff lint"
uv run --all-packages --frozen ruff check .
echo "==> Python: ruff format --check"
uv run --all-packages --frozen ruff format --check .
echo "==> Python: mypy (strict)"
uv run --all-packages --frozen mypy
echo "==> Python: pytest"
uv run --all-packages --frozen pytest

echo "==> Frontend: eslint / prettier / tsc"
npm --prefix frontend run check

echo "All checks passed."
