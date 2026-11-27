-- Data governance for the Smart Campus marts: row access by building, tag-based masking of
-- commercially sensitive work-order fields, and a separate role that owns the policies.
-- Run in a Snowsight worksheet as ACCOUNTADMIN, after setup.sql and the first load
-- (the building list comes from RAW). Then run `dbt build --target snowflake` again:
-- dbt attaches the policy and tags declared in models/marts/_marts.yml to every rebuilt table.
-- Needs Enterprise edition (the trial is Enterprise if you chose it at sign-up). ADR 0012.
--
--   GOVERNOR           owns the policies, tags and access list; engineers can apply them, not change them
--   EDUCATION_ESTATES  an estates manager for teaching buildings: Education buildings only, costs masked
--   FINANCE_ANALYST    every building (via REPORTER), work-order costs and contractors unmasked
--   REPORTER           every building, work-order costs and contractors masked
--   TRANSFORMER        dbt: sees everything, so models and tests are never filtered

use role accountadmin;

-- ---------------------------------------------------------------------------- roles
create role if not exists governor;
create role if not exists education_estates;
create role if not exists finance_analyst;
grant role governor to role sysadmin;
grant role education_estates to role sysadmin;
grant role finance_analyst to role sysadmin;
grant role reporter to role finance_analyst;

-- Policies are created centrally and applied anywhere (Snowflake's centralised model).
grant apply masking policy on account to role governor;
grant apply row access policy on account to role governor;
grant apply tag on account to role governor;
grant usage on warehouse transform_wh to role governor;

-- EDUCATION_ESTATES reads the marts directly. It is not granted REPORTER: REPORTER's
-- access-list entry would give it every building.
grant usage on warehouse transform_wh to role education_estates;
grant usage on database smart_campus to role education_estates;
grant usage on schema smart_campus.marts to role education_estates;
grant select on all tables in schema smart_campus.marts to role education_estates;
grant select on future tables in schema smart_campus.marts to role education_estates;
grant select on all tables in schema smart_campus.marts to role reporter;

-- ---------------------------------------------------------------------------- governance database
-- Kept outside SMART_CAMPUS, so CI clones of the warehouse share these policies instead of copying them.
create database if not exists smart_campus_governance;
create schema if not exists smart_campus_governance.policies;
grant ownership on schema smart_campus_governance.policies to role governor copy current grants;
grant ownership on database smart_campus_governance to role governor copy current grants;

-- The governor curates the access list from the building register.
grant usage on database smart_campus to role governor;
grant usage on schema smart_campus.raw to role governor;
grant select on table smart_campus.raw.building_metadata to role governor;

-- ---------------------------------------------------------------------------- objects (as GOVERNOR)
use role governor;
use warehouse transform_wh;
use schema smart_campus_governance.policies;

-- Which role may see which building. '*' means every building.
create table if not exists building_access (
    role_name    varchar not null,
    building_id  varchar not null,
    reason       varchar
);

insert overwrite into building_access
    select 'REPORTER', '*', 'estate-wide reporting'
    union all
    select 'EDUCATION_ESTATES', building_id, 'teaching estate'
    from smart_campus.raw.building_metadata
    where primary_space_usage = 'Education';

-- Rows: TRANSFORMER (dbt, and CI through CI_RUNNER) sees everything; anyone else needs an
-- entry in building_access for a role in their session.
-- To change the body later, use ALTER ROW ACCESS POLICY ... SET BODY (it is attached to tables).
create row access policy if not exists building_rows
    as (b_id varchar) returns boolean ->
        is_role_in_session('TRANSFORMER')
        or exists (
            select 1
            from smart_campus_governance.policies.building_access a
            where is_role_in_session(a.role_name)
              and (a.building_id = '*' or a.building_id = b_id)
        )
    comment = 'Building-level row access for the marts (ADR 0012)';

-- Columns: classified with a tag in dbt; the tag carries the masking policies, so any column
-- tagged 'commercial' is masked by type without a policy being attached to it directly.
create tag if not exists sensitivity
    allowed_values 'commercial'
    comment = 'commercial: per-job prices and contractor identities (masked outside finance)';

create masking policy if not exists mask_commercial_float
    as (v float) returns float ->
        case when is_role_in_session('FINANCE_ANALYST') or is_role_in_session('TRANSFORMER') then v end;

create masking policy if not exists mask_commercial_number
    as (v number) returns number ->
        case when is_role_in_session('FINANCE_ANALYST') or is_role_in_session('TRANSFORMER') then v end;

create masking policy if not exists mask_commercial_string
    as (v varchar) returns varchar ->
        case when is_role_in_session('FINANCE_ANALYST') or is_role_in_session('TRANSFORMER') then v
             else '***' end;

-- dbt (TRANSFORMER) may attach the policy and the tag, but not alter them.
grant usage on database smart_campus_governance to role transformer;
grant usage on schema smart_campus_governance.policies to role transformer;
grant apply on row access policy building_rows to role transformer;
grant apply on tag sensitivity to role transformer;

-- Last, because it fails if the tag already has policies: on a re-run, an error here is expected.
alter tag sensitivity set
    masking policy mask_commercial_float,
    masking policy mask_commercial_number,
    masking policy mask_commercial_string;

-- ---------------------------------------------------------------------------- check it (after dbt build)
-- Snowsight turns on all secondary roles, and any of them counts in IS_ROLE_IN_SESSION, so
-- switch them off to see what one role sees:
--
--   use secondary roles none;
--   use role education_estates;
--   select count(*) from smart_campus.marts.dim_building;                          -- 83 (Education only)
--   select contractor, total_cost_gbp from smart_campus.marts.fct_work_orders limit 5;  -- ***, NULL
--   use role reporter;
--   select count(*) from smart_campus.marts.dim_building;                          -- 147
--   use role finance_analyst;
--   select contractor, total_cost_gbp from smart_campus.marts.fct_work_orders limit 5;  -- real values
--   use role accountadmin;
--   use secondary roles all;
