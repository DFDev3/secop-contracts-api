"""The three summaries: by entity, by month and by contract type.

Every expected number comes from the six contracts below, added up by hand.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from tests.factories import COLOMBIA, a_contract, an_entity, an_import

CUCUTA, OCANA, TIBU = 700_000_001, 700_000_002, 700_000_003
SERVICES = "Prestación de servicios"
ALL = ["/summaries/by-entity", "/summaries/by-month", "/summaries/by-type"]


def signed(*when) -> datetime:
    return datetime(*when, tzinfo=COLOMBIA)


@pytest.fixture
def six_contracts(db):
    db.add_all(
        [
            an_import(),
            an_entity(id=CUCUTA, name="Cúcuta"),
            an_entity(id=OCANA, name="Ocaña"),
            an_entity(id=TIBU, name="Tibú"),  # signed nothing
        ]
    )
    db.flush()
    rows = [
        (CUCUTA, "Obra", signed(2024, 1, 31, 23, 30), "100"),  # already February in UTC
        (CUCUTA, SERVICES, signed(2024, 2, 1), "200"),
        (CUCUTA, SERVICES, signed(2024, 2, 10, 9), "600"),
        (OCANA, SERVICES, signed(2024, 2, 20, 9), "5000"),
        # Nothing in March.
        (OCANA, None, signed(2024, 4, 2, 9), "0"),
        (CUCUTA, "Obra", signed(2024, 4, 30, 23, 59), "1000.10"),  # already May in UTC
    ]
    db.add_all(
        a_contract(entity_id=entity, contract_type=type, signed_at=at, value=Decimal(value))
        for entity, type, at, value in rows
    )
    db.commit()


def rows(response) -> list[tuple]:
    """The items as tuples: what they are about, contracts, total, median."""
    assert response.status_code == 200, response.text
    items = []
    for item in response.json()["items"]:
        what = item["entity"]["name"] if "entity" in item else None
        what = what or item.get("month") or item.get("contract_type")
        items.append((what, item["contracts"], item["total_value"], item["median_value"]))
    return items


# --- The numbers -------------------------------------------------------------------------


def test_by_entity(client, six_contracts):
    assert rows(client.get("/summaries/by-entity")) == [  # largest total first
        # With two values the median is the lower one, a real contract's value (D13).
        ("Ocaña", 2, "5000.00", "0.00"),
        ("Cúcuta", 4, "1900.10", "200.00"),
    ]  # Tibú signed nothing, so it isn't listed


def test_by_month(client, six_contracts):
    assert rows(client.get("/summaries/by-month")) == [  # oldest first
        ("2024-01", 1, "100.00", "100.00"),
        ("2024-02", 3, "5800.00", "600.00"),
        ("2024-03", 0, "0.00", None),  # a true zero: the data covers March
        ("2024-04", 2, "1000.10", "0.00"),
    ]


def test_by_type(client, six_contracts):
    assert rows(client.get("/summaries/by-type")) == [  # largest total first
        (SERVICES, 3, "5800.00", "600.00"),
        ("Obra", 2, "1100.10", "100.00"),
        (None, 1, "0.00", "0.00"),  # the source didn't say
    ]


def test_equal_totals_come_in_a_fixed_order(client, db):
    db.add(an_import())
    db.add_all([an_entity(id=OCANA, name="Ocaña"), an_entity(id=CUCUTA, name="Cúcuta")])
    db.flush()
    db.add_all(
        [
            a_contract(entity_id=OCANA, contract_type="B"),
            a_contract(entity_id=CUCUTA, contract_type="A"),
        ]
    )
    db.commit()

    assert [row[0] for row in rows(client.get("/summaries/by-entity"))] == ["Cúcuta", "Ocaña"]
    assert [row[0] for row in rows(client.get("/summaries/by-type"))] == ["A", "B"]


# --- Filters -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "filters", "expected"),
    [
        (
            "by-entity",
            {"contract_type": SERVICES},
            [("Ocaña", 1, "5000.00", "5000.00"), ("Cúcuta", 2, "800.00", "200.00")],
        ),
        ("by-entity", {"signed_to": "2024-01-31"}, [("Cúcuta", 1, "100.00", "100.00")]),
        (
            "by-entity",
            {"signed_from": "2024-04-01", "signed_to": "9999-12-31"},
            [("Cúcuta", 1, "1000.10", "1000.10"), ("Ocaña", 1, "0.00", "0.00")],
        ),
        ("by-entity", {"contract_type": "obra"}, []),
        # The months listed are the ones scope covers, even half of one.
        (
            "by-month",
            {"signed_from": "2024-02-15", "signed_to": "2024-03-10"},
            [("2024-02", 1, "5000.00", "5000.00"), ("2024-03", 0, "0.00", None)],
        ),
        (
            "by-month",
            {"entity_id": CUCUTA, "contract_type": "Obra"},
            [
                ("2024-01", 1, "100.00", "100.00"),
                ("2024-02", 0, "0.00", None),
                ("2024-03", 0, "0.00", None),
                ("2024-04", 1, "1000.10", "1000.10"),
            ],
        ),
        (
            "by-type",
            {"entity_id": OCANA, "signed_to": "2024-03-31"},
            [(SERVICES, 1, "5000.00", "5000.00")],
        ),
        ("by-type", {"contract_type": "Obra"}, [("Obra", 2, "1100.10", "100.00")]),
    ],
    ids=str,
)
def test_filters(client, six_contracts, path, filters, expected):
    assert rows(client.get(f"/summaries/{path}", params=filters)) == expected


def test_every_listed_type_works_as_a_filter(client, six_contracts):
    """The summary by type is where clients find the valid types (D13)."""
    listed = [row for row in rows(client.get("/summaries/by-type")) if row[0] is not None]
    assert len(listed) == 2
    for name, contracts, *_ in listed:
        found = client.get("/contracts", params={"contract_type": name}).json()["items"]
        assert len(found) == contracts


# --- An entity ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["by-month", "by-type"])
def test_an_unknown_entity_answers_404(client, six_contracts, path):
    """Months of zeros would read as "it spent nothing"."""
    response = client.get(f"/summaries/{path}", params={"entity_id": 999})
    assert response.status_code == 404
    assert response.json()["detail"] == "Entity not found"


def test_an_entity_that_signed_nothing_is_not_an_unknown_one(client, six_contracts):
    by_month = rows(client.get("/summaries/by-month", params={"entity_id": TIBU}))
    assert [contracts for _, contracts, *_ in by_month] == [0, 0, 0, 0]
    assert rows(client.get("/summaries/by-type", params={"entity_id": TIBU})) == []


# --- Scope: what the numbers cover (D3, D13) ---------------------------------------------


@pytest.mark.parametrize("path", ALL)
def test_scope_without_filters(client, six_contracts, path):
    assert client.get(path).json()["scope"] == {
        "source": "SECOP II – Contratos Electrónicos, datos.gov.co",
        "note": "A sample, not national data: totals are true for this slice only.",
        "dataset": "jbjy-vk9h",
        "department": "Norte de Santander",
        "signed_from": "2024-01-01",
        "signed_to": "2024-04-30",
        "contract_type": None,
        "entity_id": None,
        "imported_at": "2026-01-15T13:00:00Z",
    }


@pytest.mark.parametrize(
    ("asked", "covered"),
    [
        (("2024-02-10", "2024-02-20"), ("2024-02-10", "2024-02-20")),
        (("2023-06-01", "2024-02-29"), ("2024-01-01", "2024-02-29")),  # starts before the data
        (("2024-04-01", "2030-01-01"), ("2024-04-01", "2024-04-30")),  # ends after it
        (("2023-01-01", "2024-01-01"), ("2024-01-01", "2024-01-01")),  # only its first day
        (("2024-04-30", "2025-01-01"), ("2024-04-30", "2024-04-30")),  # only its last
    ],
)
@pytest.mark.parametrize("path", ALL)
def test_scope_narrows_to_the_dates_asked_for(client, six_contracts, path, asked, covered):
    response = client.get(path, params={"signed_from": asked[0], "signed_to": asked[1]})
    scope = response.json()["scope"]
    assert (scope["signed_from"], scope["signed_to"]) == covered


def test_scope_says_which_type_and_entity(client, six_contracts):
    filters = {"contract_type": "Obra", "entity_id": CUCUTA}
    scope = client.get("/summaries/by-month", params=filters).json()["scope"]
    assert (scope["contract_type"], scope["entity_id"]) == ("Obra", CUCUTA)


def test_scope_describes_the_latest_import(client, db, six_contracts):
    db.add(an_import(date_to=date(2024, 5, 31), imported_at=signed(2026, 2, 1)))
    db.commit()

    response = client.get("/summaries/by-month")

    assert response.json()["scope"]["signed_to"] == "2024-05-31"
    assert [row[0] for row in rows(response)][-1] == "2024-05"


# --- Refusals ----------------------------------------------------------------------------


@pytest.mark.parametrize("path", ALL)
def test_without_an_import_there_is_no_summary(client, path):
    """Numbers without their scope could be taken for national totals."""
    response = client.get(path)
    assert response.status_code == 503
    assert response.json()["detail"] == "No import is recorded, so the data can't be described"


@pytest.mark.parametrize("dates", [{"signed_to": "2023-12-31"}, {"signed_from": "2024-05-01"}])
@pytest.mark.parametrize("path", ALL)
def test_dates_outside_the_data_are_refused(client, six_contracts, path, dates):
    """A total of 0 would read as "nothing was spent then"."""
    response = client.get(path, params=dates)
    assert response.status_code == 422
    assert "from 2024-01-01 to 2024-04-30" in response.json()["detail"]


@pytest.mark.parametrize(
    ("path", "params", "parameter"),
    [
        ("by-entity", {"entity_id": CUCUTA}, "entity_id"),  # it would leave one row (D13)
        ("by-entity", {"limit": 5}, "limit"),
        ("by-month", {"min_value": 1}, "min_value"),
        ("by-type", {"contract_typ": "Obra"}, "contract_typ"),
        ("by-month", {"signed_from": "2024-03-01", "signed_to": "2024-02-01"}, None),
    ],
    ids=str,
)
def test_refusals(client, six_contracts, path, params, parameter):
    response = client.get(f"/summaries/{path}", params=params)
    assert response.status_code == 422
    assert [error["parameter"] for error in response.json()["errors"]] == [parameter]
