"""GET /contracts: order, filters, refusals and pages."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select, text

from app.db import engine
from app.models import Contract
from tests.factories import COLOMBIA, a_contract, an_entity

CUCUTA, OCANA = 700_000_001, 700_000_002
SERVICES = "Prestación de servicios"


def signed(*when) -> datetime:
    return datetime(*when, tzinfo=COLOMBIA)


@pytest.fixture
def five_contracts(db):
    """Added out of order, so an answer in order is the endpoint's doing."""
    db.add_all([an_entity(id=CUCUTA, name="Cúcuta"), an_entity(id=OCANA, name="Ocaña")])
    db.flush()
    rows = [
        # id, entity, type, signed, value
        ("C", OCANA, "Obra", signed(2024, 2, 15, 10), "300"),
        ("A", CUCUTA, "Obra", signed(2024, 1, 31, 23, 30), "100"),  # February 1 in UTC
        ("E", CUCUTA, None, signed(2025, 1, 10, 8), "0"),
        ("B", CUCUTA, SERVICES, signed(2024, 2, 1), "200"),  # midnight
        ("D", OCANA, SERVICES, signed(2024, 3, 1, 12), "100.50"),
    ]
    db.add_all(
        a_contract(id=id, entity_id=entity, contract_type=type, signed_at=at, value=Decimal(value))
        for id, entity, type, at, value in rows
    )
    db.commit()


def ids(response) -> str:
    assert response.status_code == 200, response.text
    return "".join(contract["id"] for contract in response.json()["items"])


# --- Order and filters -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, "EDCBA"),  # newest first
        ({"entity_id": OCANA}, "DC"),
        ({"contract_type": "Obra"}, "CA"),
        ({"contract_type": SERVICES}, "DB"),
        ({"contract_type": "obra"}, ""),  # matched exactly, capitals included
        ({"contract_type": "Prestacion de servicios"}, ""),  # and accents
        # Days are Colombian and both ends count. In UTC, A would be a February contract.
        ({"signed_from": "2024-02-01"}, "EDCB"),
        ({"signed_to": "2024-01-31"}, "A"),
        ({"signed_from": "2024-02-01", "signed_to": "2024-02-29"}, "CB"),
        ({"signed_from": "2024-02-15", "signed_to": "2024-02-15"}, "C"),
        ({"signed_to": "9999-12-31"}, "EDCBA"),  # there is no day after it
        ({"signed_from": "2030-01-01"}, ""),
        # Both ends count here too.
        ({"min_value": "200"}, "CB"),
        ({"max_value": "100"}, "EA"),
        ({"min_value": "100", "max_value": "100.50"}, "DA"),
        ({"max_value": "0"}, "E"),
        # Together they narrow: a contract must pass all of them.
        ({"entity_id": CUCUTA, "contract_type": "Obra"}, "A"),
        ({"entity_id": CUCUTA, "signed_from": "2024-02-01", "min_value": "1"}, "B"),
        ({"entity_id": OCANA, "contract_type": "Obra", "max_value": "299.99"}, ""),
    ],
    ids=str,
)
def test_filters(client, five_contracts, filters, expected):
    assert ids(client.get("/contracts", params=filters)) == expected


def test_a_list_takes_one_query_for_its_contracts(client, five_contracts):
    """Each contract comes with its entity. Fetching those one by one would be a query per row."""
    queries = []

    def record(conn, cursor, statement, *rest):
        queries.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        items = client.get("/contracts").json()["items"]
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert [c["entity"]["name"] for c in items] == ["Cúcuta", "Ocaña", "Ocaña", "Cúcuta", "Cúcuta"]
    assert len(queries) == 2  # the API key, and the list


def test_an_index_can_find_a_type(db, five_contracts):
    """The index added in M2, step 7. Reading the whole table is turned off, as in test_days.py:
    with five rows PostgreSQL would prefer it."""
    db.execute(text("SET LOCAL enable_seqscan = off"))
    query = (
        select(Contract.id)
        .where(Contract.contract_type == "Obra")
        .order_by(Contract.signed_at.desc(), Contract.id.desc())
        .compile(db.connection())
    )
    plan = db.connection().exec_driver_sql(f"EXPLAIN {query}", query.params)
    assert "ix_contracts_type_signed" in "\n".join(row[0] for row in plan)


# --- Refusals: a mistake is reported, never answered with the wrong contracts (D12) -------


@pytest.mark.parametrize(
    ("params", "parameter"),
    [
        ({"entiy_id": OCANA}, "entiy_id"),  # misspelt: ignoring it would return every contract
        ({"entity_id": "ocaña"}, "entity_id"),
        ({"signed_from": "2024-02-30"}, "signed_from"),
        ({"signed_to": "01/02/2024"}, "signed_to"),
        ({"min_value": "-1"}, "min_value"),
        ({"max_value": "mil"}, "max_value"),
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
        ({"cursor": "xx"}, "cursor"),
        # Two parameters that contradict each other: neither one is wrong alone.
        ({"signed_from": "2024-02-02", "signed_to": "2024-02-01"}, None),
        ({"min_value": "2", "max_value": "1"}, None),
    ],
    ids=str,
)
def test_refusals(client, params, parameter):
    response = client.get("/contracts", params=params)
    assert response.status_code == 422
    assert [error["parameter"] for error in response.json()["errors"]] == [parameter]


# --- Pages -------------------------------------------------------------------------------


@pytest.fixture
def many_contracts(db) -> list[str]:
    """23 contracts signed at only 6 different moments, so every page cuts through a tie.
    Returns their IDs in the order the list should have: newest first, then by ID, backwards."""
    db.add_all([an_entity(id=CUCUTA), an_entity(id=OCANA)])
    db.flush()
    contracts = [
        a_contract(
            id=f"{number:02d}",
            entity_id=CUCUTA if number % 3 else OCANA,
            signed_at=signed(2024, 5, 10, 9) + timedelta(microseconds=number % 6),
        )
        for number in range(23)
    ]
    in_order = sorted(contracts, key=lambda c: (c.signed_at, c.id), reverse=True)
    expected = [c.id for c in in_order]
    db.add_all(contracts)
    db.commit()
    return expected


def walk(client, **params) -> list[list[str]]:
    """Every page, following next_cursor until there is none."""
    pages = []
    while True:
        response = client.get("/contracts", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        pages.append([contract["id"] for contract in page["items"]])
        if page["next_cursor"] is None:
            return pages
        assert len(pages) < 50, "the pages never end"
        params["cursor"] = page["next_cursor"]


@pytest.mark.parametrize(
    ("limit", "sizes"),
    [
        (1, [1] * 23),
        (5, [5, 5, 5, 5, 3]),
        (22, [22, 1]),
        (23, [23]),  # exactly one page: no cursor to an empty second one
        (100, [23]),
    ],
)
def test_pages_repeat_nothing_and_miss_nothing(client, many_contracts, limit, sizes):
    pages = walk(client, limit=limit)
    assert [len(page) for page in pages] == sizes
    assert sum(pages, []) == many_contracts


def test_pages_of_a_filtered_list(client, many_contracts):
    expected = [id for id in many_contracts if int(id) % 3 == 0]
    assert sum(walk(client, entity_id=OCANA, limit=3), []) == expected


def test_a_page_is_20_contracts_unless_asked_otherwise(client, many_contracts):
    assert [len(page) for page in walk(client)] == [20, 3]


def test_a_contract_added_between_pages_shifts_nothing(client, db, many_contracts):
    """The reason for cursors (D4): with page numbers, a new contract at the top would push the
    last one of page 1 onto page 2, and the client would see it twice."""
    first = client.get("/contracts", params={"limit": 5}).json()
    db.add(a_contract(id="new", signed_at=signed(2024, 6, 1)))
    db.commit()

    rest = walk(client, limit=5, cursor=first["next_cursor"])

    assert [c["id"] for c in first["items"]] + sum(rest, []) == many_contracts


def test_no_contracts_is_an_empty_list(client):
    response = client.get("/contracts")
    assert (response.status_code, response.json()) == (200, {"items": [], "next_cursor": None})
