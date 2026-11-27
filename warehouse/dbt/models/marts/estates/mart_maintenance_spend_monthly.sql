-- Grain: building x month x asset class. Reactive vs planned split drives the maintenance strategy KPI.
select
    w.building_id,
    w.building_name,
    w.space_usage,
    w.raised_month                                                      as month_start,
    w.asset_class,
    count(*)                                                            as work_orders,
    count(case when w.work_type = 'reactive' then 1 end)                as reactive_work_orders,
    sum(w.total_cost_gbp)                                               as total_cost_gbp,
    coalesce(sum(case when w.work_type = 'reactive' then w.total_cost_gbp end), 0) as reactive_cost_gbp,
    coalesce(sum(case when w.work_type = 'planned' then w.total_cost_gbp end), 0)  as planned_cost_gbp,
    count(case when w.is_sla_met then 1 end)                            as sla_met,
    count(case when w.is_sla_met is not null then 1 end)                as sla_measured,
    sum(w.total_cost_gbp) / nullif(max(b.floor_area_m2), 0)            as cost_gbp_per_m2
from {{ ref('fct_work_orders') }} w
join {{ ref('dim_building') }} b using (building_id)
group by 1, 2, 3, 4, 5
