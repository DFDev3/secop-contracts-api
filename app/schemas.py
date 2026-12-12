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


class ContractList(Schema):
    """A list of contracts, newest first.

    The list sits inside an object, not at the top level, so that more can be added next to
    it later (the cursor for the next page, D4) without changing what clients already read.
    """

    items: list[ContractOut]
    next_cursor: str | None = Field(
        description="Send this back as `cursor` to get the next page. `null` on the last page."
    )


class ContractFilters(BaseModel):
    """The query parameters of `GET /contracts`.

    Declared as one model so that `extra="forbid"` can refuse a parameter that isn't listed
    here. Otherwise a misspelt filter name is ignored and the client gets unfiltered data.
    """

    model_config = ConfigDict(extra="forbid")

    limit: int = Field(20, ge=1, le=100, description="How many contracts to return, 1 to 100.")
    cursor: str | None = Field(
        None,
        description="Where to continue: the `next_cursor` of the previous page. "
        "Leave it out for the first page.",
    )
    entity_id: int | None = Field(
        None, description="Only contracts signed by this entity (its code in SECOP)."
    )
    contract_type: str | None = Field(
        None,
        description="Only contracts of this type. Matched exactly, capitals and accents included.",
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
    min_value: Decimal | None = Field(
        None, ge=0, description="Only contracts worth at least this much, in Colombian pesos."
    )
    max_value: Decimal | None = Field(
        None, ge=0, description="Only contracts worth at most this much, in Colombian pesos."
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
    def ranges_are_in_order(self) -> Self:
        """A range whose start is after its end can only be a mistake: say so, don't
        answer an empty list that looks like "no contracts"."""
        if self.signed_from and self.signed_to and self.signed_from > self.signed_to:
            raise ValueError("signed_from must not be after signed_to")
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError("min_value must not be greater than max_value")
        return self
