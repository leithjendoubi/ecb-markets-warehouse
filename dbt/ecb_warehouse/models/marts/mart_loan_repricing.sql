-- Grain: loan (Q7). SYNTHETIC company data (seed loans; ADR 0010) priced off real ECB rates (ADR 0012).
-- All-in rate = benchmark + spread. The rate fixed at the last reset uses the benchmark on (or the last day
-- before) last_reset_date = next_reset_date - reset_frequency_months; the next reset is estimated at today's
-- benchmark. Interest is simple annual interest on the principal: principal x rate / 100.
with loans as (
    select
        loan_id,
        facility,
        principal_eur,
        benchmark,
        spread_bps,
        reset_frequency_months,
        next_reset_date,
        cast(next_reset_date - make_interval(months => reset_frequency_months) as date) as last_reset_date
    from {{ ref('loans') }}
),

benchmarks as (
    select
        'ESTR' as benchmark,
        full_date,
        estr_pct as rate_pct
    from {{ ref('fct_estr_daily') }}
    union all
    select
        'DFR' as benchmark,
        full_date,
        dfr_pct as rate_pct
    from {{ ref('fct_policy_rate_daily') }}
    where dfr_pct is not null
    union all
    select
        'MRO' as benchmark,
        full_date,
        mro_pct as rate_pct
    from {{ ref('fct_policy_rate_daily') }}
    where mro_pct is not null
),

priced as (
    select
        l.*,
        r.full_date as benchmark_date_at_reset,
        r.rate_pct as benchmark_at_reset_pct,
        n.full_date as benchmark_date_now,
        n.rate_pct as benchmark_now_pct
    from loans as l
    left join lateral (
        select
            b.full_date,
            b.rate_pct
        from benchmarks as b
        where b.benchmark = l.benchmark and b.full_date <= l.last_reset_date
        order by b.full_date desc
        limit 1
    ) as r on true
    left join lateral (
        select
            b.full_date,
            b.rate_pct
        from benchmarks as b
        where b.benchmark = l.benchmark
        order by b.full_date desc
        limit 1
    ) as n on true
),

rates as (
    select
        *,
        cast(benchmark_at_reset_pct + spread_bps / 100.0 as numeric(9, 4)) as all_in_at_reset_pct,
        cast(benchmark_now_pct + spread_bps / 100.0 as numeric(9, 4)) as all_in_now_pct
    from priced
),

interest as (
    select
        *,
        cast(round(principal_eur * all_in_at_reset_pct / 100, 2) as numeric(18, 2)) as annual_interest_at_reset_eur,
        cast(round(principal_eur * all_in_now_pct / 100, 2) as numeric(18, 2)) as annual_interest_now_eur
    from rates
)

select
    loan_id,
    facility,
    principal_eur,
    benchmark,
    spread_bps,
    reset_frequency_months,
    last_reset_date,
    next_reset_date,
    next_reset_date - benchmark_date_now as days_to_next_reset,
    benchmark_date_at_reset,
    benchmark_at_reset_pct,
    all_in_at_reset_pct,
    benchmark_date_now,
    benchmark_now_pct,
    all_in_now_pct,
    cast(all_in_now_pct - all_in_at_reset_pct as numeric(9, 4)) as rate_change_pp,
    annual_interest_at_reset_eur,
    annual_interest_now_eur,
    cast(annual_interest_now_eur - annual_interest_at_reset_eur as numeric(18, 2)) as annual_interest_change_eur,
    cast('synthetic' as text) as data_label
from interest
