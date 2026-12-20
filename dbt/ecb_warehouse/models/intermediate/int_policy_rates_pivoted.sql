-- ECB key rates pivoted to one row per observed date (DFR, MRO fixed rate, MLF); NULL where the source has
-- no observation for that rate on that date (e.g. MRR_FR 2000-06-28..2008-10-14, variable-rate tenders).
-- mro_or_min_bid_pct is the MRO headline rate: the fixed rate where it exists, else the minimum bid rate of
-- the variable-rate tenders (MRR_MBR, which covers exactly that gap; ADR 0007).
with pivoted as (
    select
        rate_date,
        max(rate_pct) filter (where rate_code = 'DFR') as dfr_pct,
        max(rate_pct) filter (where rate_code = 'MRR_FR') as mro_pct,
        max(rate_pct) filter (where rate_code = 'MRR_MBR') as mro_min_bid_pct,
        max(rate_pct) filter (where rate_code = 'MLFR') as mlf_pct
    from {{ ref('stg_ecb__fm') }}
    group by rate_date
)

select
    rate_date,
    dfr_pct,
    mro_pct,
    mro_min_bid_pct,
    coalesce(mro_pct, mro_min_bid_pct) as mro_or_min_bid_pct,
    case
        when mro_pct is not null then 'fixed'
        when mro_min_bid_pct is not null then 'minimum_bid'
    end as mro_rate_type,
    mlf_pct
from pivoted
