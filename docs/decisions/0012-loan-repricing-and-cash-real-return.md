# 0012: Loan repricing and cash real return: simple, transparent conventions

**Context.** Q7 asks what the next loan interest reset will cost; Q8 how much idle cash loses after
inflation. Real loan contracts have many conventions (fixing lag, day count, floors, compounded in-arrears
€STR), and the warehouse holds only daily ECB rates and the monthly HICP annual rate.

**Decision.**
- Benchmarks come straight from the facts: `ESTR` = `fct_estr_daily.estr_pct` (TARGET days), `DFR` and `MRO`
  = `fct_policy_rate_daily` (calendar days, forward-filled per ADR 0007).
- Rate at the last reset = benchmark on `last_reset_date = next_reset_date − reset_frequency_months`, or the
  last published day before it. The next reset is estimated at today's newest benchmark (no forward curve).
- All-in rate = benchmark + `spread_bps` / 100. Annual interest = principal × rate / 100, simple interest,
  no day count, no floor. `annual_interest_change_eur` = interest at today's benchmark − interest at the
  current rate; a dbt test checks the identity on every row.
- Cash: real rate = deposit rate − newest HICP annual rate; real EUR per year = balance × real rate / 100,
  split into interest earned and purchasing power lost; `real_eur_lost_per_year` is the loss, floored at 0.
  The mart also shows the extra interest the balance would earn at the newest €STR, as an opportunity cost.

**Consequences.**
- Every figure can be checked by hand against `fct_policy_rate_daily` / `fct_estr_daily` /
  `fct_inflation_monthly` (dbt unit tests spell out the arithmetic).
- The figures are run-rate estimates for a weekly view, not what a bank statement will show: they ignore
  day count (ACT/360), compounding of €STR in arrears, zero floors and fixing lags.
- HICP YoY is backward-looking (last month vs a year earlier); using it as "inflation over the next year" is
  the usual simplification and is stated on the dashboards.
- Seed dates are fixed (ADR 0010): once `next_reset_date` passes, `days_to_next_reset` turns negative and
  the seed needs a new date.
