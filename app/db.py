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

engine = create_engine(settings.database_url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    """One database session per request: opened when the request needs it, closed when the
    response is done, even if the endpoint raised an error."""
    with Session(engine) as session:
        yield session


# Endpoints ask for a session by declaring a parameter of this type: `session: SessionDep`.
SessionDep = Annotated[Session, Depends(get_session)]
