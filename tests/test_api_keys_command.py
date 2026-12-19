"""The command that creates, lists and revokes API keys (scripts/api_keys.py)."""

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.auth import hash_key
from app.models import ApiKey
from scripts import api_keys


@pytest.fixture
def run(db, capsys, monkeypatch):
    """Runs the command as typed in a terminal, and gives back what it printed."""

    def run(*words: str) -> str:
        monkeypatch.setattr("sys.argv", ["api_keys", *words])
        api_keys.main()
        db.expire_all()  # read again what the command changed
        return capsys.readouterr().out

    return run


def key_in(output: str) -> str:
    (key,) = re.findall(r"secop_[\w-]{43}", output)  # exactly one, once
    return key


def test_create_shows_the_key_and_stores_only_its_hash(run, db):
    key = key_in(run("create", "  Demo page "))

    row = db.scalars(select(ApiKey)).one()
    assert row.name == "Demo page"
    assert row.key_hash == hash_key(key)
    assert key.startswith(row.key_start)
    assert row.revoked_at is None
    stored = [getattr(row, column.name) for column in ApiKey.__table__.c]
    assert key not in stored


def test_list_tells_keys_apart_without_showing_them(run, db):
    first = key_in(run("create", "First"))
    second = key_in(run("create", "Second"))
    run("revoke", "1")
    for row in db.scalars(select(ApiKey)):
        row.created_at = datetime(2026, 3, 2, 2, tzinfo=UTC)  # still March 1 in Colombia
        if row.revoked_at:
            row.revoked_at = datetime(2026, 4, 5, 12, tzinfo=UTC)
    db.commit()

    output = run("list")

    assert output.splitlines()[1:] == [
        f"   1  {first[:12]}...  created 2026-03-01  revoked 2026-04-05  First",
        f"   2  {second[:12]}...  created 2026-03-01  active  Second",
    ]
    assert first not in output and second not in output


def test_list_with_no_keys(run):
    assert "No keys yet." in run("list")


def test_revoke_stops_one_key_and_keeps_its_row(run, db):
    run("create", "First")
    run("create", "Second")

    assert "Revoked key 1 (First)." in run("revoke", "1")

    first, second = db.scalars(select(ApiKey).order_by(ApiKey.id))
    assert abs((datetime.now(UTC) - first.revoked_at).total_seconds()) < 60
    assert second.revoked_at is None


def test_revoking_twice_keeps_the_first_date(run, db):
    run("create", "First")
    run("revoke", "1")
    when = db.get(ApiKey, 1).revoked_at
    with pytest.raises(SystemExit, match=r"Key 1 \(First\) was already revoked on 20"):
        run("revoke", "1")
    db.expire_all()
    assert db.get(ApiKey, 1).revoked_at == when


def test_revoking_a_key_that_does_not_exist_fails(run):
    with pytest.raises(SystemExit, match="There is no key 9."):
        run("revoke", "9")


def test_a_key_without_a_name_is_refused(run, db):
    with pytest.raises(SystemExit, match="A key needs a name"):
        run("create", "   ")
    assert db.scalars(select(ApiKey)).all() == []


def test_it_says_which_database_but_not_the_password(run):
    first_line = run("list").splitlines()[0]
    assert first_line == "Database: localhost/secop_test"
