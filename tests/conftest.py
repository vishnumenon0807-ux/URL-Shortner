import os
import tempfile

# Point the app at a throwaway database before it's imported,
# so running tests never touches your real shortener.db.
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "import.db")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db, normalise_db_url
from app.main import app

# By default tests use a fresh in-memory SQLite database. To run them against
# Postgres instead (closer to production), set TEST_DATABASE_URL, e.g.
#   TEST_DATABASE_URL=postgresql://shorty:shorty@localhost:5432/shorty_test pytest
# Every table in that database is dropped and recreated for each test.
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


def make_engine():
    if TEST_DATABASE_URL:
        return create_engine(normalise_db_url(TEST_DATABASE_URL))
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


@pytest.fixture
def client():
    engine = make_engine()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, follow_redirects=False) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()
