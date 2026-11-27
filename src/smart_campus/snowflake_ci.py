"""Ephemeral zero-copy clones of the Snowflake warehouse, for dbt CI (ADR 0011).

    python -m smart_campus.snowflake_ci clone SMART_CAMPUS_CI_1234     # clone SMART_CAMPUS
    python -m smart_campus.snowflake_ci drop SMART_CAMPUS_CI_1234
    python -m smart_campus.snowflake_ci prune --hours 6                # drop clones left by cancelled runs

A clone shares production's micro-partitions, so it is created in seconds and costs nothing
until dbt rewrites tables in it. CI then builds and tests against a full-size copy of
production without being able to change production.

Runs as the CI_RUNNER role (warehouse/snowflake/ci_setup.sql). Connection settings are the
same environment variables as `smart_campus.load_snowflake`. Every command only touches
databases named SMART_CAMPUS_CI_*.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
from datetime import UTC, datetime, timedelta

log = logging.getLogger("snowflake_ci")

CLONE_PREFIX = "SMART_CAMPUS_CI_"
_CLONE_NAME = re.compile(r"^SMART_CAMPUS_CI_[A-Z0-9_]{1,64}$")
_IDENTIFIER = re.compile(r"^[A-Z_][A-Z0-9_$]{0,254}$")


def clone_name(name: str) -> str:
    """Upper-case and validate a clone name. Refuses anything outside the CI prefix."""
    name = name.strip().upper()
    if not _CLONE_NAME.match(name):
        raise SystemExit(f"refusing {name!r}: clone names must match {_CLONE_NAME.pattern}")
    return name


def source_name(name: str) -> str:
    name = name.strip().upper()
    if not _IDENTIFIER.match(name) or name.startswith(CLONE_PREFIX):
        raise SystemExit(f"refusing source database {name!r}")
    return name


def stale_clones(rows: list[dict], older_than: timedelta, now: datetime, owner: str) -> list[str]:
    """Names from SHOW DATABASES that are CI clones owned by `owner` and older than `older_than`."""
    return [
        r["name"]
        for r in rows
        if _CLONE_NAME.match(r["name"]) and r["owner"].upper() == owner and now - r["created_on"] > older_than
    ]


def connect():
    import snowflake.connector

    from smart_campus.load_snowflake import _private_key_der

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.getenv("SNOWFLAKE_USER", "SVC_SMART_CAMPUS_CI"),
        private_key=_private_key_der(),
        role=os.getenv("SNOWFLAKE_ROLE", "CI_RUNNER"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "TRANSFORM_WH"),
        session_parameters={"QUERY_TAG": "smart_campus_ci"},
    )


def clone(conn, name: str, source: str) -> None:
    cur = conn.cursor()
    cur.execute(f"create database {name} clone {source} comment = 'CI clone of {source}; dropped after the run'")
    # Dropped within minutes: Time Travel on the clone would only add storage.
    cur.execute(f"alter database {name} set data_retention_time_in_days = 0")
    log.info("cloned %s -> %s", source, name)


def drop(conn, name: str) -> None:
    conn.cursor().execute(f"drop database if exists {name}")
    log.info("dropped %s", name)


def prune(conn, hours: float) -> None:
    from snowflake.connector import DictCursor

    cur = conn.cursor(DictCursor)
    cur.execute(f"show databases like '{CLONE_PREFIX}%'")
    owner = os.getenv("SNOWFLAKE_ROLE", "CI_RUNNER").upper()
    for name in stale_clones(cur.fetchall(), timedelta(hours=hours), datetime.now(UTC), owner):
        drop(conn, name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Zero-copy clones of the Snowflake warehouse for CI")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("clone", help="clone the source database")
    c.add_argument("name")
    c.add_argument("--source", default=os.getenv("SNOWFLAKE_SOURCE_DATABASE", "SMART_CAMPUS"))
    d = sub.add_parser("drop", help="drop a clone")
    d.add_argument("name")
    p = sub.add_parser("prune", help="drop CI clones older than --hours")
    p.add_argument("--hours", type=float, default=6)
    args = parser.parse_args()

    # Validate before connecting, so a bad name fails without touching the account.
    name = clone_name(args.name) if args.command in ("clone", "drop") else None
    source = source_name(args.source) if args.command == "clone" else None
    with connect() as conn:
        if args.command == "clone":
            clone(conn, name, source)
        elif args.command == "drop":
            drop(conn, name)
        else:
            prune(conn, args.hours)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    main()
