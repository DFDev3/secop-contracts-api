"""The data checks (scripts/check_data.py), and the tiny sample CI runs them on."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db import database_name
from app.models import Contract, Entity, Import
from scripts import check_data, import_secop
from tests.factories import a_contract, an_entity, an_import

SAMPLE = Path(__file__).parent / "sample"

OUTSIDE_DATES = "contracts signed outside the slice's dates (Colombian calendar)"
OUTSIDE_DEPARTMENT = "entities outside the slice's department"
NO_CONTRACTS = "entities with no contracts"
ENDS_FIRST = "contracts that end before they start"
OVERPAID = "contracts paid more than their value"
WORTH_NOTHING = "zero-value contracts that aren't loans of property (comodato)"


def in_slice(**changes) -> Contract:
    """A contract with nothing wrong, signed inside the slice of `an_import()`."""
    return a_contract(**{"signed_at": "2024-02-01T09:00:00-05:00"} | changes)


@pytest.fixture
def check(capsys):
    """Runs the command. Gives its exit code, and the checks that found something."""

    def run() -> tuple[object, dict[str, tuple[str, int]]]:
        capsys.readouterr()  # forget what was printed before
        with pytest.raises(SystemExit) as end:
            check_data.main()
        found = {}
        database, *results = capsys.readouterr().out.splitlines()
        assert database == f"Database: {database_name()}"  # said first, before any result
        for line in results:
            status, count, description = line.split(maxsplit=2)
            if status != "ok":
                found[description] = (status, int(count))
        return end.value.code, found

    return run


@pytest.fixture
def good_data(db):
    db.add(an_import())
    db.add(an_entity(id=1, department="Norte de Santander"))
    db.flush()
    db.add(in_slice(id="GOOD", entity_id=1))
    db.commit()


# --- Each check finds what it's for --------------------------------------------------------


def test_good_data_passes(check, good_data):
    assert check() == (0, {})


@pytest.mark.parametrize(
    ("changes", "description", "status"),
    [
        # The slice is January 1 to April 30, 2024, in Colombian days.
        ({"signed_at": "2023-12-31T23:59:59-05:00"}, OUTSIDE_DATES, "FAIL"),
        ({"signed_at": "2024-05-01T00:00:00-05:00"}, OUTSIDE_DATES, "FAIL"),
        ({"signed_at": "2024-04-30T23:59:59-05:00"}, None, None),  # already May in UTC
        ({"start_date": date(2024, 3, 2), "end_date": date(2024, 3, 1)}, ENDS_FIRST, "warn"),
        ({"start_date": date(2024, 3, 1), "end_date": date(2024, 3, 1)}, None, None),
        ({"value": Decimal("10"), "amount_paid": Decimal("10.01")}, OVERPAID, "warn"),
        ({"value": Decimal("10"), "amount_paid": Decimal("10")}, None, None),
        ({"value": Decimal("0"), "contract_type": "Obra"}, WORTH_NOTHING, "warn"),
        ({"value": Decimal("0"), "contract_type": None}, WORTH_NOTHING, "warn"),
        ({"value": Decimal("0"), "contract_type": "Comodato"}, None, None),
    ],
    ids=str,
)
def test_a_contract_that_breaks_a_rule(check, db, good_data, changes, description, status):
    db.add(in_slice(id="OTHER", entity_id=1, **changes))
    db.commit()

    code, found = check()

    assert found == ({description: (status, 1)} if description else {})
    assert code == (1 if status == "FAIL" else 0)  # a warning doesn't fail the run


@pytest.mark.parametrize("department", ["Santander", None])
def test_an_entity_from_elsewhere(check, db, good_data, department):
    db.add(an_entity(id=2, department=department))
    db.flush()
    db.add(in_slice(id="OTHER", entity_id=2))
    db.commit()
    assert check() == (1, {OUTSIDE_DEPARTMENT: ("FAIL", 1)})


def test_an_entity_with_no_contracts(check, db, good_data):
    db.add(an_entity(id=2, department="Norte de Santander"))
    db.commit()
    assert check() == (1, {NO_CONTRACTS: ("FAIL", 1)})


def test_the_latest_import_says_what_to_expect(check, db, good_data):
    db.add(an_import(department="Santander"))
    db.commit()
    assert check() == (1, {OUTSIDE_DEPARTMENT: ("FAIL", 1)})


def test_an_empty_database_does_not_pass(check, db):
    """Every check would count 0 offending rows and look fine."""
    code, _ = check()
    assert code == "No import is recorded, so there is nothing to check."


# --- The sample CI loads -------------------------------------------------------------------


def test_the_sample_loads_and_passes(check, client, db, monkeypatch):
    monkeypatch.setattr("sys.argv", ["import_secop", "--from-dir", str(SAMPLE)])
    import_secop.main()

    counts = [
        db.scalar(select(func.count()).select_from(table)) for table in (Entity, Contract, Import)
    ]
    assert counts == [3, 22, 1]
    assert db.get(Contract, "EJEMPLO.0018").status == "Terminado"  # the newer copy
    assert db.get(Contract, "EJEMPLO.0019") is None  # rejected: no value
    assert check() == (
        0,
        {ENDS_FIRST: ("warn", 1), OVERPAID: ("warn", 1), WORTH_NOTHING: ("warn", 1)},
    )

    months = client.get("/summaries/by-month").json()["items"]
    assert sum(month["contracts"] for month in months) == 22
    assert (months[0]["month"], months[0]["contracts"]) == ("2024-01", 2)
