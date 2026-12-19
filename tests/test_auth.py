"""API keys (app/auth.py) and the table that holds their hashes (D5)."""

import re

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth import VISIBLE_CHARACTERS, hash_key, new_key
from app.models import ApiKey


def a_key_row(key: str) -> ApiKey:
    return ApiKey(name="Test", key_start=key[:VISIBLE_CHARACTERS], key_hash=hash_key(key))


def test_a_key_is_recognisable_and_travels_in_a_header():
    # 32 bytes are 43 characters in this alphabet. Fewer would mean less randomness.
    assert re.fullmatch(r"secop_[A-Za-z0-9_-]{43}", new_key())


def test_no_two_keys_are_the_same():
    assert len({new_key() for _ in range(1000)}) == 1000


def test_the_hash_is_sha_256():
    """The published result for "abc". Any other function would make every key already given out
    stop working."""
    assert hash_key("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_the_visible_part_leaves_the_rest_secret():
    key = new_key()
    assert len(key) - VISIBLE_CHARACTERS == 37


def test_a_stored_key_starts_out_dated_and_not_revoked(db):
    db.add(a_key_row(new_key()))
    db.commit()
    row = db.scalars(select(ApiKey)).one()
    assert row.created_at is not None
    assert row.revoked_at is None


def test_the_database_refuses_a_key_in_place_of_its_hash(db):
    """The one mistake that would undo all this."""
    key = new_key()
    row = a_key_row(key)
    row.key_hash = key
    db.add(row)
    with pytest.raises(IntegrityError, match="key_hash_is_a_hash"):
        db.commit()


def test_the_database_refuses_the_same_key_twice(db):
    key = new_key()
    db.add_all([a_key_row(key), a_key_row(key)])
    with pytest.raises(IntegrityError, match="uq_api_keys_key_hash"):
        db.commit()
