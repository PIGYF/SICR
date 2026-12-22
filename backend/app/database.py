from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def create_sqlite_engine(db_path: Path | str) -> Engine:
    if str(db_path) == ":memory:":
        url = "sqlite+pysqlite:///:memory:"
    else:
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite+pysqlite:///{path.as_posix()}"

    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()

    return engine


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


_MIGRATION_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("sicr_children", "import_batch_id", "VARCHAR(64)"),
    ("sicr_parts", "cut_plan", "VARCHAR(16)"),
    ("sicr_parts", "cut_act", "VARCHAR(16)"),
    ("cr_items", "import_batch_id", "VARCHAR(64)"),
    ("apqp_groups", "import_batch_id", "VARCHAR(64)"),
    ("eol_mappings", "import_batch_id", "VARCHAR(64)"),
    ("ltb_items", "import_batch_id", "VARCHAR(64)"),
    ("sap_stocks", "import_batch_id", "VARCHAR(64)"),
    ("sap_md04", "import_batch_id", "VARCHAR(64)"),
    ("sap_mb51", "import_batch_id", "VARCHAR(64)"),
    ("vendor_owners", "is_manual_override", "BOOLEAN NOT NULL DEFAULT 0"),
)


def _apply_safe_migrations(engine: Engine) -> None:
    """Idempotently add newly introduced columns on existing SQLite databases."""
    with engine.begin() as conn:
        for table, col, ddl_type in _MIGRATION_COLUMNS:
            existing = {
                row[1]
                for row in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            }
            if existing and col not in existing:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_type}")

        # Backfill per-12NC cut-in dates from existing child-level dates where parts are empty
        conn.exec_driver_sql(
            """
            UPDATE sicr_parts
            SET cut_plan = COALESCE(cut_plan, (SELECT c.cut_plan FROM sicr_children c WHERE c.id = sicr_parts.sicr_id)),
                cut_act  = COALESCE(cut_act,  (SELECT c.cut_act  FROM sicr_children c WHERE c.id = sicr_parts.sicr_id))
            WHERE cut_plan IS NULL OR cut_act IS NULL
            """
        )


def init_db(db_path: Path | str) -> Engine:
    global _engine, _session_factory
    from app import models  # noqa: F401

    _engine = create_sqlite_engine(db_path)
    _session_factory = sessionmaker(bind=_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=_engine)
    _apply_safe_migrations(_engine)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        from app.config import settings

        init_db(settings.db_path)
    assert _session_factory is not None
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
