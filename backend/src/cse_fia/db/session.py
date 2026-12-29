"""Database engine and session factories for CSE-FIA (ADR-002, data-architecture.md).

Architectural separation:
  * **Offline Ingestion CLI (Write Plane):** ``create_write_engine`` and
    ``create_write_session_factory`` allow schema initialization and verified
    offline ingestion/publication transactions with ``PRAGMA foreign_keys = ON``.
  * **Online FastAPI Monolith (Read-Only Plane):** ``create_readonly_engine`` and
    ``create_readonly_session_factory`` enforce strict read-only access at three
    independent layers:
      1. SQLite URI ``mode=ro`` when backed by a file path (OS/SQLite open lock),
      2. ``PRAGMA query_only = ON`` on every SQLite connection (blocks all SQL
         ``INSERT`` / ``UPDATE`` / ``DELETE`` / DDL even on in-memory connections),
         or ``SET default_transaction_read_only = on`` on PostgreSQL,
      3. SQLAlchemy ``before_flush`` listener raising ``ReadOnlySessionError``
         before any ORM flush attempt can emit SQL.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from cse_fia.db.enums import GroupStatementAvailability
from cse_fia.db.models import Base


class ReadOnlySessionError(PermissionError):
    """Raised when an online read-only session attempts an ORM flush mutation."""


def _configure_sqlite_pragmas(engine: Engine, *, query_only: bool) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: Any, _connection_record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
            if query_only:
                cursor.execute("PRAGMA query_only = ON")
        finally:
            cursor.close()


def _configure_postgres_readonly(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn: Any, _connection_record: Any) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("SET default_transaction_read_only = on")
        finally:
            cursor.close()


def _to_sqlite_readonly_creator(db_path: Path) -> Any:
    resolved = db_path.resolve()
    encoded = quote(str(resolved), safe="/:")
    uri = f"file:{encoded}?mode=ro"

    def _creator() -> sqlite3.Connection:
        return sqlite3.connect(uri, uri=True, check_same_thread=False)

    return _creator


def create_write_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create a read-write SQLAlchemy ``Engine`` for the offline ingestion CLI."""
    url = make_url(database_url)
    connect_args: dict[str, Any] = {}
    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False
    engine = create_engine(database_url, echo=echo, connect_args=connect_args)
    if url.get_backend_name() == "sqlite":
        _configure_sqlite_pragmas(engine, query_only=False)
    return engine


def create_readonly_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Create a strictly read-only SQLAlchemy ``Engine`` for the online runtime."""
    url = make_url(database_url)
    backend = url.get_backend_name()

    if backend == "sqlite":
        database = url.database or ""
        if database and database != ":memory:" and not database.startswith("file:"):
            db_path = Path(database)
            if not db_path.is_file():
                raise FileNotFoundError(f"Read-only SQLite database file does not exist: {db_path}")
            engine = create_engine(
                "sqlite://",
                echo=echo,
                creator=_to_sqlite_readonly_creator(db_path),
            )
        else:
            engine = create_engine(
                database_url,
                echo=echo,
                connect_args={"check_same_thread": False},
            )
        _configure_sqlite_pragmas(engine, query_only=True)
        return engine

    engine = create_engine(database_url, echo=echo)
    if backend == "postgresql":
        _configure_postgres_readonly(engine)
    return engine


def create_write_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a ``sessionmaker`` for offline ingestion/publication transactions."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_readonly_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a ``sessionmaker`` whose sessions reject all ORM flush mutations."""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    @event.listens_for(factory, "before_flush")
    def _block_flush(session: Session, _flush_context: Any, _instances: Any) -> None:
        if session.new or session.dirty or session.deleted:
            raise ReadOnlySessionError(
                "Online CSE-FIA database sessions are strictly read-only; "
                "mutations are permitted only via the offline ingestion publisher."
            )

    return factory


def ensure_schema_compatibility(engine: Engine) -> None:
    """Idempotently apply backward-compatible SQLite column additions (PO-DEC-15)."""
    if engine.dialect.name != "sqlite":
        return

    allowed_values = ", ".join(f"'{member.value}'" for member in GroupStatementAvailability)
    with engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(annual_report)")).fetchall()}
        if not cols:
            return
        if "group_statement_availability" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE annual_report "
                    "ADD COLUMN group_statement_availability VARCHAR(24) "
                    "CHECK ("
                    "group_statement_availability IS NULL "
                    f"OR group_statement_availability IN ({allowed_values})"
                    ")"
                )
            )
        if "group_statement_evidence_json" not in cols:
            conn.execute(
                text("ALTER TABLE annual_report ADD COLUMN group_statement_evidence_json TEXT")
            )


def init_db(engine: Engine) -> None:
    """Create all CSE-FIA relational tables and indexes idempotently."""
    Base.metadata.create_all(bind=engine)
    ensure_schema_compatibility(engine)
