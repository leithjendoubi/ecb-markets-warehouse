-- Grain: open invoice (Q5, Q6). SYNTHETIC company data (seeds open_invoices, fx_limits; ADR 0010) valued with
-- real ECB reference rates (ADR 0011). Receivables are long the foreign currency, payables short, so amounts
-- are signed (+ receivable, - payable) and P&L = EUR value now - EUR value at the invoice date.
-- "Now" is the newest ECB rate date in fct_fx_rate_daily. EUR amounts are added up; rates never are.
with invoices as (
    select
        invoice_id,
        counterparty,
        currency as currency_code,
        direction,
        amount_fcy,
        invoice_date,
        due_date,
        case when direction = 'receivable' then amount_fcy else -amount_fcy end as signed_amount_fcy
    from {{ ref('open_invoices') }}
),

fx as (
    select
        currency_code,
        full_date,
        rate_per_eur
    from {{ ref('fct_fx_rate_daily') }}
),

as_of as (
    select max(full_date) as as_of_date
    from fx
),

valued as (
    select
        i.invoice_id,
        i.counterparty,
        i.currency_code,
        i.direction,
        i.amount_fcy,
        i.signed_amount_fcy,
        i.invoice_date,
        i.due_date,
        a.as_of_date,
        t.full_date as rate_date_then,
        t.rate_per_eur as rate_then,
        w.full_date as rate_date_7d,
        w.rate_per_eur as rate_7d,
        n.full_date as rate_date_now,
        n.rate_per_eur as rate_now
    from invoices as i
    cross join as_of as a
    -- rate on the invoice date, or the last ECB working day before it (weekends, holidays)
    left join lateral (
        select
            f.full_date,
            f.rate_per_eur
        from fx as f
        where f.currency_code = i.currency_code and f.full_date <= i.invoice_date
        order by f.full_date desc
        limit 1
    ) as t on true
    -- start of the 7-day window: 7 days before "now", or the invoice date if the invoice is newer
    left join lateral (
        select
            f.full_date,
            f.rate_per_eur
        from fx as f
        where f.currency_code = i.currency_code and f.full_date <= greatest(i.invoice_date, a.as_of_date - 7)
        order by f.full_date desc
        limit 1
    ) as w on true
    left join lateral (
        select
            f.full_date,
            f.rate_per_eur
        from fx as f
        where f.currency_code = i.currency_code and f.full_date <= a.as_of_date
        order by f.full_date desc
        limit 1
    ) as n on true
),

pnl as (
    select
        *,
        cast(round(signed_amount_fcy / rate_then, 2) as numeric(18, 2)) as eur_then,
        cast(round(signed_amount_fcy / rate_7d, 2) as numeric(18, 2)) as eur_7d,
        cast(round(signed_amount_fcy / rate_now, 2) as numeric(18, 2)) as eur_now
    from valued
),

by_currency as (
    select
        *,
        cast(eur_now - eur_then as numeric(18, 2)) as pnl_eur,
        cast(eur_now - eur_7d as numeric(18, 2)) as pnl_7d_eur,
        cast(sum(eur_now - eur_then) over (partition by currency_code) as numeric(18, 2)) as currency_pnl_eur
    from pnl
)

select
    b.invoice_id,
    b.counterparty,
    b.currency_code,
    b.direction,
    b.amount_fcy,
    b.signed_amount_fcy,
    b.invoice_date,
    b.due_date,
    b.due_date - b.as_of_date as days_to_due,
    b.as_of_date,
    b.rate_date_then,
    b.rate_then,
    b.rate_date_7d,
    b.rate_7d,
    b.rate_date_now,
    b.rate_now,
    b.eur_then,
    b.eur_7d,
    b.eur_now,
    b.pnl_eur,
    b.pnl_7d_eur,
    b.currency_pnl_eur,
    l.max_loss_eur,
    l.alert_pct,
    coalesce(-b.currency_pnl_eur > l.max_loss_eur, false) as is_limit_breached,
    cast('synthetic' as text) as data_label
from by_currency as b
left join {{ ref('fx_limits') }} as l on b.currency_code = l.currency
