"""Create, list and revoke API keys (design note D5).

    uv run python -m scripts.api_keys create "Demo page"
    uv run python -m scripts.api_keys list
    uv run python -m scripts.api_keys revoke 3

A command and not an endpoint: whoever can create keys can let anyone in, so it takes access to
the database, not to the API. It works on the database DATABASE_URL points to.
"""

import argparse
import sys
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import VISIBLE_CHARACTERS, hash_key, new_key
from app.db import database_name, engine
from app.models import ApiKey
from scripts.cleaning import COLOMBIA


def create(session: Session, name: str) -> None:
    name = name.strip()
    if not name:
        sys.exit("A key needs a name: who or what is going to use it?")
    key = new_key()
    row = ApiKey(name=name, key_start=key[:VISIBLE_CHARACTERS], key_hash=hash_key(key))
    session.add(row)
    session.commit()  # before showing it: a key that is shown always works
    print(f"Key {row.id} for {name!r}. Copy it now: it can't be shown again.\n\n{key}\n")


def list_keys(session: Session) -> None:
    rows = session.scalars(select(ApiKey).order_by(ApiKey.id)).all()
    if not rows:
        print("No keys yet.")
    for row in rows:
        state = f"revoked {day(row.revoked_at)}" if row.revoked_at else "active"
        print(f"{row.id:4}  {row.key_start}...  created {day(row.created_at)}  {state}  {row.name}")


def revoke(session: Session, key_id: int) -> None:
    row = session.get(ApiKey, key_id)
    if row is None:
        sys.exit(f"There is no key {key_id}.")
    if row.revoked_at:
        sys.exit(f"Key {key_id} ({row.name}) was already revoked on {day(row.revoked_at)}.")
    row.revoked_at = datetime.now(UTC)
    session.commit()
    print(f"Revoked key {key_id} ({row.name}).")


def day(moment: datetime) -> str:
    return f"{moment.astimezone(COLOMBIA):%Y-%m-%d}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Create, list and revoke API keys.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("create", help="make a key, and show it this one time")
    command.add_argument("name", help="who or what is going to use it")
    commands.add_parser("list", help="every key, without the keys themselves")
    command = commands.add_parser("revoke", help="make a key stop working, for good")
    command.add_argument("id", type=int, help="its number in the list")
    args = parser.parse_args()

    # Which database, without the password: a key made in the local one doesn't work in the cloud.
    print(f"Database: {database_name()}", flush=True)
    with Session(engine) as session:
        if args.command == "create":
            create(session, args.name)
        elif args.command == "list":
            list_keys(session)
        else:
            revoke(session, args.id)


if __name__ == "__main__":
    main()
