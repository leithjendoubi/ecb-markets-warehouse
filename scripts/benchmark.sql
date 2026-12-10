-- Run-time statistics, computed only from ops.pipeline_runs (project rule: no invented numbers).
-- Logic lives in dbt model mart_pipeline_run_stats (5 most recent fully successful incremental DAG runs,
-- DAG start -> end of source freshness; full loads and backfills excluded). Run `make dbt-build` first.
select
    runs_measured,
    median_run_seconds,
    min_run_seconds,
    max_run_seconds,
    first_run_started_at,
    last_run_started_at
from marts.mart_pipeline_run_stats;
