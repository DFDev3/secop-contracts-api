"""What the client sees when something goes wrong, and what the log keeps (D9)."""

import base64
import io
import json
import logging
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app.db import SessionDep, engine
from app.logs import JsonFormatter
from app.main import app
from tests.factories import an_import

SECRET = "the-secret-cause"


@pytest.fixture
def broken_endpoints():
    """Endpoints that fail on purpose, there only while a test runs: the real ones have no bug to
    call."""
    routes = list(app.router.routes)

    @app.get("/test/bug", include_in_schema=False)
    def bug():
        raise RuntimeError(SECRET)

    @app.get("/test/wrong-sql", include_in_schema=False)
    def wrong_sql(session: SessionDep):
        session.execute(text(f'SELECT * FROM "{SECRET}"'))

    @app.get("/test/slow", include_in_schema=False)
    def slow(session: SessionDep):
        session.execute(text("SET LOCAL statement_timeout = 50"))  # not the real 5 s: no waiting
        session.execute(text("SELECT pg_sleep(10)"))

    @app.get("/test/pool-empty", include_in_schema=False)
    def pool_empty():
        raise PoolTimeoutError(SECRET)

    yield
    app.router.routes[:] = routes


class Logs:
    """What the app wrote to stdout."""

    def __init__(self):
        self.bytes = io.BytesIO()
        self.stdout = io.TextIOWrapper(self.bytes)  # sys.stdout is one of these too

    def text(self) -> str:
        """What was written since the last read."""
        written = self.bytes.getvalue().decode("utf-8")
        self.bytes.seek(0)
        self.bytes.truncate()
        return written

    def read(self) -> list[dict]:
        """The same, line by line. Every line has to be JSON. The test client logs its own
        requests; those aren't the app's."""
        lines = [json.loads(line) for line in self.text().splitlines()]
        return [line for line in lines if line["logger"] != "httpx2"]


@pytest.fixture
def logs(monkeypatch) -> Logs:
    """Puts the logging setup back afterwards: the app replaces it when it starts."""
    names = [None, "uvicorn", "uvicorn.error", "uvicorn.access"]
    loggers = [logging.getLogger(name) for name in names]
    before = [(log.handlers[:], log.level, log.propagate) for log in loggers]
    logs = Logs()
    # The app takes sys.stdout when it starts. Pytest swaps its own in and out, so ours is used.
    monkeypatch.setattr(sys, "stdout", logs.stdout)
    yield logs
    for log, (handlers, level, propagate) in zip(loggers, before, strict=True):
        log.handlers, log.propagate = handlers, propagate
        log.setLevel(level)


@pytest.fixture
def api(key, logs, broken_endpoints) -> TestClient:
    """The app as a server runs it: started, so its logging is set up, and answering 500 for a
    bug, where the plain `client` would raise it in the test."""
    with TestClient(app, headers={"X-API-Key": key}, raise_server_exceptions=False) as client:
        logs.text()  # forget whatever starting wrote
        yield client


def problem(response, status: int) -> dict:
    """The body, once it's known to have the shape every error has."""
    body = response.json()
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert body["status"] == status
    assert body["title"] and isinstance(body["detail"], str) and body["detail"]
    assert set(body) <= {"title", "status", "detail", "errors"}
    return body


# --- The shape ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "status", "title"),
    [
        ("GET", "/nope", 404, "Not Found"),
        ("GET", "/contracts/X", 404, "Not Found"),
        ("POST", "/contracts", 405, "Method Not Allowed"),
        ("GET", "/summaries/by-month?signed_to=2020-01-01", 422, "Unprocessable Content"),
        ("GET", "/test/bug", 500, "Internal Server Error"),
        ("GET", "/test/slow", 503, "Service Unavailable"),
    ],
)
def test_every_error_has_one_shape(api, db, method, path, status, title):
    db.add(an_import())
    db.commit()
    body = problem(api.request(method, path), status)
    assert body["title"] == title
    assert "errors" not in body  # only when parameters are wrong


def test_a_wrong_method_says_which_is_right(api):
    assert api.post("/contracts").headers["allow"] == "GET"


def test_every_wrong_parameter_is_listed(api):
    body = problem(api.get("/contracts?limit=500&entiy_id=5"), 422)
    too_many = "Input should be less than or equal to 100"
    unknown = "This endpoint has no parameter with this name"
    assert body["errors"] == [
        {"parameter": "limit", "message": too_many},
        {"parameter": "entiy_id", "message": unknown},
    ]
    assert body["detail"] == f"limit: {too_many}; entiy_id: {unknown}"


def test_our_own_rules_speak_plainly(api):
    body = problem(api.get("/contracts?min_value=2&max_value=1"), 422)
    # Pydantic would write "Value error, " before it.
    assert body["detail"] == "min_value must not be greater than max_value"


def test_the_docs_show_the_shape(api):
    for path, operations in api.get("/openapi.json").json()["paths"].items():
        for status, response in operations["get"]["responses"].items():
            if status >= "400":
                assert list(response["content"]) == ["application/problem+json"], (path, status)


# --- Values that pass as a number or a text, but fit no column ----------------------------


def a_cursor(position: str) -> str:
    return base64.urlsafe_b64encode(position.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    ("path", "parameter"),
    [
        (f"/contracts?entity_id={10**30}", "entity_id"),
        (f"/contracts?entity_id={2**63}", "entity_id"),  # one more than bigint holds
        (f"/summaries/by-month?entity_id={10**30}", "entity_id"),
        (f"/summaries/by-type?entity_id={-(10**30)}", "entity_id"),
        ("/contracts?min_value=1e400000", "min_value"),
        ("/contracts?max_value=1e-400000", "max_value"),
        ("/contracts?min_value=NaN", "min_value"),
        ("/contracts?contract_type=a%00b", "contract_type"),
        ("/summaries/by-entity?contract_type=%00", "contract_type"),
        ("/contracts/a%00b", "contract_id"),
        ("/contracts?cursor=" + a_cursor("2024-01-01T00:00:00+00:00|a\x00b"), "cursor"),
    ],
)
def test_a_value_no_column_can_hold_is_the_clients_mistake(api, path, parameter):
    """Each of these once answered 500 (M2, step 8)."""
    assert [e["parameter"] for e in problem(api.get(path), 422)["errors"]] == [parameter]


@pytest.mark.parametrize(
    "path",
    [
        f"/contracts?entity_id={2**63 - 1}",
        "/contracts?max_value=9999999999999999.99",
        "/contracts?min_value=1e9",
        "/contracts?signed_from=9999-12-31",
        "/contracts?signed_to=0001-01-01",
    ],
)
def test_the_largest_values_that_do_fit_are_accepted(api, path):
    assert api.get(path).status_code == 200


# --- The cause goes to the log, never to the client ---------------------------------------


@pytest.mark.parametrize("path", ["/test/bug", "/test/wrong-sql"])
def test_a_bug_hides_its_cause(api, path):
    """Wrong SQL is a 500, not a 503: trying again won't help."""
    response = api.get(path)
    problem(response, 500)
    assert SECRET not in response.text
    assert response.headers["x-request-id"]  # what the message asks the client to quote


def test_an_unreachable_database_is_explained_only_in_the_log(api, logs, database_down):
    response = api.get("/contracts")

    assert problem(response, 503)["detail"] == (
        "The database can't be reached. Try again in a moment."
    )
    cause, request = logs.read()
    # The driver's own words: "refused" on Linux, "timeout" on Windows.
    assert cause["message"].startswith("Database unavailable: ")
    assert "connection" in cause["message"]
    assert "stack_trace" not in cause  # in an outage every request would write one
    assert (cause["severity"], request["severity"]) == ("ERROR", "ERROR")
    assert cause["request_id"] == request["request_id"] == response.headers["x-request-id"]


def test_a_slow_query_is_cancelled(api, logs):
    response = api.get("/test/slow")
    assert problem(response, 503)["detail"] == (
        "The database took too long to answer. Try again in a moment."
    )
    assert "statement timeout" in logs.read()[0]["message"]


def test_queries_have_a_time_limit():
    """The limit itself, which /test/slow replaces with a shorter one."""
    with engine.connect() as conn:
        assert conn.execute(text("SHOW statement_timeout")).scalar() == "5s"


def test_no_free_connection_is_a_503(api):
    response = api.get("/test/pool-empty")
    problem(response, 503)
    assert SECRET not in response.text


# --- The line each request writes ---------------------------------------------------------


def test_a_request_writes_one_line(api, logs):
    response = api.get("/contracts/CO1.PCCNTR.1?", params={"x": "1"})

    (line,) = logs.read()
    assert line.pop("time").endswith("+00:00")
    duration = line.pop("duration_ms")
    assert isinstance(duration, float) and duration > 0
    # The names are a promise: Project 4 will query them.
    assert line == {
        "severity": "INFO",  # a 404 is the client's mistake, not our failure
        "message": f"GET /contracts/CO1.PCCNTR.1 404 in {duration} ms",
        "logger": "app.requests",
        "request_id": response.headers["x-request-id"],
        "method": "GET",
        "path": "/contracts/CO1.PCCNTR.1",
        "route": "/contracts/{contract_id}",
        "query": "x=1",
        "status": 404,
        "key_id": 1,
    }


def test_headers_and_addresses_are_not_logged(api, logs):
    """API keys travel in a header (D5), and an IP address is personal data."""
    api.get("/health/ready", headers={"X-API-Key": SECRET, "X-Forwarded-For": "203.0.113.7"})
    out = logs.text()
    assert '"path": "/health/ready"' in out
    assert SECRET not in out
    assert "203.0.113.7" not in out
    assert "testclient" not in out  # the address the test client says it calls from


def test_a_health_check_that_went_well_is_not_logged(api, logs):
    response = api.get("/health")
    assert response.status_code == 200
    assert response.headers["x-request-id"]
    assert logs.read() == []


def test_a_health_check_that_failed_is_logged(api, logs, monkeypatch):
    def broken(**_):
        raise RuntimeError(SECRET)

    monkeypatch.setattr("app.routers.health.Health", broken)
    assert api.get("/health").status_code == 500
    (line,) = logs.read()
    assert (line["path"], line["status"], line["severity"]) == ("/health", 500, "ERROR")


def test_the_log_says_whose_request_it_was(api, logs):
    api.get("/contracts")
    api.get("/contracts", headers={"X-API-Key": "secop_wrong"})
    api.get("/health/ready")
    assert [(line["status"], line["key_id"]) for line in logs.read()] == [
        (200, 1),
        (401, None),
        (200, None),
    ]


def test_a_key_in_the_url_never_reaches_the_log(api, logs, key):
    """Sent in the wrong place by mistake, it still works: anyone reading the logs could use it."""
    api.get("/contracts", params={"api_key": key})
    api.get(f"/contracts/{key}")
    api.get("/contracts?cursor=" + "x" * 460 + key)  # cut in the middle of the key
    api.get(f"/test/bug?key={key}")

    written = logs.text()

    assert len(written.splitlines()) >= 4
    assert key[:13] not in written  # one character more than the list of keys shows
    assert '"query": "api_key=secop_[hidden]"' in written
    assert '"path": "/contracts/secop_[hidden]"' in written


def test_a_client_cannot_choose_its_request_id(api, logs):
    response = api.get("/health/ready", headers={"X-Request-ID": "mine"})
    assert response.headers.get_list("x-request-id") == [logs.read()[0]["request_id"]]
    assert response.headers["x-request-id"] != "mine"


def test_a_client_cannot_fake_a_line(api, logs):
    api.get("/nope%0A%7B%22severity%22:%22ERROR%22%7D")
    (line,) = logs.read()
    assert line["path"] == '/nope\n{"severity":"ERROR"}'
    assert (line["severity"], line["route"]) == ("INFO", None)


def test_a_huge_url_is_cut(api, logs):
    api.get("/contracts?cursor=" + "x" * 3000)
    assert len(logs.read()[0]["query"]) == 500


def test_requests_at_the_same_time_keep_their_own_ids(api, logs):
    def call(limit: int) -> tuple[str, str]:
        response = api.get("/contracts", params={"limit": limit})
        return response.headers["x-request-id"], f"limit={limit}"

    with ThreadPoolExecutor(8) as pool:
        answered = dict(pool.map(call, range(1, 33)))

    assert len(answered) == 32
    assert {line["request_id"]: line["query"] for line in logs.read()} == answered


def test_a_stack_trace_stays_on_one_line():
    """Uvicorn logs a bug through this formatter. The test client doesn't run Uvicorn."""
    try:
        raise RuntimeError("línea 1\nlínea 2")
    except RuntimeError:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "failed", None, sys.exc_info())
    line = JsonFormatter().format(record)
    assert "\n" not in line
    assert "RuntimeError: línea 1\nlínea 2" in json.loads(line)["stack_trace"]
