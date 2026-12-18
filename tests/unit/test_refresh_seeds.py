"""scripts/refresh_seeds.py: rolls only passed seed dates, keeps weekdays, terms and TARGET business days."""

from __future__ import annotations

import importlib.util
import shutil
import sys
from datetime import date

import pytest

from tests.conftest import ROOT

_spec = importlib.util.spec_from_file_location("refresh_seeds", ROOT / "scripts/refresh_seeds.py")
rs = importlib.util.module_from_spec(_spec)
sys.modules["refresh_seeds"] = rs
_spec.loader.exec_module(rs)


def test_easter_and_target_holidays():
    assert [rs.easter(y) for y in (2024, 2025, 2026, 2027)] == [
        date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28),
    ]  # fmt: skip
    for d in (date(2027, 1, 1), date(2027, 3, 26), date(2027, 3, 29), date(2027, 5, 1), date(2026, 12, 25),
              date(2026, 12, 26)):  # fmt: skip
        assert rs.is_target_holiday(d), d
    assert not rs.is_target_holiday(date(2027, 3, 25))


def test_add_months_clamps_to_month_end():
    assert rs.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert rs.add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert rs.add_months(date(2026, 12, 15), 12) == date(2027, 12, 15)


def test_loan_reset_moves_by_whole_periods_until_after_as_of():
    assert rs.roll_loan(date(2027, 1, 15), 3, date(2026, 12, 19)) == date(2027, 1, 15)  # still ahead: unchanged
    assert rs.roll_loan(date(2027, 1, 15), 3, date(2027, 1, 15)) == date(2027, 4, 15)  # reset day reached
    assert rs.roll_loan(date(2027, 1, 15), 3, date(2027, 8, 1)) == date(2027, 10, 15)
    nxt = rs.roll_loan(date(2027, 3, 1), 6, date(2027, 3, 2))
    assert rs.add_months(nxt, -6) <= date(2027, 3, 2) < nxt  # last reset in the past, next in the future


@pytest.mark.parametrize("as_of", [date(2027, 1, 5), date(2027, 2, 20), date(2027, 6, 30), date(2028, 1, 3)])
def test_invoice_rolls_by_whole_weeks_and_stays_valid(as_of):
    inv, due = date(2026, 10, 5), date(2027, 1, 4)  # Monday, 91-day term
    new_inv, new_due = rs.roll_invoice(inv, due, as_of)
    assert new_due >= as_of and new_inv <= as_of
    assert (new_due - new_inv) == (due - inv)
    assert (new_inv - inv).days % 7 == 0 and new_inv.weekday() == inv.weekday()
    assert not rs.is_target_holiday(new_inv)


def test_invoice_not_yet_due_is_unchanged_and_holidays_are_skipped():
    assert rs.roll_invoice(date(2026, 11, 12), date(2027, 2, 10), date(2026, 12, 19)) == (
        date(2026, 11, 12), date(2027, 2, 10),
    )  # fmt: skip
    # A Friday invoice rolled by whole weeks would land on 25 Dec 2026, then 1 Jan 2027: both TARGET holidays.
    inv, due = rs.roll_invoice(date(2026, 10, 23), date(2026, 11, 27), date(2027, 1, 26))
    assert inv == date(2027, 1, 8) and due == date(2027, 2, 12)


def test_refresh_today_changes_nothing_and_later_rolls_the_copied_seeds(tmp_path):
    for name in ("loans.csv", "open_invoices.csv"):
        shutil.copy(rs.SEEDS / name, tmp_path / name)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert rs.refresh(date(2026, 12, 19), tmp_path) == {"loans": 0, "open_invoices": 0}
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before  # untouched, byte for byte

    changed = rs.refresh(date(2027, 3, 15), tmp_path)
    assert changed["loans"] >= 2 and changed["open_invoices"] >= 1
    text = (tmp_path / "open_invoices.csv").read_text(encoding="utf-8")
    assert text.count("(synthetic)") == before["open_invoices.csv"].decode().count("(synthetic)")
    assert "\r" not in text and text.splitlines()[0] == before["open_invoices.csv"].decode().splitlines()[0]
    assert rs.refresh(date(2027, 3, 15), tmp_path) == {"loans": 0, "open_invoices": 0}  # idempotent
