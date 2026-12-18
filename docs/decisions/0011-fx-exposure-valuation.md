# 0011: FX exposure valued at ECB reference rates, limits on the net position per currency

**Context.** Q5 and Q6 ask how much EUR margin currency moves have cost on open invoices, and which exposures
crossed their limit. That needs a booked rate, a current rate, a sign convention and a level at which the
limit applies. The warehouse only has ECB euro reference rates (foreign currency per 1 EUR, one per ECB
working day); it has no intraday, bid/ask or forward rates.

**Decision.**
- Booked rate = ECB reference rate on the invoice date, or the last ECB working day before it (weekends,
  TARGET holidays). Current rate = the newest rate in `fct_fx_rate_daily`; that date is the mart's `as_of_date`.
- Amounts are signed: receivables +, payables −. EUR value = signed amount / rate, rounded to cents, and
  `pnl_eur = eur_now − eur_then` exactly (a dbt test checks this on every row). A stronger euro is a loss on
  a receivable and a gain on a payable.
- `pnl_7d_eur` measures the move since 7 calendar days before `as_of_date`, or since the invoice date if the
  invoice is newer, so it is always part of `pnl_eur`.
- Limits (`fx_limits.max_loss_eur`) apply to the net P&L of all open invoices in one currency, because
  receivables and payables in the same currency offset each other. A loss above the limit is a breach; a loss
  at or above `alert_pct` % of it is an alert. Per-invoice rows carry the currency's breach flag; the roll-up
  `mart_fx_exposure_by_currency` carries the status and is what the DAG and the dashboards read.
- Both marts are tables rebuilt on every `dbt build`; they are small and depend on the newest rate.

**Consequences.**
- Figures are reproducible from public data and the seeds, and are hand-checkable (dbt unit tests use rates
  1.10 / 1.15 / 1.20 and show the arithmetic).
- Reference rates are indicative mid rates fixed around 14:15 CET, not the rate a bank would actually deal at,
  and the model ignores hedges and forwards. That is fine for a weekly risk view, not for accounting.
- Currencies without ECB reference rates cannot be invoiced in the seeds; a dbt relationships test on the
  seed enforces this, and another one requires a limit for every invoiced currency.
