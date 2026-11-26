# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # Silver estates: assets, surveys, work orders and accessibility
#
# Types and conforms the estates extracts in **lh_bronze** and writes to **lh_silver**.
#
# | Silver table | Grain | Ported from (dbt) |
# |---|---|---|
# | `asset` | asset | `stg_assets` |
# | `condition_survey` | survey | `stg_condition_surveys` |
# | `work_order` | work order | `stg_work_orders` |
# | `accessibility_check` | building, audit check | `stg_accessibility_checks` |
#
# Each run is a full rebuild from the latest Bronze snapshot, so it is safe to repeat.
#
# Requires **lh_silver** attached as the default lakehouse, and the estates files loaded to Bronze. Run after
# `nb_silver_telemetry`, which creates `building`.

# PARAMETERS CELL ********************

# Overridable from the pipeline's Notebook activity.
bronze_schema = ""  # empty = lh_bronze.dbo in the current workspace

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import os
import uuid
from datetime import UTC, datetime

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

# ## 1. Conform

# CELL ********************

MONEY = "decimal(12,2)"

write_silver(
    bronze("asset_register").select(
        "asset_id",
        "building_id",
        "asset_class",
        F.col("description").alias("asset_description"),
        typed("install_year", "int").alias("install_year"),
        typed("expected_life_years", "int").alias("expected_life_years"),
        (typed("install_year", "int") + typed("expected_life_years", "int")).alias("end_of_life_year"),
        typed("replacement_cost_gbp", MONEY).alias("replacement_cost_gbp"),
        typed("criticality", "int").alias("criticality"),
    ),
    "asset",
)

write_silver(
    bronze("condition_survey").select(
        "survey_id",
        "asset_id",
        typed("survey_date", "date").alias("survey_date"),
        "condition_grade",
        "surveyor",
    ),
    "condition_survey",
)

labour = F.coalesce(typed("labour_cost_gbp", MONEY), F.lit(0).cast(MONEY))
material = F.coalesce(typed("material_cost_gbp", MONEY), F.lit(0).cast(MONEY))
raised_at = typed("raised_at", "timestamp")
completed_at = typed("completed_at", "timestamp")
write_silver(
    bronze("work_order").select(
        "work_order_id",
        "asset_id",
        "building_id",
        raised_at.alias("raised_at"),
        completed_at.alias("completed_at"),
        "work_type",
        "priority",
        F.col("category").alias("asset_class"),
        "description",
        labour.alias("labour_cost_gbp"),
        material.alias("material_cost_gbp"),
        (labour + material).alias("total_cost_gbp"),
        "contractor",
        "status",
        ((F.unix_timestamp(completed_at) - F.unix_timestamp(raised_at)) / 3600).alias("hours_to_complete"),
    ),
    "work_order",
)

write_silver(
    bronze("accessibility_audit").select(
        "audit_id",
        "building_id",
        typed("audit_date", "date").alias("audit_date"),
        "check_code",
        "check_name",
        "result",
        "severity",
        typed("remediation_cost_gbp", MONEY).alias("remediation_cost_gbp"),
        (F.col("result") != "n/a").alias("is_applicable"),
        F.when(F.col("result") == "pass", 1.0)
        .when(F.col("result") == "partial", 0.5)
        .when(F.col("result") == "fail", 0.0)
        .alias("compliance_score"),
    ),
    "accessibility_check",
)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# MARKDOWN ********************

# ## 2. Data quality gate
#
# The same rules as the dbt tests. Results are appended to `dq_result` before the gate is applied, so a failed run still
# leaves evidence. Any failing `error` rule fails the notebook, which will stop the pipeline before Gold.

# CELL ********************

KEYS = {
    "asset": "asset_id",
    "condition_survey": "survey_id",
    "work_order": "work_order_id",
    "accessibility_check": "audit_id",
}
for table, key in KEYS.items():
    check_not_empty(table)
    check_unique(table, key)
    check_rows(table, f"{key} not null", f"{key} is null")


def check_values(table: str, column: str, *allowed) -> None:
    values = ", ".join(repr(v) for v in allowed)
    check_rows(table, f"{column} in ({values})", f"{column} is null or {column} not in ({values})")


check_values("asset", "criticality", 1, 2, 3)
check_rows("asset", "install year and cost readable", "end_of_life_year is null or replacement_cost_gbp is null")
check_reference("asset", "building_id", "building")

check_values("condition_survey", "condition_grade", "A", "B", "C", "D")
check_rows("condition_survey", "survey_date not null", "survey_date is null")
check_reference("condition_survey", "asset_id", "asset")

check_values("work_order", "work_type", "reactive", "planned")
check_values("work_order", "priority", "P1", "P2", "P3", "P4")
check_rows("work_order", "raised_at not null", "raised_at is null")
check_rows("work_order", "total_cost_gbp non-negative", "total_cost_gbp < 0")
check_reference("work_order", "asset_id", "asset")

check_values("accessibility_check", "result", "pass", "partial", "fail", "n/a")
check_rows("accessibility_check", "audit_date not null", "audit_date is null")
check_reference("accessibility_check", "building_id", "building")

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
