# 0011: Test dbt changes on ephemeral zero-copy clones of the Snowflake warehouse

**Status:** Accepted

## Context
CI already builds the dbt project on PostgreSQL from a two-month slice of data, and compiles every model for Snowflake offline ([ADR 0010](0010-snowflake-port.md)). Neither shows that a change works on Snowflake against the full data. A slice misses problems that only appear at full size: an anomaly rule that behaves differently over two years, or a test that fails on one building out of 147. Running dbt in CI against the production database would test the real data, but a bad change could then break production.

## Decision
Each CI run builds against its own **zero-copy clone** of `SMART_CAMPUS`:

1. `python -m smart_campus.snowflake_ci clone SMART_CAMPUS_CI_<run>_<attempt>` runs `CREATE DATABASE ... CLONE SMART_CAMPUS`. Time Travel is switched off on the clone.
2. `dbt build --target snowflake` runs with `SNOWFLAKE_DATABASE` set to the clone, so every model, seed and test runs against full production data. The incremental model runs incrementally, as it would in production.
3. An `always()` step drops the clone, then prunes CI clones older than 6 hours left by cancelled runs.

A clone shares production's micro-partitions. It is created in seconds and adds storage only for the tables that dbt rewrites, for the few minutes the clone exists.

**Access:**
- A separate `SVC_SMART_CAMPUS_CI` service user with its own key, held as a GitHub secret. It can be revoked without affecting the main user.
- It uses the `CI_RUNNER` role. That role reads production through TRANSFORMER and LOADER, and has `CREATE DATABASE` for its clones. It doesn't own `SMART_CAMPUS`, so it can't drop or replace it.
- `snowflake_ci` only creates or drops databases whose names match `SMART_CAMPUS_CI_*`, and it validates names before connecting.
- The job runs only when the repository has the `SNOWFLAKE_ACCOUNT` variable, and never for pull requests from forks, which don't get secrets.

## Consequences
- A pull request is tested against the same data and engine as production. That's the standard approach on Snowflake, and it costs well under a credit a month at this project's size.
- The governance policies live in a separate database ([ADR 0012](0012-snowflake-governance.md)). Clones therefore share the real policies instead of copying them, and CI exercises the same policy attachment as production.
- The clone reflects production when the run starts. A pull request that also needs a schema change in RAW must apply it in the clone first. That case doesn't come up in this project, because RAW is written only by the loader.
- When the Snowflake trial ends, delete the `SNOWFLAKE_ACCOUNT` repository variable and the job is skipped instead of failing.
