"""Summary endpoints: contracts added up, with the scope the numbers are true for (D3)."""

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.days import signed_on_or_after, signed_on_or_before
from app.db import SessionDep
from app.errors import Problem
from app.models import Contract, Entity
from app.schemas import (
    EntityFilters,
    SummaryByEntity,
    SummaryByMonth,
    SummaryByType,
    SummaryFilters,
)
from app.scope import get_scope, narrow

router = APIRouter(prefix="/summaries", tags=["summaries"])

Filters = Annotated[SummaryFilters, Query()]
WithEntity = Annotated[EntityFilters, Query()]
UNKNOWN_ENTITY = {
    404: {"model": Problem, "description": "No entity with that `entity_id` is in the data."}
}


def apply_filters(query: Select, filters: SummaryFilters | EntityFilters) -> Select:
    """The conditions every summary shares: days on the Colombian calendar, both ends included
    (D2) and compared on signed_at so the index serves them (app/days.py), the type matched
    exactly (D12), and one entity where the summary takes it."""
    if filters.contract_type is not None:
        query = query.where(Contract.contract_type == filters.contract_type)
    if filters.signed_from is not None:
        query = query.where(signed_on_or_after(filters.signed_from))
    if filters.signed_to is not None:
        query = query.where(signed_on_or_before(filters.signed_to))
    if getattr(filters, "entity_id", None) is not None:
        query = query.where(Contract.entity_id == filters.entity_id)
    return query


def entity_must_exist(session: Session, filters: EntityFilters) -> None:
    """An entity that isn't in the data answers 404: a summary of nothing would read as "it
    spent nothing"."""
    if filters.entity_id is not None and session.get(Entity, filters.entity_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entity not found")


def months_between(first: date, last: date) -> list[str]:
    """Every month from first's to last's, as "YYYY-MM"."""
    months = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


@router.get("/by-entity", summary="Spending by entity")
def summary_by_entity(session: SessionDep, filters: Filters) -> SummaryByEntity:
    """For each entity: how many contracts it signed, their total value and their median value,
    largest total first. Filters are optional and combine with AND; `scope` in the response
    shows the dates and type the numbers cover. Entities with no matching contract are left out.

    The median is reported because the mean misleads here: a few huge contracts pull it far
    above a typical one. All entities come in one response, with no pagination: there are 81.

    **Data scope:** only contracts signed in 2024–2025 by public entities located in Norte de
    Santander are in this API. These are not national totals; `scope` in the response says
    exactly what they cover.
    """
    total = func.sum(Contract.value)
    query = (
        select(
            Entity,
            func.count().label("contracts"),
            total.label("total_value"),
            # percentile_disc returns one of the actual values, as an exact numeric.
            # percentile_cont would average the two middle ones, but only in floating point,
            # which money never goes through (D2).
            func.percentile_disc(0.5).within_group(Contract.value).label("median_value"),
        )
        .join(Contract, Contract.entity_id == Entity.id)
        # Grouping by the primary key lets every column of Entity be selected.
        .group_by(Entity.id)
        # Entity.id breaks ties, so the order is the same on every request.
        .order_by(total.desc(), Entity.id)
    )
    query = apply_filters(query, filters)
    # Checked before running the summary: a range outside the data is refused, not summed.
    scope = narrow(get_scope(session), filters)
    items = [
        {"entity": entity, "contracts": n, "total_value": t, "median_value": m}
        for entity, n, t, m in session.execute(query)
    ]
    return {"scope": scope, "items": items}


@router.get(
    "/by-month",
    summary="Spending by month",
    responses=UNKNOWN_ENTITY,
)
def summary_by_month(session: SessionDep, filters: WithEntity) -> SummaryByMonth:
    """For each month: how many contracts were signed, their total value and their median
    value, oldest month first. Months follow the Colombian calendar: a contract signed at 8 pm on
    January 31 belongs to January, even though it is already February in UTC.

    Every month in `scope`'s dates is listed, even one with no contracts: it shows 0 contracts,
    a total of 0 and no median. Inside the data, 0 is a true answer, and a chart of the months
    stays evenly spaced.

    Filters are optional and combine with AND. Besides the shared ones, this summary takes
    `entity_id`, to follow one entity month by month. An entity that isn't in the data answers
    404: twenty-four months of zeros would read as "it spent nothing".

    **Data scope:** only contracts signed in 2024–2025 by public entities located in Norte de
    Santander are in this API. These are not national totals; `scope` in the response says
    exactly what they cover.
    """
    # The month as text, "2024-01", taken from signed_on: the Colombian day, never the UTC date
    # (D2). As text it also sorts in calendar order.
    month = func.to_char(Contract.signed_on, "YYYY-MM")
    query = (
        select(
            month.label("month"),
            func.count().label("contracts"),
            func.sum(Contract.value).label("total_value"),
            func.percentile_disc(0.5).within_group(Contract.value).label("median_value"),
        )
        .group_by(month)
        .order_by(month)
    )
    query = apply_filters(query, filters)
    entity_must_exist(session, filters)
    scope = narrow(get_scope(session), filters)
    found = {row.month: row._asdict() for row in session.execute(query)}
    # The database only returns months that have contracts; the others are filled in here.
    empty = {"contracts": 0, "total_value": Decimal("0.00"), "median_value": None}
    items = [
        found.get(month, {"month": month} | empty)
        for month in months_between(scope.signed_from, scope.signed_to)
    ]
    return {"scope": scope, "items": items}


@router.get(
    "/by-type",
    summary="Spending by contract type",
    responses=UNKNOWN_ENTITY,
)
def summary_by_type(session: SessionDep, filters: WithEntity) -> SummaryByType:
    """For each contract type: how many contracts, their total value and their median value,
    largest total first.

    This is also where to find the valid values of the `contract_type` filter: they're matched
    exactly, capitals and accents included. And it's how to tell spending from borrowing:
    public credit operations are recorded as contracts too.

    Filters are optional and combine with AND. Types with no matching contract are left out.

    **Data scope:** only contracts signed in 2024–2025 by public entities located in Norte de
    Santander are in this API. These are not national totals; `scope` in the response says
    exactly what they cover.
    """
    total = func.sum(Contract.value)
    query = apply_filters(
        select(
            Contract.contract_type,
            func.count().label("contracts"),
            total.label("total_value"),
            func.percentile_disc(0.5).within_group(Contract.value).label("median_value"),
        )
        .group_by(Contract.contract_type)
        .order_by(total.desc(), Contract.contract_type),
        filters,
    )
    entity_must_exist(session, filters)
    scope = narrow(get_scope(session), filters)
    return {"scope": scope, "items": [row._asdict() for row in session.execute(query)]}
