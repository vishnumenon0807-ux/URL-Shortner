import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def normalise_db_url(url: str) -> str:
    """Hosts like Neon and Render hand out URLs starting postgres:// or postgresql://.
    SQLAlchemy needs to be told which driver to use, so point those at psycopg (v3)."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


# SQLite by default so it runs with no setup. In production, set DATABASE_URL to
# your Postgres connection string, e.g. the one Neon gives you.
DATABASE_URL = normalise_db_url(os.getenv("DATABASE_URL", "sqlite:///./shortener.db"))

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(
        DATABASE_URL,
        # Neon pauses the database when idle and drops open connections.
        # pre_ping checks a connection is alive before using it, and recycle
        # throws away connections older than 5 minutes.
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
    )

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
