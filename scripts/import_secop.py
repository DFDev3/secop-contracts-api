"""Download and load the SECOP II sample (design note D3).

Step 1, download: pages from the SODA API are saved to data/raw/.
Step 2, clean and load: rules in scripts/cleaning.py, then batched upserts into PostgreSQL.

Run from the project root, as a module (so `app` can be imported):
    uv run python -m scripts.import_secop                  # download, then load
    uv run python -m scripts.import_secop --skip-download  # reload from data/raw/
    uv run python -m scripts.import_secop --from-dir tests/sample  # load other files
"""

import argparse
import json
import shutil
import time
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from sqlalchemy import func, literal_column
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.db import database_name, engine
from app.models import Contract, Entity, Import
from scripts.cleaning import Result, transform

DATASET_URL = "https://www.datos.gov.co/resource/jbjy-vk9h.json"
PAGE_SIZE = 5000
RAW_DIR = Path("data/raw")
RETRY_STATUSES = {429, 500, 502, 503, 504}  # "try again later" answers
MAX_ATTEMPTS = 5
BATCH_SIZE = 1000
MAX_REJECTED_SHARE = 0.05  # more than 5% rejected = the source changed, not 5% bad rows

# Only the fields the API needs (D2). Personal data never leaves the source:
# the supplier's document number is requested only when it's a company NIT.
FIELDS = [
    "id_contrato",
    "codigo_entidad",
    "nombre_entidad",
    "nit_entidad",
    "departamento",
    "ciudad",
    "orden",
    "sector",
    "rama",
    "referencia_del_contrato",
    "proceso_de_compra",
    "estado_contrato",
    "tipo_de_contrato",
    "modalidad_de_contratacion",
    "objeto_del_contrato",
    "fecha_de_firma",
    "fecha_de_inicio_del_contrato",
    "fecha_de_fin_del_contrato",
    "valor_del_contrato",
    "valor_pagado",
    "proveedor_adjudicado",
    "tipodocproveedor",
    "es_pyme",
    "urlproceso",
    "ultima_actualizacion",
    "case(tipodocproveedor = 'NIT', documento_proveedor) AS supplier_nit",
]


def soql_text(value: str) -> str:
    """Quote a value for a SoQL filter (a ' inside the value is doubled)."""
    return "'" + value.replace("'", "''") + "'"


def build_query(department: str, date_from: str, date_to: str, after_id: str | None) -> dict:
    """The SODA parameters for one page: the slice, sorted by id, starting after `after_id`."""
    where = (
        f"departamento = {soql_text(department)} AND fecha_de_firma between "
        f"{soql_text(date_from + 'T00:00:00')} and {soql_text(date_to + 'T23:59:59.999')}"
    )
    if after_id:
        where += f" AND id_contrato > {soql_text(after_id)}"
    return {
        "$select": ", ".join(FIELDS),
        "$where": where,
        "$order": "id_contrato",
        "$limit": PAGE_SIZE,
    }


def fetch_page(client: httpx.Client, params: dict) -> list[dict]:
    """One page, retried with growing waits when the failure is temporary."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.get(DATASET_URL, params=params)
            if response.status_code not in RETRY_STATUSES:
                response.raise_for_status()  # other 4xx: our request is wrong; retrying won't help
                return response.json()
            reason = f"HTTP {response.status_code}"
        except httpx.TransportError as error:  # timeout, connection reset, DNS
            reason = type(error).__name__
        if attempt == MAX_ATTEMPTS:
            raise RuntimeError(f"Gave up after {MAX_ATTEMPTS} attempts ({reason})")
        delay = 2**attempt  # 2, 4, 8, 16 s
        print(f"  {reason}; retrying in {delay} s")
        time.sleep(delay)
    raise AssertionError("unreachable")


def download(department: str, date_from: str, date_to: str) -> int:
    """Download every page of the slice into data/raw/. Returns the row count."""
    partial = RAW_DIR.with_name("raw.partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)

    token = settings.socrata_app_token
    headers = {"X-App-Token": token} if token else {}
    after_id, total, pages = None, 0, 0
    with httpx.Client(headers=headers, timeout=60) as client:
        while True:
            page = fetch_page(client, build_query(department, date_from, date_to, after_id))
            if not page:
                break
            pages += 1
            path = partial / f"page_{pages:04d}.json"
            path.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
            total += len(page)
            after_id = page[-1]["id_contrato"]
            print(f"Page {pages}: {len(page)} rows (total {total})")
            if len(page) < PAGE_SIZE:
                break

    if total == 0:  # likely a misspelled department: keep the previous download
        raise SystemExit(
            f"Stopped: no contracts found for {department!r}, {date_from} to {date_to}. "
            "Nothing was replaced or loaded."
        )

    manifest = {
        "dataset": "jbjy-vk9h",
        "department": department,
        "date_from": date_from,
        "date_to": date_to,
        "downloaded_at": datetime.now(UTC).isoformat(),
        "pages": pages,
        "rows": total,
    }
    (partial / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    shutil.rmtree(RAW_DIR, ignore_errors=True)
    partial.rename(RAW_DIR)  # swapped in only once complete
    return total


def read_raw(folder: Path) -> tuple[dict, list[dict]]:
    """The manifest and all downloaded rows, checked against it."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for path in sorted(folder.glob("page_*.json")):
        rows += json.loads(path.read_text(encoding="utf-8"))
    if len(rows) != manifest["rows"]:
        raise RuntimeError(f"{len(rows)} rows on disk, manifest says {manifest['rows']}")
    return manifest, rows


def upsert_statement(model, guard=None):
    """INSERT ... ON CONFLICT (id) DO UPDATE every column except the id and generated columns.

    Generated columns (like `signed_on`) are PostgreSQL's to compute; it refuses to be told a value.
    `guard(excluded)` optionally returns a condition; the update happens only when it's true.
    """
    stmt = insert(model)
    columns = {
        c.name: stmt.excluded[c.name]
        for c in model.__table__.columns
        if c.name != "id" and c.computed is None
    }
    where = guard(stmt.excluded) if guard else None
    return stmt.on_conflict_do_update(index_elements=["id"], set_=columns, where=where)


NEGATIVE_INFINITY = literal_column("'-infinity'::timestamptz")


def newest_wins(excluded):
    """Same rule as cleaning.is_newer, in SQL: a missing date counts as oldest, and on a tie
    the incoming row wins. Keep the two in step."""
    incoming = func.coalesce(excluded.source_updated_at, NEGATIVE_INFINITY)
    stored = func.coalesce(Contract.source_updated_at, NEGATIVE_INFINITY)
    return incoming >= stored


def load(manifest: dict, rows_read: int, result: Result) -> None:
    imported_at = datetime.now(UTC)  # one timestamp for the whole run
    with engine.begin() as conn:  # entities first: contracts point at them
        conn.execute(upsert_statement(Entity), list(result.entities.values()))
    print(f"Loaded {len(result.entities)} entities")

    contracts = [c | {"imported_at": imported_at} for c in result.contracts.values()]
    statement = upsert_statement(Contract, newest_wins)
    for start in range(0, len(contracts), BATCH_SIZE):
        with engine.begin() as conn:  # one transaction per batch
            conn.execute(statement, contracts[start : start + BATCH_SIZE])
        done = min(start + BATCH_SIZE, len(contracts))
        if done % 10_000 == 0 or done == len(contracts):
            print(f"Loaded {done} / {len(contracts)} contracts")

    # Recorded last, so only a run that finished leaves a record. The slice comes from the
    # manifest, which describes the files actually loaded, not from this run's options:
    # with --skip-download they can differ.
    with engine.begin() as conn:
        conn.execute(
            insert(Import).values(
                dataset=manifest["dataset"],
                department=manifest["department"],
                date_from=date.fromisoformat(manifest["date_from"]),
                date_to=date.fromisoformat(manifest["date_to"]),
                downloaded_at=datetime.fromisoformat(manifest["downloaded_at"]),
                imported_at=imported_at,
                rows_read=rows_read,
                contracts_loaded=len(contracts),
            )
        )
    print("Recorded the import")


def report(rows: list[dict], result: Result) -> None:
    print(
        f"Read {len(rows)} rows: {len(result.contracts)} contracts, {len(result.entities)} entities"
    )
    for reason, count in result.rejected.most_common():
        print(f"  rejected  {count:6}  {reason}")
    for note, count in result.notes.most_common():
        print(f"  note      {count:6}  {note}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--department", default="Norte de Santander")
    parser.add_argument("--from", dest="date_from", default="2024-01-01")
    parser.add_argument("--to", dest="date_to", default="2025-12-31")
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--skip-download", action="store_true", help="load data/raw/ as it is")
    files.add_argument("--from-dir", type=Path, help="load this folder instead of downloading")
    args = parser.parse_args()

    print(f"Database: {database_name()}", flush=True)

    if not args.skip_download and not args.from_dir:
        total = download(args.department, args.date_from, args.date_to)
        print(f"Downloaded {total} rows to {RAW_DIR}")

    manifest, rows = read_raw(args.from_dir or RAW_DIR)
    result = transform(rows)
    report(rows, result)
    rejected = sum(result.rejected.values())
    if rows and rejected / len(rows) > MAX_REJECTED_SHARE:
        raise SystemExit(f"Stopped: {rejected} of {len(rows)} rows rejected. Nothing was loaded.")
    load(manifest, len(rows), result)


if __name__ == "__main__":
    main()
