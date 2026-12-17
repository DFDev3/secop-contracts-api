"""Loading into PostgreSQL (scripts/import_secop.py), from raw rows to the tables."""

import pytest
from sqlalchemy import select

from app.models import Contract, Entity, Import
from scripts.cleaning import transform
from scripts.import_secop import load
from tests.factories import NEWEST_WINS, raw_row

MANIFEST = {
    "dataset": "jbjy-vk9h",
    "department": "Norte de Santander",
    "date_from": "2024-01-01",
    "date_to": "2025-12-31",
    "downloaded_at": "2026-01-15T12:00:00+00:00",
}


def import_rows(*rows: dict) -> None:
    load(MANIFEST, len(rows), transform(list(rows)))


@pytest.mark.parametrize(("stored", "incoming", "incoming_wins"), NEWEST_WINS)
def test_the_newest_copy_wins_across_imports(db, stored, incoming, incoming_wins):
    """The same cases as in test_cleaning.py: there both copies arrive in one import and Python
    chooses; here the first is already in the table and SQL chooses."""
    import_rows(raw_row(ultima_actualizacion=stored, estado_contrato="Stored"))
    import_rows(raw_row(ultima_actualizacion=incoming, estado_contrato="Incoming"))

    status = db.scalars(select(Contract.status)).one()
    assert status == ("Incoming" if incoming_wins else "Stored")


def test_importing_twice_changes_nothing_but_the_import_date(db):
    rows = [raw_row(id_contrato="A"), raw_row(id_contrato="B", valor_del_contrato="0.01")]

    def contents():
        db.expire_all()
        contracts = db.scalars(select(Contract).order_by(Contract.id))
        return [
            {c.name: getattr(row, c.name) for c in Contract.__table__.c if c.name != "imported_at"}
            for row in contracts
        ]

    import_rows(*rows)
    first = contents()
    import_rows(*rows)

    assert len(first) == 2
    assert contents() == first


def test_an_import_updates_what_changed(db):
    import_rows(raw_row(nombre_entidad="Alcaldía", valor_del_contrato="1000"))
    import_rows(raw_row(nombre_entidad="Alcaldía Mayor", valor_del_contrato="2500.50"))

    assert str(db.scalars(select(Contract.value)).one()) == "2500.50"
    assert db.scalars(select(Entity.name)).one() == "Alcaldía Mayor"


def test_a_finished_import_records_itself(db):
    import_rows(raw_row(id_contrato="A"), raw_row(id_contrato="B"), raw_row(id_contrato="A"))

    record = db.scalars(select(Import)).one()
    assert (record.rows_read, record.contracts_loaded) == (3, 2)
    assert record.department == "Norte de Santander"
    assert (str(record.date_from), str(record.date_to)) == ("2024-01-01", "2025-12-31")
    # One moment for the whole run, on the record and on every contract.
    assert set(db.scalars(select(Contract.imported_at))) == {record.imported_at}


def test_an_import_that_fails_leaves_no_record(db):
    result = transform([raw_row()])
    for contract in result.contracts.values():
        contract["entity_id"] = 999  # no such entity: the database refuses it

    with pytest.raises(Exception, match="fk_contracts_entity_id_entities"):
        load(MANIFEST, 1, result)

    assert db.scalars(select(Import)).all() == []
