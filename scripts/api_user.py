"""Create the database user the API connects as, which can only read (design note D7).

    uv run --env-file .env.neon python -m scripts.api_user .env.neon-api

Connects as the owner, creates the user, and writes its address to the file given, never to the
screen. Run it again to change the password: the old one stops working for new connections, so the
API needs the new address.

Made with SQL and not in Neon's console, whose users can write to every table.
"""

import argparse
import secrets
from pathlib import Path

from psycopg import sql
from sqlalchemy import Connection, text

from app.db import database_name, engine

API_USER = "secop_api"


def create_user(conn: Connection, name: str, password: str) -> None:
    """The user with this password and permission to read every table, and nothing else."""
    exists = conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": name})
    database = conn.scalar(text("SELECT current_database()"))
    # Names and passwords can't be query parameters in these statements: psycopg quotes them.
    statements = [
        "ALTER ROLE {user} LOGIN PASSWORD {password}"
        if exists
        else "CREATE ROLE {user} LOGIN PASSWORD {password}",
        "GRANT CONNECT ON DATABASE {database} TO {user}",
        "GRANT USAGE ON SCHEMA public TO {user}",
        "GRANT SELECT ON ALL TABLES IN SCHEMA public TO {user}",
        # The tables of future migrations too, as long as this same owner runs them.
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {user}",
    ]
    driver = conn.connection.driver_connection
    for statement in statements:
        driver.execute(
            sql.SQL(statement).format(
                user=sql.Identifier(name),
                password=sql.Literal(password),
                database=sql.Identifier(database),
            )
        )


def env_file(name: str) -> Path:
    """Only a name Git ignores: the file will hold a password."""
    path = Path(name)
    if not path.name.startswith(".env.") or path.name == ".env.example":
        raise argparse.ArgumentTypeError("the file's name must start with .env. so Git ignores it")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the API's read-only database user.")
    parser.add_argument(
        "file", type=env_file, help="where to write its address, like .env.neon-api"
    )
    args = parser.parse_args()

    print(f"Database: {database_name()}", flush=True)
    password = secrets.token_urlsafe(32)
    with engine.begin() as conn:  # all of it or nothing
        create_user(conn, API_USER, password)
    address = engine.url.set(username=API_USER, password=password)
    args.file.write_text(
        f"DATABASE_URL={address.render_as_string(hide_password=False)}\n", encoding="utf-8"
    )
    print(f"{API_USER} can read every table and change nothing. Its address is in {args.file}")


if __name__ == "__main__":
    main()
