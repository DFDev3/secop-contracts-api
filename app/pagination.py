"""Cursors for paging through contracts (design note D4).

A cursor marks the last contract a client has seen: its signing moment and its ID, the two
values the list is ordered by. The next page is "the contracts after this one". The token is
base64 text, so clients treat it as an opaque value to send back, not something to read or
build. Base64 hides nothing; it only keeps the value safe to put in a URL.
"""

import base64
from datetime import UTC, datetime

SEPARATOR = "|"


class InvalidCursor(ValueError):
    """A cursor this API didn't produce, or one that was damaged on the way."""


def encode_cursor(signed_at: datetime, contract_id: str) -> str:
    """(moment, id) -> token. The moment is written in full, to the microsecond: if it were
    rounded, the next page would start in the wrong place and rows would be skipped or repeated."""
    text = f"{signed_at.astimezone(UTC).isoformat()}{SEPARATOR}{contract_id}"
    # URL-safe alphabet ("-" and "_", not "+" and "/"); the "=" padding is dropped and
    # restored on decoding, so the token needs no escaping in a query string.
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """token -> (moment, id), or InvalidCursor if the token isn't one of ours."""
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        text = base64.urlsafe_b64decode(padded.encode("ascii")).decode()
        moment, contract_id = text.split(SEPARATOR, 1)
        signed_at = datetime.fromisoformat(moment)
    except ValueError:  # bad base64, bad UTF-8, no separator, or not a date and time
        raise InvalidCursor("not a valid cursor") from None
    # PostgreSQL text can't hold a null character, so no real ID has one: the cursor is hand-made.
    if signed_at.tzinfo is None or not contract_id or "\x00" in contract_id:
        raise InvalidCursor("not a valid cursor")
    return signed_at, contract_id
