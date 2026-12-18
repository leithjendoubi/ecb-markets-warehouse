import json
import logging
from datetime import date
from decimal import Decimal

from ecb_ingest import cli
from ecb_ingest.fx_limits import BREACHES_SQL, Breach, fetch_breaches, report_breaches

ROW = ("CNY", date(2026, 12, 17), Decimal("19663.59"), Decimal("15000.00"), Decimal("131.1"), Decimal("-4449.04"), 1)


class FakeConn:
    def __init__(self, rows):
        self.rows, self.sql = rows, None

    def execute(self, sql):
        self.sql = sql
        return self

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_fetch_reads_only_breached_rows_from_the_mart():
    conn = FakeConn([ROW])
    assert fetch_breaches(conn) == [Breach(*ROW)]
    assert "marts.mart_fx_exposure_by_currency" in conn.sql and "where is_limit_breached" in conn.sql
    assert conn.sql == BREACHES_SQL


def test_breaches_are_logged_as_warnings_with_the_figures(caplog):
    with caplog.at_level(logging.INFO, logger="ecb_ingest.fx_limits"):
        report_breaches([Breach(*ROW)])
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings[0] == "FX limits: 1 breached (synthetic sample data): CNY"
    assert warnings[1] == (
        "FX limit breached - CNY: loss EUR 19,663.59 vs limit EUR 15,000.00 (131.1% used), "
        "7-day P&L EUR -4,449.04, 1 open invoice(s), rates as of 2026-12-17"
    )


def test_no_breach_is_one_info_line(caplog):
    with caplog.at_level(logging.INFO, logger="ecb_ingest.fx_limits"):
        report_breaches([])
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.INFO, "FX limits: no breaches (synthetic sample data)")
    ]


def test_cli_prints_breach_summary_and_never_fails_on_a_breach(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_connect", lambda: FakeConn([ROW]))
    assert cli.main(["check-fx-limits"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert json.loads(last) == {"breaches": 1, "currencies": ["CNY"]}
