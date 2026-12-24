"""How PostgreSQL runs each endpoint's query (milestone 2, step 7).

Each case calls an endpoint the way a client would, records the SQL the endpoint sent, and runs
it again under EXPLAIN ANALYZE. So the plans are those of the real queries, built by the
endpoints' own code, not of hand-written copies that could drift from them.

For each query it prints how the table was read (which index, or a full scan), how many rows
PostgreSQL read compared with how many it kept, and the time spent in the database. A query
that reads many times more rows than it returns is the kind worth a closer look.

    uv run python -m scripts.explain_queries

It only reads, so it can also be pointed at the deployed database (M4).
"""

from dataclasses import dataclass

from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app.auth import require_key
from app.db import database_name, engine
from app.main import app
from app.pagination import encode_cursor


@dataclass
class Plan:
    scans: list[str]  # how each table was read: "index ix_..." or "full scan"
    read: int  # rows the scans looked at, including the ones a filter then threw away
    returned: int  # rows the query handed back
    ms: float  # execution time inside PostgreSQL


def scans_in(node: dict) -> list[dict]:
    """Every node of the plan that reads a table, however deep it sits."""
    found = [node] if "Relation Name" in node else []
    for child in node.get("Plans", []):
        found += scans_in(child)
    return found


def index_names(node: dict) -> list[str]:
    """The indexes a node uses. A bitmap heap scan names none itself: its children do."""
    names = [node["Index Name"]] if "Index Name" in node else []
    for child in node.get("Plans", []):
        names += index_names(child)
    return names


def describe(scan: dict) -> str:
    kind = scan["Node Type"].lower()
    indexes = index_names(scan)
    used = f" on {', '.join(indexes)}" if indexes else ""
    return f"{scan['Relation Name']}: {kind}{used}"


def explain(statement: str, parameters: dict) -> Plan:
    with engine.connect() as conn:
        result = conn.exec_driver_sql(
            "EXPLAIN (ANALYZE, FORMAT JSON) " + statement, parameters
        ).scalar()
    top = result[0]
    scans = scans_in(top["Plan"])
    read = sum(
        (
            s["Actual Rows"]
            + s.get("Rows Removed by Filter", 0)
            + s.get("Rows Removed by Index Recheck", 0)
        )
        * s["Actual Loops"]
        for s in scans
    )
    return Plan(
        [describe(s) for s in scans], read, top["Plan"]["Actual Rows"], top["Execution Time"]
    )


def sample_values() -> dict:
    """Values that make the cases realistic: picked from the data, not hard-coded."""
    with engine.connect() as conn:
        largest = conn.execute(
            text("SELECT entity_id FROM contracts GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
        ).scalar()
        mid = conn.execute(
            text("""SELECT entity_id FROM contracts GROUP BY 1
                    ORDER BY count(*) DESC OFFSET 40 LIMIT 1""")  # the 41st of 81
        ).scalar()
        deep = conn.execute(
            text("""SELECT signed_at, id FROM contracts
                    ORDER BY signed_at DESC, id DESC OFFSET 40000 LIMIT 1""")
        ).one()
        an_id = conn.execute(text("SELECT id FROM contracts LIMIT 1")).scalar()
    return {"largest": largest, "mid": mid, "cursor": encode_cursor(*deep), "id": an_id}


def cases(v: dict) -> list[tuple[str, str, dict]]:
    """(label, path, query parameters): the questions clients are expected to ask."""
    return [
        ("one contract", f"/contracts/{v['id']}", {}),
        ("list, no filters", "/contracts", {}),
        ("list, largest entity", "/contracts", {"entity_id": v["largest"]}),
        ("list, mid-sized entity", "/contracts", {"entity_id": v["mid"]}),
        (
            "list, newest month",
            "/contracts",
            {"signed_from": "2025-12-01", "signed_to": "2025-12-31"},
        ),
        (
            "list, oldest month",
            "/contracts",
            {"signed_from": "2024-01-01", "signed_to": "2024-01-31"},
        ),
        ("list, common type", "/contracts", {"contract_type": "Prestación de servicios"}),
        ("list, rare type", "/contracts", {"contract_type": "Venta muebles"}),
        ("list, over 1 bn", "/contracts", {"min_value": "1000000000"}),
        ("list, page ~2,000 (cursor)", "/contracts", {"cursor": v["cursor"]}),
        (
            "list, mid entity, 2024",
            "/contracts",
            {"entity_id": v["mid"], "signed_from": "2024-01-01", "signed_to": "2024-12-31"},
        ),
        ("by entity", "/summaries/by-entity", {}),
        (
            "by entity, oldest month",
            "/summaries/by-entity",
            {"signed_from": "2024-01-01", "signed_to": "2024-01-31"},
        ),
        ("by entity, one type", "/summaries/by-entity", {"contract_type": "Obra"}),
        ("by month", "/summaries/by-month", {}),
        ("by month, rare type", "/summaries/by-month", {"contract_type": "Comodato"}),
        ("by month, mid entity", "/summaries/by-month", {"entity_id": v["mid"]}),
        ("by type", "/summaries/by-type", {}),
        ("by type, mid entity", "/summaries/by-type", {"entity_id": v["mid"]}),
    ]


def main() -> None:
    print(f"Database: {database_name()}", flush=True)
    sent: list[tuple[str, dict]] = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(conn, cursor, statement, parameters, context, executemany):
        if not statement.startswith("EXPLAIN"):
            sent.append((statement, parameters))

    # No key: these requests never leave this process, and the lookup isn't what is measured.
    app.dependency_overrides[require_key] = lambda: None
    client = TestClient(app)
    rows = []
    for label, path, params in cases(sample_values()):
        sent.clear()
        response = client.get(path, params=params)
        if response.status_code != 200:
            raise SystemExit(f"{label}: {response.status_code} {response.text}")
        # Only the queries on contracts: the scope's one-row read and the entity lookup by
        # primary key are left out.
        for statement, parameters in sent:
            if "FROM contracts" in statement or "JOIN contracts" in statement:
                rows.append((label, explain(statement, parameters)))

    print(f"{'case':34} {'read':>7} {'returned':>9} {'ratio':>7} {'ms':>7}  how the table was read")
    for label, plan in rows:
        ratio = plan.read / max(plan.returned, 1)
        print(
            f"{label:34} {plan.read:7,} {plan.returned:9,} {ratio:7,.0f} {plan.ms:7.2f}  "
            + "; ".join(plan.scans)
        )


if __name__ == "__main__":
    main()
