# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # Bronze ingest: BDG2 telemetry and estates extracts
#
# Lands source data in **lh_bronze** exactly as received, plus load metadata. No business logic here; cleansing,
# typing and quality flags happen in Silver.
#
# | Source | Landing (immutable, dated) | Bronze table |
# |---|---|---|
# | BDG2 electricity / gas meters (HTTP, wide CSV) | `Files/landing/bdg2/<load_date>/` | `meter_reading` (long format) |
# | BDG2 building metadata | same | `building_metadata` |
# | BDG2 weather | same | `weather_hourly` |
# | Estates extracts (CAFM, surveys, audits; Parquet, uploaded) | `Files/landing/estates/` | one table per file |
#
# - **Files are the raw history.** Each run downloads into a new dated folder and never overwrites an old one, so any
#   load can be replayed.
# - **Tables hold the latest snapshot.** The sources are full snapshots, so tables are overwritten. Every table gets
#   `_batch_id`, `_source_file` and `_ingested_at`, and every load is recorded in `load_log`.
# - **Values stay as strings.** Typing is a Silver concern, so a bad value in a source file can never fail the load.
#
# Requires **lh_bronze** attached as the default lakehouse.

# PARAMETERS CELL ********************

# Overridable from the pipeline's Notebook activity.
load_date = ""  # yyyy-mm-dd; empty = today (UTC)
force_download = False  # re-download even if today's landing folder already has the file
bdg2_base_url = "https://media.githubusercontent.com/media/buds-lab/building-data-genome-project-2/master/data"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import os
import uuid
from datetime import UTC, datetime

import requests
from pyspark.sql import functions as F

LAKEHOUSE_ROOT = "/lakehouse/default"  # local mount of the default lakehouse
BDG2_FILES = {
    "meters/cleaned/electricity_cleaned.csv": "electricity",
    "meters/cleaned/gas_cleaned.csv": "gas",
    "metadata/metadata.csv": None,
    "weather/weather.csv": None,
}

if not os.path.isdir(f"{LAKEHOUSE_ROOT}/Files"):
    raise RuntimeError("Attach lh_bronze as the default lakehouse before running this notebook.")

spark.conf.set("spark.sql.session.timeZone", "UTC")
load_date = load_date or datetime.now(UTC).strftime("%Y-%m-%d")
batch_id = str(uuid.uuid4())
landing_bdg2 = f"Files/landing/bdg2/{load_date}"
print(f"batch_id={batch_id} load_date={load_date}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 1. Land BDG2 files (HTTP to OneLake)

# CELL ********************

def download(url: str, dest: str) -> int:
    """Stream a file to the lakehouse mount via a temp name, so a failed download never leaves a partial file."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    with requests.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=8 * 1024 * 1024):
                fh.write(chunk)
    os.replace(tmp, dest)
    return os.path.getsize(dest)


for src in BDG2_FILES:
    dest = f"{LAKEHOUSE_ROOT}/{landing_bdg2}/{os.path.basename(src)}"
    if os.path.exists(dest) and not force_download:
        print(f"exists  {dest}")
        continue
    size = download(f"{bdg2_base_url}/{src}", dest)
    print(f"fetched {src} ({size / 1e6:.1f} MB)")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 2. Load Bronze tables

# CELL ********************

load_log = []
METADATA_COLUMNS = ["_source_file", "_batch_id", "_ingested_at"]


def with_load_metadata(df):
    return (
        df.withColumn("_source_file", F.col("_metadata.file_path"))
        .withColumn("_batch_id", F.lit(batch_id))
        .withColumn("_ingested_at", F.current_timestamp())
    )


def write_bronze(df, table: str, source: str) -> None:
    df.write.mode("overwrite").option("overwriteSchema", "true").format("delta").saveAsTable(table)
    rows = spark.table(table).count()
    load_log.append((batch_id, load_date, table, source, rows, datetime.now(UTC)))
    print(f"{table}: {rows:,} rows")


def read_csv(path: str):
    # All columns as strings: Bronze keeps values as received.
    return spark.read.option("header", True).option("inferSchema", False).csv(path)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Meters arrive wide (one column per building, ~1,600 columns). Unpivot to long format so the table schema doesn't
# change when buildings are added. Empty cells are dropped: they are "no reading", not a value.
meter_frames = []
for src, meter in BDG2_FILES.items():
    if meter is None:
        continue
    wide = with_load_metadata(read_csv(f"{landing_bdg2}/{os.path.basename(src)}"))
    ids = ["timestamp", *METADATA_COLUMNS]
    buildings = [c for c in wide.columns if c not in ids]
    long = (
        wide.unpivot(ids, buildings, "building_id", "value")
        .where(F.col("value").isNotNull() & (F.col("value") != ""))
        .withColumn("site_id", F.split("building_id", "_").getItem(0))
        .withColumn("meter", F.lit(meter))
    )
    meter_frames.append(long)

meter_reading = meter_frames[0]
for frame in meter_frames[1:]:
    meter_reading = meter_reading.unionByName(frame)

write_bronze(
    meter_reading.select("site_id", "building_id", "meter", "timestamp", "value", *METADATA_COLUMNS),
    "meter_reading",
    "bdg2",
)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

write_bronze(with_load_metadata(read_csv(f"{landing_bdg2}/metadata.csv")), "building_metadata", "bdg2")
write_bronze(with_load_metadata(read_csv(f"{landing_bdg2}/weather.csv")), "weather_hourly", "bdg2")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Estates extracts (asset_register, condition_survey, work_order, accessibility_audit) are uploaded to
# Files/landing/estates/ for now; later they come from Azure SQL through a pipeline. Optional for this run.
estates_dir = "Files/landing/estates"
estates_files = []
if notebookutils.fs.exists(estates_dir):
    estates_files = [f.name for f in notebookutils.fs.ls(estates_dir) if f.name.endswith(".parquet")]

for name in estates_files:
    df = with_load_metadata(spark.read.parquet(f"{estates_dir}/{name}"))
    # Parquet carries types; cast to string so every Bronze table follows the same rule.
    df = df.select(*[c if c in METADATA_COLUMNS else F.col(c).cast("string") for c in df.columns])
    write_bronze(df, name.removesuffix(".parquet"), "estates")

if not estates_files:
    print(f"No estates files in {estates_dir}; skipped.")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 3. Record the load

# CELL ********************

LOAD_LOG_SCHEMA = (
    "batch_id string, load_date string, table_name string, source string, row_count long, loaded_at timestamp"
)
(
    spark.createDataFrame(load_log, LOAD_LOG_SCHEMA)
    .write.mode("append")
    .format("delta")
    .saveAsTable("load_log")
)

display(spark.table("load_log").where(F.col("batch_id") == batch_id))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
