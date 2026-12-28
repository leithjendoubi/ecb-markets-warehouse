# Runbook

How to run, operate and debug the local stack.

## Prerequisites
- Docker Desktop (WSL2 backend). Seven long-running containers incl. Metabase (JVM capped by `JAVA_OPTS=-Xmx1g`);
  check actual memory use with `make stats`.
- GNU make: `scoop install make` (or `winget install GnuWin32.Make`); Python 3.12 for host-side tests.

## Start / stop
| Task | Command |
|---|---|
| First time | `cp .env.example .env` then `make venv` |
| Start everything, wait until healthy | `make up` |
| Status | `make ps` |
| Follow logs | `make logs` |
| Stop (keep data) | `make down` |
| Stop and DELETE all data volumes | `make clean` |
| SQL shell on the warehouse | `make psql` |
| Re-apply warehouse DDL | `make migrate` |

## Services and ports
| Service | URL | Login |
|---|---|---|
| Airflow 3 API server / UI | http://localhost:8080 | `AIRFLOW_ADMIN_USER` / `AIRFLOW_ADMIN_PASSWORD` from `.env` |
| Metabase | http://localhost:3000 | `METABASE_ADMIN_EMAIL` / `METABASE_ADMIN_PASSWORD` from `.env` (created by `make dashboard`) |
| SeaweedFS S3 API | http://localhost:8333 | `S3_ACCESS_KEY` / `S3_SECRET_KEY` from `.env` |
| PostgreSQL 16 | localhost:5432 | `WAREHOUSE_USER` / `WAREHOUSE_PASSWORD` (db `warehouse`) |

One Postgres instance holds three databases: `airflow` (Airflow metadata), `metabase` (Metabase app DB)
and `warehouse` (schemas `raw`, `ops`, `staging`, `intermediate`, `marts`, `snapshots`).
Metabase connects to `warehouse` as the read-only user `WAREHOUSE_RO_USER`, which can only read `marts`.

## How the pieces start
1. `postgres` runs `sql/init/00_init.sh` once on an empty volume (roles, databases, DDL from `sql/init/ddl`).
   Its healthcheck uses TCP so it only turns healthy after init has finished.
2. `seaweedfs` renders `infra/s3.json` (a template with placeholders) using `S3_ACCESS_KEY`/`S3_SECRET_KEY`.
3. `airflow-init` builds the Airflow image (`airflow/Dockerfile`), migrates the Airflow DB, creates the admin
   user and the S3 bucket (`python -m ecb_ingest.cli ensure-bucket`), then exits 0.
4. Airflow api-server, scheduler (LocalExecutor, runs the tasks), dag-processor and triggerer start; Metabase starts.

## Troubleshooting
- **Port already in use**: change `WAREHOUSE_PORT`, `AIRFLOW_PORT`, `METABASE_PORT` or `S3_PORT` in `.env`.
- **Changed a password in `.env` after first start**: Postgres roles were created with the old values.
  Either `make clean` (deletes data) or `alter role ... password ...` via `make psql`.
- **Changed pinned Python deps**: `make up` rebuilds the Airflow image. Code changes in `ingestion/`, `dbt/` and
  `airflow/dags/` are bind-mounted and need no rebuild.
- **S3 smoke test**: `make test-integration` (boto3 upload/read/delete against :8333).

## Data operations
| Task | Command |
|---|---|
| Normal run now | `make trigger` |
| Backfill a range (watermarks untouched) | `make backfill START=2024-01-01 END=2024-12-31` |
| Rebuild all dbt models from raw | `docker compose exec airflow-scheduler bash -c "cd /opt/project/dbt/ecb_warehouse && /opt/pipeline-venv/bin/dbt build --full-refresh"` |
| Idempotency proof | `make checksum` (row count + checksum of `fct_fx_rate_daily`) |
| Docs + lineage check | `make docs-check` |
| Run-time statistics | `make benchmark` (from ops.pipeline_runs) |

- A revision older than the 7-day look-back is only picked up by a full refresh (ADR 0008).
- To version a currency (SCD2): edit `dbt/ecb_warehouse/seeds/currency_reference.csv`; the next DAG run
  (`dbt build` = seed + snapshot + models) creates the new version (ADR 0006).
- To restart incremental extraction from scratch for one dataset, remove its entry from
  `s3://$S3_BUCKET/_state/watermarks.json`; the next run is a full load.

### Add a currency
Extraction is incremental, so the history of a new currency only arrives with a full reload of EXR:
1. Add the ISO code to the EXR `key` in `ingestion/ecb_ingest/config.yaml`.
2. Add a row to `dbt/ecb_warehouse/seeds/currency_reference.csv` and add the code to the `accepted_values`
   test of `currency_code` in `dbt/ecb_warehouse/models/staging/_staging.yml`.
3. Remove the `exr` entry from `s3://$S3_BUCKET/_state/watermarks.json`, then `make trigger` (full EXR load).
4. Rebuild the facts once with `dbt build --full-refresh` (command above): an incremental run only rewrites
   the last 7 days, so the older history of the new currency would never reach `fct_fx_rate_daily`.

### After upgrading to the MRO minimum bid rate (one-off)
The FM key now includes `MRR_MBR` (ADR 0007). Its observations stopped in 2008, so the incremental extract
never fetches them on an existing stack:
1. Remove the `fm` entry from `s3://$S3_BUCKET/_state/watermarks.json`, then `make trigger` (full FM load).
2. Rebuild with `dbt build --full-refresh` (command above). `fct_policy_rate_daily` has new columns and
   `on_schema_change='fail'`, so the incremental run stops until this full refresh has run.

### When a load fails
`dbt build` only runs when all four loads succeeded. If a dataset still fails after its retries, the marts keep
the previous run's state instead of mixing fresh and stale data, and the failed load is logged in
`ops.pipeline_runs` (`status = 'failed'`, with the error). Fix the cause and run `make trigger`: the watermark of
the failed dataset did not move, so the next run fetches everything it missed.

### FX limit warnings (treasury monitor)
After `dbt build`, the DAG task `check_fx_limits` reads `marts.mart_fx_exposure_by_currency` and logs one
`WARNING FX limit breached - <currency>: loss EUR … vs limit EUR …` line per breached currency, or
`FX limits: no breaches`. A breach does not fail the run. Run it by hand with `make fx-limits`. The company
data behind it is synthetic (seeds `open_invoices`, `fx_limits`; ADR 0010): to try it, lower a
`max_loss_eur` in `dbt/ecb_warehouse/seeds/fx_limits.csv`, run `make dbt-build` and `make fx-limits`.

### Refresh the synthetic company data
The Acme Trading GmbH seeds (ADR 0010) have fixed dates. As time passes, invoices fall due and loan resets move
into the past; the marts show that (`days_to_due`, `days_to_next_reset` turn negative) instead of hiding it.
Refresh them about once a month (the earliest dates in the current seeds are 4 Jan 2027 for an invoice and
15 Jan 2027 for a loan reset):
1. `make refresh-seeds` (`scripts/refresh_seeds.py`; `AS_OF=YYYY-MM-DD` to pick the date, default today).
   It moves only dates that have passed: a loan's `next_reset_date` by whole reset periods until it lies after
   the date (so the last reset stays in the past and has a benchmark rate); a due invoice by whole weeks, keeping
   its weekday and payment term, off TARGET holidays, so it has an ECB reference rate. Amounts, currencies and
   `(synthetic)` labels never change. Running it before anything is due changes nothing.
2. `make trigger` (fresh rates, then `dbt build` with the new seeds), `make fx-limits`, `make test`.
3. `make dashboard-screenshot`, `make site`, `make site-screenshots`, then commit and push (the public page
   redeploys from `main`).

## Dashboard
- `make dashboard`: creates the Metabase admin (`METABASE_ADMIN_EMAIL`/`_PASSWORD`) on first run, connects
  Metabase to the warehouse as the read-only user (schema `marts` only), and creates/updates every card in
  `docs/dashboard.md` plus the dashboards "ECB Markets Monitor" and "Treasury" (synthetic company data; cards
  after the `<!-- dashboard: ... -->` marker). Each card's query is executed once; a SQL error fails the
  command. CI also runs every card's SQL as the read-only user (`tests/integration/test_dashboard_sql.py`).
- `make dashboard-screenshot`: enables Metabase public sharing (local instance only) and renders
  `docs/img/dashboard.png` (full page), `docs/img/dashboard-overview.png` (its top, shown in the README) and
  `docs/img/dashboard-treasury.png` with headless Chrome/Edge in a throwaway profile.
- Layout rules are unit-tested: tiles must fit the 24-column grid without overlapping, and tables with 7 or more
  columns must be full width (narrower ones are clipped on the right).

## CI
`.github/workflows/ci.yml` has three jobs: `lint-unit` (ruff, sqlfluff, offline unit tests), `integration-dbt`
(Postgres 16 initialised by `sql/init`, integration tests, real fixtures loaded through extract+load,
`dbt build`, docs check, full refresh == incremental) and `dag` (builds the Airflow image, DAG tests).
The integration logic lives in `scripts/ci/*.sh` so it can be run the same way locally:

```bash
bash scripts/ci/start_postgres.sh ci-pg "" 5439          # throwaway Postgres on :5439
CI_WAREHOUSE_PORT=5439 PYTHON=.venv/Scripts/python bash scripts/ci/integration.sh   # (Linux: .venv/bin/python)
docker rm -f ci-pg
```
Tests marked `stack` (S3 smoke test) need the full compose stack and are not run in CI. Tests marked `site`
and `marts` need built marts and run in CI after `dbt build`.

## pre-commit
`pre-commit install` once; hooks: whitespace/EOF/YAML/JSON, large files, private keys, ruff, sqlfluff, and a guard
that refuses to commit `.env`. `tests/fixtures/` is excluded (real API responses are kept byte-for-byte).

## Public dashboard page (GitHub Pages)
Published at https://leithjendoubi.github.io/ecb-markets-warehouse/site/ (Pages source: branch `main`, folder `/docs`;
`docs/.nojekyll` is not needed because nothing under `docs/` starts with `_`).
- `make site`: builds `docs/site/index.html` from the marts as the read-only user (inside the stack; includes
  `dbt parse` so the test count is current). Commit the file to publish it; GitHub Pages serves `main` / `docs`.
- `make site-screenshots`: `docs/img/site-desktop.png` (1280 px) and `docs/img/site-mobile.png` (390 px).
- Without the local stack: run the "Public page" workflow in the Actions tab. It loads the full history from the ECB,
  runs `dbt build` and pushes the new page to the branch `refresh/public-page`; merge that branch to publish it.
- The page is a snapshot: refresh it after a DAG run with `make site` and a commit. GitHub Pages redeploys on
  every push to `main` (about a minute; see the "pages build and deployment" workflow in the Actions tab).
