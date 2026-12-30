"""Send a few real requests to an API that is already running, to see that it works as a whole.

The tests check every rule, but they call the code directly. This checks what they can't: that the
thing we deploy starts, reaches its database and answers over the network. CI runs it on the Docker
image. It only reads, so it can also be pointed at the deployed API.

    API_KEY=... uv run python -m scripts.check_api http://localhost:8080

The exit code is 1 if any check fails. The key comes in an environment variable, so it doesn't
stay in the terminal's history or in the list of running programs.
"""

import os
import sys
import time
from collections.abc import Callable

import httpx

# Render's free plan stops the API after 15 minutes without visits, and says it takes about a minute
# to start again. Twice that, so a slow day isn't reported as a failure.
WAIT_SECONDS = 120

Check = tuple[str, Callable[[httpx.Response], bool], str, dict[str, str]]


def checks(key: str) -> list[Check]:
    """(What it checks, what must be true of the response, path, headers)."""
    with_key = {"X-API-Key": key}
    return [
        ("the database can be reached", lambda r: r.status_code == 200, "/health/ready", {}),
        ("no data without a key", lambda r: r.status_code == 401, "/contracts", {}),
        ("a key gets contracts", has_items, "/contracts?limit=1", with_key),
        ("a key gets a summary", has_items, "/summaries/by-entity", with_key),
        ("the docs open", lambda r: r.status_code == 200, "/docs", {}),
        # What the host tells the API about a request that came over HTTPS. A redirect to http://
        # would make the client send its key unencrypted.
        ("redirects stay on HTTPS", goes_to_https, "/contracts/", {"X-Forwarded-Proto": "https"}),
    ]


def has_items(response: httpx.Response) -> bool:
    return response.status_code == 200 and len(response.json()["items"]) > 0


def goes_to_https(response: httpx.Response) -> bool:
    return response.is_redirect and response.headers["Location"].startswith("https://")


def wait_until_up(client: httpx.Client) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            if client.get("/health").status_code == 200:
                return
        except httpx.TransportError:
            pass  # nothing is listening yet
        if time.monotonic() > deadline:
            sys.exit(f"The API didn't answer at {client.base_url} in {WAIT_SECONDS} seconds.")
        time.sleep(0.5)


def main() -> None:
    key = os.environ.get("API_KEY")
    if len(sys.argv) != 2 or not key:
        sys.exit("Usage: API_KEY=... python -m scripts.check_api http://localhost:8080")
    failed = 0
    with httpx.Client(base_url=sys.argv[1], timeout=WAIT_SECONDS) as client:
        wait_until_up(client)
        for name, passes, path, headers in checks(key):
            response = client.get(path, headers=headers)
            ok = passes(response)
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'}  {name}  (GET {path}: {response.status_code})")
    if failed:
        sys.exit(f"{failed} checks failed.")


if __name__ == "__main__":
    main()
