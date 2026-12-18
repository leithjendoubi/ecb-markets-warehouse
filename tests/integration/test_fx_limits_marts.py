"""Runs in CI after `dbt build` on the fixture-loaded warehouse (marker `marts`): the FX limit check reads the
real mart and agrees with it. Locally: make up && make dbt-build, then pytest -m marts."""

import os

import psycopg
import pytest

from ecb_ingest.fx_limits import fetch_breaches
from ecb_ingest.settings import WarehouseSettings

pytestmark = [pytest.mark.integration, pytest.mark.marts]


@pytest.fixture
def conn():
    if not os.environ.get("WAREHOUSE_HOST"):
        pytest.skip("WAREHOUSE_HOST not set")
    with psycopg.connect(WarehouseSettings.from_env().conninfo(), autocommit=True) as c:
        yield c


def test_breach_list_matches_the_mart(conn):
    breaches = fetch_breaches(conn)
    expected = conn.execute(
        "select currency_code from marts.mart_fx_exposure_by_currency where limit_status = 'breach' order by 1"
    ).fetchall()
    assert sorted(b.currency_code for b in breaches) == [r[0] for r in expected]
    rows = conn.execute(
        "select count(*), count(*) filter (where data_label = 'synthetic') from marts.mart_fx_exposure_by_currency"
    ).fetchone()
    assert rows[0] > 0 and rows[0] == rows[1]  # every treasury row is labelled synthetic
