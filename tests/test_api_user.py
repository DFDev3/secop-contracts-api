"""The database user the API connects as (scripts/api_user.py): it can do what the API needs, and
nothing else."""

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db import database_name, engine, get_session
from app.main import app
from app.models import Base
from scripts import api_user
from tests.factories import a_contract, an_entity, an_import

TABLES = [table.name for table in Base.metadata.sorted_tables]


@pytest.fixture
def run(db, tmp_path, monkeypatch, capsys):
    """Runs the command, and gives the address it wrote and what it printed. Users belong to the
    whole server and not to one database, so this one has another name, and is deleted after."""
    name = "secop_api_test"
    monkeypatch.setattr(api_user, "API_USER", name)
    file = tmp_path / ".env.test-user"

    def run() -> tuple[str, str]:
        monkeypatch.setattr("sys.argv", ["api_user", str(file)])
        api_user.main()
        return file.read_text(encoding="utf-8").strip().removeprefix("DATABASE_URL="), (
            capsys.readouterr().out
        )

    yield run
    db.rollback()
    with engine.begin() as conn:
        if conn.scalar(text(f"SELECT 1 FROM pg_roles WHERE rolname = '{name}'")):
            conn.execute(text(f"DROP OWNED BY {name}"))
            conn.execute(text(f"DROP ROLE {name}"))


@pytest.fixture
def reader(run):
    """The database, as the API's user sees it."""
    address, _ = run()
    reader = create_engine(address)
    yield reader
    reader.dispose()


def test_the_api_works_as_this_user(reader, client, db):
    db.add(an_import())
    db.add(an_entity(id=1))
    db.flush()
    db.add(a_contract(id="A", entity_id=1))
    db.commit()

    def session_as_reader():
        with Session(reader) as session:
            yield session

    app.dependency_overrides[get_session] = session_as_reader
    try:
        for path in app.openapi()["paths"]:  # every endpoint, future ones included
            response = client.get(path.replace("{contract_id}", "A"))
            assert response.status_code == 200, f"{path}: {response.text}"
    finally:
        del app.dependency_overrides[get_session]


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO {} DEFAULT VALUES",
        "UPDATE {} SET id = id",
        "DELETE FROM {}",
        "TRUNCATE {}",
        "DROP TABLE {} CASCADE",
    ],
)
def test_it_changes_nothing(reader, statement, table):
    assert refused(reader, statement.format(table))


def test_it_creates_no_tables(reader):
    assert refused(reader, "CREATE TABLE mine (id int)")


def refused(reader, statement: str) -> bool:
    with reader.connect() as conn, pytest.raises(ProgrammingError) as error:
        conn.execute(text(statement))
    return isinstance(error.value.orig, InsufficientPrivilege)


def test_it_can_read_tables_created_later(reader):
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE later (id int)"))
    try:
        with reader.connect() as conn:
            assert conn.execute(text("SELECT * FROM later")).all() == []
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE later"))


def test_running_it_again_changes_the_password(run):
    old, _ = run()
    new, _ = run()
    assert make_url(old).password != make_url(new).password
    # NullPool: the connection really closes, instead of waiting to be used again.
    with create_engine(new, poolclass=NullPool).connect() as conn:
        assert conn.scalar(text("SELECT current_user")) == "secop_api_test"
    with pytest.raises(OperationalError, match="password authentication failed"):
        create_engine(old, poolclass=NullPool).connect()


def test_the_password_is_written_but_never_printed(run):
    address, printed = run()
    assert make_url(address).password not in printed
    assert printed.splitlines()[0] == f"Database: {database_name()}"


@pytest.mark.parametrize("name", ["neon.txt", ".env", ".env.example"])
def test_it_only_writes_to_a_file_git_ignores(database, monkeypatch, capsys, name):
    monkeypatch.setattr("sys.argv", ["api_user", name])
    with pytest.raises(SystemExit):
        api_user.main()
    assert "must start with .env." in capsys.readouterr().err
