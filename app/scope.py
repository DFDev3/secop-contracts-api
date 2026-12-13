"""The `scope` of every summary: which slice of the source the numbers cover (D3)."""

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Import
from app.schemas import Scope, SummaryFilters


def get_scope(session: Session) -> Scope:
    """The slice loaded by the latest import. With no import recorded the data can't be
    described, and a total without its scope could be mistaken for a national one, so the
    request fails with a 503 instead of answering without it."""
    latest = session.scalars(select(Import).order_by(Import.id.desc()).limit(1)).first()
    if latest is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "No import is recorded, so the data can't be described",
        )
    return Scope(
        dataset=latest.dataset,
        department=latest.department,
        signed_from=latest.date_from,
        signed_to=latest.date_to,
        imported_at=latest.imported_at,
    )


def narrow(scope: Scope, filters: SummaryFilters) -> Scope:
    """The scope of a filtered summary: the sample's dates narrowed to the ones asked for, and
    the contract type and entity, if any. The numbers then come with exactly what they cover.

    A date range entirely outside the sample is refused (422), not answered with zeros: a
    total of 0 for 2023 would read as "nothing was spent in 2023", when 2023 simply isn't
    loaded."""
    signed_from = max(scope.signed_from, filters.signed_from or date.min)
    signed_to = min(scope.signed_to, filters.signed_to or date.max)
    if signed_from > signed_to:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The dates asked for are outside the data: it covers contracts signed from "
            f"{scope.signed_from} to {scope.signed_to}.",
        )
    return scope.model_copy(
        update={
            "signed_from": signed_from,
            "signed_to": signed_to,
            "contract_type": filters.contract_type,
            # Only some summaries filter by entity; the others leave scope's entity_id as null.
            "entity_id": getattr(filters, "entity_id", None),
        }
    )
