"""Database engine and sessions.

`get_db` is a FastAPI dependency: each request gets its own session, closed afterwards.
"""
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings


def make_engine(url: str | None = None) -> Engine:
    url = url or settings.database_url
    is_sqlite = url.startswith("sqlite")
    in_memory = url in ("sqlite://", "sqlite:///:memory:")
    engine = create_engine(
        url,
        # SQLite + FastAPI's threadpool: allow the connection across threads.
        connect_args={"check_same_thread": False} if is_sqlite else {},
        # An in-memory DB exists per connection: share ONE connection so all sessions see it (tests).
        poolclass=StaticPool if in_memory else None,
    )
    if is_sqlite:
        # SQLite ignores foreign keys unless you switch them on per connection.
        @event.listens_for(engine, "connect")
        def _enable_fk(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
