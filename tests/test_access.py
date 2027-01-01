"""Who may call the API: every endpoint that returns data asks for a key (D5)."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth import hash_key, new_key
from app.main import app
from app.models import ApiKey

PUBLIC = {"/health", "/health/ready"}
ENDPOINTS = app.openapi()["paths"]
DATA = sorted(set(ENDPOINTS) - PUBLIC)


@pytest.fixture
def stranger(db) -> TestClient:
    """A client with no key."""
    return TestClient(app)


def detail(response) -> str:
    assert response.status_code == 401, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["www-authenticate"] == "APIKey"  # HTTP requires it on a 401
    return response.json()["detail"]


# --- What needs a key ----------------------------------------------------------------------


@pytest.mark.parametrize("path", DATA)
def test_every_endpoint_but_health_needs_a_key(stranger, path):
    """The list comes from the API itself, so an endpoint added later without a key fails here."""
    response = stranger.get(path.replace("{contract_id}", "X"))
    assert detail(response) == "This endpoint needs an API key, in the X-API-Key header."


def test_the_data_endpoints_are_the_ones_we_think():
    assert DATA == [
        "/contracts",
        "/contracts/{contract_id}",
        "/summaries/by-entity",
        "/summaries/by-month",
        "/summaries/by-type",
    ]


@pytest.mark.parametrize("path", ["/health", "/health/ready", "/docs", "/openapi.json"])
def test_health_and_the_docs_are_public(stranger, path):
    assert stranger.get(path).status_code == 200


@pytest.mark.parametrize("method", ["GET", "HEAD"])  # the host asks with HEAD when it deploys
def test_the_bare_address_leads_to_the_docs(stranger, method):
    response = stranger.request(method, "/", follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (307, "/docs")


def test_the_docs_say_which_endpoints_need_a_key():
    locked = {path for path, methods in ENDPOINTS.items() if methods["get"].get("security")}
    assert locked == set(DATA)
    assert all("401" in ENDPOINTS[path]["get"]["responses"] for path in DATA)


# --- Which keys are valid -------------------------------------------------------------------


def test_a_valid_key_gets_in(stranger, key):
    assert stranger.get("/contracts", headers={"X-API-Key": key}).status_code == 200


@pytest.mark.parametrize(
    "spoil",
    [
        lambda key: new_key(),
        lambda key: key[:-1],
        lambda key: key + "A",
        lambda key: key.swapcase(),
        hash_key,  # what someone who read the database would have
        lambda key: key[:12],  # what the list of keys shows
        lambda key: "ñ'; --".encode(),
    ],
    ids=["another", "shorter", "longer", "other capitals", "its hash", "its start", "odd text"],
)
def test_any_other_key_does_not(stranger, key, spoil):
    response = stranger.get("/contracts", headers={"X-API-Key": spoil(key)})
    assert detail(response) == "This API key isn't valid."


def test_an_empty_key_is_a_missing_one(stranger):
    response = stranger.get("/contracts", headers={"X-API-Key": ""})
    assert "needs an API key" in detail(response)


def test_a_revoked_key_stops_working_at_once(client, db):
    assert client.get("/contracts").status_code == 200
    db.scalars(select(ApiKey)).one().revoked_at = datetime.now(UTC)
    db.commit()
    # The same words as for a key that never existed.
    assert detail(client.get("/contracts")) == "This API key isn't valid."


# --- What comes first -----------------------------------------------------------------------


def test_the_key_is_checked_before_the_parameters(stranger):
    assert "needs an API key" in detail(stranger.get("/contracts?limit=0&nope=1"))


def test_without_a_key_the_database_is_not_even_asked(stranger, database_down):
    """So requests with no key can't keep it busy, or awake."""
    assert "needs an API key" in detail(stranger.get("/contracts"))


def test_a_key_that_cannot_be_checked_does_not_get_in(client, database_down):
    assert client.get("/contracts").status_code == 503
