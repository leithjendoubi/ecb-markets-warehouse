"""Daily FX limit check for the treasury risk monitor (Q6, ADR 0011).

Reads marts.mart_fx_exposure_by_currency (built by dbt from SYNTHETIC company data, ADR 0010) and logs one
WARNING line per currency whose net FX loss is above its limit, or one INFO line when nothing is breached.
A breach is a business signal, not a pipeline failure: the check never fails the task because of it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

log = logging.getLogger("ecb_ingest.fx_limits")

BREACHES_SQL = """
select currency_code, as_of_date, loss_eur, max_loss_eur, limit_used_pct, pnl_7d_eur, open_invoices
from marts.mart_fx_exposure_by_currency
where is_limit_breached
order by limit_used_pct desc, currency_code
"""


@dataclass(frozen=True)
class Breach:
    currency_code: str
    as_of_date: date
    loss_eur: Decimal
    max_loss_eur: Decimal
    limit_used_pct: Decimal
    pnl_7d_eur: Decimal
    open_invoices: int

    def describe(self) -> str:
        return (
            f"{self.currency_code}: loss EUR {self.loss_eur:,.2f} vs limit EUR {self.max_loss_eur:,.2f} "
            f"({self.limit_used_pct}% used), 7-day P&L EUR {self.pnl_7d_eur:+,.2f}, "
            f"{self.open_invoices} open invoice(s), rates as of {self.as_of_date.isoformat()}"
        )


def fetch_breaches(conn) -> list[Breach]:
    return [Breach(*row) for row in conn.execute(BREACHES_SQL).fetchall()]


def report_breaches(breaches: list[Breach]) -> None:
    if not breaches:
        log.info("FX limits: no breaches (synthetic sample data)")
        return
    log.warning(
        "FX limits: %d breached (synthetic sample data): %s",
        len(breaches),
        ", ".join(b.currency_code for b in breaches),
    )
    for b in breaches:
        log.warning("FX limit breached - %s", b.describe())
