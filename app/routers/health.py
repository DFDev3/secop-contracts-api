"""Health endpoints: is the API process up, and can it reach its database?

Two separate questions, so two endpoints. `/health` never touches the database: whatever
checks it every few seconds must not wake a suspended Neon database (D7) or fail because
of one. `/health/ready` runs a real query, for when we want to know the whole chain works.
"""

from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.db import SessionDep

router = APIRouter(prefix="/health", tags=["health"])


class Health(BaseModel):
    status: Literal["ok"]


@router.get("", summary="Is the API running?")
def health() -> Health:
    """Answers as long as the process is up. Does not touch the database."""
    return Health(status="ok")


@router.get(
    "/ready",
    summary="Can the API reach its database?",
    responses={503: {"description": "The database can't be reached"}},
)
def ready(session: SessionDep) -> Health:
    """Runs `SELECT 1`. Answers 503 if the database can't be reached."""
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The database can't be reached"
        ) from None
    return Health(status="ok")
