-- One-time Snowflake account setup for the Smart Campus warehouse.
-- Run in a Snowsight worksheet as ACCOUNTADMIN (Projects -> Worksheets -> + -> SQL Worksheet),
-- after pasting your public key into the last statement. Safe to re-run.
--
-- It mirrors the least-privilege layout of the Postgres warehouse (db/init/001_roles_schemas.sh):
--   LOADER       writes the RAW landing tables          (Postgres: ingest_writer)
--   TRANSFORMER  reads RAW, owns the dbt schemas         (Postgres: transformer)
--   REPORTER     reads MARTS only                        (Postgres: bi_reader)
-- and adds a credit cap so a forgotten warehouse cannot use up the trial credit.

use role accountadmin;

-- ---------------------------------------------------------------------------- compute + cost guardrail
create warehouse if not exists transform_wh
    warehouse_size = xsmall
    auto_suspend = 60            -- seconds idle before it stops billing
    auto_resume = true
    initially_suspended = true;

create resource monitor if not exists smart_campus_monitor
    with credit_quota = 20       -- ~1/20th of the trial credit; this project needs well under 5
    frequency = monthly
    start_timestamp = immediately
    triggers on 80 percent do notify
             on 100 percent do suspend;

alter warehouse transform_wh set resource_monitor = smart_campus_monitor;

-- ---------------------------------------------------------------------------- storage
create database if not exists smart_campus;
create schema if not exists smart_campus.raw;
create schema if not exists smart_campus.staging;
create schema if not exists smart_campus.intermediate;
create schema if not exists smart_campus.marts;
create schema if not exists smart_campus.seeds;

-- ---------------------------------------------------------------------------- roles
create role if not exists loader;
create role if not exists transformer;
create role if not exists reporter;
grant role loader to role sysadmin;
grant role transformer to role sysadmin;
grant role reporter to role sysadmin;

grant usage on warehouse transform_wh to role loader;
grant usage on warehouse transform_wh to role transformer;
grant usage on warehouse transform_wh to role reporter;
grant usage on database smart_campus to role loader;
grant usage on database smart_campus to role transformer;
grant usage on database smart_campus to role reporter;

-- LOADER: creates and refreshes the RAW tables (and the temporary stage write_pandas uses).
grant usage, create table, create stage on schema smart_campus.raw to role loader;

-- TRANSFORMER: read RAW, build everything else.
grant usage on schema smart_campus.raw to role transformer;
grant select on all tables in schema smart_campus.raw to role transformer;
grant select on future tables in schema smart_campus.raw to role transformer;
grant ownership on schema smart_campus.staging to role transformer copy current grants;
grant ownership on schema smart_campus.intermediate to role transformer copy current grants;
grant ownership on schema smart_campus.marts to role transformer copy current grants;
grant ownership on schema smart_campus.seeds to role transformer copy current grants;

-- REPORTER: read the marts only.
grant usage on schema smart_campus.marts to role reporter;
grant select on future tables in schema smart_campus.marts to role reporter;
grant select on future views in schema smart_campus.marts to role reporter;

-- ---------------------------------------------------------------------------- service user (key-pair auth)
-- Password sign-in is being phased out for programmatic users; a SERVICE user with an RSA key
-- is the supported pattern for tools like dbt. See warehouse/snowflake/README.md for the key.
create user if not exists svc_smart_campus
    type = service
    default_role = transformer
    default_warehouse = transform_wh
    comment = 'dbt + batch loader for the Smart Campus project';
grant role loader to user svc_smart_campus;
grant role transformer to user svc_smart_campus;

-- Paste the public key that `keygen` printed (one line, no BEGIN/END lines) here:
alter user svc_smart_campus set rsa_public_key = 'PASTE_PUBLIC_KEY_HERE';
