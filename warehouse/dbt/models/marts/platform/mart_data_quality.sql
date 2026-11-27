-- Grain: building x meter. Completeness and quality of telemetry - the "can we trust it?" view.
select
    f.building_id,
    b.building_name,
    f.meter,
    min(f.reading_ts)                                               as first_reading_ts,
    max(f.reading_ts)                                               as last_reading_ts,
    max(f.ingested_at)                                              as last_ingested_at,
    count(*)                                                        as readings,
    ({{ seconds_between('min(f.reading_ts)', 'max(f.reading_ts)') }} / 3600)::int + 1 as expected_readings,
    cast(count(*) as {{ dbt.type_numeric() }})
        / (({{ seconds_between('min(f.reading_ts)', 'max(f.reading_ts)') }} / 3600) + 1) as completeness,
    count(case when f.is_spike then 1 end)                          as spike_readings,
    count(case when f.is_stuck then 1 end)                          as stuck_readings,
    count(case when f.load_source = 'stream' then 1 end)            as streamed_readings
from {{ ref('int_meter_readings_flagged') }} f
join {{ ref('dim_building') }} b using (building_id)
group by f.building_id, b.building_name, f.meter
