"""Unit tests for scripts/build_site.py: formatting helpers, data contract, rendering (spec D6)."""

import copy
import importlib.util
import json
import re
import sys
from datetime import date

import pytest

from tests.conftest import ROOT

_spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts/build_site.py")
bs = importlib.util.module_from_spec(_spec)
sys.modules["build_site"] = bs
_spec.loader.exec_module(bs)

MINUS = "−"

# An example data-contract object (one row per list).
CONTRACT_EXAMPLE = {
    "as_of": "2026-11-23",
    "built_at": "2026-11-24T15:00:00Z",
    "kpis": {
        "eurusd": {"value": 1.0915, "change_1d_pct": -0.21, "date": "2026-11-23", "spark": [1.09] * 30},
        "deposit_rate": {"value": 2.5, "last_change_date": "2026-09-16", "last_change_pp": 0.25, "spark": []},
        "estr": {"value": 2.441, "date": "2026-11-23", "spark": []},
        "hicp": {"value": 4.0, "month": "2026-10", "target": 2.0, "spark": []},
    },
    "fx_ytd": [{"code": "USD", "name": "US dollar", "ytd_pct": -6.8, "mtd_pct": -1.1}],
    "fx_latest": [
        {"code": "USD", "name": "US dollar", "rate": 1.0915, "change_1d_pct": -0.21, "vol_30d_annualised_pct": 4.76}
    ],
    "fx_series": {"dates": ["2021-11-24"], "USD": [1.13], "GBP": [0.84], "CHF": [1.04], "JPY": [129.5]},
    "rates_series": {"dates": ["2019-10-04"], "deposit": [-0.5], "estr": [-0.548]},
    "decisions": [
        {
            "date": "2026-09-16",
            "deposit_before": 2.25,
            "deposit_after": 2.5,
            "estr_after_5d": 2.44,
            "eurusd_change_5d_pct": -0.66,
        }
    ],  # fmt: skip
    "inflation": {"months": ["2015-01"], "hicp": [-0.6], "estr_avg": [None], "real_estr": [None]},
    "health": [
        {
            "dataset": "exr",
            "label": "Exchange rates",
            "status": "fresh",
            "latest_observation": "2026-11-23",
            "last_load": "2026-11-24T13:36:00Z",
            "failed_7d": 0,
        }
    ],  # fmt: skip
    "build": {"dbt_tests": 115, "median_run_s": 27.9},
    "treasury": {
        "data_label": "synthetic",
        "fx": [
            {
                "code": "CNY",
                "net_fcy": -3800000.0,
                "pnl_eur": -19663.59,
                "pnl_7d_eur": -4449.04,
                "limit_used_pct": 131.1,
                "status": "breach",
                "data_label": "synthetic",
            }
        ],
        "loans": [
            {
                "facility": "Term loan (synthetic)",
                "next_reset_date": "2027-03-01",
                "annual_interest_change_eur": 16250.0,
                "data_label": "synthetic",
            }
        ],
        "cash": [
            {"account": "Operating account (synthetic)", "real_eur_lost_per_year": 118400.0, "data_label": "synthetic"}
        ],
    },  # fmt: skip
}

FX = [
    {"code": "CNY", "pnl_eur": -19663.59, "pnl_7d_eur": -4449.04, "limit_used_pct": 131.1, "status": "breach"},
    {"code": "CHF", "pnl_eur": -4823.52, "pnl_7d_eur": -1065.35, "limit_used_pct": 80.4, "status": "alert"},
    {"code": "USD", "pnl_eur": 16858.92, "pnl_7d_eur": 4272.89, "limit_used_pct": 0.0, "status": "ok"},
]  # fmt: skip
LOANS = [
    {"facility": "Revolving credit facility (synthetic)", "next_reset_date": "2027-01-15",
     "annual_interest_change_eur": 120.0},
    {"facility": "Term loan (synthetic)", "next_reset_date": "2027-03-01", "annual_interest_change_eur": 16250.0},
]  # fmt: skip
CASH = [
    {"balance_eur": 3200000.0, "real_eur_lost_per_year": 118400.0, "hicp_yoy_pct": 3.7, "hicp_month": "2026-11-01"},
    {"balance_eur": 4000000.0, "real_eur_lost_per_year": 60000.0, "hicp_yoy_pct": 3.7, "hicp_month": "2026-11-01"},
]  # fmt: skip


# ------------------------------------------------------------------ formatting helpers


@pytest.mark.parametrize(
    ("value", "expected"),
    [("2026-09-16", "16 Sep 2026"), (date(2026, 1, 3), "3 Jan 2026"), ("2026-11-24T13:36:00Z", "24 Nov 2026"),
     (None, "n/a")],
)  # fmt: skip
def test_fmt_date(value, expected):
    assert bs.fmt_date(value) == expected


def test_fmt_month():
    assert bs.fmt_month("2026-10") == "Oct 2026"
    assert bs.fmt_month(date(2015, 1, 1)) == "Jan 2015"


@pytest.mark.parametrize(
    ("value", "decimals", "unit", "expected"),
    [(0.21, 2, "%", "+0.21 %"), (-0.214, 2, "%", f"{MINUS}0.21 %"), (0.0, 2, "%", "0.00 %"),
     (-0.25, 2, "pp", f"{MINUS}0.25 pp"), (1234.5, 1, "%", "+1,234.5 %"), (None, 2, "%", "n/a")],
)  # fmt: skip
def test_fmt_signed_uses_sign_and_unit(value, decimals, unit, expected):
    assert bs.fmt_signed(value, decimals, unit) == expected


def test_decision_and_deposit_labels():
    assert bs.decision_label(2.25, 2.5) == "Raised +0.25 pp"
    assert bs.decision_label(2.5, 2.25) == f"Cut {MINUS}0.25 pp"
    assert bs.decision_label(2.5, 2.5) == "Unchanged"
    assert bs.deposit_context(0.25, "2026-09-16") == "Raised 0.25 pp on 16 Sep 2026"
    assert bs.deposit_context(-0.25, "2025-06-11") == "Cut 0.25 pp on 11 Jun 2025"
    assert bs.deposit_context(None, None) == "No change in the data"


def test_real_rate_sentence():
    assert bs.real_rate_sentence(-1.56, 2.44, 4.0, "2026-10") == (
        "In Oct 2026 the €STR averaged 2.44 % while inflation was 4.0 %: money-market savings lost purchasing power."
    )
    assert bs.real_rate_sentence(0.5, 2.5, 2.0, "2025-01").endswith("beat inflation.")
    assert bs.real_rate_sentence(None, 2.5, 2.0, "2025-01").startswith("Not enough data")


@pytest.mark.parametrize(("hours", "expected"), [(0.5, "30 min"), (1.2, "1 h"), (30, "30 h"), (72, "3 days")])
def test_fmt_age(hours, expected):
    assert bs.fmt_age(hours) == expected


@pytest.mark.parametrize(("age", "expected"), [(2, "fresh"), (24, "warn"), (71.9, "warn"), (72, "error"),
                                               (None, "error")])  # fmt: skip
def test_freshness_status_uses_dbt_rule(age, expected):
    assert bs.freshness_status(age, 24, 72) == expected


def test_freshness_thresholds_come_from_the_dbt_source_definition():
    assert bs.freshness_thresholds() == (24.0, 72.0)


def test_dbt_test_count_from_manifest(tmp_path):
    nodes = {"test.p.a": {"resource_type": "test"}, "model.p.m": {"resource_type": "model"},
             "test.p.b": {"resource_type": "test"}}  # fmt: skip
    (tmp_path / "manifest.json").write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
    assert bs.dbt_test_count(tmp_path) == 2
    assert bs.dbt_test_count(tmp_path / "missing") is None
    assert bs.dbt_test_count(None) is None


@pytest.mark.parametrize(
    ("value", "signed", "expected"),
    [
        (19663.59, False, "€19,664"),
        (-3321.23, True, f"{MINUS}€3,321"),
        (2557.38, True, "+€2,557"),
        (0.4, True, "€0"),
        (12700000, False, "€12.7m"),
        (None, False, "n/a"),
    ],
)
def test_fmt_eur(value, signed, expected):
    assert bs.fmt_eur(value, signed=signed) == expected


def test_treasury_summary_totals_and_sentences():
    s = bs.treasury_summary(FX, LOANS, CASH)
    assert s["pnl_eur"] == pytest.approx(-7628.19)  # EUR amounts are summed across currencies
    assert (s["breaches"], s["alerts"]) == (1, 1)
    assert s["interest_change_eur"] == pytest.approx(16370.0)
    assert s["cash_lost_eur"] == pytest.approx(178400.0)
    labels = s["labels"]
    assert labels["pnl"] == f"{MINUS}€7,628"
    assert labels["pnl_context"] == f"{MINUS}€1,241 in the last 7 days"
    assert labels["limits"] == "1 over · 1 close"
    assert labels["limits_context"] == "CNY over (131 % of limit); CHF close (80 % of limit)"
    assert labels["interest"] == "+€16,370 a year"
    assert labels["interest_context"] == (
        "If the 2 loans reset at today's rates. Next: Revolving credit facility on 15 Jan 2027"
    )
    assert labels["cash"] == "€178,400 a year"
    assert labels["cash_context"] == "Lost to inflation (3.7 % in Nov 2026) on €7.2m of cash"


def test_treasury_summary_without_breaches_or_data():
    ok = [dict(FX[2])]
    assert bs.treasury_summary(ok, [], [])["labels"]["limits_context"] == "All currencies within their loss limits"
    empty = bs.treasury_summary([], [], [])
    assert empty["pnl_eur"] is None and empty["labels"]["interest"] == "n/a" and empty["labels"]["cash"] == "n/a"


# ------------------------------------------------------------------ data contract


def test_spec_example_satisfies_the_contract():
    assert bs.validate_contract(CONTRACT_EXAMPLE) == []


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.pop("kpis"), "kpis"),
        (lambda d: d["kpis"]["eurusd"].pop("spark"), "kpis.eurusd"),
        (lambda d: d["kpis"]["estr"].update(spark=[1.0] * 31), "more than 30"),
        (lambda d: d["fx_series"].update(USD=[1.0, 2.0]), "fx_series.USD"),
        (lambda d: d["decisions"][0].pop("estr_after_5d"), "decisions[0]"),
        (lambda d: d["health"][0].update(status="green"), "status"),
        (lambda d: d["inflation"].update(hicp=[]), "inflation.hicp"),
        (lambda d: d.update(decisions=d["decisions"] * 9), "more than 8"),
        (lambda d: d.pop("treasury"), "treasury"),
        (lambda d: d["treasury"].update(data_label="real"), "treasury.data_label"),
        (lambda d: d["treasury"]["fx"][0].update(data_label="real"), "treasury.fx[0]"),
        (lambda d: d["treasury"]["loans"][0].pop("facility"), "treasury.loans[0]"),
        (lambda d: d["treasury"]["fx"][0].update(status="red"), "ok, alert or breach"),
    ],
)
def test_contract_violations_are_reported(mutate, message):
    data = copy.deepcopy(CONTRACT_EXAMPLE)
    mutate(data)
    problems = bs.validate_contract(data)
    assert problems and any(message in p for p in problems), problems


# ------------------------------------------------------------------ rendering


def test_render_embeds_json_and_escapes_script_end():
    data = copy.deepcopy(CONTRACT_EXAMPLE)
    data["fx_ytd"][0]["name"] = "</script><b>x"
    html = bs.render(data, f"<script id=d type=application/json>{bs.PLACEHOLDER}</script>")
    assert "</script><b>" not in html.split("application/json>", 1)[1].rsplit("</script>", 1)[0]
    payload = html.split("application/json>", 1)[1].rsplit("</script>", 1)[0]
    assert json.loads(payload)["fx_ytd"][0]["name"] == "</script><b>x"


def test_render_requires_placeholder_and_size_limit():
    with pytest.raises(ValueError, match="placeholder"):
        bs.render(CONTRACT_EXAMPLE, "<html></html>")
    big = copy.deepcopy(CONTRACT_EXAMPLE)
    big["fx_series"] = {"dates": ["2020-01-01"] * 200_000}
    with pytest.raises(ValueError, match="1 MB"):
        bs.render(big, bs.PLACEHOLDER)


def test_template_is_self_contained():
    """No external scripts, styles, fonts or images: the page must work from file:// with no network."""
    html = (ROOT / "site/template.html").read_text(encoding="utf-8")
    assert bs.PLACEHOLDER in html
    for needle in ("<script src", "@import", "url(http", 'src="http', "fetch(", "XMLHttpRequest"):
        assert needle not in html, needle
    for link in re.findall(r"<link[^>]*>", html):  # only inline data: links (the empty favicon) are allowed
        assert 'href="data:' in link, link


def test_fx_table_shows_annualised_volatility_like_metabase():
    """The page and the Metabase Q1 card quote the same number: 30-day volatility x sqrt(252)."""
    assert "vol_30d_annualised_pct" in bs.ROW_KEYS["fx_latest"]
    assert "vol_30d_pct" not in bs.ROW_KEYS["fx_latest"]
    template = (ROOT / "site/template.html").read_text(encoding="utf-8")
    assert "30-day volatility (annualised)" in template
    assert "(daily" not in template
    dashboard = (ROOT / "docs/dashboard.md").read_text(encoding="utf-8")
    formula = "vol_30d_pct * sqrt(cast(252 as numeric)), 2) as vol_30d_annualised_pct"
    assert formula in dashboard
    assert formula in (ROOT / "scripts/build_site.py").read_text(encoding="utf-8")
