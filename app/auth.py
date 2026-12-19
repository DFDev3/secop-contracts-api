"""API keys (design note D5): how one is made, and what is stored of it.

A key is shown once, when it's created. The database keeps only its hash, so whoever reads the
database, or a copy of it, can't call the API with what they find there.
"""

import hashlib
import secrets

# Says what the text is, to a person and to the tools that search code for leaked keys.
KEY_PREFIX = "secop_"
# How much of a key may be shown afterwards, to tell one from another: the prefix and 6 characters
# of the 43 random ones. Far too few to guess the rest.
VISIBLE_CHARACTERS = len(KEY_PREFIX) + 6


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
