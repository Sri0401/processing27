# Snowflake port

The same dbt project (`warehouse/dbt`) builds on **Snowflake** as well as PostgreSQL. The models were not forked: the few Postgres-only constructs now go through cross-database macros ([`macros/cross_db.sql`](../dbt/macros/cross_db.sql)), and `dbt build --target snowflake` builds the same 23 models and runs the same 60 tests. [ADR 0010](../../docs/adr/0010-snowflake-port.md) explains the choices.

| Postgres | Snowflake | Where |
|---|---|---|
| `ts at time zone 'Europe/London'` | `convert_timezone('Europe/London', ts)::timestamp_ntz` | `to_local_ts` |
| `extract(epoch from b - a)` | `datediff('millisecond', a, b) / 1000.0` | `seconds_between` |
| `RANGE BETWEEN interval '168 hours' PRECEDING ...` | numeric `RANGE` over epoch hours | `trailing_hours_window` |
| `generate_series(date, date, interval '1 day')` | `generator(rowcount => n)` + `row_number()` | `calendar_days` |
| `extract(isodow ...)`, `to_char(d, 'Dy')` | `dayofweekiso`, `dayname` | `iso_day_of_week`, `day_name_short` |
| `payload ->> 'key'` (jsonb) | `payload:key::varchar` (VARIANT) | `json_text` |
| `bool_or` | `boolor_agg` | dbt built-in `dbt.bool_or` |
| `count(*) filter (where ...)` | not supported | rewritten as portable `count(case when ... then 1 end)` |
| named `WINDOW` clause | not supported | windows written inline |
| `greatest(NULL, x)` = `x` | `greatest(NULL, x)` = `NULL` | made explicit with `coalesce` |

On Postgres, every macro emits the SQL the models used before the port. A full-refresh build on Postgres gives the same [fingerprint](fingerprint.sql) as before.

**Live run (2026-11-26, trial account, X-Small):** the loader wrote all 7 RAW tables, including 4,389,729 meter readings in 13 s, and `dbt build --target snowflake` finished `PASS=89 WARN=0 ERROR=0` in 29 s.

## Run it (about 30 minutes, free trial)

**1. Create a trial account** at <https://signup.snowflake.com>. The trial is free for 30 days and includes $400 of credit. It doesn't need a credit card. Choose **Enterprise**, **AWS** and **Europe (London)**. When the trial ends, the account is suspended rather than billed.

**2. Make a key pair for the service user.** This uses the Snowflake Python environment, from the repo root in PowerShell:

```powershell
python -m venv .venv-snowflake
.\.venv-snowflake\Scripts\Activate.ps1
pip install -r requirements-snowflake.txt
$env:PYTHONPATH = "src"
python -m smart_campus.load_snowflake keygen
```

This writes `.snowflake/rsa_key.p8`, which is gitignored, and prints the public key.

**3. Set up the account.** Open [`setup.sql`](setup.sql) in a Snowsight worksheet. Paste the public key into the last statement, then **Run All**. It creates:
- an X-Small warehouse that suspends after 60 seconds idle
- a 20-credit resource monitor that suspends the warehouse if it is reached
- the database, schemas and LOADER / TRANSFORMER / REPORTER roles
- the `SVC_SMART_CAMPUS` service user

**4. Load and build.** Your account identifier is in Snowsight under *your name → Account → View account details* (`orgname-accountname`).

```powershell
$env:SNOWFLAKE_ACCOUNT = "<orgname>-<accountname>"   # e.g. from: select current_organization_name() || '-' || current_account_name();
$env:SNOWFLAKE_PRIVATE_KEY_PATH = "$PWD\.snowflake\rsa_key.p8"   # dbt needs this; the loader defaults to it
python -m smart_campus.load_snowflake load      # ~4.4M readings + reference + estates data
```

The loader reads the Parquet files that `make extract` and `make synthetic` already wrote to `data/`.

Then open [`governance.sql`](governance.sql) in Snowsight and **Run All** (see [Governance](#governance) below). Then build:

```powershell
cd warehouse/dbt
dbt build --target snowflake
dbt docs generate --target snowflake            # optional: lineage + data dictionary
```

To build without the governance objects, use `dbt build --target snowflake --vars '{snowflake_governance: false}'`.

**5. Check it matches Postgres.** Run [`fingerprint.sql`](fingerprint.sql) in Snowsight and locally (`make psql`, then `\i warehouse/snowflake/fingerprint.sql`). These rows should agree:
- the 2016 energy KPIs, out-of-hours opportunity and building scorecard (£221,928/yr, 1,111 tCO₂e/yr)
- every estates mart
- `dim_date`

The telemetry row counts will differ by about 55k rows. Snowflake loads every reading from the Parquet files in one batch. Locally, H2 2017 arrived through the MQTT stream, which drops and rejects some readings on purpose.

## Governance

[`governance.sql`](governance.sql) adds building-level row access and masking of commercially sensitive fields ([ADR 0012](../../docs/adr/0012-snowflake-governance.md)). The policies are owned by a `GOVERNOR` role in a separate `SMART_CAMPUS_GOVERNANCE` database. dbt attaches them after every build, from metadata in the model YAML ([`macros/governance.sql`](../dbt/macros/governance.sql)).

| Role | Buildings | `fct_work_orders` contractor and per-job costs |
|---|---|---|
| `REPORTER` | all 147 | masked (`***` / NULL) |
| `EDUCATION_ESTATES` | 83 Education buildings | masked |
| `FINANCE_ANALYST` | all 147 (through REPORTER) | visible |
| `TRANSFORMER` (dbt) | all | visible |

- **Rows:** every mart is filtered by `building_id` unless its YAML opts out (`dim_date`, `mart_telemetry_rejects`). Who sees which buildings is data, in `SMART_CAMPUS_GOVERNANCE.POLICIES.BUILDING_ACCESS`.
- **Columns:** a column marked `meta: {sensitivity: commercial}` gets the `SENSITIVITY` tag. The tag carries the masking policies, so nothing else has to be attached.
- **Check it:** after `dbt build`, run the queries at the end of `governance.sql`. Start with `use secondary roles none;`, because Snowsight enables all secondary roles and they count as being in the session.

## CI on zero-copy clones

With the repository set up as below, every push and pull request clones `SMART_CAMPUS` in seconds, runs the full `dbt build` against the clone, and drops it ([ADR 0011](../../docs/adr/0011-snowflake-ci-clones.md), job `dbt-snowflake-clone` in [`ci.yml`](../../.github/workflows/ci.yml)). Changes are tested on all 4.4M readings without touching production.

1. Make a second key pair, for the CI user:
   ```powershell
   $env:SNOWFLAKE_PRIVATE_KEY_PATH = "$PWD\.snowflake\ci_rsa_key.p8"
   python -m smart_campus.load_snowflake keygen
   ```
2. Paste the printed public key into [`ci_setup.sql`](ci_setup.sql) and **Run All** in Snowsight. It creates the `CI_RUNNER` role and the `SVC_SMART_CAMPUS_CI` user.
3. Add the account and key to GitHub. The key is a secret, and the account identifier is a plain variable:
   ```powershell
   gh variable set SNOWFLAKE_ACCOUNT --body "<orgname>-<accountname>"
   Get-Content .snowflake\ci_rsa_key.p8 -Raw | gh secret set SNOWFLAKE_CI_PRIVATE_KEY
   ```
4. Set `SNOWFLAKE_PRIVATE_KEY_PATH` back to `.snowflake\rsa_key.p8` before you use the loader or dbt locally again.

To try it locally: `python -m smart_campus.snowflake_ci clone SMART_CAMPUS_CI_LOCAL` with the CI key, then `dbt build` with `SNOWFLAKE_USER=SVC_SMART_CAMPUS_CI`, `SNOWFLAKE_ROLE=CI_RUNNER` and `SNOWFLAKE_DATABASE=SMART_CAMPUS_CI_LOCAL`, then `drop SMART_CAMPUS_CI_LOCAL`. When the trial ends, run `gh variable delete SNOWFLAKE_ACCOUNT` and the job is skipped.

## Cost

An X-Small warehouse uses 1 credit per hour, billed per second after the first minute. The load plus a full `dbt build` should take a few minutes, well under 1 credit. Storage for this project is under 1 GB. The resource monitor in `setup.sql` is a backstop. To remove everything:

```sql
use role accountadmin;
drop database smart_campus; drop database smart_campus_governance; drop warehouse transform_wh;
drop user svc_smart_campus; drop user svc_smart_campus_ci;
drop resource monitor smart_campus_monitor;
drop role loader; drop role transformer; drop role reporter; drop role ci_runner;
drop role governor; drop role education_estates; drop role finance_analyst;
```
