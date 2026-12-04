"""Offline CLI entrypoint for idempotently seeding CSE-FIA reference tables (T-004).

Usage:
    uv run --all-packages python -m cse_fia_ingestion.seed_cli --database-url sqlite:///./data/cse_fia.db
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

from cse_fia.seeds import seed_database_url

DEFAULT_DATABASE_URL = "sqlite:///./data/cse_fia.db"


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        db_file = url.database or ""
        if db_file and db_file != ":memory:" and not db_file.startswith("file:"):
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Idempotently seed CSE-FIA catalog & glossary.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL),
        help="Target SQLAlchemy DATABASE_URL (defaults to $DATABASE_URL or local SQLite).",
    )
    parser.add_argument(
        "--preserve-active-flags",
        action="store_true",
        help="Preserve existing Company.is_active flags if companies already exist.",
    )
    args = parser.parse_args(argv)

    _ensure_sqlite_parent_dir(args.database_url)
    summary = seed_database_url(
        args.database_url,
        preserve_active_flags=bool(args.preserve_active_flags),
    )
    print(
        f"Seeded CSE-FIA reference data: "
        f"companies(ins={summary.companies_inserted}, upd={summary.companies_updated}, "
        f"unchanged={summary.companies_unchanged}), "
        f"metrics(ins={summary.metrics_inserted}, upd={summary.metrics_updated}, "
        f"unchanged={summary.metrics_unchanged}; core19={summary.core_19_metric_count}, "
        f"total={summary.total_metric_count}), "
        f"tooltips(ins={summary.tooltips_inserted}, upd={summary.tooltips_updated}, "
        f"unchanged={summary.tooltips_unchanged})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
