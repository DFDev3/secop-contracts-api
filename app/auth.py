"""API keys (design note D5): how one is made, what is stored of it, and how a request is checked.

A key is shown once, when it's created. The database keeps only its hash, so whoever reads the
database, or a copy of it, can't call the API with what they find there.
"""

import hashlib
import re
import secrets
from typing import Annotated

from fastapi import HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy import select

from app.db import SessionDep
from app.limits import rate_limit
from app.models import ApiKey

# Says what the text is, to a person and to the tools that search code for leaked keys.
KEY_PREFIX = "secop_"
# How much of a key may be shown afterwards, to tell one from another: the prefix and 6 characters
# of the 43 random ones. Far too few to guess the rest.
VISIBLE_CHARACTERS = len(KEY_PREFIX) + 6
# A key, or a piece of one longer than its visible part, inside any text.
KEY_IN_TEXT = re.compile(KEY_PREFIX + "[A-Za-z0-9_-]{7,}")

# Reads the header, and adds the "Authorize" button to the docs. auto_error=False: we answer a
# missing key ourselves, to say where it goes.
key_header = APIKeyHeader(
    name="X-API-Key",
    scheme_name="API key",
    # The docs page only keeps the key. The API checks it, on each request.
    description=(
        "Every endpoint that returns data needs one. **This box doesn't check it:** it says "
        '"Authorized" for any text. A wrong key gets a 401 when you send a request.'
    ),
    auto_error=False,
)


def new_key() -> str:
    """A new key: 32 random bytes from the operating system, as text that is safe in a header."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """The SHA-256 of a key, as 64 hexadecimal characters. The same key always gives the same
    hash, so a request's key is found by looking its hash up.

    A password would need a slow hash with a salt (bcrypt, Argon2), because people choose
    passwords that can be guessed. A key is 256 random bits: there is nothing to guess, and a slow
    hash would only make every request slower."""
    return hashlib.sha256(key.encode()).hexdigest()


def hide_keys(text: str) -> str:
    """The text with every key in it covered, for the logs."""
    return KEY_IN_TEXT.sub(KEY_PREFIX + "[hidden]", text)


def require_key(
    request: Request, session: SessionDep, key: Annotated[str | None, Security(key_header)]
) -> None:
    """Let the request through only with a key that exists, wasn't revoked and is within its
    limit. Added to whole routers in app/main.py, so it runs before the endpoint and before its
    parameters are checked."""
    if not key:
        raise refused("This endpoint needs an API key, in the X-API-Key header.")
    key_id = session.scalar(
        select(ApiKey.id).where(ApiKey.key_hash == hash_key(key), ApiKey.revoked_at.is_(None))
    )
    if key_id is None:
        # The same answer for a wrong key and a revoked one: which of the two is in our records.
        raise refused("This API key isn't valid.")
    request.state.key_id = key_id  # for the request's log line (app/logs.py)
    if seconds := rate_limit.wait(key_id):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"This API key has used its {rate_limit.limit} requests for this minute. "
            f"Try again in {seconds} s.",
            headers={"Retry-After": str(seconds)},  # the same, for programs
        )


def refused(detail: str) -> HTTPException:
    # HTTP requires a 401 to name the way to authenticate. API keys have no standard name.
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "APIKey"}
    )
