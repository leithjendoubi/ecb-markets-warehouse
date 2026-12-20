"""Build the public dashboard page docs/site/index.html from the warehouse marts.

    python scripts/build_site.py [--out docs/site/index.html] [--dbt-target dbt/ecb_warehouse/target]
    make site      # runs it inside the Airflow container and copies the page into docs/site/

Reads ONLY `marts.*`, connected as the read-only user (WAREHOUSE_RO_USER). Every figure on the page comes from
the JSON built here (the data contract); the template (site/template.html) only formats and draws.
`build.dbt_tests` comes from dbt's manifest.json; freshness thresholds from the dbt source definition.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "site/template.html"
DEFAULT_OUT = ROOT / "docs/site/index.html"
SOURCES_YML = ROOT / "dbt/ecb_warehouse/models/staging/_sources.yml"
PLACEHOLDER = "__DASHBOARD_DATA__"
MAX_JSON_BYTES = 1_000_000

FX_SERIES = ("USD", "GBP", "CHF", "JPY")
DATASET_LABELS = {"exr": "Exchange rates", "est": "€STR", "fm": "Key ECB rates", "hicp": "Inflation"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MINUS = "−"  # typographic minus sign

# ----------------------------------------------------------------------------------------------- formatting


def fmt_date(value: str | date | None) -> str:
    """'2026-09-16' -> '16 Sep 2026'."""
    if value is None:
        return "n/a"
    d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def fmt_month(value: str | date | None) -> str:
    """'2026-10' or a date -> 'Oct 2026'."""
    if value is None:
        return "n/a"
    text = value.isoformat() if isinstance(value, date) else str(value)
    year, month = int(text[:4]), int(text[5:7])
    return f"{MONTHS[month - 1]} {year}"


def fmt_signed(value: float | None, decimals: int, unit: str) -> str:
    """+0.21 % / −0.25 pp; zero has no sign; None -> 'n/a'."""
    if value is None:
        return "n/a"
    rounded = round(float(value), decimals)
    sign = "+" if rounded > 0 else (MINUS if rounded < 0 else "")
    return f"{sign}{abs(rounded):,.{decimals}f} {unit}"


def fmt_eur(value: float | None, *, signed: bool = False) -> str:
    """12345.6 -> '€12,346'; signed: '+€12,346' / '−€12,346'; >= 1 million -> '€12.7m'; None -> 'n/a'."""
    if value is None:
        return "n/a"
    v = float(value)
    body = f"€{abs(v) / 1e6:,.1f}m" if abs(v) >= 1e6 else f"€{abs(round(v)):,.0f}"
    if round(v) == 0:
        return "€0"
    if v < 0:
        return MINUS + body
    return ("+" if signed else "") + body


def treasury_summary(fx: list[dict], loans: list[dict], cash: list[dict]) -> dict[str, Any]:
    """Headline totals and sentences for "This week's exposure" (SYNTHETIC company data, ADR 0010).
    EUR amounts are added up; rates are only shown, never summed."""
    pnl = sum(r["pnl_eur"] for r in fx) if fx else None
    pnl_7d = sum(r["pnl_7d_eur"] for r in fx) if fx else None
    over = [r for r in fx if r["status"] == "breach"]
    close = [r for r in fx if r["status"] == "alert"]
    change = sum(r["annual_interest_change_eur"] for r in loans) if loans else None
    nxt = min(loans, key=lambda r: r["next_reset_date"]) if loans else None
    lost = sum(r["real_eur_lost_per_year"] for r in cash) if cash else None
    balance = sum(r["balance_eur"] for r in cash) if cash else None
    infl = cash[0] if cash else None

    def limit_text(rows: list[dict], word: str) -> str:
        return ", ".join(f"{r['code']} {word} ({float(r['limit_used_pct']):.0f} % of limit)" for r in rows)

    if over or close:
        limits = "; ".join(s for s in (limit_text(over, "over"), limit_text(close, "close")) if s)
    else:
        limits = "All currencies within their loss limits"
    n_loans = len(loans)
    return {
        "pnl_eur": pnl,
        "pnl_7d_eur": pnl_7d,
        "breaches": len(over),
        "alerts": len(close),
        "interest_change_eur": change,
        "cash_lost_eur": lost,
        "labels": {
            "pnl": fmt_eur(pnl, signed=True),
            "pnl_context": f"{fmt_eur(pnl_7d, signed=True)} in the last 7 days" if fx else "No open invoices",
            "limits": f"{len(over)} over · {len(close)} close" if fx else "n/a",
            "limits_context": limits if fx else "No open invoices",
            "interest": f"{fmt_eur(change, signed=True)} a year" if loans else "n/a",
            "interest_context": (
                f"If {'the loan resets' if n_loans == 1 else f'the {n_loans} loans reset'} at today's rates. Next: "
                f"{nxt['facility'].replace(' (synthetic)', '')} on {fmt_date(nxt['next_reset_date'])}"
                if nxt
                else "No loans"
            ),
            "cash": f"{fmt_eur(lost)} a year" if cash else "n/a",
            "cash_context": (
                f"Lost to inflation ({float(infl['hicp_yoy_pct']):.1f} % in {fmt_month(infl['hicp_month'])}) "
                f"on {fmt_eur(balance)} of cash"
                if infl
                else "No cash balances"
            ),
        },
    }


def decision_label(before: float | None, after: float | None) -> str:
    """Decision chip text for a deposit-rate change."""
    if before is None or after is None:
        return "n/a"
    delta = round(float(after) - float(before), 4)
    if delta > 0:
        return f"Raised {fmt_signed(delta, 2, 'pp')}"
    if delta < 0:
        return f"Cut {fmt_signed(delta, 2, 'pp')}"
    return "Unchanged"


def deposit_context(change_pp: float | None, change_date: str | None) -> str:
    """'Raised 0.25 pp on 16 Sep 2026' / 'Cut 0.25 pp on …'."""
    if change_pp is None or change_date is None:
        return "No change in the data"
    verb = "Raised" if change_pp > 0 else "Cut"
    return f"{verb} {abs(float(change_pp)):.2f} pp on {fmt_date(change_date)}"


def real_rate_sentence(real: float | None, estr: float | None, hicp: float | None, month: str | None) -> str:
    """One-sentence interpretation of the real €STR (Mini figure G)."""
    if real is None or estr is None or hicp is None or month is None:
        return "Not enough data to compute the real interest rate."
    period = fmt_month(month)
    base = f"In {period} the €STR averaged {float(estr):.2f} % while inflation was {float(hicp):.1f} %"
    if real < 0:
        return f"{base}: money-market savings lost purchasing power."
    if real > 0:
        return f"{base}: money-market savings beat inflation."
    return f"{base}: money-market savings just kept pace with inflation."


def fmt_age(hours: float | None) -> str:
    """Hours -> '45 min' / '3 h' / '2 days'."""
    if hours is None:
        return "n/a"
    if hours < 1:
        return f"{max(1, round(hours * 60))} min"
    if hours < 48:
        return f"{round(hours)} h"
    return f"{round(hours / 24)} days"


def freshness_status(age_hours: float | None, warn_hours: float, error_hours: float) -> str:
    """Same rule as dbt source freshness: fresh below warn, warn below error, otherwise error."""
    if age_hours is None or age_hours >= error_hours:
        return "error"
    return "warn" if age_hours >= warn_hours else "fresh"


# ----------------------------------------------------------------------------------------------- data access


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        f = float(value)
        return None if math.isnan(f) else f
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _rows(conn, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    cur = conn.execute(sql, params)
    names = [c.name for c in cur.description]
    return [{n: _plain(v) for n, v in zip(names, row, strict=True)} for row in cur.fetchall()]


def freshness_thresholds(path: Path = SOURCES_YML) -> tuple[float, float]:
    """warn/error hours from the dbt source definition of raw.exr (the same thresholds dbt checks)."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw = next(s for s in doc["sources"] if s["name"] == "raw")
    exr = next(t for t in raw["tables"] if t["name"] == "exr")
    hours = {"minute": 1 / 60, "hour": 1, "day": 24}

    def to_hours(rule: dict) -> float:
        return float(rule["count"]) * hours[rule["period"]]

    return to_hours(exr["freshness"]["warn_after"]), to_hours(exr["freshness"]["error_after"])


def dbt_test_count(target_dir: Path | None) -> int | None:
    """Number of data tests defined in the dbt project (manifest.json, written by every dbt command)."""
    if target_dir is None:
        return None
    path = Path(target_dir) / "manifest.json"
    if not path.exists():
        return None
    nodes = json.loads(path.read_text(encoding="utf-8")).get("nodes", {})
    return sum(1 for n in nodes.values() if n.get("resource_type") == "test")


def _spark(rows: list[dict], key: str) -> list[float | None]:
    return [r[key] for r in reversed(rows)]  # queries return newest first


def collect(conn, *, now: datetime, dbt_target: Path | None) -> dict[str, Any]:
    """Query the marts and assemble the data contract."""
    usd = _rows(
        conn,
        """
        select full_date, rate_per_eur, daily_return_pct from marts.fct_fx_rate_daily
        where currency_code = 'USD' order by full_date desc limit 30""",
    )
    policy = _rows(conn, "select full_date, dfr_pct from marts.fct_policy_rate_daily order by full_date desc limit 1")
    last_change = _rows(
        conn,
        """
        with d as (
            select full_date, dfr_pct, lag(dfr_pct) over (order by full_date) as dfr_before
            from marts.fct_policy_rate_daily
        )
        select full_date, dfr_pct - dfr_before as change_pp from d
        where dfr_before is not null and dfr_pct <> dfr_before order by full_date desc limit 1""",
    )
    dfr_spark = _rows(
        conn,
        """
        select month_start, dfr_month_end_pct from marts.mart_rates_monthly
        where dfr_month_end_pct is not null order by month_start desc limit 30""",
    )
    estr = _rows(conn, "select full_date, estr_pct from marts.fct_estr_daily order by full_date desc limit 30")
    hicp = _rows(
        conn,
        """
        select month_start, hicp_yoy_pct from marts.fct_inflation_monthly order by month_start desc limit 30""",
    )
    target = _rows(conn, "select max(inflation_target_pct) as target from marts.mart_rates_monthly")

    fx_ytd = _rows(
        conn,
        """
        select currency_code as code, currency_name as name, ytd_change_pct as ytd_pct, mtd_change_pct as mtd_pct
        from marts.mart_fx_performance
        where month_start = (select max(m.month_start) from marts.mart_fx_performance as m)
        order by ytd_change_pct desc nulls last, currency_code""",
    )
    fx_latest = _rows(
        conn,
        """
        select f.currency_code as code, c.currency_name as name, f.rate_per_eur as rate,
               f.daily_return_pct as change_1d_pct,
               round(f.vol_30d_pct * sqrt(cast(252 as numeric)), 2) as vol_30d_annualised_pct
        from marts.fct_fx_rate_daily as f
        inner join marts.dim_currency as c on f.currency_sk = c.currency_sk
        where f.full_date = (select max(m.full_date) from marts.fct_fx_rate_daily as m)
        order by c.currency_name""",
    )
    fx_rows = _rows(
        conn,
        """
        select full_date, currency_code, rate_per_eur from marts.fct_fx_rate_daily
        where currency_code = any(%s)
          and full_date > (select max(m.full_date) - interval '5 years' from marts.fct_fx_rate_daily as m)
        order by full_date""",
        (list(FX_SERIES),),
    )
    rates = _rows(
        conn,
        """
        select cast(date_trunc('week', p.full_date) as date) as week_start,
               (array_agg(p.dfr_pct order by p.full_date desc))[1] as deposit,
               round(avg(e.estr_pct), 3) as estr
        from marts.fct_policy_rate_daily as p
        left join marts.fct_estr_daily as e on p.full_date = e.full_date
        where p.full_date >= date '2019-10-01'
        group by 1 order by 1""",
    )
    decisions = _rows(
        conn,
        """
        with d as (
            select full_date, dfr_pct, lag(dfr_pct) over (order by full_date) as dfr_before
            from marts.fct_policy_rate_daily
        )
        select d.full_date as date, d.dfr_before as deposit_before, d.dfr_pct as deposit_after,
            (select e.estr_pct from marts.fct_estr_daily as e
             where e.full_date >= d.full_date order by e.full_date offset 4 limit 1) as estr_after_5d,
            round(((select f.rate_per_eur from marts.fct_fx_rate_daily as f
                    where f.currency_code = 'USD' and f.full_date >= d.full_date order by f.full_date offset 4 limit 1)
                 / (select f.rate_per_eur from marts.fct_fx_rate_daily as f
                    where f.currency_code = 'USD' and f.full_date < d.full_date order by f.full_date desc limit 1)
                 - 1) * 100, 3) as eurusd_change_5d_pct
        from d
        where d.dfr_before is not null and d.dfr_pct <> d.dfr_before and d.full_date >= date '2019-10-01'
        order by d.full_date desc limit 8""",
    )
    decision_points = _rows(
        conn,
        """
        with d as (
            select full_date, dfr_pct, lag(dfr_pct) over (order by full_date) as dfr_before
            from marts.fct_policy_rate_daily
        )
        select full_date as date, dfr_before as deposit_before, dfr_pct as deposit_after from d
        where dfr_before is not null and dfr_pct <> dfr_before and full_date >= date '2019-10-01'
        order by full_date""",
    )
    inflation = _rows(
        conn,
        """
        select month_start, hicp_yoy_pct, avg_estr_pct, real_estr_pct from marts.mart_rates_monthly
        where month_start >= date '2015-01-01' and hicp_yoy_pct is not null order by month_start""",
    )
    health = _rows(
        conn,
        """
        select dataset, max(latest_observation) as latest_observation,
               max(last_finished_at) filter (where successful_loads + no_data_loads > 0) as last_load,
               coalesce(sum(failed_loads) filter (where run_date_berlin >= current_date - 7), 0) as failed_7d
        from marts.mart_pipeline_health group by dataset order by dataset""",
    )
    run_stats = _rows(conn, "select median_run_seconds, runs_measured from marts.mart_pipeline_run_stats")
    treasury_fx = _rows(
        conn,
        """
        select currency_code as code, net_amount_fcy as net_fcy, pnl_eur, pnl_7d_eur, loss_eur, max_loss_eur,
               limit_used_pct, limit_status as status, as_of_date, data_label
        from marts.mart_fx_exposure_by_currency
        order by limit_used_pct desc, pnl_eur, currency_code""",
    )
    treasury_loans = _rows(
        conn,
        """
        select loan_id, facility, benchmark, next_reset_date, all_in_at_reset_pct, all_in_now_pct,
               annual_interest_change_eur, data_label
        from marts.mart_loan_repricing order by next_reset_date, loan_id""",
    )
    treasury_cash = _rows(
        conn,
        """
        select account, balance_eur, deposit_rate_pct, hicp_month, hicp_yoy_pct, real_rate_pct,
               real_eur_lost_per_year, data_label
        from marts.mart_cash_real_return order by real_eur_lost_per_year desc, account""",
    )

    as_of = usd[0]["full_date"] if usd else None
    fx_series: dict[str, Any] = {"dates": sorted({r["full_date"] for r in fx_rows})}
    index = {d: i for i, d in enumerate(fx_series["dates"])}
    for code in FX_SERIES:
        fx_series[code] = [None] * len(fx_series["dates"])
    for r in fx_rows:
        fx_series[r["currency_code"]][index[r["full_date"]]] = r["rate_per_eur"]

    warn_h, error_h = freshness_thresholds()
    health_out = []
    order = list(DATASET_LABELS)
    for h in sorted(health, key=lambda r: order.index(r["dataset"]) if r["dataset"] in order else len(order)):
        last = datetime.fromisoformat(h["last_load"].replace("Z", "+00:00")) if h["last_load"] else None
        age = (now - last).total_seconds() / 3600 if last else None
        health_out.append({
            "dataset": h["dataset"], "label": DATASET_LABELS.get(h["dataset"], h["dataset"]),
            "status": freshness_status(age, warn_h, error_h), "latest_observation": h["latest_observation"],
            "last_load": h["last_load"], "failed_7d": int(h["failed_7d"]),
            "load_age_text": fmt_age(age),
        })  # fmt: skip

    dep = policy[0] if policy else {}
    change = last_change[0] if last_change else {}
    infl = {
        "months": [r["month_start"][:7] for r in inflation],
        "hicp": [r["hicp_yoy_pct"] for r in inflation],
        "estr_avg": [r["avg_estr_pct"] for r in inflation],
        "real_estr": [r["real_estr_pct"] for r in inflation],
    }
    real_row = next((r for r in reversed(inflation) if r["real_estr_pct"] is not None), None)
    real_latest = (
        {
            "month": real_row["month_start"][:7], "value": real_row["real_estr_pct"],
            "estr_avg": real_row["avg_estr_pct"], "hicp": real_row["hicp_yoy_pct"],
            "sentence": real_rate_sentence(real_row["real_estr_pct"], real_row["avg_estr_pct"],
                                           real_row["hicp_yoy_pct"], real_row["month_start"][:7]),
        }
        if real_row else None
    )  # fmt: skip
    stats = run_stats[0] if run_stats else {}

    return {
        "as_of": as_of,
        "built_at": now.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "kpis": {
            "eurusd": {
                "value": usd[0]["rate_per_eur"] if usd else None,
                "change_1d_pct": usd[0]["daily_return_pct"] if usd else None,
                "date": as_of,
                "spark": _spark(usd, "rate_per_eur"),
            },
            "deposit_rate": {
                "value": dep.get("dfr_pct"),
                "date": dep.get("full_date"),
                "last_change_date": change.get("full_date"),
                "last_change_pp": change.get("change_pp"),
                "spark": _spark(dfr_spark, "dfr_month_end_pct"),
            },
            "estr": {
                "value": estr[0]["estr_pct"] if estr else None,
                "date": estr[0]["full_date"] if estr else None,
                "spark": _spark(estr, "estr_pct"),
            },
            "hicp": {
                "value": hicp[0]["hicp_yoy_pct"] if hicp else None,
                "month": hicp[0]["month_start"][:7] if hicp else None,
                "target": target[0]["target"] if target else None,
                "spark": _spark(hicp, "hicp_yoy_pct"),
            },
        },  # fmt: skip
        "fx_ytd": fx_ytd,
        "fx_latest": fx_latest,
        "fx_series": fx_series,
        "rates_series": {
            "dates": [r["week_start"] for r in rates],
            "deposit": [r["deposit"] for r in rates],
            "estr": [r["estr"] for r in rates],
        },
        "decisions": decisions,
        "decision_points": decision_points,
        "inflation": infl,
        "real_rate": real_latest,
        "health": health_out,
        "build": {
            "dbt_tests": dbt_test_count(dbt_target),
            "median_run_s": stats.get("median_run_seconds"),
            "runs_measured": stats.get("runs_measured"),
            "freshness_warn_hours": warn_h,
            "freshness_error_hours": error_h,
        },
        "treasury": {
            "data_label": "synthetic",
            "company": "Acme Trading GmbH",
            "as_of": treasury_fx[0]["as_of_date"] if treasury_fx else None,
            "fx": treasury_fx,
            "loans": treasury_loans,
            "cash": treasury_cash,
            **treasury_summary(treasury_fx, treasury_loans, treasury_cash),
        },
        "labels": build_labels(usd=usd, change=change, estr=estr, hicp=hicp, target=target, decisions=decisions),
    }


def build_labels(*, usd, change, estr, hicp, target, decisions) -> dict[str, Any]:
    """Pre-formatted sentences (formatting helpers are unit-tested here, not in JS)."""
    tgt = target[0]["target"] if target else None
    h = hicp[0] if hicp else {}
    above = None if tgt is None or h.get("hicp_yoy_pct") is None else h["hicp_yoy_pct"] > tgt
    return {
        "eurusd_change": f"{fmt_signed(usd[0]['daily_return_pct'], 2, '%')} vs previous day" if usd else "n/a",
        "eurusd_date": fmt_date(usd[0]["full_date"]) if usd else "n/a",
        "deposit_context": deposit_context(change.get("change_pp"), change.get("full_date")),
        "estr_context": f"Overnight interbank rate · {fmt_date(estr[0]['full_date'])}" if estr else "n/a",
        "hicp_context": (f"ECB target {tgt:.1f} % · {fmt_month(h.get('month_start'))}" if tgt is not None else "n/a"),
        "hicp_vs_target": None if above is None else ("above" if above else "at or below"),
        "decisions": [decision_label(d["deposit_before"], d["deposit_after"]) for d in decisions],
        "decision_dates": [fmt_date(d["date"]) for d in decisions],
    }


# ----------------------------------------------------------------------------------------------- contract

CONTRACT: dict[str, Any] = {
    "as_of": str, "built_at": str, "kpis": dict, "fx_ytd": list, "fx_latest": list, "fx_series": dict,
    "rates_series": dict, "decisions": list, "inflation": dict, "health": list, "build": dict, "treasury": dict,
}  # fmt: skip
KPI_KEYS = {
    "eurusd": {"value", "change_1d_pct", "date", "spark"},
    "deposit_rate": {"value", "last_change_date", "last_change_pp", "spark"},
    "estr": {"value", "date", "spark"},
    "hicp": {"value", "month", "target", "spark"},
}
ROW_KEYS = {
    "fx_ytd": {"code", "name", "ytd_pct", "mtd_pct"},
    "fx_latest": {"code", "name", "rate", "change_1d_pct", "vol_30d_annualised_pct"},
    "decisions": {"date", "deposit_before", "deposit_after", "estr_after_5d", "eurusd_change_5d_pct"},
    "health": {"dataset", "label", "status", "latest_observation", "last_load", "failed_7d"},
}


TREASURY_ROW_KEYS = {
    "fx": {"code", "net_fcy", "pnl_eur", "pnl_7d_eur", "limit_used_pct", "status", "data_label"},
    "loans": {"facility", "next_reset_date", "annual_interest_change_eur", "data_label"},
    "cash": {"account", "real_eur_lost_per_year", "data_label"},
}


def _check_treasury(tr: dict[str, Any]) -> list[str]:
    """The section must say it is synthetic, and so must every row it shows (ADR 0010)."""
    errors = [] if tr.get("data_label") == "synthetic" else ["treasury.data_label: must be 'synthetic'"]
    for section, keys in TREASURY_ROW_KEYS.items():
        for i, row in enumerate(tr.get(section, [])):
            if keys - set(row):
                errors.append(f"treasury.{section}[{i}]: missing {sorted(keys - set(row))}")
            elif row["data_label"] != "synthetic":
                errors.append(f"treasury.{section}[{i}]: data_label must be 'synthetic'")
    if any(r.get("status") not in {"ok", "alert", "breach"} for r in tr.get("fx", [])):
        errors.append("treasury.fx: status must be ok, alert or breach")
    return errors


def _check_kpis(kpis: dict[str, Any]) -> list[str]:
    errors = []
    for kpi, keys in KPI_KEYS.items():
        missing = keys - set(kpis.get(kpi, {}))
        if missing:
            errors.append(f"kpis.{kpi}: missing {sorted(missing)}")
        elif len(kpis[kpi]["spark"]) > 30:
            errors.append(f"kpis.{kpi}.spark: more than 30 points")
    return errors


def _check_rows(data: dict[str, Any]) -> list[str]:
    errors = [
        f"{section}[{i}]: missing {sorted(keys - set(row))}"
        for section, keys in ROW_KEYS.items()
        for i, row in enumerate(data[section])
        if keys - set(row)
    ]
    if len(data["decisions"]) > 8:
        errors.append("decisions: more than 8")
    if any(h.get("status") not in {"fresh", "warn", "error"} for h in data["health"]):
        errors.append("health: status must be fresh, warn or error")
    return errors


def _check_series(data: dict[str, Any]) -> list[str]:
    errors = []
    for name, series in (("fx_series", data["fx_series"]), ("rates_series", data["rates_series"])):
        n = len(series.get("dates", []))
        errors += [
            f"{name}.{k}: {len(v)} values for {n} dates" for k, v in series.items() if k != "dates" and len(v) != n
        ]
    n = len(data["inflation"].get("months", []))
    errors += [
        f"inflation.{k}: length differs from months"
        for k in ("hicp", "estr_avg", "real_estr")
        if len(data["inflation"].get(k, [])) != n
    ]
    return errors


def validate_contract(data: dict[str, Any]) -> list[str]:
    """Return a list of contract violations; empty means valid."""
    errors = [f"{key}: expected {typ.__name__}" for key, typ in CONTRACT.items() if not isinstance(data.get(key), typ)]
    if errors:
        return errors
    return _check_kpis(data["kpis"]) + _check_rows(data) + _check_series(data) + _check_treasury(data["treasury"])


# ----------------------------------------------------------------------------------------------- render


def render(data: dict[str, Any], template: str) -> str:
    if PLACEHOLDER not in template:
        raise ValueError(f"template has no {PLACEHOLDER} placeholder")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(payload.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError(f"embedded JSON is {len(payload)} bytes; the contract allows < 1 MB")
    return template.replace(PLACEHOLDER, payload.replace("</", "<\\/"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--dbt-target", default=os.environ.get("DBT_TARGET_PATH", "dbt/ecb_warehouse/target"))
    args = parser.parse_args(argv)

    import psycopg  # noqa: PLC0415 (keep the module importable for unit tests without a driver configured)

    conninfo = (
        f"host={os.environ.get('WAREHOUSE_HOST', 'localhost')} port={os.environ.get('WAREHOUSE_PORT', '5432')} "
        f"dbname={os.environ['WAREHOUSE_DB']} user={os.environ['WAREHOUSE_RO_USER']} "
        f"password={os.environ['WAREHOUSE_RO_PASSWORD']} application_name=build_site"
    )
    with psycopg.connect(conninfo) as conn:
        data = collect(conn, now=datetime.now(UTC), dbt_target=Path(args.dbt_target))
    problems = validate_contract(data)
    if problems:
        raise SystemExit("data contract violated: " + "; ".join(problems))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data, TEMPLATE.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    print(json.dumps({"out": str(out), "as_of": data["as_of"], "bytes": out.stat().st_size}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
