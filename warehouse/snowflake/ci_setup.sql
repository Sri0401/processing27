-- One-time setup for CI on ephemeral zero-copy clones (ADR 0011).
-- Run in a Snowsight worksheet as ACCOUNTADMIN, after pasting the CI public key into the last
-- statement. Safe to re-run.
--
-- Each CI run clones SMART_CAMPUS (seconds, no extra storage until data changes), runs
-- `dbt build` against the clone, and drops it. CI_RUNNER owns the clones and nothing else:
-- it can read production to clone it, but it never writes to SMART_CAMPUS.

use role accountadmin;

create role if not exists ci_runner;
grant role ci_runner to role sysadmin;

-- Cloning needs USAGE on the database and schemas and SELECT on the tables. TRANSFORMER
-- has those on every dbt schema and on RAW, plus APPLY on the governance policy and tag.
-- LOADER owns the RAW tables.
grant role transformer to role ci_runner;
grant role loader to role ci_runner;
grant create database on account to role ci_runner;

-- A separate service user, so the CI key can be revoked without touching the main one.
create user if not exists svc_smart_campus_ci
    type = service
    default_role = ci_runner
    default_warehouse = transform_wh
    comment = 'GitHub Actions: dbt build on ephemeral clones of SMART_CAMPUS';
grant role ci_runner to user svc_smart_campus_ci;

-- Paste the public key that `keygen` printed for .snowflake/ci_rsa_key.p8 (one line) here:
alter user svc_smart_campus_ci set rsa_public_key = 'PASTE_CI_PUBLIC_KEY_HERE';
