"""What the API's requests and responses look like (Pydantic models).

These are separate from the database tables in `app/models.py` on purpose. A table has
columns the API doesn't show, and the API's shape is a promise to its users: it must be
able to stay the same while the tables change, and the other way round.
"""

from datetime import UTC, date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.pagination import decode_cursor

# A moment in time, always written in UTC ("2024-01-20T15:51:10.373000Z"). The database hands
# back a moment in whatever time zone its connection is set to; converting here means the API
# prints the same text on every server. AwareDatetime refuses a time that carries no zone.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda moment: moment.astimezone(UTC))]


def no_null_character(text: str) -> str:
    """PostgreSQL text can't hold the null character, so nothing can match it: the query would
    fail instead of finding nothing."""
    if "\x00" in text:
        raise ValueError("must not contain a null character")
    return text


# Types for request parameters. Each limit is what the database column can hold: a value outside
# it is the client's mistake (422), and without the limit it fails in the query (500).
QueryText = Annotated[str, AfterValidator(no_null_character)]
EntityId = Annotated[int, Field(ge=1, le=2**63 - 1)]  # bigint
Amount = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]  # numeric(18, 2)


class Schema(BaseModel):
    """Base for response models: they can be built straight from database objects."""

    model_config = ConfigDict(from_attributes=True)


class EntityOut(Schema):
    """A public body that signs contracts."""

    id: int = Field(description="The entity's code in SECOP.")
    name: str
    nit: str | None = Field(description="Tax ID. Several entities can share one.")
    department: str | None
    city: str | None
    level: str | None = Field(description="Level of government, such as 'Territorial'.")
    sector: str | None
    branch: str | None = Field(description="Branch of government, such as 'Ejecutivo'.")


class ContractOut(Schema):
    """One SECOP II contract, with the entity that signed it."""

    id: str = Field(description="The contract's ID in SECOP, such as 'CO1.PCCNTR.1234567'.")
    entity: EntityOut
    reference: str | None
    process_id: str | None
    status: str | None
    contract_type: str | None
    procurement_method: str | None
    description: str | None = Field(description="What the contract is for.")
    signed_at: UtcDatetime = Field(description="The moment of signing, in UTC.")
    signed_on: date = Field(description="The day of signing on the Colombian calendar.")
    start_date: date | None
    end_date: date | None
    value: Decimal = Field(description="Contract value in Colombian pesos, as an exact decimal.")
    amount_paid: Decimal | None = Field(description="Amount paid so far, in Colombian pesos.")
    supplier_name: str | None
    supplier_doc_type: str | None
    supplier_nit: str | None = Field(
        description="The supplier's tax ID, only when the supplier is a company."
    )
    is_sme: bool | None = Field(description="Whether the supplier is a small or medium business.")
    url: str | None = Field(description="The contract's page on SECOP.")
    source_updated_at: UtcDatetime | None = Field(
        description="When SECOP last changed this record, in UTC."
    )


class Scope(Schema):
    """What the numbers of a summary cover. It travels with every summary, so the totals can't
    be taken for Colombian national figures (D3)."""

    note: str = Field(
        "A sample, not national data: totals are true for this slice only.",
        description="The caveat, in words.",
    )
    source: str = Field(
        "SECOP II – Contratos Electrónicos, datos.gov.co",
        description="Where the data comes from.",
    )
    dataset: str = Field(description="The source dataset's ID on datos.gov.co.")
    department: str = Field(description="Only contracts signed by entities in this department.")
    signed_from: date = Field(description="Only contracts signed on or after this day.")
    signed_to: date = Field(description="Only contracts signed on or before this day.")
    contract_type: str | None = Field(
        None, description="Only contracts of this type. `null` means every type."
    )
    entity_id: int | None = Field(
        None, description="Only contracts signed by this entity. `null` means every entity."
    )
    imported_at: UtcDatetime = Field(description="When the data was last loaded from the source.")


class EntitySummary(Schema):
    """One entity's contracts, added up."""

    entity: EntityOut
    contracts: int = Field(description="How many contracts the entity signed.")
    total_value: Decimal = Field(description="The value of all of them added together, in COP.")
    median_value: Decimal = Field(
        description="The middle value: half the contracts are worth this or less. With an even "
        "number of contracts, the lower of the two middle values, so it is always a real "
        "contract's value. Contracts worth 0 (such as loans of property) count."
    )


class SummaryByEntity(Schema):
    """Spending by entity, largest total first, with what the numbers cover."""

    scope: Scope
    items: list[EntitySummary]


class MonthSummary(Schema):
    """One month's contracts, added up."""

    month: str = Field(
        description="The month of signing on the Colombian calendar, YYYY-MM.", examples=["2024-01"]
    )
    contracts: int = Field(
        description="How many contracts were signed that month. 0 is a real answer."
    )
    total_value: Decimal = Field(description="The value of all of them added together, in COP.")
    median_value: Decimal | None = Field(
        description="The middle value, computed as in the summary by entity: with an even number "
        "of contracts, the lower of the two middle values. `null` in a month with no contracts."
    )


class SummaryByMonth(Schema):
    """Spending by month, oldest first, with what the numbers cover."""

    scope: Scope
    items: list[MonthSummary]


class TypeSummary(Schema):
    """One contract type's contracts, added up."""

    contract_type: str | None = Field(
        description="The type, exactly as `contract_type` filters expect it. `null` adds up the "
        "contracts whose type the source doesn't say; no filter value selects those.",
        examples=["Prestación de servicios"],
    )
    contracts: int = Field(description="How many contracts of this type.")
    total_value: Decimal = Field(description="The value of all of them added together, in COP.")
    median_value: Decimal = Field(
        description="The middle value, computed as in the summary by entity: with an even number "
        "of contracts, the lower of the two middle values."
    )


class SummaryByType(Schema):
    """Spending by contract type, largest total first, with what the numbers cover."""

    scope: Scope
    items: list[TypeSummary]


class ContractList(Schema):
    """A list of contracts, newest first.

    The list sits inside an object, not at the top level, so that more can be added next to
    it later (the cursor for the next page, D4) without changing what clients already read.
    """

    items: list[ContractOut]
    next_cursor: str | None = Field(
        description="Send this back as `cursor` to get the next page. `null` on the last page."
    )


class SummaryFilters(BaseModel):
    """The query parameters of the summaries, and the filters `GET /contracts` shares with
    them: one definition, so a rule like "dates are Colombian days" can't drift apart.

    Declared as one model so that `extra="forbid"` can refuse a parameter that isn't listed
    here. Otherwise a misspelt filter name is ignored and the client gets unfiltered data.
    """

    model_config = ConfigDict(extra="forbid")

    contract_type: QueryText | None = Field(
        None,
        description="Only contracts of this type. Matched exactly, capitals and accents "
        "included; `GET /summaries/by-type` lists the valid values.",
        examples=["Prestación de servicios"],
    )
    signed_from: date | None = Field(
        None,
        description="Only contracts signed on or after this day (Colombian calendar), YYYY-MM-DD.",
    )
    signed_to: date | None = Field(
        None,
        description="Only contracts signed on or before this day (Colombian calendar), YYYY-MM-DD.",
    )

    @model_validator(mode="after")
    def dates_in_order(self) -> Self:
        """A range whose start is after its end can only be a mistake: say so, don't
        answer an empty result that looks like "no contracts"."""
        if self.signed_from and self.signed_to and self.signed_from > self.signed_to:
            raise ValueError("signed_from must not be after signed_to")
        return self


class EntityFilters(SummaryFilters):
    """The shared filters, and one entity: for the summaries where following a single entity
    makes sense (by month, by type). Not by entity, where it would leave one row."""

    entity_id: EntityId | None = Field(
        None, description="Only contracts signed by this entity (its code in SECOP)."
    )


class ContractFilters(SummaryFilters):
    """The query parameters of `GET /contracts`: the summaries' filters, and more."""

    limit: int = Field(20, ge=1, le=100, description="How many contracts to return, 1 to 100.")
    cursor: str | None = Field(
        None,
        description="Where to continue: the `next_cursor` of the previous page. "
        "Leave it out for the first page.",
    )
    entity_id: EntityId | None = Field(
        None, description="Only contracts signed by this entity (its code in SECOP)."
    )
    min_value: Amount | None = Field(
        None, description="Only contracts worth at least this much, in Colombian pesos."
    )
    max_value: Amount | None = Field(
        None, description="Only contracts worth at most this much, in Colombian pesos."
    )

    @field_validator("cursor")
    @classmethod
    def cursor_is_ours(cls, cursor: str | None) -> str | None:
        """Refuse a cursor that can't be decoded, so it answers 422 like any other bad
        parameter. InvalidCursor is a ValueError, which Pydantic reports as a validation error."""
        if cursor is not None:
            decode_cursor(cursor)
        return cursor

    @model_validator(mode="after")
    def values_in_order(self) -> Self:
        """The same rule as dates_in_order, for the value range."""
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError("min_value must not be greater than max_value")
        return self
