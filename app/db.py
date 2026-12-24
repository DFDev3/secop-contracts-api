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

# How long one query may run before PostgreSQL cancels it. The slowest query takes about 75 ms,
# and about half a second when nothing is in memory yet, so reaching this means something is wrong.
# Set when a connection opens: that needs a direct connection, as a pooler such as Neon's
# PgBouncer refuses the `options` setting.
STATEMENT_TIMEOUT_MS = 5_000

# How long to wait on an open connection whose other end has vanished. A server that is gone can't
# cancel its own query, so this side has to notice: the operating system checks a quiet connection
# after 5 seconds, then every 2, and gives up after 3 checks (keepalives). tcp_user_timeout covers
# data that was sent and never acknowledged; it only exists on Linux, where the API is deployed.
# Not covered: a server whose network still answers while PostgreSQL itself is frozen.
DEAD_CONNECTION_LIMITS = {
    "keepalives_idle": 5,
    "keepalives_interval": 2,
    "keepalives_count": 3,
    "tcp_user_timeout": 10_000,  # milliseconds
}

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args={
        "connect_timeout": CONNECT_TIMEOUT_SECONDS,
        "options": f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
        **DEAD_CONNECTION_LIMITS,
    },
)


def database_name() -> str:
    """Which database this process works on, without its password. Every command prints it first:
    the same command works on the local database or the live one, and only the address differs.
    Print it with flush=True: outside a terminal, Python would hold it back until the end."""
    return f"{engine.url.host}/{engine.url.database}"


def get_session() -> Iterator[Session]:
    """One database session per request: opened when the request needs it, closed when the
    response is done, even if the endpoint raised an error."""
    with Session(engine) as session:
        yield session


# Endpoints ask for a session by declaring a parameter of this type: `session: SessionDep`.
SessionDep = Annotated[Session, Depends(get_session)]
