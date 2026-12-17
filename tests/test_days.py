"""Filters by day (app/days.py): a Colombian day, written as a range of moments."""

from datetime import date, datetime

import pytest
from sqlalchemy import select, text

from app.days import signed_on_or_after, signed_on_or_before
from app.models import Contract
from tests.factories import COLOMBIA, a_contract, an_entity

# The last and first moments around two midnights in Colombia. In UTC, all the "last" ones are
# already the next day.
MOMENTS = {
    "Jan 31, last moment": datetime(2024, 1, 31, 23, 59, 59, 999_999, tzinfo=COLOMBIA),
    "Feb 1, midnight": datetime(2024, 2, 1, tzinfo=COLOMBIA),
    "Feb 1, 7:15 pm": datetime(2024, 2, 1, 19, 15, tzinfo=COLOMBIA),
    "Feb 1, last moment": datetime(2024, 2, 1, 23, 59, 59, 999_999, tzinfo=COLOMBIA),
    "Feb 2, midnight": datetime(2024, 2, 2, tzinfo=COLOMBIA),
}
FEB_1 = date(2024, 2, 1)


@pytest.fixture
def contracts(db):
    db.add(an_entity())
    db.flush()
    db.add_all(a_contract(id=name, signed_at=moment) for name, moment in MOMENTS.items())
    db.commit()


def found(db, *conditions) -> set[str]:
    return set(db.scalars(select(Contract.id).where(*conditions)))


# The connection's time zone is the server's choice, so the answer must not depend on it.
@pytest.mark.parametrize("zone", ["UTC", "America/Bogota", "Asia/Tokyo"])
def test_a_day_is_the_colombian_day(db, contracts, zone):
    db.execute(text(f"SET LOCAL TIME ZONE '{zone}'"))
    on_feb_1 = {"Feb 1, midnight", "Feb 1, 7:15 pm", "Feb 1, last moment"}

    assert found(db, signed_on_or_after(FEB_1), signed_on_or_before(FEB_1)) == on_feb_1
    assert found(db, signed_on_or_after(FEB_1)) == on_feb_1 | {"Feb 2, midnight"}
    assert found(db, signed_on_or_before(FEB_1)) == on_feb_1 | {"Jan 31, last moment"}
    # signed_on is the same day, computed by PostgreSQL. The two definitions must agree.
    assert found(db, Contract.signed_on == FEB_1) == on_feb_1


def test_the_first_and_last_dates_there_are(db, contracts):
    """There is no day after date.max, which the end of the range would need."""
    assert found(db, signed_on_or_before(date.max)) == set(MOMENTS)
    assert found(db, signed_on_or_after(date.min)) == set(MOMENTS)


def test_an_index_can_find_a_day(db, contracts):
    """Why the filter is written this way (M2, step 7). With a few rows PostgreSQL would read the
    whole table, so that is turned off: what matters is whether the index *can* find them."""
    db.execute(text("SET LOCAL enable_seqscan = off"))

    def plan(condition) -> str:
        query = select(Contract.id).where(condition).compile(db.connection())
        return "\n".join(
            row[0] for row in db.connection().exec_driver_sql(f"EXPLAIN {query}", query.params)
        )

    assert "Index Cond: (signed_at >=" in plan(signed_on_or_after(FEB_1))
    assert "Index Cond" not in plan(Contract.signed_on >= FEB_1)  # the form it replaced
