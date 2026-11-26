# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # Silver telemetry: buildings, weather and meter readings
#
# Types, filters and quality-flags the BDG2 data in **lh_bronze** for one campus, and writes to **lh_silver**.
#
# | Silver table | Grain | Ported from (dbt) |
# |---|---|---|
# | `building` | building | `stg_buildings` |
# | `weather_hourly` | site, hour | `stg_weather` |
# | `meter_reading` | building, meter, hour | `stg_meter_readings` + `int_meter_readings_flagged` |
# | `meter_reading_reject` | rejected Bronze row | ingest contract (`raw.telemetry_reject`) |
# | `dq_result` | rule, run | dbt tests |
#
# - **Reject** what is structurally invalid (unreadable timestamp or value, negative kWh). **Flag, never delete**, what
#   is only suspect ([ADR 0004](https://github.com/Sri0401/processing27/blob/main/docs/adr/0004-data-quality-rules.md)).
# - **UTC.** BDG2 timestamps are local standard time, which equals UTC only for UK sites, so the notebook refuses a site
#   in any other timezone (ADR 0003).
# - **Full rebuild.** Bronze is a full snapshot, so each run overwrites Silver and is safe to repeat.
#
# Requires **lh_silver** attached as the default lakehouse, and `nb_bronze_ingest` to have run.

# PARAMETERS CELL ********************

# Overridable from the pipeline's Notebook activity.
site_id = "Lamb"  # BDG2 site used as the campus
bronze_schema = ""  # empty = lh_bronze.dbo in the current workspace

# Quality thresholds: same values and meaning as the dbt vars (ADR 0004).
spike_sigma = 6  # standard deviations above the trailing 7-day mean
stuck_hours = 24  # identical non-zero readings for this many consecutive hours
zero_outage_hours = 168  # continuous zero for this long is an outage, not zero use

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import os
import uuid
from datetime import UTC, datetime

from pyspark.sql import Window
from pyspark.sql import functions as F

if not os.path.isdir("/lakehouse/default/Files"):
    raise RuntimeError("Attach lh_silver as the default lakehouse before running this notebook.")

spark.conf.set("spark.sql.session.timeZone", "UTC")
if not bronze_schema:
    workspace = notebookutils.runtime.context["currentWorkspaceName"]
    bronze_schema = f"`{workspace}`.lh_bronze.dbo"
batch_id = str(uuid.uuid4())
checks = []


def bronze(table: str):
    return spark.table(f"{bronze_schema}.{table}")


def typed(column: str, dtype: str):
    """Cast a Bronze string; a bad value becomes NULL instead of failing the run."""
    return F.expr(f"try_cast(`{column}` as {dtype})")


def write_silver(df, table: str) -> None:
    (
        df.withColumn("_silver_batch_id", F.lit(batch_id))
        .write.mode("overwrite")
        .option("overwriteSchema", "true")
        .format("delta")
        .saveAsTable(table)
    )
    print(f"{table}: {spark.table(table).count():,} rows")


def check(table: str, rule: str, failing_rows: int, severity: str = "error") -> None:
    checks.append((batch_id, table, rule, severity, int(failing_rows), datetime.now(UTC)))


def check_rows(table: str, rule: str, failing: str, severity: str = "error") -> None:
    """`failing` is a SQL predicate that selects bad rows."""
    check(table, rule, spark.table(table).where(failing).count(), severity)


def check_not_empty(table: str) -> None:
    check(table, "not empty", spark.table(table).isEmpty())


def check_unique(table: str, *keys: str) -> None:
    check(table, f"unique ({', '.join(keys)})", spark.table(table).groupBy(*keys).count().where("count > 1").count())


def check_reference(table: str, key: str, parent: str) -> None:
    orphans = spark.table(table).where(f"{key} is not null").join(spark.table(parent), key, "left_anti")
    check(table, f"{key} exists in {parent}", orphans.count())

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 1. Buildings

# CELL ********************

site = bronze("building_metadata").where(F.col("site_id") == site_id)
timezones = {r["timezone"] for r in site.select("timezone").distinct().collect()}
if timezones != {"Europe/London"}:
    raise RuntimeError(f"Site {site_id!r} has timezones {timezones or 'none (not found)'}; expected Europe/London.")

buildings = site.select(
    "building_id",
    "site_id",
    F.split("building_id", "_").getItem(2).alias("building_name"),
    F.col("primaryspaceusage").alias("space_usage"),
    F.col("sub_primaryspaceusage").alias("sub_space_usage"),
    typed("sqm", "double").alias("floor_area_m2"),
    # Whole numbers arrive as "1976.0"
    typed("yearbuilt", "double").cast("int").alias("year_built"),
    typed("numberoffloors", "double").cast("int").alias("number_of_floors"),
    typed("occupants", "double").cast("int").alias("occupants"),
    typed("lat", "double").alias("lat"),
    typed("lng", "double").alias("lng"),
    F.coalesce(F.col("electricity") == "Yes", F.lit(False)).alias("has_electricity_meter"),
    F.coalesce(F.col("gas") == "Yes", F.lit(False)).alias("has_gas_meter"),
)

# BDG2 lacks a build year for a few buildings; impute from the same use type, and say so.
usage_median = buildings.groupBy("space_usage").agg(
    F.bround(F.expr("percentile(year_built, 0.5)")).cast("int").alias("median_year_built")
)
write_silver(
    buildings.join(usage_median, "space_usage", "left")
    .withColumn("year_built_or_imputed", F.coalesce("year_built", "median_year_built", F.lit(1970)))
    .withColumn("is_year_built_imputed", F.col("year_built").isNull())
    .drop("median_year_built"),
    "building",
)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 2. Weather

# CELL ********************

write_silver(
    bronze("weather_hourly")
    .where(F.col("site_id") == site_id)
    .select(
        "site_id",
        typed("timestamp", "timestamp").alias("weather_ts"),
        typed("airTemperature", "double").alias("air_temperature_c"),
        typed("dewTemperature", "double").alias("dew_temperature_c"),
        typed("windSpeed", "double").alias("wind_speed_ms"),
        typed("cloudCoverage", "double").alias("cloud_coverage"),
        typed("precipDepth1HR", "double").alias("precip_mm"),
    )
    .dropDuplicates(["site_id", "weather_ts"]),
    "weather_hourly",
)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 3. Meter readings: type, reject, deduplicate

# CELL ********************

parsed = (
    bronze("meter_reading")
    .where(F.col("site_id") == site_id)
    .withColumn("reading_ts", typed("timestamp", "timestamp"))
    .withColumn("kwh", typed("value", "double"))
    .withColumn(
        "reject_reason",
        F.when(F.col("reading_ts").isNull(), "invalid timestamp")
        .when(F.col("kwh").isNull() | F.isnan("kwh"), "invalid value")
        .when(F.col("kwh") < 0, "negative value"),
    )
)

write_silver(
    parsed.where(F.col("reject_reason").isNotNull()).select(
        "site_id", "building_id", "meter", "timestamp", "value", "reject_reason", "_source_file", "_batch_id"
    ),
    "meter_reading_reject",
)

readings = (
    parsed.where(F.col("reject_reason").isNull())
    .select("site_id", "building_id", "meter", "reading_ts", "kwh", "_batch_id", "_ingested_at")
    .dropDuplicates(["building_id", "meter", "reading_ts"])
)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 4. Meter readings: quality flags
#
# - `is_spike`: more than `spike_sigma` standard deviations above the trailing 7-day mean, and more than double it.
#   The window is by time range, not row count, so gaps don't distort it.
# - `is_stuck`: the reading belongs to a long run of identical values (gaps and islands: a changed value or a missing
#   hour starts a new run). Runs are flagged in full. Zero is allowed for longer than other values.

# CELL ********************

HOUR = 3600
series = Window.partitionBy("building_id", "meter").orderBy("epoch")
trailing_week = series.rangeBetween(-168 * HOUR, -1 * HOUR)
run = Window.partitionBy("building_id", "meter", "run_id")

same_run = (F.lag("kwh").over(series) == F.col("kwh")) & (F.col("epoch") - F.lag("epoch").over(series) == HOUR)
spike_threshold = F.col("trailing_mean_kwh") + spike_sigma * F.greatest("trailing_std_kwh", F.lit(0.5))

flagged = (
    readings.withColumn("epoch", F.unix_timestamp("reading_ts"))
    .withColumn("is_run_start", F.when(same_run, 0).otherwise(1))
    .withColumn("run_id", F.sum("is_run_start").over(series.rowsBetween(Window.unboundedPreceding, 0)))
    .withColumn("trailing_mean_kwh", F.avg("kwh").over(trailing_week))
    .withColumn("trailing_std_kwh", F.stddev_samp("kwh").over(trailing_week))
    .withColumn("run_length_hours", F.count("*").over(run))
    .withColumn(
        "is_spike",
        F.coalesce(
            (F.col("kwh") > spike_threshold) & (F.col("kwh") > 2 * F.col("trailing_mean_kwh") + 1),
            F.lit(False),
        ),
    )
    .withColumn(
        "is_stuck",
        ((F.col("run_length_hours") >= stuck_hours) & (F.col("kwh") > 0))
        | ((F.col("run_length_hours") >= zero_outage_hours) & (F.col("kwh") == 0)),
    )
    .withColumn("load_source", F.lit("backfill"))  # the Eventstream path will add 'stream'
    .drop("epoch", "is_run_start", "run_id")
)

write_silver(flagged, "meter_reading")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 5. Data quality gate
#
# The same rules as the dbt tests. Results are appended to `dq_result` before the gate is applied, so a failed run still
# leaves evidence. Any failing `error` rule fails the notebook, which will stop the pipeline before Gold.

# CELL ********************

for table in ("building", "weather_hourly", "meter_reading"):
    check_not_empty(table)

check_unique("building", "building_id")
check_rows("building", "building_id not null", "building_id is null")
check_rows("building", "floor_area_m2 not null, non-negative", "floor_area_m2 is null or floor_area_m2 < 0")

check_unique("weather_hourly", "site_id", "weather_ts")
check_rows("weather_hourly", "weather_ts not null", "weather_ts is null")

check_unique("meter_reading", "building_id", "meter", "reading_ts")
check_rows("meter_reading", "kwh not null, non-negative", "kwh is null or kwh < 0")
check_rows("meter_reading", "meter in (electricity, gas)", "meter is null or meter not in ('electricity', 'gas')")
check_reference("meter_reading", "building_id", "building")

# Rejected rows are reported but do not block the load.
check_rows("meter_reading_reject", "no rejected readings", "true", severity="warn")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

DQ_SCHEMA = (
    "batch_id string, table_name string, rule string, severity string, failing_rows long, checked_at timestamp"
)
dq = spark.createDataFrame(checks, DQ_SCHEMA).withColumn("passed", F.col("failing_rows") == 0)
dq.write.mode("append").format("delta").saveAsTable("dq_result")
display(dq)

failed = [f"{table}: {rule} ({rows:,} rows)" for _, table, rule, sev, rows, _ in checks if sev == "error" and rows]
if failed:
    raise RuntimeError("Data quality checks failed: " + "; ".join(failed))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
