"""Cursors (app/pagination.py): a position in the list, to a token and back."""

import base64
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.pagination import InvalidCursor, decode_cursor, encode_cursor

COLOMBIA = timezone(timedelta(hours=-5))


def token(text: str) -> str:
    """A hand-made cursor: any text, encoded the way ours are."""
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2024, 1, 20, 15, 51, 10, tzinfo=UTC),
        # Rounding this one would start the next page in the wrong place.
        datetime(2024, 1, 20, 15, 51, 10, 373_001, tzinfo=UTC),
        datetime(2024, 1, 31, 19, 15, tzinfo=COLOMBIA),
    ],
    ids=["whole second", "one microsecond matters", "Colombian time"],
)
def test_a_position_survives_the_round_trip(moment):
    assert decode_cursor(encode_cursor(moment, "CO1.PCCNTR.5488301")) == (
        moment,
        "CO1.PCCNTR.5488301",
    )


# Base64 pads its text to a multiple of 4 with "=", which we remove and put back. IDs of four
# lengths in a row go through every amount of padding.
@pytest.mark.parametrize("contract_id", ["A", "AB", "ABC", "ABCD", "ñ|?/+"])
def test_any_id_gives_a_token_safe_in_a_url(contract_id):
    moment = datetime(2024, 1, 1, tzinfo=UTC)
    cursor = encode_cursor(moment, contract_id)

    assert cursor.replace("-", "").replace("_", "").isalnum()
    assert decode_cursor(cursor) == (moment, contract_id)


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "xx",
        "not base64!",
        "ñ",
        base64.urlsafe_b64encode(b"\xff\xfe\xfd").decode(),
        token("2024-01-01T00:00:00+00:00"),
        token("yesterday|A"),
        token("2024-01-01T00:00:00|A"),
        token("2024-01-01T00:00:00+00:00|"),
        token("2024-01-01T00:00:00+00:00|A\x00B"),
    ],
    ids=[
        "empty",
        "too short",
        "not base64",
        "not ASCII",
        "not text inside",
        "no ID part",
        "not a date",
        "no time zone",
        "empty ID",
        "null character in the ID",
    ],
)
def test_a_cursor_that_is_not_ours_is_refused(cursor):
    with pytest.raises(InvalidCursor):
        decode_cursor(cursor)


def test_a_cursor_cut_short_never_fails_another_way():
    """A damaged cursor may still read as a valid position (a shorter ID), which D4 accepts. What
    it must not do is raise anything else: that would answer 500."""
    cursor = encode_cursor(datetime(2024, 1, 20, 15, 51, 10, 373_000, tzinfo=UTC), "CO1.5488301")
    for length in range(len(cursor)):
        try:
            decode_cursor(cursor[:length])
        except InvalidCursor:
            pass
