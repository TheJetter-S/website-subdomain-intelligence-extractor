from contextlib import contextmanager
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base, Session
from app.config import get_settings

settings = get_settings()
db_url = settings.effective_database_url

connect_args = {}
if db_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False, "timeout": 30}

engine = create_engine(
    db_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

if db_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Session:
    """Provide a transactional scope around a series of operations."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _apply_safe_migrations() -> None:
    """Safely add newly introduced columns to existing databases without dropping data."""
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    is_sqlite = db_url.startswith("sqlite")
    json_default = "'[]'" if is_sqlite else "'[]'::json"

    with engine.begin() as conn:
        if "pages" in table_names:
            existing_page_cols = {col["name"] for col in inspector.get_columns("pages")}
            page_migrations = [
                ("raw_html_snapshot", "TEXT NOT NULL DEFAULT ''"),
                (
                    "iframe_contents",
                    f"JSON NOT NULL DEFAULT {json_default}" if is_sqlite else "JSONB NOT NULL DEFAULT '[]'::jsonb",
                ),
                ("html_elements_count", "INTEGER NOT NULL DEFAULT 0"),
                ("hidden_elements_count", "INTEGER NOT NULL DEFAULT 0"),
            ]
            for col_name, col_def in page_migrations:
                if col_name not in existing_page_cols:
                    conn.execute(text(f"ALTER TABLE pages ADD COLUMN {col_name} {col_def}"))

        if "scans" in table_names:
            existing_scan_cols = {col["name"] for col in inspector.get_columns("scans")}
            dt_type = "DATETIME" if is_sqlite else "TIMESTAMPTZ"
            scan_migrations = [
                ("snapshot_status", "VARCHAR(32) NOT NULL DEFAULT 'idle'"),
                ("snapshot_current_url", "TEXT"),
                ("snapshot_current_viewport", "VARCHAR(32)"),
                ("last_snapshot_at", f"{dt_type}"),
            ]
            for col_name, col_def in scan_migrations:
                if col_name not in existing_scan_cols:
                    conn.execute(text(f"ALTER TABLE scans ADD COLUMN {col_name} {col_def}"))


def init_db() -> None:
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _apply_safe_migrations()
