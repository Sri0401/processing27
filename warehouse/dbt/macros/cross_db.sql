{#-
  Cross-database helpers: the models run unchanged on PostgreSQL and Snowflake.
  Each macro dispatches to <adapter>__<name>; the Postgres versions emit exactly the SQL the
  models used before the Snowflake port, so the Postgres build is unchanged.
-#}

{#- Wall-clock time in the campus time zone (Europe/London), as a zone-less timestamp. -#}
{% macro to_local_ts(ts) -%}
    {{ return(adapter.dispatch('to_local_ts')(ts)) }}
{%- endmacro %}
{% macro default__to_local_ts(ts) -%}
    ({{ ts }} at time zone 'Europe/London')
{%- endmacro %}
{% macro snowflake__to_local_ts(ts) -%}
    convert_timezone('Europe/London', {{ ts }})::timestamp_ntz
{%- endmacro %}

{#- Seconds elapsed from start_ts to end_ts, fractional where the database allows. -#}
{% macro seconds_between(start_ts, end_ts) -%}
    {{ return(adapter.dispatch('seconds_between')(start_ts, end_ts)) }}
{%- endmacro %}
{% macro default__seconds_between(start_ts, end_ts) -%}
    extract(epoch from {{ end_ts }} - {{ start_ts }})
{%- endmacro %}
{% macro snowflake__seconds_between(start_ts, end_ts) -%}
    (datediff('millisecond', {{ start_ts }}, {{ end_ts }}) / 1000.0)
{%- endmacro %}

{#- ISO day of week: Monday = 1 .. Sunday = 7. -#}
{% macro iso_day_of_week(ts) -%}
    {{ return(adapter.dispatch('iso_day_of_week')(ts)) }}
{%- endmacro %}
{% macro default__iso_day_of_week(ts) -%}
    extract(isodow from {{ ts }})
{%- endmacro %}
{% macro snowflake__iso_day_of_week(ts) -%}
    dayofweekiso({{ ts }})
{%- endmacro %}

{#- Three-letter day name: Mon, Tue, ... -#}
{% macro day_name_short(d) -%}
    {{ return(adapter.dispatch('day_name_short')(d)) }}
{%- endmacro %}
{% macro default__day_name_short(d) -%}
    to_char({{ d }}, 'Dy')
{%- endmacro %}
{% macro snowflake__day_name_short(d) -%}
    dayname({{ d }})
{%- endmacro %}

{#- One row per calendar day, start_date to end_date inclusive, in a column `date_day`. -#}
{% macro calendar_days(start_date, end_date) -%}
    {{ return(adapter.dispatch('calendar_days')(start_date, end_date)) }}
{%- endmacro %}
{% macro default__calendar_days(start_date, end_date) -%}
    select d::date as date_day
    from generate_series('{{ start_date }}'::date, '{{ end_date }}'::date, interval '1 day') d
{%- endmacro %}
{% macro snowflake__calendar_days(start_date, end_date) -%}
    {%- set start = modules.datetime.date.fromisoformat(start_date) -%}
    {%- set days = (modules.datetime.date.fromisoformat(end_date) - start).days + 1 -%}
    {#- seq4() can skip values; row_number() over it is gap-free. -#}
    select dateadd(day, row_number() over (order by seq4()) - 1, '{{ start_date }}'::date) as date_day
    from table(generator(rowcount => {{ days }}))
{%- endmacro %}

{#-
  Window over the same meter's readings from `from_hours` to `to_hours` before the current
  reading. A RANGE frame (not ROWS), so the statistics stay correct across telemetry gaps.
  Snowflake gets a numeric RANGE over epoch hours: same frame, no interval offsets needed.
-#}
{% macro trailing_hours_window(partition_by, order_ts, from_hours, to_hours) -%}
    {{ return(adapter.dispatch('trailing_hours_window')(partition_by, order_ts, from_hours, to_hours)) }}
{%- endmacro %}
{% macro default__trailing_hours_window(partition_by, order_ts, from_hours, to_hours) -%}
    partition by {{ partition_by }} order by {{ order_ts }}
    range between interval '{{ from_hours }} hours' preceding and interval '{{ to_hours }} hour' preceding
{%- endmacro %}
{% macro snowflake__trailing_hours_window(partition_by, order_ts, from_hours, to_hours) -%}
    partition by {{ partition_by }} order by date_part(epoch_second, {{ order_ts }}) / 3600
    range between {{ from_hours }} preceding and {{ to_hours }} preceding
{%- endmacro %}

{#- A top-level text field of a JSON document column (jsonb / VARIANT). -#}
{% macro json_text(column, key) -%}
    {{ return(adapter.dispatch('json_text')(column, key)) }}
{%- endmacro %}
{% macro default__json_text(column, key) -%}
    {{ column }} ->> '{{ key }}'
{%- endmacro %}
{% macro snowflake__json_text(column, key) -%}
    {{ column }}:{{ key }}::varchar
{%- endmacro %}
