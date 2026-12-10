-- One row: run time of the 5 most recent fully successful incremental DAG runs (dataset = 'all' rows written
-- by the DAG's last task). Runs that contained a full load or a backfill are excluded. Thin mart so the public
-- page (marts-only user) can show the figure; scripts/benchmark.sql selects from it.
with dag_runs as (
    select
        r.load_id as dag_run_id,
        r.started_at,
        r.duration_seconds
    from {{ ref('stg_ops__pipeline_runs') }} as r
    where
        r.dataset = 'all'
        and r.status = 'success'
        and not exists (
            select 1
            from {{ ref('stg_ops__pipeline_runs') }} as d
            where d.dag_run_id = r.load_id and d.mode in ('full', 'backfill')
        )
),

last_five as (
    select
        dag_run_id,
        started_at,
        duration_seconds
    from dag_runs
    order by started_at desc
    limit 5
)

select
    count(*) as runs_measured,
    round(cast(percentile_cont(0.5) within group (order by duration_seconds) as numeric), 1) as median_run_seconds,
    round(cast(min(duration_seconds) as numeric), 1) as min_run_seconds,
    round(cast(max(duration_seconds) as numeric), 1) as max_run_seconds,
    min(started_at) as first_run_started_at,
    max(started_at) as last_run_started_at
from last_five
