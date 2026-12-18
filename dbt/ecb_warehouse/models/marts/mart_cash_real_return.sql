-- Grain: cash account (Q8). SYNTHETIC company data (seed cash_balances; ADR 0010) against real ECB data:
-- the newest euro-area HICP annual rate and the newest EUR STR (ADR 0012).
-- Real rate = deposit rate - HICP YoY. Real EUR per year = interest earned - purchasing power lost to inflation
-- = balance x (deposit rate - HICP) / 100; negative means the cash loses value in real terms.
with inflation as (
    select
        month_start as hicp_month,
        hicp_yoy_pct
    from {{ ref('fct_inflation_monthly') }}
    where hicp_yoy_pct is not null
    order by month_start desc
    limit 1
),

estr as (
    select
        full_date as estr_date,
        estr_pct
    from {{ ref('fct_estr_daily') }}
    order by full_date desc
    limit 1
),

accounts as (
    select
        c.account,
        c.balance_eur,
        c.deposit_rate_pct,
        i.hicp_month,
        i.hicp_yoy_pct,
        e.estr_date,
        e.estr_pct,
        cast(round(c.balance_eur * c.deposit_rate_pct / 100, 2) as numeric(18, 2)) as interest_eur_per_year,
        cast(round(c.balance_eur * i.hicp_yoy_pct / 100, 2) as numeric(18, 2)) as inflation_cost_eur_per_year,
        cast(round(c.balance_eur * e.estr_pct / 100, 2) as numeric(18, 2)) as interest_at_estr_eur_per_year
    from {{ ref('cash_balances') }} as c
    cross join inflation as i
    cross join estr as e
)

select
    account,
    balance_eur,
    deposit_rate_pct,
    hicp_month,
    hicp_yoy_pct,
    cast(deposit_rate_pct - hicp_yoy_pct as numeric(9, 4)) as real_rate_pct,
    interest_eur_per_year,
    inflation_cost_eur_per_year,
    cast(interest_eur_per_year - inflation_cost_eur_per_year as numeric(18, 2)) as real_return_eur_per_year,
    cast(greatest(inflation_cost_eur_per_year - interest_eur_per_year, 0) as numeric(18, 2))
        as real_eur_lost_per_year,
    estr_date,
    estr_pct,
    cast(interest_at_estr_eur_per_year - interest_eur_per_year as numeric(18, 2))
        as extra_interest_at_estr_eur_per_year,
    cast('synthetic' as text) as data_label
from accounts
