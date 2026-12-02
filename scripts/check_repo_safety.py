#!/usr/bin/env python3
"""Repository safety check for CSE-FIA (T-001, NFR-007).

Scans every file Git would commit (tracked + untracked-but-not-ignored) and
fails if it finds:

* secret files (``.env``, private keys, credential JSON),
* annual-report PDFs, local databases, vector stores, model weights or
  MLflow runs (restricted / non-redistributable data),
* oversized files (> 5 MB),
* high-confidence secret patterns inside text files,
* non-empty secret values in ``.env.example``.

Usage: ``uv run python scripts/check_repo_safety.py``. Exit code 0 means clean.
Standard library only, so it also runs in CI before dependencies install.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_FILE_BYTES = 5 * 1024 * 1024

FORBIDDEN_SUFFIXES = {
    ".pdf",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".db-journal",
    ".onnx",
    ".gguf",
    ".safetensors",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".parquet",
}
FORBIDDEN_DIR_PARTS = {"data", "mlruns", "mlartifacts", "qdrant_storage", "secrets", "backups"}
FORBIDDEN_NAME_PATTERNS = [
    re.compile(r"^\.env(\..+)?$"),
    re.compile(r"^credentials.*\.json$"),
    re.compile(r"^service-account.*\.json$"),
]
ALLOWED_NAMES = {".env.example"}

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{30,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}\b"),
    "Anthropic key": re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{32,}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
}
SECRET_ENV_KEY = re.compile(r"(KEY|SECRET|TOKEN|PASSWORD)", re.IGNORECASE)
PLACEHOLDER_VALUE = re.compile(r"^(<[^>]*>|changeme|your[-_].*)?$", re.IGNORECASE)


def candidate_files() -> list[str]:
    """Return repo-relative paths Git would include in a commit."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )
    return [p for p in result.stdout.decode().split("\0") if p]


def check_path(rel: str) -> list[str]:
    path = PurePosixPath(rel)
    problems: list[str] = []
    if path.name in ALLOWED_NAMES:
        return problems
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        problems.append(f"{rel}: forbidden file type '{path.suffix}'")
    if FORBIDDEN_DIR_PARTS.intersection(path.parts[:-1]):
        problems.append(f"{rel}: inside a restricted data directory")
    if any(p.match(path.name) for p in FORBIDDEN_NAME_PATTERNS):
        problems.append(f"{rel}: secret/credential file")
    return problems


def check_content(rel: str) -> list[str]:
    full = REPO_ROOT / rel
    if not full.is_file():
        return []
    problems: list[str] = []
    size = full.stat().st_size
    if size > MAX_FILE_BYTES:
        problems.append(f"{rel}: file is {size / 1_048_576:.1f} MB (limit 5 MB)")
        return problems
    raw = full.read_bytes()
    if b"\0" in raw[:8192]:
        return problems  # binary; covered by suffix/size rules
    text = raw.decode("utf-8", errors="ignore")
    for label, pattern in SECRET_PATTERNS.items():
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            problems.append(f"{rel}:{line}: possible {label}")
    return problems


def check_env_example() -> list[str]:
    env_example = REPO_ROOT / ".env.example"
    if not env_example.is_file():
        return [".env.example: missing"]
    problems: list[str] = []
    for lineno, line in enumerate(env_example.read_text().splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = (part.strip() for part in stripped.split("=", 1))
        if SECRET_ENV_KEY.search(key) and not PLACEHOLDER_VALUE.match(value):
            problems.append(f".env.example:{lineno}: '{key}' must be empty or a placeholder")
    return problems


def main() -> int:
    files = candidate_files()
    problems: list[str] = []
    for rel in files:
        problems.extend(check_path(rel))
        problems.extend(check_content(rel))
    problems.extend(check_env_example())

    if problems:
        print(f"Repository safety check FAILED ({len(problems)} issue(s)):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"Repository safety check passed ({len(files)} committable files scanned).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
