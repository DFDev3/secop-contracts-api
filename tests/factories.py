"""Made-up data for the tests. Each function fills in everything the test doesn't care about, so
a test shows only what matters to it."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import count

from app.models import Contract, Entity, Import

COLOMBIA = timezone(timedelta(hours=-5))

_numbers = count(1)


def an_entity(**changes) -> Entity:
    return Entity(**{"id": 700_000_001, "name": "Alcaldía de Prueba"} | changes)


def a_contract(**changes) -> Contract:
    """A contract of `an_entity()`, with an ID of its own."""
    fields = {
        "id": f"CO1.PCCNTR.{next(_numbers):07d}",
        "entity_id": 700_000_001,
        "signed_at": datetime(2024, 5, 10, 9, tzinfo=COLOMBIA),
        "value": Decimal("1000.00"),
    }
    return Contract(**fields | changes)


def an_import(**changes) -> Import:
    """The record of a finished import, which the summaries take their scope from. Its slice is
    four months long, so a summary by month is short enough to read."""
    fields = {
        "dataset": "jbjy-vk9h",
        "department": "Norte de Santander",
        "date_from": date(2024, 1, 1),
        "date_to": date(2024, 4, 30),
        "downloaded_at": datetime(2026, 1, 15, 12, tzinfo=UTC),
        "imported_at": datetime(2026, 1, 15, 13, tzinfo=UTC),
        "rows_read": 6,
        "contracts_loaded": 6,
    }
    return Import(**fields | changes)


def raw_row(**changes) -> dict:
    """A minimal raw row, as the source sends it. A change to None removes the field: that is how
    the source writes a missing value."""
    row = {
        "id_contrato": "CO1.PCCNTR.1",
        "codigo_entidad": "700000001",
        "nombre_entidad": "Alcaldía",
        "fecha_de_firma": "2024-05-10T09:00:00.000",
        "valor_del_contrato": "1000",
    } | changes
    return {field: value for field, value in row.items() if value is not None}


EARLY, LATE = "2025-01-01T00:00:00.000", "2025-06-01T00:00:00.000"
# Two copies of one contract: the update date of the copy already there, of the one arriving, and
# whether the arriving one wins. The rule is written twice, in Python and in SQL, and both have to
# pass these cases.
NEWEST_WINS = [
    (EARLY, LATE, True),
    (LATE, EARLY, False),
    (EARLY, EARLY, True),
    (None, EARLY, True),
    (EARLY, None, False),
    (None, None, True),
]
