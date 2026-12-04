"""Data checks for the loaded sample: facts that must hold, and oddities worth watching.

Each check is a SQL query that counts offending rows. An "error" check must count 0; a
"warn" check is reported but doesn't fail the run. The exit code is 1 if any error check
fails, so the same command can gate CI later (M3).

    uv run python -m scripts.check_data
"""

import json
import sys
from datetime import date

from sqlalchemy import Connection, text

from app.db import engine
from scripts.import_secop import RAW_DIR

LOCAL_DAY = "(signed_at AT TIME ZONE 'America/Bogota')::date"  # the Colombian calendar day

CHECKS = [  # (severity, what it counts, SQL)
    (
        "error",
        "contracts signed outside the slice's dates (Colombian calendar)",
        f"SELECT count(*) FROM contracts WHERE {LOCAL_DAY} NOT BETWEEN :date_from AND :date_to",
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


def run_checks(conn: Connection, slice_: dict) -> int:
    """Print each check's result; return how many error checks failed."""
    failed = 0
    for severity, description, sql in CHECKS:
        count = conn.execute(text(sql), slice_).scalar_one()
        status = "ok" if count == 0 else ("FAIL" if severity == "error" else "warn")
        print(f"{status:5} {count:6}  {description}")
        failed += severity == "error" and count > 0
    return failed


def main() -> None:
    manifest = json.loads((RAW_DIR / "manifest.json").read_text(encoding="utf-8"))
    slice_ = {
        "department": manifest["department"],
        "date_from": date.fromisoformat(manifest["date_from"]),
        "date_to": date.fromisoformat(manifest["date_to"]),
    }
    with engine.connect() as conn:
        failed = run_checks(conn, slice_)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
