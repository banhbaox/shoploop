import os
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway database before it is imported.
_TMP = Path(tempfile.mkdtemp(prefix="shoploop-test-"))
os.environ["SHOPLOOP_DB"] = str(_TMP / "test.db")
os.environ["SHOPLOOP_SECRET"] = "test-secret-not-used-anywhere-else-0123456789"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import connect, create_schema, ensure_database  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import DEMO_PASSWORD  # noqa: E402


@pytest.fixture(scope="session")
def client():
    ensure_database()
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def seeded():
    ensure_database()
    conn = connect()
    yield conn
    conn.close()


def _login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def estimator(client):
    return _login(client, "estimator@shoploop.test")


@pytest.fixture(scope="session")
def manager(client):
    return _login(client, "manager@shoploop.test")


@pytest.fixture()
def empty_db():
    """A fresh in-memory database with the schema and nothing else."""
    conn = connect(":memory:")
    create_schema(conn)
    yield conn
    conn.close()
