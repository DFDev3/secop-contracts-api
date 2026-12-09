"""Contract endpoints."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from sqlalchemy.orm import joinedload

from app.db import SessionDep
from app.models import Contract
from app.schemas import ContractOut

router = APIRouter(prefix="/contracts", tags=["contracts"])

ContractId = Annotated[
    str,
    Path(description="The contract's ID in SECOP.", examples=["CO1.PCCNTR.5488301"]),
]


@router.get(
    "/{contract_id}",
    summary="Get one contract",
    responses={404: {"description": "No contract has this ID"}},
)
def get_contract(contract_id: ContractId, session: SessionDep) -> ContractOut:
    """Returns one contract with the entity that signed it.

    **Data scope:** only contracts signed in 2024–2025 by public entities located in Norte de
    Santander are in this API. A contract outside that sample answers 404 even though it
    exists in SECOP.
    """
    # joinedload: fetch the entity in the same query, not in a second one when it's read.
    contract = session.get(Contract, contract_id, options=[joinedload(Contract.entity)])
    if contract is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contract not found")
    return contract
