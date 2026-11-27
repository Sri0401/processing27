{#-
  Grain: one row per building - latest audit outcome.
  compliance_pct = (passes + 0.5 x partials) / applicable checks.
  RAG: Red if any high-severity check fails or compliance < 60%; Amber < 90%; else Green.
-#}
with checks as (
    select * from {{ ref('stg_accessibility_checks') }}
)

select
    c.building_id,
    b.building_name,
    b.space_usage,
    b.age_band,
    max(c.audit_date)                                                           as audit_date,
    count(case when c.is_applicable then 1 end)                                 as applicable_checks,
    count(case when c.result = 'pass' then 1 end)                               as passed,
    count(case when c.result = 'partial' then 1 end)                            as partial,
    count(case when c.result = 'fail' then 1 end)                               as failed,
    count(case when c.result = 'fail' and c.severity = 'high' then 1 end)       as high_severity_fails,
    avg(case when c.is_applicable then c.compliance_score end)                  as compliance_pct,
    sum(c.remediation_cost_gbp)                                                 as remediation_cost_gbp,
    case
        when count(case when c.result = 'fail' and c.severity = 'high' then 1 end) > 0
          or avg(case when c.is_applicable then c.compliance_score end) < 0.6 then 'Red'
        when avg(case when c.is_applicable then c.compliance_score end) < 0.9 then 'Amber'
        else 'Green'
    end                                                                         as rag_status
from checks c
join {{ ref('dim_building') }} b using (building_id)
group by c.building_id, b.building_name, b.space_usage, b.age_band
