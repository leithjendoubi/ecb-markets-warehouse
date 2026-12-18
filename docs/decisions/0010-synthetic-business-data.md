# 0010: Synthetic company data in dbt seeds, labelled everywhere it appears

**Context.** Q1-Q4 describe the market; they do not say what a market move costs a business. Q5-Q8 (the
treasury risk monitor) need a company's own positions: open foreign-currency invoices, FX loss limits,
floating-rate loans and cash balances. No real company data is available, and the ECB API has no such fields.

**Decision.** Use a fictional company, Acme Trading GmbH. Its positions are small, hand-written CSV files in
`dbt/ecb_warehouse/seeds/` (`open_invoices`, `fx_limits`, `loans`, `cash_balances`), loaded by `dbt seed`
into the `staging` schema next to `currency_reference`. They are synthetic, and say so in every place a reader
meets them: the seed descriptions in `_seeds.yml`, the column `data_label` = `synthetic` on every treasury
mart row, the Metabase Treasury dashboard heading, the public page section and the README. Only the market
side (FX rates, €STR, key rates, HICP) comes from the ECB.

**Consequences.**
- The treasury marts are reproducible and run in CI with no external input; editing a seed (for example a
  limit) and running `dbt build` changes the result, which is how the breach logic is demonstrated.
- Nobody can mistake the figures for a real company's: the label travels with the data, not only with the docs.
- Swapping in real positions later means replacing four seeds (or pointing the staging models at an ERP
  extract) with the same columns; the marts do not change.
- Seed dates are fixed. As time passes, invoices fall due and loan resets move into the past; the marts show
  that (days to due, reset already passed) rather than hiding it, and the seeds need a periodic refresh.
