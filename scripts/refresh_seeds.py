"""Roll the synthetic Acme Trading GmbH seed dates forward so the treasury view stays current (ADR 0010).

    python scripts/refresh_seeds.py [--as-of YYYY-MM-DD]     # make refresh-seeds

Only dates that have passed move; everything else (amounts, currencies, labels) is left as it is.
- loans.csv: a `next_reset_date` on or before the as-of date moves forward by `reset_frequency_months` until it
  lies after it, so the last reset (next minus one period) is always in the past and has a benchmark rate.
- open_invoices.csv: an invoice whose `due_date` is before the as-of date is treated as settled and replaced by
  the same invoice issued later: both dates move by whole weeks (weekday and payment term kept) until the due
  date is on or after the as-of date. The invoice date then stays on or before the as-of date (terms are at
  least 7 days) and is moved off TARGET holidays, so an ECB reference rate exists for it.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import io
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT / "dbt/ecb_warehouse/seeds"


def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = (h + l_ - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def is_target_holiday(d: date) -> bool:
    """TARGET closing days (same rule as dim_date, ADR 0004)."""
    e = easter(d.year)
    fixed = {(1, 1), (5, 1), (12, 25), (12, 26)}
    return (d.month, d.day) in fixed or d in {e - timedelta(days=2), e + timedelta(days=1)}


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def roll_loan(next_reset: date, months: int, as_of: date) -> date:
    while next_reset <= as_of:
        next_reset = add_months(next_reset, months)
    return next_reset


def roll_invoice(invoice_date: date, due_date: date, as_of: date) -> tuple[date, date]:
    if due_date >= as_of:
        return invoice_date, due_date
    weeks = -(-(as_of - due_date).days // 7)  # ceil: smallest shift that brings the due date to as_of or later
    shift = timedelta(weeks=weeks)
    invoice_date, due_date = invoice_date + shift, due_date + shift
    while is_target_holiday(invoice_date):  # a week later keeps the weekday (25 Dec -> 1 Jan loops twice)
        invoice_date, due_date = invoice_date + timedelta(weeks=1), due_date + timedelta(weeks=1)
    if invoice_date > as_of:
        raise ValueError(f"payment term too short to roll: {invoice_date} > {as_of}")
    return invoice_date, due_date


def _rewrite(path: Path, update) -> int:
    """Apply update(row) -> bool (changed) to every row; keep the header, column order and string values."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    changed = sum(1 for r in rows if update(r))
    if changed:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        path.write_bytes(out.getvalue().encode("utf-8"))
    return changed


def refresh(as_of: date, seeds: Path = SEEDS) -> dict[str, int]:
    def loan(r: dict) -> bool:
        new = roll_loan(date.fromisoformat(r["next_reset_date"]), int(r["reset_frequency_months"]), as_of)
        changed = new.isoformat() != r["next_reset_date"]
        r["next_reset_date"] = new.isoformat()
        return changed

    def invoice(r: dict) -> bool:
        inv, due = roll_invoice(date.fromisoformat(r["invoice_date"]), date.fromisoformat(r["due_date"]), as_of)
        changed = due.isoformat() != r["due_date"]
        r["invoice_date"], r["due_date"] = inv.isoformat(), due.isoformat()
        return changed

    return {
        "loans": _rewrite(seeds / "loans.csv", loan),
        "open_invoices": _rewrite(seeds / "open_invoices.csv", invoice),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    changed = refresh(args.as_of)
    print(f"as of {args.as_of}: rolled {changed['loans']} loan(s), {changed['open_invoices']} invoice(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
