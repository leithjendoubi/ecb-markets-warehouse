"""Runs in CI after `dbt build` (marker `marts`): every Metabase card in docs/dashboard.md executes as the
read-only user against the built marts, so a broken card is caught without a running Metabase."""

import importlib.util
import os
import sys

import psycopg
import pytest

from tests.conftest import ROOT

pytestmark = [pytest.mark.integration, pytest.mark.marts]

_spec = importlib.util.spec_from_file_location("metabase_setup", ROOT / "scripts/metabase_setup.py")
mb = importlib.util.module_from_spec(_spec)
sys.modules["metabase_setup"] = mb
_spec.loader.exec_module(mb)

CARDS = [
    (d.name, c) for d in mb.parse_dashboards((ROOT / "docs/dashboard.md").read_text(encoding="utf-8")) for c in d.cards
]


@pytest.fixture(scope="module")
def ro_conn():
    if not os.environ.get("WAREHOUSE_RO_USER"):
        pytest.skip("WAREHOUSE_RO_USER not set")
    conninfo = (
        f"host={os.environ.get('WAREHOUSE_HOST', 'localhost')} port={os.environ.get('WAREHOUSE_PORT', '5432')} "
        f"dbname={os.environ['WAREHOUSE_DB']} user={os.environ['WAREHOUSE_RO_USER']} "
        f"password={os.environ['WAREHOUSE_RO_PASSWORD']}"
    )
    with psycopg.connect(conninfo, autocommit=True) as conn:
        yield conn


@pytest.mark.parametrize(("dashboard", "card"), CARDS, ids=[f"{d}: {c.name}" for d, c in CARDS])
def test_card_sql_runs_as_read_only_user(ro_conn, dashboard, card):
    cur = ro_conn.execute(card.sql)
    names = {col.name for col in cur.description}
    cur.fetchall()
    for col in card.y + ([card.x] if card.x else []) + list(card.columns):
        assert col in names, (dashboard, card.name, col)  # settings refer to real result columns
    if dashboard == "Treasury":
        assert cur.rowcount > 0, card.name
