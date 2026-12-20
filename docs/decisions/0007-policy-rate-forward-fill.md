# 0007: Policy rates: bounded forward fill, minimum bid rate for the MRO gap

**Context.** DFR, MRO and MLF are forward-filled onto a daily date spine. The FM series turned out to have a
row for every calendar day, except `MRR_FR` (MRO fixed rate), which has no observations from 2000-06-28 to
2008-10-14 (3,032 days) because the ECB ran variable-rate tenders then. An unbounded forward fill would
report the June 2000 value (4.25%) for eight years, which is false.

**Decision.** Forward fill carries a value over at most `max_ffill_days` = 7 days without an observation
(dbt var). As a result `mro_pct` (fixed rate) is NULL from 2000-07-05 to 2008-10-14; DFR and MLF are complete.

For the gap, the FM key also loads the minimum bid rate `FM.D.U2.EUR.4F.KR.MRR_MBR.LEV`. It covers exactly the
tender period (checked live 2026-12-20: 3,031 daily rows, 2000-06-28..2008-10-14, no overlap with `MRR_FR`).
`mro_or_min_bid_pct` takes the fixed rate where it exists and the minimum bid rate otherwise, with the same
7-day fill limit, and `mro_rate_type` (`fixed` / `minimum_bid`) says which one a day holds. `mro_pct` keeps its
meaning, so nothing that reads it (for example the loan repricing mart) changes.

`is_change_day` compares each day with the previous day (NULL-safe) on DFR, MLF and `mro_or_min_bid_pct`,
since the source has no "change date" flag. Using the continuous series counts the minimum bid rate moves of
2000-2008 as rate decisions, and no longer marks a false change on 2000-07-05, the day the capped fixed rate
turned NULL.

**Consequences.** The fact never shows a fixed rate that did not exist, and the MRO headline rate is complete
from 1999. A minimum bid rate is a floor, not the rate banks paid, so charts that need the rate actually paid
in those tenders still need another source. Existing stacks need a one-off full FM reload and dbt full refresh
(runbook).
