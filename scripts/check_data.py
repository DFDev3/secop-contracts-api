"""Data checks for the loaded sample: facts that must hold, and oddities worth watching.

Each check is a SQL query that counts offending rows. An "error" check must count 0; a
"warn" check is reported but doesn't fail the run. The exit code is 1 if any error check
fails, so the same command can gate CI.

    uv run python -m scripts.check_data
"""

import sys
from collections.abc import Mapping

from sqlalchemy import Connection, text

from app.db import database_name, engine

CHECKS = [  # (severity, what it counts, SQL)
    (
        "error",
        "contracts signed outside the slice's dates (Colombian calendar)",
        "SELECT count(*) FROM contracts WHERE signed_on NOT BETWEEN :date_from AND :date_to",
    ),
    (
        "error",
        "entities outside the slice's department",
        "SELECT count(*) FROM entities WHERE department IS DISTINCT FROM :department",
    ),
    (
        "error",
        "entities with no contracts",
        "SELECT count(*) FROM entities e WHERE NOT EXISTS "
        "(SELECT 1 FROM contracts c WHERE c.entity_id = e.id)",
    ),
    (
        "warn",
        "contracts that end before they start",
        "SELECT count(*) FROM contracts WHERE end_date < start_date",
    ),
    (
        "warn",
        "contracts paid more than their value",
        "SELECT count(*) FROM contracts WHERE amount_paid > value",
    ),
    (
        "warn",
        "zero-value contracts that aren't loans of property (comodato)",
        "SELECT count(*) FROM contracts "
        "WHERE value = 0 AND contract_type IS DISTINCT FROM 'Comodato'",
    ),
]


# What the database says it holds, not the files in data/raw/: those can be missing (in CI, on
# another machine) or belong to a download that was never loaded.
LOADED_SLICE = "SELECT department, date_from, date_to FROM imports ORDER BY id DESC LIMIT 1"


def run_checks(conn: Connection, slice_: Mapping) -> int:
    """Print each check's result; return how many error checks failed."""
    failed = 0
    for severity, description, sql in CHECKS:
        count = conn.execute(text(sql), slice_).scalar_one()
        status = "ok" if count == 0 else ("FAIL" if severity == "error" else "warn")
        print(f"{status:5} {count:6}  {description}")
        failed += severity == "error" and count > 0
    return failed


def main() -> None:
    print(f"Database: {database_name()}", flush=True)
    with engine.connect() as conn:
        slice_ = conn.execute(text(LOADED_SLICE)).mappings().first()
        if slice_ is None:
            sys.exit("No import is recorded, so there is nothing to check.")
        failed = run_checks(conn, slice_)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
