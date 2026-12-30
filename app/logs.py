"""Logs: one JSON object per line on stdout, one line per request (D9), except health checks
that went well.

The host (Render) collects whatever the process writes to stdout. When a line is JSON, log services
such as Google's Cloud Logging read `severity`, `message` and `time` from it and keep the other
fields searchable. The field
names are a contract: Project 4 will query them in BigQuery, so add fields, don't rename them.

Not logged on purpose: the client's IP address (personal data nothing here needs) and headers
(API keys travel in one, D5). A key sent in the URL by mistake is covered before writing.
"""

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth import hide_keys

logger = logging.getLogger("app.requests")

# The ID of the request being answered. A context variable has a separate value for each request,
# even when many run at once, so any log line can carry the ID without it being passed around.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# The host asks this every few seconds. Each "yes" would be a line that says nothing, and thousands
# a day would bury the real requests.
HEALTH_CHECK = "/health"

# A URL is written by the client: don't let a huge one become a huge log line.
MAX_TEXT = 500


class JsonFormatter(logging.Formatter):
    """A log record as one line of JSON. JSON escapes line breaks, so text sent by a client
    can't fake a second log line."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "request_id": request_id.get(),
            # What the caller passed as extra={"fields": {...}}.
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            line["stack_trace"] = self.formatException(record.exc_info)
        # Over the finished line, so no field is forgotten: the URL, a message, a stack trace.
        return hide_keys(json.dumps(line, ensure_ascii=False, default=str))


def set_up_logging() -> None:
    """Send every log line, Uvicorn's included, to stdout as JSON. Called when the server starts,
    not on import, so scripts that import the app keep their own output clean."""
    # Windows would otherwise write accents in its own encoding.
    sys.stdout.reconfigure(encoding="utf-8")
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    # Uvicorn sets up its own plain-text output. Remove it: its messages go to the handler above.
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Its line per request is replaced by ours, which has the duration and the request ID.
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False


class RequestLog:
    """Middleware: wraps every request, gives it an ID, and logs one line when it ends, unless it
    was a health check that went well.

    The ID is always ours, never taken from the client, and goes back in `X-Request-ID`. Someone
    reporting a problem can quote it, and it finds the matching lines here.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Not reset at the end: Uvicorn logs a crash after this returns, and that line needs the
        # ID too. Each request runs in its own task, so the value can't leak into another.
        request_id.set(uuid.uuid4().hex)
        started = time.perf_counter()
        status = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id.get()
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            # Nothing handled it, so the client gets a 500, sent from outside this middleware.
            status = 500
            raise
        finally:
            if not (scope["path"] == HEALTH_CHECK and status == 200):
                self.log(scope, status, time.perf_counter() - started)

    def log(self, scope: Scope, status: int | None, seconds: float) -> None:
        method, path = scope["method"], scope["path"][:MAX_TEXT]
        # The route's pattern, "/contracts/{contract_id}", groups requests that differ only in an
        # ID. A URL that matches nothing has none.
        route = getattr(scope.get("route"), "path", None)
        duration_ms = round(seconds * 1000, 1)
        # Our failures stand out. A 4xx is the client's mistake: the API did its job.
        level = logging.ERROR if status is not None and status >= 500 else logging.INFO
        logger.log(
            level,
            "%s %s %s in %s ms",
            method,
            path,
            status,
            duration_ms,
            extra={
                "fields": {
                    "method": method,
                    "path": path,
                    "route": route,
                    "query": scope["query_string"].decode("latin-1")[:MAX_TEXT],
                    "status": status,
                    "duration_ms": duration_ms,
                    # Whose request it was: the key's number. None without a valid key.
                    "key_id": scope.get("state", {}).get("key_id"),
                }
            },
        )
