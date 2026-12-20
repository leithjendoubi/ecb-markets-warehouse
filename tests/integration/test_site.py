"""Integration (spec D6): build the public page from the warehouse marts and check it.

Runs against a database whose marts are built (local stack, or CI after the fixture load + `dbt build`).
Connects as the read-only user, exactly like `make site`. If a Chrome/Edge/Chromium is available, the page is
also rendered headless to prove the JavaScript runs and that no raw identifiers are visible.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import psycopg
import pytest

from tests.conftest import ROOT

pytestmark = [pytest.mark.integration, pytest.mark.site]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bs = _load("build_site")


def _ro_conn():
    return psycopg.connect(
        host=os.environ.get("WAREHOUSE_HOST", "localhost"),
        port=os.environ.get("WAREHOUSE_PORT", "5432"),
        dbname=os.environ["WAREHOUSE_DB"],
        user=os.environ["WAREHOUSE_RO_USER"],
        password=os.environ["WAREHOUSE_RO_PASSWORD"],
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("site") / "index.html"
    target = os.environ.get("DBT_TARGET_PATH", str(ROOT / "dbt/ecb_warehouse/target"))
    started = time.monotonic()
    assert bs.main(["--out", str(out), "--dbt-target", target]) == 0
    seconds = time.monotonic() - started
    page = out.read_text(encoding="utf-8")
    payload = re.search(r'<script id="dashboard-data" type="application/json">(.*?)</script>', page, re.S).group(1)
    return out, page, json.loads(payload), seconds


def test_page_is_built_valid_and_small(built):
    _, page, data, seconds = built
    assert bs.PLACEHOLDER not in page
    assert bs.validate_contract(data) == []
    assert len(json.dumps(data).encode()) < 1_000_000
    assert seconds < 30  # acceptance criterion 1 (the query part of `make site`)


def test_figures_match_the_marts(built):
    """Spot-check: the embedded figures equal direct queries on the marts."""
    _, _, data, _ = built
    with _ro_conn() as conn:
        as_of, usd = conn.execute(
            "select full_date::text, rate_per_eur from marts.fct_fx_rate_daily "
            "where currency_code = 'USD' order by full_date desc limit 1"
        ).fetchone()
        dfr = conn.execute("select dfr_pct from marts.fct_policy_rate_daily order by full_date desc limit 1").fetchone()
        n_ccy = conn.execute(
            "select count(*) from marts.fct_fx_rate_daily "
            "where full_date = (select max(full_date) from marts.fct_fx_rate_daily)"
        ).fetchone()[0]
        months = conn.execute(
            "select count(*) from marts.mart_rates_monthly where month_start >= date '2015-01-01' "
            "and hicp_yoy_pct is not null"
        ).fetchone()[0]
    assert data["as_of"] == as_of
    assert data["kpis"]["eurusd"]["value"] == pytest.approx(float(usd))
    assert data["kpis"]["deposit_rate"]["value"] == pytest.approx(float(dfr[0]))
    assert len(data["fx_latest"]) == n_ccy
    assert len(data["inflation"]["months"]) == months


def test_fx_volatility_is_annualised_from_the_fact(built):
    _, _, data, _ = built
    with _ro_conn() as conn:
        expected = dict(
            conn.execute(
                "select currency_code, round(vol_30d_pct * sqrt(cast(252 as numeric)), 2) "
                "from marts.fct_fx_rate_daily where full_date = (select max(full_date) from marts.fct_fx_rate_daily)"
            ).fetchall()
        )
    assert {r["code"]: r["vol_30d_annualised_pct"] for r in data["fx_latest"]} == {
        k: (None if v is None else float(v)) for k, v in expected.items()
    }


def test_exposure_section_matches_the_treasury_marts_and_is_labelled_synthetic(built):
    _, page, data, _ = built
    tr = data["treasury"]
    with _ro_conn() as conn:
        pnl, n_ccy = conn.execute("select sum(pnl_eur), count(*) from marts.mart_fx_exposure_by_currency").fetchone()
        change = conn.execute("select sum(annual_interest_change_eur) from marts.mart_loan_repricing").fetchone()[0]
        lost = conn.execute("select sum(real_eur_lost_per_year) from marts.mart_cash_real_return").fetchone()[0]
    assert len(tr["fx"]) == n_ccy > 0
    assert tr["pnl_eur"] == pytest.approx(float(pnl))
    assert tr["interest_change_eur"] == pytest.approx(float(change))
    assert tr["cash_lost_eur"] == pytest.approx(float(lost))
    assert tr["data_label"] == "synthetic"
    assert all(r["data_label"] == "synthetic" for k in ("fx", "loans", "cash") for r in tr[k])
    main = page.split("<main>", 1)[1]
    assert main.index('id="exposure"') < main.index('id="kpi-title"')  # first section on the page
    assert "Synthetic sample data" in main.split('id="kpi-title"', 1)[0]


def test_read_only_user_cannot_read_raw():
    with _ro_conn() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select 1 from raw.exr limit 1")


def test_page_renders_without_raw_identifiers(built):
    out, _, _, _ = built
    try:
        browser = _load("dashboard_screenshot").find_browser()
    except SystemExit:
        pytest.skip("no Chrome/Edge/Chromium available")
    with tempfile.TemporaryDirectory() as profile:
        dom = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={profile}",
             "--window-size=1280,900", "--virtual-time-budget=5000", "--dump-dom", out.as_uri()],
            check=True, capture_output=True, text=True, encoding="utf-8", timeout=120,
        ).stdout  # fmt: skip
    assert re.search(r'data-height="\d+"', dom), "page script did not finish (JavaScript error?)"
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", dom, flags=re.S)
    visible = html.unescape(re.sub(r"<[^>]+>", " ", body))
    visible += " " + " ".join(re.findall(r'(?:aria-label|title|data-label)="([^"]*)"', body))
    assert re.findall(r"\b[a-z]+_[a-z0-9_]+\b", visible) == []
    assert re.findall(r"\bQ[1-4](?:\.\d)?\b", visible) == []
    assert re.findall(r"\b(NaN|undefined|null)\b", visible) == []
    assert "ECB Markets Monitor" in visible
    assert "This week’s exposure" in visible and "Synthetic sample data" in visible
    assert "is fictional" in visible  # the explanation is rendered, not only the pill
