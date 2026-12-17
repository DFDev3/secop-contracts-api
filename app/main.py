"""Builds the FastAPI application.

Run it locally from the project root:
    uv run uvicorn app.main:app --reload
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.errors import INVALID_PARAMETERS, UNAVAILABLE, use_problem_details
from app.logs import RequestLog, set_up_logging
from app.routers import contracts, health, summaries

DESCRIPTION = """
Search, filter and summarize Colombian public contracts from SECOP II open data.

**Data scope.** This API serves a sample, not national data: every SECOP II contract signed in
2024–2025 by public entities located in Norte de Santander (about 50,000 contracts). Totals and
summaries are true for that slice only.

Source: *SECOP II – Contratos Electrónicos* (datos.gov.co, dataset `jbjy-vk9h`), published by
Colombia Compra Eficiente under CC BY-SA 4.0.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """What runs when the server starts (before `yield`) and stops (after it)."""
    set_up_logging()
    yield


app = FastAPI(
    title="SECOP Contracts API", version="0.1.0", description=DESCRIPTION, lifespan=lifespan
)

app.add_middleware(RequestLog)

use_problem_details(app)

app.include_router(health.router)
app.include_router(contracts.router, responses=INVALID_PARAMETERS | UNAVAILABLE)
app.include_router(summaries.router, responses=INVALID_PARAMETERS | UNAVAILABLE)
