"""The cleaning rules, run from the tables that document them (docs/cleaning/).

Add a rule or an example there, not here: the tests read the files.
"""

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from scripts import cleaning
from scripts.cleaning import Rejected, is_newer, to_contract, to_entity, transform
from tests.factories import NEWEST_WINS, raw_row

TABLES = Path(__file__).parent.parent / "docs" / "cleaning"


def read(name: str) -> list[dict]:
    with open(TABLES / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


EXAMPLES = read("examples.csv")
FIELDS = read("fields.csv")

# For each rule: the function that applies it, and how to read its output from the table.
RULES = {
    "text": (cleaning.clean_text, str),
    "category": (cleaning.clean_category, str),
    "moment": (cleaning.parse_timestamp, datetime.fromisoformat),
    "day": (cleaning.parse_date, date.fromisoformat),
    "amount": (cleaning.parse_money, Decimal),
    "yes_no": (cleaning.parse_yes_no, {"true": True, "false": False}.__getitem__),
    "url": (cleaning.parse_url, str),
    "code": (cleaning.parse_code, int),
}


def raw_input(example: dict):
    if example["input"] == "NULL":
        return None
    return json.loads(example["input"]) if example["rule"] == "url" else example["input"]


def expected(example: dict):
    if example["output"] == "NULL":
        return None
    return RULES[example["rule"]][1](example["output"])


# --- The rules, one value at a time ------------------------------------------------------


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: f"{e['rule']}: {e['input']!r}")
def test_example(example):
    rule = RULES[example["rule"]][0]
    if example["output"] == "ERROR":
        with pytest.raises(ValueError):
            rule(raw_input(example))
    else:
        result = rule(raw_input(example))
        assert result == expected(example)
        assert type(result) is type(expected(example))  # 1 == True == Decimal(1) in Python


# --- The columns: each filled from the right field, by the right rule --------------------


@pytest.mark.parametrize("field", FIELDS, ids=lambda f: f"{f['table']}.{f['column']}")
def test_column_is_filled_from_its_field(field):
    clean = to_entity if field["table"] == "entities" else to_contract
    # The first example of each rule is one that no other rule would turn into the same value.
    example = next(e for e in EXAMPLES if e["rule"] == field["rule"])

    row = clean(raw_row(**{field["source_field"]: raw_input(example)}))

    assert row[field["column"]] == expected(example)


def test_every_column_is_in_the_table():
    documented = {(f["table"], f["column"]) for f in FIELDS}
    filled = {("entities", column) for column in to_entity(raw_row())}
    filled |= {("contracts", column) for column in to_contract(raw_row())}
    assert documented == filled


@pytest.mark.parametrize(
    "source_field", sorted({f["source_field"] for f in FIELDS if f["required"] == "yes"})
)
@pytest.mark.parametrize("how", ["left out", "null", "a placeholder"])
def test_a_row_without_a_required_field_is_rejected(source_field, how):
    row = raw_row(**{source_field: None})
    if how != "left out":
        row[source_field] = None if how == "null" else "No Definido"

    result = transform([row])

    assert result.contracts == {}
    assert result.entities == {}
    assert result.rejected.total() == 1
    (reason,) = result.rejected
    assert reason.startswith("no ")  # says what is missing, not "malformed"


# --- Whole rows --------------------------------------------------------------------------


def test_a_negative_value_is_rejected():
    with pytest.raises(Rejected, match="negative value"):
        to_contract(raw_row(valor_del_contrato="-0.01"))


def test_one_bad_row_does_not_stop_the_others():
    result = transform(
        [
            raw_row(id_contrato="A", valor_del_contrato="mil"),
            raw_row(id_contrato="B", valor_del_contrato=None),
            raw_row(id_contrato="C", valor_del_contrato="0"),
        ]
    )
    assert list(result.contracts) == ["C"]
    assert result.rejected == {"malformed: not an amount: 'mil'": 1, "no value": 1}
    assert result.notes["contracts worth 0 (kept)"] == 1


@pytest.mark.parametrize(("stored", "incoming", "incoming_wins"), NEWEST_WINS)
def test_the_newest_copy_of_a_contract_wins(stored, incoming, incoming_wins):
    rows = [
        raw_row(ultima_actualizacion=stored, estado_contrato="Stored"),
        raw_row(ultima_actualizacion=incoming, estado_contrato="Incoming"),
    ]
    assert is_newer(to_contract(rows[1]), to_contract(rows[0])) is incoming_wins

    result = transform(rows)
    (contract,) = result.contracts.values()
    assert contract["status"] == ("Incoming" if incoming_wins else "Stored")
    assert result.notes["duplicate contract ids merged"] == 1


def test_the_first_version_of_an_entity_is_kept():
    result = transform(
        [
            raw_row(id_contrato="A", nombre_entidad="Alcaldía"),
            raw_row(id_contrato="B", nombre_entidad="ALCALDÍA"),
        ]
    )
    assert [entity["name"] for entity in result.entities.values()] == ["Alcaldía"]
    assert result.notes["entity rows that disagree with the first one seen"] == 1
