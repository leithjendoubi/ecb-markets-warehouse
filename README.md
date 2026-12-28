# ECB Treasury Risk Monitor

Euro exchange rates, ECB policy rates, €STR and euro-area inflation in one tested star schema,
loaded from the European Central Bank's official API, and turned into a weekly
treasury risk view for a fictional company.

**Public dashboard: [ECB Markets Monitor](https://leithjendoubi.github.io/ecb-markets-warehouse/site/)**, a
read-only snapshot built from the warehouse marts (nothing to install). The page states the date of its data;
the warehouse itself is refreshed every working day on my laptop.

[![CI](https://github.com/leithjendoubi/ecb-markets-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/leithjendoubi/ecb-markets-warehouse/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-003399?logo=python&logoColor=white)
![Airflow 3.4](https://img.shields.io/badge/Airflow-3.4-003399?logo=apacheairflow&logoColor=white)
![dbt 1.12](https://img.shields.io/badge/dbt-1.12-003399?logo=dbt&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-003399?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-003399?logo=docker&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-003399)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/pipeline-dark.svg">
  <img alt="Pipeline: ECB Data Portal, raw landing in SeaweedFS (S3-compatible storage), PostgreSQL, dbt star schema, Metabase. Airflow runs it every working day at 18:00 Berlin time." src="docs/img/pipeline-light.svg" width="100%">
</picture>

## Business problem

Mid-sized eurozone companies carry foreign-currency invoices and floating-rate loans, but most of them track both
in spreadsheets. They only learn what a currency move or a rate reset cost them after the money is gone.

This project pulls official ECB data every day (FX rates, €STR, policy rates, HICP) into a tested Postgres
warehouse. It then answers two questions a CFO asks every week, for a fictional company, **Acme Trading GmbH**
(all company data is synthetic and labelled as such, see
[ADR 0010](docs/decisions/0010-synthetic-business-data.md)):

1. *How much margin did currency moves cost on our open invoices, and which exposures crossed our limit?*
2. *What will our next loan interest reset cost, and how much does idle cash lose after inflation?*

## What it answers

| | Question | Read it from |
|---|---|---|
| **Q1** | How have major currencies moved against the euro, and how volatile are they? | `mart_fx_performance` |
| **Q2** | How do ECB rate decisions line up with €STR and FX moves? | `fct_policy_rate_daily`, `fct_estr_daily` |
| **Q3** | What is inflation doing, and what is the real (inflation-adjusted) €STR? | `mart_rates_monthly` |
| **Q4** | Is today's data complete and fresh? | `mart_pipeline_health` |
| **Q5** | How much EUR margin have currency moves cost on open invoices? | `mart_fx_exposure` |
| **Q6** | Which currency exposures have crossed their loss limit today? | `mart_fx_exposure_by_currency`, daily DAG warning |
| **Q7** | What will the next loan interest reset cost per year? | `mart_loan_repricing` |
| **Q8** | How much does idle cash lose per year after inflation? | `mart_cash_real_return` |

Q1 to Q4 use only ECB data. Q5 to Q8 combine ECB data with **synthetic** company data for Acme Trading GmbH
(invoices, FX limits, loans, cash balances), kept in dbt seed files.

[![ECB Markets Monitor, the public dashboard page](docs/img/site-desktop.png)](https://leithjendoubi.github.io/ecb-markets-warehouse/site/)

The page opens with **This week's exposure**: Acme Trading GmbH's FX gain or loss on open invoices, the
currencies over or close to their loss limit, what the next loan resets cost, and what idle cash loses to
inflation. That company data is **synthetic** and the page says so; the rates are real ECB data.

The **public page** is one self-contained HTML file (inline CSS, JS, SVG charts and data; no CDN, no chart
library) built from the `marts` schema with the read-only user, by `make site` or by the "Public page" workflow, and
served by GitHub Pages from `docs/site/` ([ADR 0009](docs/decisions/0009-public-static-dashboard.md)). Mobile view:
[docs/img/site-mobile.png](docs/img/site-mobile.png).

<img alt="Metabase dashboard ECB Markets Monitor: headline figures (EUR/USD, ECB deposit rate, €STR, inflation), how the euro moved this year, the euro against major currencies and the latest rates" src="docs/img/dashboard-overview.png" width="100%">

**Metabase** (local, interactive) asks the same questions in 14 SQL cards on the `marts` schema, defined as
code in [docs/dashboard.md](docs/dashboard.md). [Full dashboard](docs/img/dashboard.png). A second dashboard,
**Treasury**, has one tile per treasury question (Q5 to Q8) and a "synthetic sample data" banner above them
([screenshot](docs/img/dashboard-treasury.png)). `make dashboard-screenshot` renders all three images.

## Run it

You need Docker with Compose v2 and GNU make (on Windows: `scoop install make`).

```bash
cp .env.example .env   # local-only passwords
make up                # starts Postgres, SeaweedFS, Airflow and Metabase
make demo              # loads the full history and builds both Metabase dashboards
```

Open Metabase at http://localhost:3000 and Airflow at http://localhost:8080 (logins are in `.env`).
From then on the pipeline runs Monday to Friday at 18:00 Berlin time.
`make site` rebuilds the public page into `docs/site/index.html`.
Backfills, checks and troubleshooting are in the [runbook](docs/runbook.md).

## How it stays correct

- **Incremental.** Each run asks the API only for observations changed since the last successful load.
- **Idempotent.** Raw rows are replaced by `load_id` inside one transaction, so re-running a day or a backfill
  changes nothing. CI checks that a full refresh and an incremental run give the same checksums.
- **Nothing is overwritten.** Every API response lands unchanged in SeaweedFS (S3-compatible storage that runs in
  Docker, not AWS), and every ECB revision stays in `raw`.
- **Tested.** `dbt build` passes on the full history: 271 nodes (236 data tests, 8 dbt unit tests), no errors, one
  warning (see below). 137 Python unit tests run offline, with saved real API responses in place of the live API.
- **Watched.** After `dbt build`, the DAG's `check_fx_limits` task logs a warning for every currency whose FX
  loss is over its limit (`make fx-limits` runs it by hand).

## What the real data taught me

- When nothing matches, the API answers HTTP 404 with a JSON error, not an empty CSV.
  An incremental run reads that as "no change"; a first load reads it as a wrong series key.
- `updatedAfter` rejects timestamps with fractional seconds (HTTP 400), so watermarks are cut to whole seconds.
- The key-rate series have a row for every calendar day, so rate decisions are found by comparing each day
  with the day before.
- The MRO fixed rate does not exist from mid-2000 to late 2008, when the ECB ran variable-rate tenders.
  The model leaves it empty instead of repeating 4.25% for eight years, and fills a separate headline column
  with the minimum bid rate the ECB published for those tenders, so the MRO series is continuous from 1999.
- The one dbt warning is real: EUR/CHF fell 14.4% on 15 January 2015, the day the Swiss National Bank
  dropped its floor.

## Data

Source: [ECB Data Portal](https://data.ecb.europa.eu/), free and without an API key.

| Dataset | Content | Since | Rows |
|---|---|---|---|
| EXR | Daily reference rates for USD, GBP, CHF, JPY, CNY, SEK, NOK, PLN, CAD, AUD | 2015 | 30,680 |
| EST | €STR rate and volume | 2019 | 3,706 |
| FM | Deposit facility, main refinancing (fixed and minimum bid) and marginal lending rates | 1999 | 30,672 |
| HICP | Euro-area inflation, annual rate | 2015 | 143 |

Rows are from the full load of 28 December 2026.

Treasury questions Q5 to Q8 add four small **synthetic** seed files for the fictional Acme Trading GmbH
(`dbt/ecb_warehouse/seeds/`): `open_invoices` (11 invoices in 7 currencies), `fx_limits` (loss limit per
currency), `loans` (3 floating-rate loans on €STR, the deposit rate and the main refinancing rate) and
`cash_balances` (3 accounts). Every treasury mart row carries `data_label = 'synthetic'`.

<details>
<summary><b>Data model</b></summary>
<br>

Layers: `raw` (text, every load kept) → `staging` views (typed, latest version of each observation)
→ `intermediate` pivots → `marts`. FX rates are foreign currency per 1 EUR and are never summed.

```mermaid
erDiagram
    dim_date ||--o{ fct_fx_rate_daily : date_key
    dim_currency ||--o{ fct_fx_rate_daily : currency_sk
    dim_date ||--o{ fct_policy_rate_daily : date_key
    dim_date ||--o{ fct_estr_daily : date_key
    dim_date ||--o{ fct_inflation_monthly : month_start_date_key
    dim_currency {
        text currency_sk PK "SCD2 version"
        text currency_code
        text status
        timestamp valid_from
        timestamp valid_to
        boolean is_current
    }
    fct_fx_rate_daily {
        text currency_sk FK
        int date_key FK
        numeric rate_per_eur
        numeric daily_return_pct
        numeric vol_30d_pct
    }
    fct_policy_rate_daily {
        int date_key FK
        numeric dfr_pct
        numeric mro_pct
        numeric mro_or_min_bid_pct
        numeric mlf_pct
        boolean is_change_day
    }
    fct_estr_daily {
        int date_key FK
        numeric estr_pct
        numeric total_volume_eur_mn
    }
    fct_inflation_monthly {
        int month_start_date_key FK
        numeric hicp_yoy_pct
    }
```

| Table | Grain | How it is built |
|---|---|---|
| `dim_date` | day, 1999 to 2030 | full rebuild; weekend, TARGET holiday and ECB working day flags |
| `dim_currency` | currency × version | dbt snapshot of a seed file, SCD Type 2 |
| `fct_fx_rate_daily` | currency × ECB working day | incremental, 7-day look-back |
| `fct_policy_rate_daily` | calendar day | incremental; DFR, MRO, MLF carried forward for at most 7 days |
| `fct_estr_daily` | TARGET day | incremental |
| `fct_inflation_monthly` | month | incremental, 12-month look-back |
| `mart_rates_monthly` | month | average €STR, month-end key rates, HICP, real €STR = €STR − HICP |
| `mart_fx_performance` | currency × month | month and year-to-date change, 30-day volatility (daily and annualised) |
| `mart_pipeline_health` | dataset × run day | loads, rows, failures, newest observation |
| `mart_pipeline_run_stats` | one row | run time of the five most recent incremental DAG runs |
| `mart_fx_exposure` | open invoice (synthetic) | EUR value at the invoice-date rate vs the newest rate, P&L since invoicing and over 7 days |
| `mart_fx_exposure_by_currency` | currency (synthetic) | net position, P&L, limit use, status ok / alert / breach |
| `mart_loan_repricing` | loan (synthetic) | rate fixed at the last reset vs today's benchmark + spread, change in annual interest |
| `mart_cash_real_return` | cash account (synthetic) | deposit rate − HICP, real EUR lost per year, extra interest at €STR |

</details>

<details>
<summary><b>Design decisions</b></summary>
<br>

| | Decision |
|---|---|
| [0001](docs/decisions/0001-pipeline-venv-in-airflow-image.md) | Pipeline code and dbt get their own virtualenv inside the Airflow image |
| [0002](docs/decisions/0002-load-ids-and-watermarks.md) | Unique load ids for incremental runs, fixed ids for backfills, watermark moved after commit |
| [0003](docs/decisions/0003-empty-responses.md) | HTTP 404 means "no data": normal for incremental runs, an error on a first load |
| [0004](docs/decisions/0004-calendar-and-working-days.md) | TARGET calendar computed, ECB working days observed, and the two cross-checked |
| [0005](docs/decisions/0005-freshness-anchor.md) | FX freshness measured from the 16:00 publication time |
| [0006](docs/decisions/0006-scd2-currency-dimension.md) | SCD2 currency dimension from a seed snapshot, first version back-dated |
| [0007](docs/decisions/0007-policy-rate-forward-fill.md) | Bounded forward fill; the minimum bid rate covers the 2000 to 2008 MRO gap |
| [0008](docs/decisions/0008-incremental-facts.md) | Incremental facts read extra history so they match a full refresh |
| [0009](docs/decisions/0009-public-static-dashboard.md) | Public dashboard as a static page on GitHub Pages, built from the marts |
| [0010](docs/decisions/0010-synthetic-business-data.md) | Company data for the treasury questions is synthetic, kept in seeds and labelled everywhere |
| [0011](docs/decisions/0011-fx-exposure-valuation.md) | FX exposure valued at ECB reference rates; loss limits apply to the net position per currency |
| [0012](docs/decisions/0012-loan-repricing-and-cash-real-return.md) | Loan repricing and cash real return use simple, hand-checkable conventions |

</details>

<details>
<summary><b>Data quality checks</b></summary>
<br>

| Layer | Check | Severity |
|---|---|---|
| Source | FX freshness: warn after 24 h, error after 72 h from publication | warn / error |
| Staging | `(series_key, time_period)` unique and not null; rate > 0; known currency | error |
| Dimension | one current row per currency; SCD2 versions do not overlap | error |
| Dimension | FX rates only on TARGET business days | error |
| Fact | foreign keys resolve; grain unique; policy-rate calendar has no gaps | error |
| Fact | no missing ECB working day for an active currency | warn |
| Fact | daily move below 10% | warn |
| Pipeline | rows loaded on every working day | error |

</details>

<details>
<summary><b>Idempotency proof and run time</b></summary>
<br>

Idempotency checks measured on 24 November 2026, run time on 18 December 2026, with the scripts named here.

- **Re-running a day:** raw row counts and checksums (`scripts/raw_counts.sql`) are identical afterwards;
  incremental loads find nothing new and log `no_data`.
- **Re-running a backfill:** `make backfill START=2024-11-25 END=2026-11-24` twice gives the same raw counts
  and checksums both times (exr 5,090, est 1,018, fm 2,190, hicp 23 rows), because backfill load ids are fixed.
- **Full refresh = incremental:** `scripts/checksum.sql` and `scripts/fact_checksums.sql` return the same
  result after an incremental run, after deleting the last 20 days and running incrementally, and after
  `dbt build --full-refresh` (24 Nov 2026, `fct_fx_rate_daily`: 30,450 rows, md5 `f025dcf3c13a34e30c3201007da042f8`).
  CI repeats this check on every push.

**Run time** (`make benchmark`, 18 Dec 2026): median 60.7 s, from 30.1 s to 188.4 s, over the five most recent
incremental runs (11-18 Dec 2026, scheduled and manual, some loading new data), on a Windows 11 laptop with
Docker Desktop. That is the fixed cost of a daily run: API checks, loads, `dbt build`, the freshness check and
the FX limit check.

</details>

<details>
<summary><b>Production changes and limitations</b></summary>
<br>

In production I would:

- use managed services: S3 with object lock, managed Postgres, Airflow on Kubernetes or MWAA, secrets from a vault;
- keep watermarks in a transactional store (or use S3 conditional writes) so loads can run in parallel;
- send Airflow failures and freshness errors to Slack or PagerDuty, and log dbt test results to a table;
- separate dev, CI and prod targets, run slim CI with `state:modified`, and swap marts blue/green;
- add cross rates and more currencies.

Known limitations:

- ECB revisions older than the look-back (7 days, 12 months for HICP) need `dbt build --full-refresh`.
- The watermark uses the pipeline host's clock; large clock skew could skip an update.
- SCD2 versions are only as fine-grained as the snapshot runs, and the first version is back-dated to 1999.
- Metabase shows at most 2,000 rows per question, so the long policy-rate chart is weekly.
- The treasury figures are a weekly risk view, not accounting: ECB reference rates are mid rates, loans use
  simple interest without floors or compounding, and the seed dates need a monthly `make refresh-seeds` as
  invoices fall due and loans reset ([ADR 0011](docs/decisions/0011-fx-exposure-valuation.md),
  [ADR 0012](docs/decisions/0012-loan-repricing-and-cash-real-return.md)).
- Security is local-only: Metabase reads `marts` through a read-only user, but credentials live in `.env`.

</details>

<details>
<summary><b>Repository layout</b></summary>
<br>

```
ingestion/ecb_ingest/   API client, extract, load, watermarks, config.yaml, CLI
airflow/                Dockerfile and the ecb_daily DAG
dbt/ecb_warehouse/      staging, intermediate and mart models, snapshot, seeds, tests, macros
sql/init/               roles, databases, raw and ops schemas
scripts/                checksums, benchmark, Metabase setup, public page build, CI helpers
dbt/.../seeds/          currency reference list and the synthetic Acme Trading GmbH positions
site/                   HTML template of the public page
tests/                  unit, integration and DAG tests, saved ECB responses
docs/                   runbook, dashboard SQL, design decisions, images; site/ is the published page
```

</details>

## License

[MIT](LICENSE)
