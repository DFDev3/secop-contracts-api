"""Summary endpoints: contracts added up, with the scope the numbers are true for (D3)."""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.db import SessionDep
from app.models import Contract, Entity
from app.schemas import SummaryByEntity, SummaryFilters
from app.scope import get_scope, narrow

router = APIRouter(prefix="/summaries", tags=["summaries"])

Filters = Annotated[SummaryFilters, Query()]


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
    # The same conditions as GET /contracts: days on the Colombian calendar, both ends
    # included (D2), and the type matched exactly (D12).
    if filters.contract_type is not None:
        query = query.where(Contract.contract_type == filters.contract_type)
    if filters.signed_from is not None:
        query = query.where(Contract.signed_on >= filters.signed_from)
    if filters.signed_to is not None:
        query = query.where(Contract.signed_on <= filters.signed_to)
    # Checked before running the summary: a range outside the data is refused, not summed.
    scope = narrow(get_scope(session), filters)
    items = [
        {"entity": entity, "contracts": n, "total_value": t, "median_value": m}
        for entity, n, t, m in session.execute(query)
    ]
    return {"scope": scope, "items": items}
