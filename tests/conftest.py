"""The test database (D6). pytest loads this file before any test.

A real PostgreSQL, next to the development database but separate from it: created empty at the
start of every run, by the real migrations. Only tests that ask for `db` need it, and only those
need Docker running.
"""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://secop:secop@localhost:5432/secop_test"
)
TEST_DATABASE = make_url(TEST_DATABASE_URL).database or ""

# The tests delete this database and every row in it. The name is what stops a wrong setting from
# pointing them at real data.
if not TEST_DATABASE.endswith("_test"):
    pytest.exit(f"The test database's name must end in _test, not {TEST_DATABASE!r}", 2)

# Set before anything imports `app`, which reads it once. So the app, the scripts and the
# migrations only know the test database while the tests run, whatever .env says.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.auth import hash_key, new_key  # noqa: E402
from app.db import engine, get_session  # noqa: E402
from app.limits import rate_limit  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ApiKey, Base  # noqa: E402


@pytest.fixture(scope="session")
def migrations() -> Config:
    """What Alembic needs to run our migrations, without the logging setup of alembic.ini."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent.parent / "migrations"))
    return config


@pytest.fixture(scope="session")
def database(migrations) -> None:
    """Once per run: drop the test database, create it again, and build its tables."""
    # A database can't be created from inside itself: connect to the one that always exists.
    # AUTOCOMMIT, because PostgreSQL refuses CREATE DATABASE inside a transaction.
    server = create_engine(
        make_url(TEST_DATABASE_URL).set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with server.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{TEST_DATABASE}"'))
    except OperationalError as error:
        # Failed, not skipped: a skipped test looks like a passing run.
        pytest.fail(
            f"PostgreSQL isn't answering. Start it with: docker compose up -d\n{error.orig}",
            pytrace=False,
        )
    finally:
        server.dispose()
    command.upgrade(migrations, "head")


@pytest.fixture
def db(database) -> Session:
    """A session on the test database, with every table empty."""
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with Session(engine) as session:
        session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
        session.commit()
        yield session


@pytest.fixture
def key(db) -> str:
    """A valid API key, with none of its requests used."""
    rate_limit.windows.clear()  # it remembers keys by number, and every test's first key is 1
    key = new_key()
    db.add(ApiKey(name="Tests", key_start=key[:12], key_hash=hash_key(key)))
    db.commit()
    return key


@pytest.fixture
def client(key) -> TestClient:
    """Calls the API the way a client would, with its key and without starting a server. Its
    requests use the test database, emptied for each test like `db`."""
    return TestClient(app, headers={"X-API-Key": key})


@pytest.fixture
def database_down():
    """While a test runs, every request's session points at an address where nothing listens: the
    same answer as a stopped database, without stopping the real one."""
    unreachable = create_engine(
        make_url(TEST_DATABASE_URL).set(host="127.0.0.1", port=5999),
        connect_args={"connect_timeout": 2},
    )

    def session_on_nothing():
        with Session(unreachable) as session:
            yield session

    app.dependency_overrides[get_session] = session_on_nothing
    yield
    del app.dependency_overrides[get_session]
    unreachable.dispose()
