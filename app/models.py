"""Database tables, described as Python classes (SQLAlchemy ORM).

These classes are the *target* shape of the schema. Alembic compares them with the real
database to write migrations, and the migrations are what actually change the database.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Predictable names for constraints and indexes, so later migrations can refer to them.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        str: Text,  # every str column is PostgreSQL `text` (D2)
        Decimal: Numeric(18, 2),  # money: exact decimals, never float (D2)
        datetime: DateTime(timezone=True),  # timestamptz: a point in time, not a wall-clock time
    }


class Entity(Base):
    """A public body that signs contracts (an *entidad* in SECOP)."""

    __tablename__ = "entities"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str]
    nit: Mapped[str | None]
    department: Mapped[str | None]
    city: Mapped[str | None]
    level: Mapped[str | None]
    sector: Mapped[str | None]
    branch: Mapped[str | None]


class Contract(Base):
    """One SECOP II contract. Personal data the API doesn't need is left out (D2)."""

    __tablename__ = "contracts"
    __table_args__ = (CheckConstraint("value >= 0", name="value_not_negative"),)

    id: Mapped[str] = mapped_column(primary_key=True)  # id_contrato from the source
    entity_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("entities.id"))
    # The entity this contract belongs to, as an object. Not a column: SQLAlchemy fills it by
    # following entity_id. Reading it on a contract loaded without it runs one more query, so
    # queries that need it ask for it up front with joinedload(Contract.entity).
    entity: Mapped[Entity] = relationship()
    reference: Mapped[str | None]
    process_id: Mapped[str | None]
    status: Mapped[str | None]
    contract_type: Mapped[str | None]
    procurement_method: Mapped[str | None]
    description: Mapped[str | None]
    signed_at: Mapped[datetime]
    # The Colombian calendar day of signing, computed by PostgreSQL from signed_at. Group and
    # filter by days or months with this column: a UTC date puts 520 contracts in the wrong month.
    signed_on: Mapped[date] = mapped_column(
        Computed("(signed_at AT TIME ZONE 'America/Bogota')::date", persisted=True)
    )
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]
    value: Mapped[Decimal]
    amount_paid: Mapped[Decimal | None]
    supplier_name: Mapped[str | None]
    supplier_doc_type: Mapped[str | None]
    supplier_nit: Mapped[str | None]  # only a company's NIT, never a person's ID
    is_sme: Mapped[bool | None]
    url: Mapped[str | None]
    source_updated_at: Mapped[datetime | None]
    imported_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Import(Base):
    """One run of the import: which slice of the source it loaded, and when.

    The API reads the latest row to tell clients what its numbers cover (the `scope` of every
    summary, D3). It lives in the database, next to the data it describes, so it travels with
    the data: an import into Neon records itself there too.
    """

    __tablename__ = "imports"
    __table_args__ = (CheckConstraint("date_from <= date_to", name="dates_in_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # 1, 2, 3... in the order runs finished
    dataset: Mapped[str]  # the source dataset's ID on datos.gov.co, e.g. jbjy-vk9h
    department: Mapped[str]
    date_from: Mapped[date]  # the signing dates the slice was defined by, both ends included
    date_to: Mapped[date]
    downloaded_at: Mapped[datetime]  # when the raw files were fetched from the source
    imported_at: Mapped[datetime]  # the same moment written on every contract of this run
    rows_read: Mapped[int]
    contracts_loaded: Mapped[int]


class ApiKey(Base):
    """A client allowed to call the API (D5). The key itself is never stored: see app/auth.py."""

    __tablename__ = "api_keys"
    __table_args__ = (
        # A SHA-256 and nothing else. A key stored by mistake instead of its hash is refused.
        CheckConstraint("key_hash ~ '^[0-9a-f]{64}$'", name="key_hash_is_a_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]  # who or what uses it, e.g. "demo page"
    key_start: Mapped[str]  # its first characters, to recognise it in a list
    key_hash: Mapped[str] = mapped_column(unique=True)  # unique also gives the index to find it by
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    revoked_at: Mapped[datetime | None]  # when it stopped working; kept, not deleted


# Each index serves a specific query (D2). `id` comes last so every row has a unique position (D4).
Index(
    "ix_contracts_entity_signed",
    Contract.entity_id,
    Contract.signed_at.desc(),
    Contract.id.desc(),
)
Index("ix_contracts_signed", Contract.signed_at.desc(), Contract.id.desc())
# Contracts of one type, newest first: the type filter on GET /contracts and on the summaries.
# Without it, a rare type read the whole table to find a handful of rows (milestone 2, step 7).
Index(
    "ix_contracts_type_signed",
    Contract.contract_type,
    Contract.signed_at.desc(),
    Contract.id.desc(),
)
