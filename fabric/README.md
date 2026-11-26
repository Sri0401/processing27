# Smart Campus on Microsoft Fabric

The Smart Campus platform rebuilt natively on Microsoft Fabric: a medallion lakehouse, a Gold warehouse, a Direct Lake
semantic model and Power BI reporting. The business logic is ported from the dbt project in
[`warehouse/dbt/`](../warehouse/dbt), and the data is the same: BDG2 meter readings and the estates extracts.

`fabric/workspace/` is the folder the Fabric workspace is connected to with Git integration. Every Fabric item lives
there in Fabric's own serialised format (`<name>.<Type>/`). Edit items in Fabric and commit from the workspace's
Source control panel, or edit them here and choose **Update all** in Fabric.

## Target layout

| Layer | Item | Built with | Status |
|---|---|---|---|
| Bronze | `lh_bronze` lakehouse | `nb_bronze_ingest` (PySpark) | built, not yet run in Fabric |
| Silver | `lh_silver` lakehouse | `nb_silver_telemetry`, `nb_silver_estates` (PySpark): typing, dedupe, DQ flags and gate | built, not yet run in Fabric |
| Gold | `wh_gold` warehouse | T-SQL star schema and load procedures | planned |
| Orchestration | `pl_smartcampus_daily` | Data Factory pipeline | planned |
| Semantic model | `sm_smartcampus` | Direct Lake, DAX, RLS | planned |
| Reporting | `rpt_smartcampus` | Power BI | planned |
| Real-time | `es_telemetry` → `eh_telemetry` | Eventstream, Eventhouse, Activator | planned |

## Naming

| Prefix | Item type |
|---|---|
| `ws-` | workspace (`ws-smartcampus-dev`, `ws-smartcampus-prod`) |
| `lh_` / `wh_` / `eh_` | lakehouse / warehouse / eventhouse |
| `nb_` / `pl_` / `df_` | notebook / pipeline / Dataflow Gen2 |
| `sm_` / `rpt_` | semantic model / report |

Bronze tables keep their source names (`meter_reading`, `building_metadata`, ...), matching the `raw` schema in
[`db/init/002_raw_tables.sql`](../db/init/002_raw_tables.sql).

## Bronze conventions

- `Files/landing/<source>/<load_date>/` holds the immutable raw files. A run never overwrites an earlier folder.
- Tables hold the latest snapshot, with all values as strings, plus `_source_file`, `_batch_id` and `_ingested_at`.
- `load_log` records one row per table per run.

## Silver conventions

- Tables are named for the entity (`building`, `meter_reading`, `work_order`, ...) and hold the `Lamb` campus only.
- Structurally invalid readings go to `meter_reading_reject`; suspect readings are flagged (`is_spike`, `is_stuck`) and
  kept ([ADR 0004](../docs/adr/0004-data-quality-rules.md)).
- Each notebook records its checks in `dq_result`, then fails if any `error` rule fails.

**Parity with dbt.** The notebooks were run locally on Spark 3.5 / Delta and compared with the PostgreSQL warehouse. The
3,283,494 backfilled readings (2016-01 to 2017-06) match row for row, with identical `is_spike` and `is_stuck` flags.
Buildings, weather, assets, surveys, work orders and accessibility checks match on every column compared.

Setup steps are in [SETUP.md](SETUP.md).
