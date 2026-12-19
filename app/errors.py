"""One shape for every error: Problem Details, the standard for HTTP API errors (RFC 9457, D9).

FastAPI answers errors in two shapes: `detail` is a list for a validation error and plain text
for everything else. Here every error has the same fields, and `detail` is always text.

Endpoints don't change: they keep raising HTTPException, and Pydantic keeps validating. The
handlers below are where either one becomes a response. Two more cover what endpoints don't raise
themselves: a database that can't be reached (503) and a bug (500). For those the client gets a
general sentence, and the real cause goes to the log.
"""

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import QueryCanceled
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

# Starlette's, not FastAPI's: it is the parent class, and the one raised for an unknown URL or a
# method the URL doesn't take. A handler for it catches both.
from starlette.exceptions import HTTPException

from app.logs import request_id

logger = logging.getLogger("app.errors")

PROBLEM_JSON = "application/problem+json"


class ParameterError(BaseModel):
    """One thing wrong with the request."""

    parameter: str | None = Field(
        description="The parameter that is wrong. `null` when the problem is how two of them "
        "combine, such as a range whose start is after its end.",
        examples=["limit"],
    )
    message: str = Field(examples=["Input should be less than or equal to 100"])


class Problem(BaseModel):
    """An error, as Problem Details (RFC 9457). The standard's `type` field is left out, which it
    defines as "nothing more to say than the status code"."""

    title: str = Field(
        description="The name of the status code.", examples=["Unprocessable Content"]
    )
    status: int = Field(description="The HTTP status code, repeated.", examples=[422])
    detail: str = Field(
        description="What went wrong this time, in words.",
        examples=["limit: Input should be less than or equal to 100"],
    )
    errors: list[ParameterError] | None = Field(
        None, description="Only when parameters are wrong: each problem on its own."
    )


# For `responses=` on routes and routers, so the docs show the shape.
INVALID_PARAMETERS = {422: {"model": Problem, "description": "A parameter is wrong or unknown."}}
NO_VALID_KEY = {401: {"model": Problem, "description": "The API key is missing or isn't valid."}}
TOO_MANY_REQUESTS = {
    429: {"model": Problem, "description": "The key used up its requests. See `Retry-After`."}
}
UNAVAILABLE = {
    503: {"model": Problem, "description": "The database can't be reached, or took too long."}
}


def problem(
    status: int,
    detail: str,
    errors: list[ParameterError] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = Problem(title=HTTPStatus(status).phrase, status=status, detail=detail, errors=errors)
    return JSONResponse(
        # `errors` is left out, not null, on the errors that don't have it.
        body.model_dump(exclude={"errors"} if errors is None else None),
        status_code=status,
        headers=headers,
        media_type=PROBLEM_JSON,
    )


def parameter_error(error: dict) -> ParameterError:
    """One of Pydantic's errors, in our words where its own would confuse a client."""
    # The location is ("query", "limit"), or just ("query",) for a rule about two parameters.
    location = error["loc"][1:]
    message = error["msg"]
    if error["type"] == "extra_forbidden":
        message = "This endpoint has no parameter with this name"
    elif error["type"] == "value_error":
        # Raised by our own validators. Pydantic puts "Value error, " before the message.
        message = str(error["ctx"]["error"])
    return ParameterError(
        parameter=".".join(str(part) for part in location) or None, message=message
    )


def on_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
    # The headers matter: a 405 says in `Allow` which methods the URL does take.
    return problem(exc.status_code, exc.detail, headers=exc.headers)


def on_invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [parameter_error(error) for error in exc.errors()]
    detail = "; ".join(f"{e.parameter}: {e.message}" if e.parameter else e.message for e in errors)
    return problem(HTTPStatus.UNPROCESSABLE_CONTENT, detail, errors)


def on_database_unavailable(
    request: Request, exc: OperationalError | PoolTimeoutError
) -> JSONResponse:
    """The database is down, unreachable, cutting connections or too slow: worth
    retrying, and not a bug.
    Other database errors (wrong SQL, a missing table) aren't caught here: those are bugs."""
    # `orig` is the driver's own error, with the reason. Only that line is logged, not the stack
    # trace: during an outage every request fails the same way.
    cause = getattr(exc, "orig", None) or exc
    logger.error("Database unavailable: %s: %s", type(cause).__name__, cause)
    # The time limit on queries (app/db.py) arrives here too, but there the database did answer.
    what = (
        "The database took too long to answer"
        if isinstance(cause, QueryCanceled)
        else "The database can't be reached"
    )
    return problem(HTTPStatus.SERVICE_UNAVAILABLE, f"{what}. Try again in a moment.")


def on_bug(request: Request, exc: Exception) -> JSONResponse:
    """Anything nothing else handled. Not logged here: Starlette raises it again after this
    response, and Uvicorn logs it with its stack trace."""
    # This runs outside the RequestLog middleware, so the header has to be added here.
    return problem(
        HTTPStatus.INTERNAL_SERVER_ERROR,
        "Something failed on our side. If you report it, include the X-Request-ID header of this "
        "response.",
        headers={"X-Request-ID": request_id.get() or ""},
    )


def use_problem_details(app: FastAPI) -> None:
    """Make every error of this app a Problem, in the responses and in the docs."""
    app.add_exception_handler(HTTPException, on_http_exception)
    app.add_exception_handler(RequestValidationError, on_invalid_request)
    app.add_exception_handler(OperationalError, on_database_unavailable)
    app.add_exception_handler(PoolTimeoutError, on_database_unavailable)
    app.add_exception_handler(Exception, on_bug)

    # FastAPI documents every response as application/json. Correct the errors' content type.
    build_docs = app.openapi

    def openapi() -> dict:
        docs = build_docs()
        for path in docs["paths"].values():
            for operation in path.values():
                for status, response in operation["responses"].items():
                    content = response.get("content", {})
                    if status >= "400" and "application/json" in content:
                        content[PROBLEM_JSON] = content.pop("application/json")
        return docs

    app.openapi = openapi
