"""What the API's responses look like (Pydantic models).

These are separate from the database tables in `app/models.py` on purpose. A table has
columns the API doesn't show, and the API's shape is a promise to its users: it must be
able to stay the same while the tables change, and the other way round.
"""

from datetime import UTC, date
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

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
