"""Batch loader into the Snowflake RAW schema (the Snowflake port of the warehouse).

    python -m smart_campus.load_snowflake keygen     # key pair for the service user (once)
    python -m smart_campus.load_snowflake load       # create RAW tables, load everything
    python -m smart_campus.load_snowflake load --until 2017-07-01

Reads the same Parquet files as `smart_campus.load` (data/staged/<site>, data/synthetic) and
writes them with `write_pandas`, which stages compressed Parquet and runs one COPY INTO per
table. Each table is truncated first, so a re-run gives the same result.

Connection settings come from the environment (see warehouse/snowflake/README.md):
    SNOWFLAKE_ACCOUNT            orgname-accountname
    SNOWFLAKE_USER               default SVC_SMART_CAMPUS
    SNOWFLAKE_PRIVATE_KEY_PATH   PKCS#8 private key (.p8), default .snowflake/rsa_key.p8
    SNOWFLAKE_WAREHOUSE / SNOWFLAKE_DATABASE   default TRANSFORM_WH / SMART_CAMPUS
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from smart_campus.config import REPO_ROOT, SITE_ID, SYNTHETIC_DIR, site_dir

log = logging.getLogger("load_snowflake")

RAW_DDL = REPO_ROOT / "warehouse" / "snowflake" / "raw_tables.sql"
SYNTHETIC_TABLES = ("asset_register", "condition_survey", "work_order", "accessibility_audit")
CHUNK_ROWS = 500_000
DEFAULT_KEY_PATH = REPO_ROOT / ".snowflake" / "rsa_key.p8"  # gitignored


def key_path() -> Path:
    return Path(os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", DEFAULT_KEY_PATH)).expanduser()


def keygen() -> None:
    """Create an RSA key pair and print the public key body for `ALTER USER ... SET RSA_PUBLIC_KEY`."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    path = key_path()
    if path.exists():
        raise SystemExit(f"{path} already exists - delete it first to make a new key")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    body = "".join(line for line in public_pem.splitlines() if "-----" not in line)
    print(f"Private key written to {path} (keep it out of git).\n")
    print("Paste this into the last statement of setup.sql (or ci_setup.sql for the CI key):\n")
    print(body)


def _private_key_der() -> bytes:
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(key_path().read_bytes(), password=None)
    return key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def connect():
    import snowflake.connector

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.getenv("SNOWFLAKE_USER", "SVC_SMART_CAMPUS"),
        private_key=_private_key_der(),
        role=os.getenv("SNOWFLAKE_LOADER_ROLE", "LOADER"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "TRANSFORM_WH"),
        database=os.getenv("SNOWFLAKE_DATABASE", "SMART_CAMPUS"),
        schema="RAW",
        session_parameters={"QUERY_TAG": "smart_campus_loader", "TIMEZONE": "UTC"},
    )


def replace_table(conn, table: str, df: pd.DataFrame) -> None:
    """Truncate and reload one RAW table. Column names are upper-cased to match the DDL."""
    from snowflake.connector.pandas_tools import write_pandas

    df = df.copy()
    df["ingested_at" if table == "meter_reading" else "loaded_at"] = datetime.now(UTC)
    df.columns = [c.upper() for c in df.columns]
    started = time.monotonic()
    conn.cursor().execute(f"truncate table if exists {table}")
    ok, _, rows, _ = write_pandas(
        conn,
        df,
        table_name=table.upper(),
        chunk_size=CHUNK_ROWS,
        compression="snappy",
        use_logical_type=True,  # keep timezone-aware timestamps as TIMESTAMP_TZ, not epoch numbers
    )
    if not ok:
        raise RuntimeError(f"write_pandas failed for {table}")
    log.info("%s: %d rows in %.0fs", table, rows, time.monotonic() - started)


def load_all(conn, site_id: str, until: str | None) -> None:
    conn.execute_string(RAW_DDL.read_text(encoding="utf-8"))

    replace_table(conn, "building_metadata", pd.read_parquet(site_dir(site_id) / "buildings.parquet"))
    replace_table(conn, "weather_hourly", pd.read_parquet(site_dir(site_id) / "weather.parquet"))

    readings = pd.read_parquet(site_dir(site_id) / "readings.parquet")
    if until:
        readings = readings[readings["ts"] < pd.Timestamp(until, tz="UTC")]
    readings.insert(0, "site_id", site_id)
    readings["source"] = "backfill"
    replace_table(conn, "meter_reading", readings[["site_id", "building_id", "meter", "ts", "value", "source"]])

    for name in SYNTHETIC_TABLES:
        replace_table(conn, name, pd.read_parquet(SYNTHETIC_DIR / f"{name}.parquet"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the staged Parquet files into Snowflake RAW")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("keygen", help="create the service user's RSA key pair")
    load = sub.add_parser("load", help="create the RAW tables and load every source")
    load.add_argument("--site", default=SITE_ID)
    load.add_argument("--until", default=None, help="only load readings before this date (default: all)")
    args = parser.parse_args()
    if args.command == "keygen":
        keygen()
        return
    with connect() as conn:
        load_all(conn, args.site, args.until)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    main()
