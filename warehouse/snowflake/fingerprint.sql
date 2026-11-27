-- Portable fingerprint of the dbt marts: row counts plus a checksum measure per model.
-- Run it on Postgres and on Snowflake; the two outputs should match row for row.
--   Postgres:  make psql, then \i warehouse/snowflake/fingerprint.sql
--   Snowflake: paste into a Snowsight worksheet (database SMART_CAMPUS)
select 'int_meter_readings_flagged' as model, count(*) as row_count,
       round(sum(kwh)) as measure,
       sum(case when is_spike then 1 else 0 end) as flag_1,
       sum(case when is_stuck then 1 else 0 end) as flag_2
from intermediate.int_meter_readings_flagged
union all
select 'fct_energy_hourly', count(*), round(sum(cost_gbp_clean)),
       sum(case when is_occupied then 1 else 0 end), sum(case when is_term_time then 1 else 0 end)
from marts.fct_energy_hourly
union all
select 'fct_energy_daily', count(*), round(sum(kwh)),
       round(sum(heating_degree_days)), sum(flagged_readings)
from marts.fct_energy_daily
union all
select 'mart_building_energy_kpis', count(*), round(sum(cost_gbp)),
       count(eui_kwh_m2), round(sum(baseload_kw))
from marts.mart_building_energy_kpis
union all
select 'mart_out_of_hours_opportunity', count(*), round(sum(savings_gbp)),
       round(sum(savings_tco2e)), max(opportunity_rank)
from marts.mart_out_of_hours_opportunity
union all
select 'mart_energy_anomalies', count(*), round(sum(deviation_kwh)),
       sum(case when anomaly_type = 'spike' then 1 else 0 end), null
from marts.mart_energy_anomalies
union all
select 'mart_data_quality', count(*), sum(expected_readings),
       sum(spike_readings), sum(stuck_readings)
from marts.mart_data_quality
union all
select 'fct_work_orders', count(*), round(sum(total_cost_gbp)),
       sum(case when is_sla_met then 1 else 0 end), round(sum(hours_to_complete))
from marts.fct_work_orders
union all
select 'mart_maintenance_spend_monthly', count(*), round(sum(reactive_cost_gbp)),
       sum(sla_met), sum(sla_measured)
from marts.mart_maintenance_spend_monthly
union all
select 'mart_asset_condition', count(*), round(sum(backlog_cost_gbp)),
       sum(risk_score), sum(case when has_deteriorated then 1 else 0 end)
from marts.mart_asset_condition
union all
select 'mart_accessibility_compliance', count(*), round(sum(remediation_cost_gbp)),
       round(sum(compliance_pct) * 1000), sum(case when rag_status = 'Red' then 1 else 0 end)
from marts.mart_accessibility_compliance
union all
select 'mart_accessibility_gaps', count(*), round(sum(remediation_cost_gbp)),
       sum(severity_rank), null
from marts.mart_accessibility_gaps
union all
select 'mart_building_scorecard', count(*), round(sum(ooh_savings_gbp)),
       round(sum(backlog_cost_gbp)), round(sum(sla_compliance) * 1000)
from marts.mart_building_scorecard
union all
select 'dim_date', count(*), sum(case when is_weekend then 1 else 0 end),
       sum(case when is_term_time then 1 else 0 end), count(distinct day_name)
from marts.dim_date
order by 1;
