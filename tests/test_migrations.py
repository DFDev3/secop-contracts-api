"""The migrations (migrations/versions/). The test database is built by them, so every test that
uses it already checks that they run from nothing."""

from alembic import command
from sqlalchemy import inspect

from app.db import database_name, engine


def test_the_tables_match_the_models(database, migrations):
    """Fails when a model changed and its migration was forgotten."""
    command.check(migrations)


def test_every_migration_can_be_undone(database, migrations):
    command.downgrade(migrations, "base")
    try:
        assert inspect(engine).get_table_names() == ["alembic_version"]
    finally:
        command.upgrade(migrations, "head")  # the other tests need the tables back


def test_it_says_which_database_first(database, migrations, capsys):
    command.upgrade(migrations, "head")  # already there: nothing changes
    assert capsys.readouterr().out.splitlines()[0] == f"Database: {database_name()}"
