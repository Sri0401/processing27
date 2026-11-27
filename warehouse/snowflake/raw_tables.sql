-- Snowflake RAW layer: the same landing tables as db/init/002_raw_tables.sql.
-- Executed by `python -m smart_campus.load_snowflake` as the LOADER role.
-- Differences from Postgres:
--   * timestamptz -> TIMESTAMP_TZ, jsonb -> VARIANT, uuid / text -> VARCHAR
--   * primary keys are declared for documentation only: Snowflake does not enforce them,
--     so uniqueness is enforced by dbt tests instead (unique_combination on the readings).
--   * no indexes or hypertables: Snowflake prunes micro-partitions automatically; at this
--     size (4.4M rows) clustering keys would cost more than they save.

create table if not exists meter_reading (
    site_id      varchar       not null,
    building_id  varchar       not null,
    meter        varchar       not null,
    ts           timestamp_tz  not null,
    value        float         not null,
    unit         varchar       not null default 'kWh',
    source       varchar       not null,
    message_id   varchar,
    ingested_at  timestamp_tz  not null,
    primary key (building_id, meter, ts)
);

create table if not exists telemetry_reject (
    reject_id    number autoincrement,
    received_at  timestamp_tz  not null,
    reason       varchar       not null,
    payload      variant       not null
);

create table if not exists building_metadata (
    building_id              varchar primary key,
    site_id                  varchar not null,
    primary_space_usage      varchar,
    sub_primary_space_usage  varchar,
    sqm                      float,
    lat                      float,
    lng                      float,
    timezone                 varchar,
    year_built               integer,
    number_of_floors         integer,
    occupants                integer,
    has_electricity_meter    boolean,
    has_gas_meter            boolean,
    loaded_at                timestamp_tz not null
);

create table if not exists weather_hourly (
    site_id             varchar      not null,
    ts                  timestamp_tz not null,
    air_temperature     float,
    dew_temperature     float,
    cloud_coverage      float,
    precip_depth_1hr    float,
    sea_lvl_pressure    float,
    wind_speed          float,
    loaded_at           timestamp_tz not null,
    primary key (site_id, ts)
);

create table if not exists asset_register (
    asset_id              varchar primary key,
    building_id           varchar       not null,
    asset_class           varchar       not null,
    description           varchar,
    install_year          integer       not null,
    expected_life_years   integer       not null,
    replacement_cost_gbp  number(12, 2) not null,
    criticality           smallint      not null,
    loaded_at             timestamp_tz  not null
);

create table if not exists condition_survey (
    survey_id        varchar primary key,
    asset_id         varchar      not null,
    survey_date      date         not null,
    condition_grade  varchar(1)   not null,
    surveyor         varchar,
    notes            varchar,
    loaded_at        timestamp_tz not null
);

create table if not exists work_order (
    work_order_id      varchar primary key,
    asset_id           varchar,
    building_id        varchar       not null,
    raised_at          timestamp_tz  not null,
    completed_at       timestamp_tz,
    work_type          varchar       not null,
    priority           varchar       not null,
    category           varchar       not null,
    description        varchar,
    labour_cost_gbp    number(12, 2),
    material_cost_gbp  number(12, 2),
    contractor         varchar,
    status             varchar       not null,
    loaded_at          timestamp_tz  not null
);

create table if not exists accessibility_audit (
    audit_id              varchar primary key,
    building_id           varchar       not null,
    audit_date            date          not null,
    check_code            varchar       not null,
    check_name            varchar       not null,
    result                varchar       not null,
    severity              varchar       not null,
    remediation_cost_gbp  number(12, 2),
    loaded_at             timestamp_tz  not null
);
