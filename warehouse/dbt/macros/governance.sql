{#-
    Governance declared next to the docs, in the model YAML, and applied after each build (ADR 0012).
    Runs as a post-hook on every mart (dbt_project.yml). dbt recreates tables on each run, which
    drops their policies and tags, so they are attached again every time.

      config: {meta: {row_access: building_id}}   -> row access policy BUILDING_ROWS on that column
      columns: [{name: x, meta: {sensitivity: commercial}}]   -> tag SENSITIVITY = 'commercial',
                                                   which masks the column through the tag's policies

    The policies and tag live in var('governance_schema') (warehouse/snowflake/governance.sql).
    PostgreSQL has no equivalent here; its access control is schema-level (ADR 0005), so the
    default implementation does nothing and the hook is skipped.
-#}
{% macro apply_governance() %}
    {{ return(adapter.dispatch('apply_governance', 'smart_campus')()) }}
{% endmacro %}

{% macro default__apply_governance() %}{% endmacro %}

{% macro snowflake__apply_governance() %}
    {%- if execute and var('snowflake_governance') -%}
        {%- set gov = var('governance_schema') -%}
        {%- set row_access_column = (config.get('meta') or {}).get('row_access') -%}
        {%- if row_access_column -%}
            {%- do run_query('alter table ' ~ this ~ ' add row access policy ' ~ gov ~ '.building_rows on (' ~ row_access_column ~ ')') -%}
        {%- endif -%}
        {%- for column_name, column in model.columns.items() -%}
            {%- set sensitivity = (column.meta or {}).get('sensitivity') -%}
            {%- if sensitivity -%}
                {%- do run_query('alter table ' ~ this ~ ' modify column ' ~ column_name ~ ' set tag ' ~ gov ~ ".sensitivity = '" ~ sensitivity ~ "'") -%}
            {%- endif -%}
        {%- endfor -%}
    {%- endif -%}
{% endmacro %}
