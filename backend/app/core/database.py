from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import BACKEND_DIR, settings
from app.models.base import Base


def resolve_database_url(database_url: str) -> str:
    """Resolve relative file-backed SQLite URLs consistently against backend/."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return database_url

    db_path_str = url.database
    if not db_path_str or db_path_str == ":memory:":
        return database_url

    db_path = Path(db_path_str)
    if not db_path.is_absolute():
        db_path = (BACKEND_DIR / db_path).resolve()
        return f"sqlite:///{db_path.as_posix()}"
    return database_url


def ensure_sqlite_directory(database_url: str) -> None:
    """Create the parent directory for a file-backed SQLite database URL if missing."""
    url = make_url(resolve_database_url(database_url))
    if url.get_backend_name() != "sqlite":
        return

    db_path_str = url.database
    if not db_path_str or db_path_str == ":memory:":
        return

    Path(db_path_str).parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite integrity and directory safety."""
    resolved_url = resolve_database_url(database_url or settings.database_url)
    ensure_sqlite_directory(resolved_url)

    url = make_url(resolved_url)
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {}
    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False
        if url.database == ":memory:":
            engine_kwargs["poolclass"] = StaticPool

    db_engine = create_engine(
        resolved_url,
        connect_args=connect_args,
        future=True,
        **engine_kwargs,
    )

    if url.get_backend_name() == "sqlite":
        @event.listens_for(db_engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return db_engine


def create_session_factory(target_engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy session factory bound to the provided engine."""
    return sessionmaker(
        bind=target_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


engine = create_db_engine()
SessionLocal = create_session_factory(engine)


def _ensure_additive_sqlite_columns(target_engine: Engine) -> None:
    """Safely add additive columns and indexes to pre-existing SQLite DBs without data loss."""
    if target_engine.dialect.name != "sqlite":
        return

    with target_engine.begin() as conn:
        mpr_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(message_process_records)")).fetchall()
        }
        if mpr_cols:
            if "lease_token" not in mpr_cols:
                conn.execute(
                    text("ALTER TABLE message_process_records ADD COLUMN lease_token VARCHAR(64)")
                )
            if "processing_started_at" not in mpr_cols:
                conn.execute(
                    text(
                        "ALTER TABLE message_process_records "
                        "ADD COLUMN processing_started_at DATETIME"
                    )
                )
            if "lease_expires_at" not in mpr_cols:
                conn.execute(
                    text("ALTER TABLE message_process_records ADD COLUMN lease_expires_at DATETIME")
                )
            if "attempt_count" not in mpr_cols:
                conn.execute(
                    text(
                        "ALTER TABLE message_process_records "
                        "ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 1"
                    )
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_message_process_records_lease_expires_at "
                    "ON message_process_records (lease_expires_at)"
                )
            )

        ctx_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(conversation_contexts)")).fetchall()
        }
        if ctx_cols and "explanation_state" not in ctx_cols:
            conn.execute(
                text(
                    "ALTER TABLE conversation_contexts "
                    "ADD COLUMN explanation_state JSON NOT NULL DEFAULT '{}'"
                )
            )

        draft_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(dispute_drafts)")).fetchall()
        }
        if draft_cols:
            additive_draft_cols = (
                ("draft_reference", "VARCHAR(64)"),
                ("structured_summary", "TEXT"),
                ("transaction_snapshot", "JSON"),
                ("expected_outcome", "TEXT"),
                ("actual_outcome", "TEXT"),
                ("timeline_details", "TEXT"),
                ("merchant_contacted", "BOOLEAN"),
                ("merchant_contact_details", "TEXT"),
                ("refund_reversal_details", "TEXT"),
                ("requested_resolution", "TEXT"),
                ("missing_or_unknown_fields", "JSON NOT NULL DEFAULT '[]'"),
                ("field_provenance", "JSON NOT NULL DEFAULT '{}'"),
                ("content_hash", "VARCHAR(64)"),
            )
            for col_name, col_def in additive_draft_cols:
                if col_name not in draft_cols:
                    conn.execute(
                        text(f"ALTER TABLE dispute_drafts ADD COLUMN {col_name} {col_def}")
                    )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ix_dispute_drafts_draft_reference "
                    "ON dispute_drafts (draft_reference)"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_dispute_drafts_one_active_per_conv "
                    "ON dispute_drafts (conversation_id) "
                    "WHERE status IN ('DRAFT', 'READY_FOR_REVIEW', 'INCOMPLETE')"
                )
            )

        case_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(dispute_cases)")).fetchall()
        }
        if case_cols:
            additive_case_cols = (
                ("account_id", "INTEGER"),
                ("draft_id", "INTEGER"),
                ("draft_reference", "VARCHAR(64)"),
                ("confirmed_draft_version", "INTEGER"),
                ("confirmed_content_hash", "VARCHAR(64)"),
                ("confirmation_id", "INTEGER"),
                ("structured_summary", "TEXT"),
                ("transaction_snapshot", "JSON"),
                ("disputed_amount", "NUMERIC(12, 2)"),
                ("currency", "VARCHAR(3)"),
                ("requested_resolution", "TEXT"),
                ("is_simulated", "BOOLEAN NOT NULL DEFAULT 1"),
                ("confirmed_at", "DATETIME"),
            )
            for col_name, col_def in additive_case_cols:
                if col_name not in case_cols:
                    conn.execute(
                        text(f"ALTER TABLE dispute_cases ADD COLUMN {col_name} {col_def}")
                    )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_dispute_cases_one_per_conversation "
                    "ON dispute_cases (conversation_id)"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_dispute_cases_confirmation_id "
                    "ON dispute_cases (confirmation_id)"
                )
            )

        conf_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(dispute_confirmations)")).fetchall()
        }
        if conf_cols:
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_dispute_confirmations_one_pending_per_conv "
                    "ON dispute_confirmations (conversation_id) WHERE status = 'PENDING'"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_dispute_confirmations_one_confirmed_per_conv "
                    "ON dispute_confirmations (conversation_id) WHERE status = 'CONFIRMED'"
                )
            )


def init_db(target_engine: Engine | None = None) -> None:
    """Create missing database tables non-destructively."""
    import app.models  # noqa: F401 - ensures all ORM models are registered on Base.metadata

    active_engine = target_engine or engine
    ensure_sqlite_directory(str(active_engine.url))
    Base.metadata.create_all(bind=active_engine)
    _ensure_additive_sqlite_columns(active_engine)


def check_database_connection(target_engine: Engine | None = None) -> tuple[bool, str | None]:
    """Execute a lightweight query to verify live database connectivity."""
    active_engine = target_engine or engine
    try:
        with active_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:  # pragma: no cover - verified via explicit failure test
        return False, type(exc).__name__


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at: {engine.url}")
