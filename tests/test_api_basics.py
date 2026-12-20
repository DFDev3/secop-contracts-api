"""The health endpoints and GET /contracts/{id}, called the way a client would."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.db import engine
from tests.factories import COLOMBIA, a_contract, an_entity


def test_health_answers_without_the_database(client, database_down):
    """Whatever checks the API every few seconds uses this one: it must not need the database."""
    response = client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_ready_answers_when_the_database_does(client):
    response = client.get("/health/ready")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


# Two of the endpoints: the others reach the database the same way. On Windows each case takes
# about 2 seconds, which is how long a refused connection is retried there.
@pytest.mark.parametrize("path", ["/health/ready", "/summaries/by-entity"])
def test_a_database_that_cannot_be_reached_answers_503(client, database_down, path):
    response = client.get(path)

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == "The database can't be reached. Try again in a moment."


def test_a_contract(client, db):
    db.add(an_entity(id=700_445_042, name="Municipio de San José de Cúcuta", city="Cúcuta"))
    db.flush()
    db.add(
        a_contract(
            id="CO1.PCCNTR.5488301",
            entity_id=700_445_042,
            contract_type="Prestación de servicios",
            # 7:15 pm in Colombia is 00:15 the next day in UTC: two different days.
            signed_at=datetime(2024, 1, 31, 19, 15, 0, 373_000, tzinfo=COLOMBIA),
            value=Decimal("9999999999999999.99"),  # floating point would change the last digits
            supplier_name="TNS SAS",
            is_sme=False,
        )
    )
    db.commit()

    response = client.get("/contracts/CO1.PCCNTR.5488301")

    assert response.status_code == 200
    contract = response.json()
    assert contract["entity"] == {
        "id": 700445042,
        "name": "Municipio de San José de Cúcuta",
        "nit": None,
        "department": None,
        "city": "Cúcuta",
        "level": None,
        "sector": None,
        "branch": None,
    }
    assert contract["signed_at"] == "2024-02-01T00:15:00.373000Z"  # always UTC (D11)
    assert contract["signed_on"] == "2024-01-31"  # the Colombian day (D2)
    assert contract["value"] == "9999999999999999.99"  # money as text, exact (D2)
    assert contract["amount_paid"] is None
    assert (contract["contract_type"], contract["supplier_name"], contract["is_sme"]) == (
        "Prestación de servicios",
        "TNS SAS",
        False,
    )
    # Exactly these fields: no personal data the API doesn't need (D2).
    assert set(contract) == {
        "id", "entity", "reference", "process_id", "status", "contract_type",
        "procurement_method", "description", "signed_at", "signed_on", "start_date", "end_date",
        "value", "amount_paid", "supplier_name", "supplier_doc_type", "supplier_nit", "is_sme",
        "url", "source_updated_at",
    }  # fmt: skip


@pytest.fixture
def tokyo_connections(database):
    """New connections to the test database start in Tokyo time: the server's choice, not ours."""
    name = engine.url.database  # the test database in use, whatever its name
    with engine.connect() as conn:
        conn.execute(text(f"ALTER DATABASE \"{name}\" SET timezone TO 'Asia/Tokyo'"))
        conn.commit()
    engine.dispose()  # so the next requests open new connections, which read the setting
    yield
    with engine.connect() as conn:
        conn.execute(text(f'ALTER DATABASE "{name}" RESET timezone'))
        conn.commit()
    engine.dispose()


def test_moments_are_utc_whatever_the_connection_zone(client, db, tokyo_connections):
    db.add(an_entity())
    db.flush()
    db.add(
        a_contract(
            id="A",
            signed_at=datetime(2024, 1, 31, 19, 15, tzinfo=COLOMBIA),
            source_updated_at=datetime(2025, 3, 1, 8, tzinfo=COLOMBIA),
            start_date=date(2024, 2, 1),
        )
    )
    db.commit()

    contract = client.get("/contracts/A").json()

    with engine.connect() as conn:  # the setting did reach the connections
        assert conn.execute(text("SHOW timezone")).scalar() == "Asia/Tokyo"
    assert contract["signed_at"] == "2024-02-01T00:15:00Z"
    assert contract["source_updated_at"] == "2025-03-01T13:00:00Z"
    assert (contract["signed_on"], contract["start_date"]) == ("2024-01-31", "2024-02-01")


@pytest.mark.parametrize("contract_id", ["CO1.PCCNTR.0000000", "co1.pccntr.5488301"])
def test_an_unknown_contract_answers_404(client, db, contract_id):
    db.add(an_entity())
    db.flush()
    db.add(a_contract(id="CO1.PCCNTR.5488301"))
    db.commit()

    response = client.get(f"/contracts/{contract_id}")  # IDs match exactly, capitals too

    assert response.status_code == 404
    assert response.json() == {"title": "Not Found", "status": 404, "detail": "Contract not found"}


@pytest.mark.parametrize(
    "path",
    [
        "/contracts/X",  # 404 from the endpoint
        "/contracts?limit=0",  # 422 before the endpoint runs
        "/summaries/by-entity",  # 503 from scope: no import recorded
        "/summaries/by-month?entity_id=1",  # 404 after a query
        "/contracts",  # 200
    ],
)
def test_every_request_gives_its_connection_back(client, path):
    """A connection not given back after a failed request would leave the pool empty after a few
    errors: every later request would wait, then fail."""
    for _ in range(engine.pool.size() + 2):  # more requests than the pool has connections
        client.get(path)
    assert engine.pool.checkedout() == 0
