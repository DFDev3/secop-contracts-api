"""Contract endpoints."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from sqlalchemy import select, tuple_
from sqlalchemy.orm import joinedload

from app.days import signed_on_or_after, signed_on_or_before
from app.db import SessionDep
from app.errors import Problem
from app.models import Contract
from app.pagination import decode_cursor, encode_cursor
from app.schemas import ContractFilters, ContractList, ContractOut, QueryText

router = APIRouter(prefix="/contracts", tags=["contracts"])

ContractId = Annotated[
    QueryText,
    Path(description="The contract's ID in SECOP.", examples=["CO1.PCCNTR.5488301"]),
]
# The query parameters as one object. Query() tells FastAPI to fill it from the URL's query
# string (the part after the "?"), not from a request body.
Filters = Annotated[ContractFilters, Query()]


@router.get("", summary="List contracts")
def list_contracts(session: SessionDep, filters: Filters) -> ContractList:
    """Returns contracts, newest first. Filters are optional and combine with AND.

    A filter that matches nothing answers an empty list, not an error. A parameter this
    endpoint doesn't know answers 422, so a misspelt filter can't be silently ignored.

    Results come a page at a time. To get the next page, send the same request again with
    `cursor` set to the `next_cursor` of the page you have. `next_cursor` is `null` on the
    last page.

    **Data scope:** only contracts signed in 2024–2025 by public entities located in Norte de
    Santander are in this API. This is a sample, not national data.
    """
    query = (
        select(Contract)
        # Fetch each contract's entity in the same query, not one more query per row.
        .options(joinedload(Contract.entity))
        # Newest first. Nothing stops two contracts sharing a signing time, so id breaks ties:
        # the order is the same on every request. The index ix_contracts_signed is in this
        # order (D2).
        .order_by(Contract.signed_at.desc(), Contract.id.desc())
        # One row more than asked for: if it arrives, there is a next page.
        .limit(filters.limit + 1)
    )
    # Continue after the last contract of the previous page. A row comparison:
    # (a, b) < (x, y) means a < x, or a = x and b < y. In newest-first order, "smaller"
    # means "comes later in the list". The cursor was already checked by ContractFilters.
    if filters.cursor is not None:
        signed_at, contract_id = decode_cursor(filters.cursor)
        query = query.where(
            tuple_(Contract.signed_at, Contract.id) < tuple_(signed_at, contract_id)
        )
    # Each filter adds a condition only if the client sent it. Values travel to the database
    # as parameters, never pasted into the SQL text.
    if filters.entity_id is not None:
        query = query.where(Contract.entity_id == filters.entity_id)
    if filters.contract_type is not None:
        query = query.where(Contract.contract_type == filters.contract_type)
    # Dates are Colombian calendar days, never UTC dates (D2), both ends included. They're
    # compared as moments on signed_at, so the index serves them (app/days.py).
    if filters.signed_from is not None:
        query = query.where(signed_on_or_after(filters.signed_from))
    if filters.signed_to is not None:
        query = query.where(signed_on_or_before(filters.signed_to))
    if filters.min_value is not None:
        query = query.where(Contract.value >= filters.min_value)
    if filters.max_value is not None:
        query = query.where(Contract.value <= filters.max_value)
    rows = session.scalars(query).all()
    items = rows[: filters.limit]
    has_more = len(rows) > filters.limit
    next_cursor = encode_cursor(items[-1].signed_at, items[-1].id) if has_more else None
    return {"items": items, "next_cursor": next_cursor}


@router.get(
    "/{contract_id}",
    summary="Get one contract",
    responses={404: {"model": Problem, "description": "No contract has this ID"}},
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
