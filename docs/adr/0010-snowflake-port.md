# 0010: Run the same dbt project on Snowflake through cross-database macros

**Status:** Accepted

## Context
The warehouse is PostgreSQL everywhere (TimescaleDB locally, Azure Flexible Server, Aurora/RDS on AWS). Many analytics teams use Snowflake instead, and the dbt models are the most transferable part of this project. dbt has a Snowflake adapter, but the models used Postgres-only SQL: `FILTER (WHERE ...)` aggregates, `AT TIME ZONE`, interval arithmetic and `RANGE` frames with interval offsets, `generate_series`, named `WINDOW` clauses and `jsonb` operators.

## Decision
Keep **one** dbt project and make it portable. Don't fork a Snowflake copy.

- **Portable SQL where it exists.** `count(*) filter (where c)` becomes `count(case when c then 1 end)`. Named windows are written inline. `greatest()` gets an explicit `coalesce`, because Snowflake returns NULL where Postgres skips NULLs.
- **Dispatched macros where it doesn't** (`macros/cross_db.sql`): time-zone conversion, timestamp differences, ISO weekday, day name, the calendar spine, JSON field access and the trailing 7-day window. The `default__` versions emit the original Postgres SQL. Snowflake gets `convert_timezone`, `datediff`, `generator()` and a numeric `RANGE` over epoch hours, which is the same frame as `interval '168 hours'` without interval offsets.
- **Loading:** `smart_campus.load_snowflake` writes the same Parquet files with `write_pandas`, which stages compressed Parquet and runs a bulk `COPY INTO`. It doesn't stream: this is a warehouse port, not a second ingest path ([ADR 0002](0002-backfill-vs-stream.md)).
- **Security mirrors [ADR 0005](0005-layering-and-access-control.md):**
  - LOADER, TRANSFORMER and REPORTER roles, matching `ingest_writer`, `transformer` and `bi_reader`.
  - A `TYPE = SERVICE` user with key-pair auth. Snowflake is retiring password-only sign-in for programmatic users.
  - The private key lives in the gitignored `.snowflake/` folder.
- **Cost guardrail mirrors the Azure budget:**
  - an X-Small warehouse with `AUTO_SUSPEND = 60`
  - a resource monitor that suspends the warehouse at 20 credits

## Verification
- **Postgres:** a full-refresh `dbt build` passed all 89 nodes. [`fingerprint.sql`](../../warehouse/snowflake/fingerprint.sql) gave the same row counts and totals before and after the port.
- **The comparison exposed a latent bug.** The median building in each peer group should save exactly 0 kWh, but floating-point rounding left about 1e-10 kWh with a sign that depended on summation order. So the number of buildings with a saving varied between runs. `mart_out_of_hours_opportunity` now treats under 1 Wh as zero, and its ranks are deterministic.
- **CI** compiles every Snowflake model offline (`dbt compile --target snowflake --no-populate-cache`). The incremental model is excluded, because compiling it needs a live connection to check whether the table exists.

## Consequences
- The same models, tests and documentation cover two warehouse engines. Adding another engine (BigQuery, Databricks) means writing one macro per row of the table in `warehouse/snowflake/README.md`.
- Snowflake doesn't enforce primary keys, so uniqueness relies on the dbt tests that already exist (`unique`, `unique_combination`).
- `indexes` configs are Postgres-only and are ignored on Snowflake. At 4.4M rows, automatic micro-partition pruning is enough, and clustering keys would cost more than they save.
- The models now use `count(case when ...)` instead of the more readable `FILTER` clause. That is the price of portability.
