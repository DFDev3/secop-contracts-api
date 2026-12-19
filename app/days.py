"""Filtering by Colombian calendar day in a way the `signed_at` index can serve (D2, D13).

Clients ask for days ("signed from 2024-01-01 to 2024-01-31"), and a day means the Colombian
calendar day, the one `signed_on` holds. Comparing `signed_on` directly gives the right rows,
but no index starts with it, so PostgreSQL walked `ix_contracts_signed` throwing rows away: the
oldest month read 49,214 rows to return 21 (milestone 2, step 7).

The same days written as moments select exactly the same contracts: "signed on or after Jan 1"
is "signed at or after Jan 1, 00:00 in Bogotá", and "on or before Jan 31" is "before Feb 1,
00:00 in Bogotá". On `signed_at`, the index serves the range and the newest-first order at
once. Checked on every day of the sample: identical counts on all 731, identical contracts.
"""

import os
from datetime import date, timedelta

from sqlalchemy import ColumnElement, DateTime, cast, func, literal, true

from app.models import Contract

# The same zone the signed_on column is computed with (app/models.py).
COLOMBIA = "America/Bogota"


def start_of(day: date) -> ColumnElement:
    """The first moment of `day` on the Colombian clock. PostgreSQL works it out, with the same
    time zone rules it uses for signed_on, so the two can't disagree."""
    # timezone(zone, timestamp) reads a clock time in that zone and gives the moment it names.
    return func.timezone(COLOMBIA, cast(literal(day), DateTime()))


def signed_on_or_after(day: date) -> ColumnElement:
    """Same contracts as `signed_on >= day`."""
    return Contract.signed_at >= start_of(day)


def signed_on_or_before(day: date) -> ColumnElement:
    """Same contracts as `signed_on <= day`: everything before the next day starts. The last day
    a date can hold (9999-12-31) has no next day; it excludes nothing, so the condition is true."""
    if day == date.max:
        return true()
    return Contract.signed_at < start_of(day + timedelta(days=1))
