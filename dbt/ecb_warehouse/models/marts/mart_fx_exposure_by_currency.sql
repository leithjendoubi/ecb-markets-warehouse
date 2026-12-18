-- Grain: currency (Q6). Roll-up of mart_fx_exposure: net open position, P&L since invoicing and over the
-- last 7 days, and the loss limit from the SYNTHETIC seed fx_limits (ADR 0010, 0011).
-- status: breach = loss above max_loss_eur; alert = loss at or above alert_pct % of the limit; else ok.
with positions as (
    select
        currency_code,
        max(as_of_date) as as_of_date,
        max(rate_now) as rate_now,
        count(*) as open_invoices,
        sum(signed_amount_fcy) as net_amount_fcy,
        cast(sum(eur_then) as numeric(18, 2)) as eur_then,
        cast(sum(eur_now) as numeric(18, 2)) as eur_now,
        cast(sum(pnl_eur) as numeric(18, 2)) as pnl_eur,
        cast(sum(pnl_7d_eur) as numeric(18, 2)) as pnl_7d_eur
    from {{ ref('mart_fx_exposure') }}
    group by currency_code
),

limited as (
    select
        p.*,
        l.max_loss_eur,
        l.alert_pct,
        cast(greatest(-p.pnl_eur, 0) as numeric(18, 2)) as loss_eur
    from positions as p
    left join {{ ref('fx_limits') }} as l on p.currency_code = l.currency
)

select
    currency_code,
    as_of_date,
    rate_now,
    open_invoices,
    net_amount_fcy,
    eur_then,
    eur_now,
    pnl_eur,
    pnl_7d_eur,
    loss_eur,
    max_loss_eur,
    alert_pct,
    round(100 * loss_eur / nullif(max_loss_eur, 0), 1) as limit_used_pct,
    coalesce(loss_eur > max_loss_eur, false) as is_limit_breached,
    case
        when loss_eur > max_loss_eur then 'breach'
        when loss_eur >= max_loss_eur * alert_pct / 100 then 'alert'
        else 'ok'
    end as limit_status,
    cast('synthetic' as text) as data_label
from limited
