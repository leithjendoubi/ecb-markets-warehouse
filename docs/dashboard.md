# Metabase dashboard: "ECB Markets Monitor"

One local Metabase dashboard answering the four business questions Q1-Q4, labelled to the same standard as
the public page. Every card is a native SQL question on the `marts` schema, run by the read-only
user `WAREHOUSE_RO_USER` (it cannot read `raw`, `staging` or `ops`). The public static page
(`docs/site/index.html`, `make site`) shows the same figures; its queries live in `scripts/build_site.py`.

This file is the **single source** of the Metabase dashboard: `scripts/metabase_setup.py` (`make dashboard`)
reads every `###` card below (title = heading, settings = the JSON in the `card:` comment, query = the SQL block)
and every `text:` comment (section headings), then creates or updates the questions and the dashboard through
the Metabase API. Settings keys: `display`, `x`, `y`, layout `row` / `col` / `w` / `h` (24-column grid),
`columns` (column name -> display title, or `{title, decimals, suffix, prefix}`), `colors` (series colours).
Q-codes below are documentation only; they never appear on the dashboard.

Reading guide: FX rates are foreign currency per 1 EUR, so a positive change means the euro strengthened.
Rates are averaged or compared, never summed. Screenshot: `docs/img/dashboard.png` (`make dashboard-screenshot`).

## Headline figures

### Euro in US dollars (USD per €)
<!-- card: {"display": "scalar", "row": 0, "col": 0, "w": 6, "h": 3,
     "columns": {"rate_per_eur": {"title": "USD per €", "decimals": 4}}} -->
```sql
select rate_per_eur
from marts.fct_fx_rate_daily
where currency_code = 'USD'
order by full_date desc
limit 1
```

### ECB deposit rate (%)
<!-- card: {"display": "scalar", "row": 0, "col": 6, "w": 6, "h": 3,
     "columns": {"dfr_pct": {"title": "Deposit rate", "decimals": 2, "suffix": " %"}}} -->
```sql
select dfr_pct
from marts.fct_policy_rate_daily
order by full_date desc
limit 1
```

### Euro short-term rate, €STR (%)
<!-- card: {"display": "scalar", "row": 0, "col": 12, "w": 6, "h": 3,
     "columns": {"estr_pct": {"title": "€STR", "decimals": 3, "suffix": " %"}}} -->
```sql
select estr_pct
from marts.fct_estr_daily
order by full_date desc
limit 1
```

### Euro-area inflation (%)
<!-- card: {"display": "scalar", "row": 0, "col": 18, "w": 6, "h": 3,
     "columns": {"hicp_yoy_pct": {"title": "Inflation", "decimals": 1, "suffix": " %"}}} -->
```sql
select hicp_yoy_pct
from marts.fct_inflation_monthly
order by month_start desc
limit 1
```

## Q1: How have major currencies moved vs the euro, and how volatile are they?

<!-- text: {"text": "## Currencies\nPositive changes mean one euro buys more of that currency.", "row": 3, "col": 0, "w": 24, "h": 2} -->

### How the euro moved this year (%)
<!-- card: {"display": "row", "x": "currency", "y": ["ytd_change_pct"], "row": 5, "col": 0, "w": 10, "h": 8,
     "columns": {"currency": "Currency", "ytd_change_pct": {"title": "Year to date", "decimals": 1, "suffix": " %"}},
     "colors": {"ytd_change_pct": "#1E3A8A"}} -->
```sql
select
    currency_name || ' (' || currency_code || ')' as currency,
    ytd_change_pct
from marts.mart_fx_performance
where month_start = (select max(m.month_start) from marts.mart_fx_performance as m)
order by ytd_change_pct desc
```

### Euro against major currencies, last 2 years (rebased to 100)
<!-- card: {"display": "line", "x": "full_date", "y": ["usd", "gbp", "chf", "jpy"], "row": 5, "col": 10, "w": 14, "h": 8,
     "columns": {"full_date": "Date", "usd": {"title": "US dollar", "decimals": 1}, "gbp": {"title": "Pound sterling", "decimals": 1},
                 "chf": {"title": "Swiss franc", "decimals": 1}, "jpy": {"title": "Japanese yen", "decimals": 1}},
     "colors": {"usd": "#1E3A8A", "gbp": "#C99A2E", "chf": "#0F766E", "jpy": "#64748B"}} -->
```sql
-- Each currency divided by its first rate in the window, times 100.
with window_rates as (
    select
        full_date,
        currency_code,
        rate_per_eur,
        first_value(rate_per_eur) over (partition by currency_code order by full_date) as base_rate
    from marts.fct_fx_rate_daily
    where
        currency_code in ('USD', 'GBP', 'CHF', 'JPY')
        and full_date > (select max(f.full_date) - interval '2 years' from marts.fct_fx_rate_daily as f)
)

select
    full_date,
    round(max(rate_per_eur / base_rate * 100) filter (where currency_code = 'USD'), 2) as usd,
    round(max(rate_per_eur / base_rate * 100) filter (where currency_code = 'GBP'), 2) as gbp,
    round(max(rate_per_eur / base_rate * 100) filter (where currency_code = 'CHF'), 2) as chf,
    round(max(rate_per_eur / base_rate * 100) filter (where currency_code = 'JPY'), 2) as jpy
from window_rates
group by full_date
order by full_date
```

### Latest rates
<!-- card: {"display": "table", "row": 13, "col": 0, "w": 24, "h": 7,
     "columns": {"currency": "Currency", "rate_per_eur": {"title": "Rate per €", "decimals": 4},
                 "change_1d_pct": {"title": "1-day change", "decimals": 2, "suffix": " %"},
                 "vol_30d_annualised_pct": {"title": "30-day volatility (annualised)", "decimals": 2, "suffix": " %"}}} -->
```sql
-- Volatility annualised with the square root of 252 trading days, as FX desks quote it.
select
    c.currency_name || ' (' || f.currency_code || ')' as currency,
    f.rate_per_eur,
    f.daily_return_pct as change_1d_pct,
    round(f.vol_30d_pct * sqrt(cast(252 as numeric)), 2) as vol_30d_annualised_pct
from marts.fct_fx_rate_daily as f
inner join marts.dim_currency as c on f.currency_sk = c.currency_sk
where f.full_date = (select max(m.full_date) from marts.fct_fx_rate_daily as m)
order by c.currency_name
```

## Q2: How do ECB policy-rate decisions line up with €STR and FX moves?

<!-- text: {"text": "## Interest rates\n€STR, the overnight rate banks actually pay, tracks the ECB deposit rate closely.", "row": 20, "col": 0, "w": 24, "h": 2} -->

### ECB deposit rate vs €STR, weekly since Oct 2019 (%)
<!-- card: {"display": "line", "x": "week_start", "y": ["deposit_rate", "estr"], "row": 22, "col": 0, "w": 24, "h": 7,
     "columns": {"week_start": "Week", "deposit_rate": {"title": "ECB deposit rate", "decimals": 2, "suffix": " %"},
                 "estr": {"title": "€STR (weekly average)", "decimals": 3, "suffix": " %"}},
     "colors": {"deposit_rate": "#1E3A8A", "estr": "#C99A2E"}} -->
```sql
-- Weekly, not daily: Metabase shows at most 2,000 rows per question.
select
    cast(date_trunc('week', p.full_date) as date) as week_start,
    (array_agg(p.dfr_pct order by p.full_date desc))[1] as deposit_rate,
    round(avg(e.estr_pct), 3) as estr
from marts.fct_policy_rate_daily as p
left join marts.fct_estr_daily as e on p.full_date = e.full_date
where p.full_date >= date '2019-10-01'
group by cast(date_trunc('week', p.full_date) as date)
order by week_start
```

### Recent rate decisions
<!-- card: {"display": "table", "row": 29, "col": 0, "w": 24, "h": 6,
     "columns": {"decision_date": "Date", "decision": "Decision",
                 "deposit_rate_after": {"title": "Deposit rate after", "decimals": 2, "suffix": " %"},
                 "estr_5_days_later": {"title": "€STR 5 days later", "decimals": 3, "suffix": " %"},
                 "eurusd_move_5_days_later": {"title": "EUR/USD 5 days later", "decimals": 2, "suffix": " %"}}} -->
```sql
-- Days on which the deposit facility rate changed; "5 days later" = fifth working day from the decision.
with d as (
    select
        full_date,
        dfr_pct,
        lag(dfr_pct) over (order by full_date) as dfr_before
    from marts.fct_policy_rate_daily
)

select
    d.full_date as decision_date,
    case
        when d.dfr_pct > d.dfr_before then 'Raised +' || to_char(d.dfr_pct - d.dfr_before, 'FM0.00') || ' pp'
        else 'Cut −' || to_char(d.dfr_before - d.dfr_pct, 'FM0.00') || ' pp'
    end as decision,
    d.dfr_pct as deposit_rate_after,
    (
        select e.estr_pct from marts.fct_estr_daily as e
        where e.full_date >= d.full_date order by e.full_date offset 4 limit 1
    ) as estr_5_days_later,
    round((
        (
            select f.rate_per_eur from marts.fct_fx_rate_daily as f
            where f.currency_code = 'USD' and f.full_date >= d.full_date order by f.full_date offset 4 limit 1
        ) / (
            select f.rate_per_eur from marts.fct_fx_rate_daily as f
            where f.currency_code = 'USD' and f.full_date < d.full_date order by f.full_date desc limit 1
        ) - 1
    ) * 100, 3) as eurusd_move_5_days_later
from d
where d.dfr_before is not null and d.dfr_pct <> d.dfr_before and d.full_date >= date '2019-10-01'
order by d.full_date desc
limit 8
```

## Q3: What is euro-area inflation doing; what is the real €STR?

<!-- text: {"text": "## Inflation\nWhen the €STR is below inflation, the real interest rate is negative.", "row": 35, "col": 0, "w": 24, "h": 2} -->

### Inflation vs the ECB's 2 % target, monthly since 2015 (%)
<!-- card: {"display": "line", "x": "month_start", "y": ["inflation", "estr_average", "target"], "row": 37, "col": 0, "w": 14, "h": 8,
     "columns": {"month_start": "Month", "inflation": {"title": "Inflation (HICP, annual)", "decimals": 1, "suffix": " %"},
                 "estr_average": {"title": "€STR (monthly average)", "decimals": 2, "suffix": " %"},
                 "target": {"title": "ECB target", "decimals": 1, "suffix": " %"}},
     "colors": {"inflation": "#C99A2E", "estr_average": "#1E3A8A", "target": "#64748B"}} -->
```sql
select
    month_start,
    hicp_yoy_pct as inflation,
    avg_estr_pct as estr_average,
    inflation_target_pct as target
from marts.mart_rates_monthly
where month_start >= date '2015-01-01' and hicp_yoy_pct is not null
order by month_start
```

### Real interest rate, latest month (%)
<!-- card: {"display": "scalar", "row": 37, "col": 14, "w": 10, "h": 3,
     "columns": {"real_estr_pct": {"title": "Real €STR", "decimals": 2, "suffix": " %"}}} -->
```sql
-- Average €STR minus HICP annual inflation, latest month with both figures.
select real_estr_pct
from marts.mart_rates_monthly
where real_estr_pct is not null
order by month_start desc
limit 1
```

### Inflation and €STR, last 6 months
<!-- card: {"display": "table", "row": 40, "col": 14, "w": 10, "h": 5,
     "columns": {"month_start": "Month", "inflation": {"title": "Inflation", "decimals": 1, "suffix": " %"},
                 "estr_average": {"title": "€STR", "decimals": 2, "suffix": " %"},
                 "real_rate": {"title": "Real €STR", "decimals": 2, "suffix": " %"}}} -->
```sql
select
    month_start,
    hicp_yoy_pct as inflation,
    avg_estr_pct as estr_average,
    real_estr_pct as real_rate
from marts.mart_rates_monthly
where hicp_yoy_pct is not null
order by month_start desc
limit 6
```

## Q4: Is today's data complete and fresh?

<!-- text: {"text": "## Data freshness", "row": 45, "col": 0, "w": 24, "h": 1} -->

### Hours since latest ECB rate
<!-- card: {"display": "scalar", "row": 46, "col": 0, "w": 6, "h": 6,
     "columns": {"hours_since_latest_rate": {"title": "Hours", "decimals": 1}}} -->
```sql
-- ECB reference rates are published around 16:00 CET on the observation day (ADR 0005).
select
    round(
        cast(extract(epoch from now() - ((max(full_date) + time '16:00') at time zone 'Europe/Berlin')) / 3600 as numeric),
        1
    ) as hours_since_latest_rate
from marts.fct_fx_rate_daily
```

### Pipeline health per dataset
<!-- card: {"display": "table", "row": 46, "col": 6, "w": 18, "h": 6,
     "columns": {"dataset": "Dataset", "latest_data": "Latest data", "last_load_finished": "Last load finished",
                 "rows_loaded_today": "Rows loaded today", "failed_loads_7_days": "Failed loads (7 days)"}} -->
```sql
select
    case dataset
        when 'exr' then 'Exchange rates'
        when 'est' then '€STR'
        when 'fm' then 'Key ECB rates'
        when 'hicp' then 'Inflation'
    end as dataset,
    max(latest_observation) as latest_data,
    max(last_finished_at) as last_load_finished,
    coalesce(sum(rows_loaded) filter (where run_date_berlin = current_date), 0) as rows_loaded_today,
    coalesce(sum(failed_loads) filter (where run_date_berlin >= current_date - 7), 0) as failed_loads_7_days
from marts.mart_pipeline_health
group by dataset
order by min(case dataset when 'exr' then 1 when 'est' then 2 when 'fm' then 3 else 4 end)
```
