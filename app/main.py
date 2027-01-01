"""Builds the FastAPI application.

Run it locally from the project root:
    uv run uvicorn app.main:app --reload
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import RedirectResponse

from app.auth import require_key
from app.errors import (
    INVALID_PARAMETERS,
    NO_VALID_KEY,
    TOO_MANY_REQUESTS,
    UNAVAILABLE,
    use_problem_details,
)
from app.limits import REQUESTS_PER_MINUTE
from app.logs import RequestLog, set_up_logging
from app.routers import contracts, health, summaries

DESCRIPTION = f"""
Search, filter and summarize Colombian public contracts from SECOP II open data.

**Data scope.** This API serves a sample, not national data: every SECOP II contract signed in
2024–2025 by public entities located in Norte de Santander (about 50,000 contracts). Totals and
summaries are true for that slice only.

**Access.** Every endpoint that returns data needs an API key, in the `X-API-Key` header. Here, use
the *Authorize* button, then look at *Server response* after sending a request: the responses listed
below it are only examples. Each key may make {REQUESTS_PER_MINUTE} requests a minute.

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


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def home() -> RedirectResponse:
    """Whoever opens the bare address sees the docs, not an error. A temporary redirect (307), so
    browsers don't remember it: the demo page will take this place (D10)."""
    return RedirectResponse("/docs")


app.include_router(health.router)
# Everything that returns data asks for a key. Health stays open, for whatever monitors the API.
for router in (contracts.router, summaries.router):
    app.include_router(
        router,
        dependencies=[Depends(require_key)],
        responses=NO_VALID_KEY | INVALID_PARAMETERS | TOO_MANY_REQUESTS | UNAVAILABLE,
    )
