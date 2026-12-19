"""The limit of requests per key (app/limits.py, D5)."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.auth import hash_key, new_key
from app.limits import REQUESTS_PER_MINUTE, RateLimit, rate_limit
from app.main import app
from app.models import ApiKey


class Clock:
    """A clock the test moves by hand, so nothing waits."""

    now = 1000.0

    def __call__(self) -> float:
        return self.now


# --- The counting --------------------------------------------------------------------------


def test_a_key_gets_its_requests_then_waits_for_its_window_to_end():
    clock = Clock()
    limit = RateLimit(3, seconds=60, clock=clock)

    assert [limit.wait(1) for _ in range(3)] == [0, 0, 0]
    clock.now += 12.5
    assert limit.wait(1) == 48  # 47.5, rounded up: at 47 it would still be refused
    clock.now += 47.4
    assert limit.wait(1) == 1
    clock.now += 0.1  # 60 seconds since the first request
    assert [limit.wait(1) for _ in range(4)] == [0, 0, 0, 60]


def test_insisting_does_not_make_the_wait_longer():
    clock = Clock()
    limit = RateLimit(1, seconds=60, clock=clock)
    limit.wait(1)
    for _ in range(5):
        clock.now += 10
        limit.wait(1)
    clock.now += 10
    assert limit.wait(1) == 0


def test_each_key_has_its_own_count():
    limit = RateLimit(1)
    assert limit.wait(1) == 0
    assert limit.wait(1) > 0
    assert limit.wait(2) == 0


def test_requests_at_the_same_moment_are_all_counted():
    class SlowToRead(dict):
        """Leaves time for another thread to come in between reading a count and writing it."""

        def get(self, *args):
            found = super().get(*args)
            time.sleep(0.001)
            return found

    limit = RateLimit(20)
    limit.windows = SlowToRead()
    with ThreadPoolExecutor(8) as pool:
        waits = list(pool.map(limit.wait, [1] * 60))
    assert waits.count(0) == 20


# --- In the API ------------------------------------------------------------------------------


@pytest.fixture
def three_requests(monkeypatch):
    monkeypatch.setattr(rate_limit, "limit", 3)


def test_the_limit_is_60_a_minute():
    assert (rate_limit.limit, rate_limit.seconds) == (REQUESTS_PER_MINUTE, 60) == (60, 60)


def test_too_many_requests_answer_429(client, three_requests):
    # Every request with a valid key counts, whatever its answer and its endpoint.
    paths = ["/contracts", "/contracts/X", "/contracts?limit=0"]
    assert [client.get(path).status_code for path in paths] == [200, 404, 422]

    response = client.get("/summaries/by-type")

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    seconds = response.headers["retry-after"]
    assert 55 <= int(seconds) <= 60
    assert response.json() == {
        "title": "Too Many Requests",
        "status": 429,
        "detail": "This API key has used its 3 requests for this minute. "
        f"Try again in {seconds} s.",
    }


def test_one_key_at_its_limit_stops_nobody_else(client, db, three_requests):
    other = new_key()
    db.add(ApiKey(name="Other", key_start=other[:12], key_hash=hash_key(other)))
    db.commit()
    for _ in range(4):
        client.get("/contracts")

    assert client.get("/contracts").status_code == 429
    assert client.get("/contracts", headers={"X-API-Key": other}).status_code == 200
    assert client.get("/health/ready").status_code == 200  # no key, no limit


def test_requests_without_a_valid_key_are_not_counted(client, three_requests):
    for _ in range(5):
        assert client.get("/contracts", headers={"X-API-Key": new_key()}).status_code == 401
    assert client.get("/contracts").status_code == 200
    assert len(rate_limit.windows) == 1  # so made-up keys can't fill the memory


def test_the_docs_mention_the_limit():
    docs = app.openapi()
    assert "60 requests a minute" in docs["info"]["description"]
    limited = {path for path, get in docs["paths"].items() if "429" in get["get"]["responses"]}
    assert limited == set(docs["paths"]) - {"/health", "/health/ready"}
