"""Database engine and session factory."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

# At most 7 connections, plus 1 for /health. The Supabase session pooler allows 15 for everything together:
# the live app, a second instance during a deploy, and a laptop that runs the eval.
# hide_parameters keeps emails and hashes out of error logs.
engine = create_engine(settings.sqlalchemy_url, pool_size=4, max_overflow=3, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
