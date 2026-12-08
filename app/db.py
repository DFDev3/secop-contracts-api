"""Database connection.

The engine holds a small pool of open connections that requests reuse, instead of
opening a new connection (slow) for every request.
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import settings

# How long to wait for a new connection before giving up. Without a limit, a database that
# doesn't answer at all leaves the request waiting forever. Ten seconds leaves room for a
# suspended Neon database to wake up (D7). The limit applies to each address the host name
# resolves to: `localhost` has two (IPv6 and IPv4), so locally the wait can reach 20 seconds.
CONNECT_TIMEOUT_SECONDS = 10

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
)


def get_session() -> Iterator[Session]:
    """One database session per request: opened when the request needs it, closed when the
    response is done, even if the endpoint raised an error."""
    with Session(engine) as session:
        yield session


# Endpoints ask for a session by declaring a parameter of this type: `session: SessionDep`.
SessionDep = Annotated[Session, Depends(get_session)]
