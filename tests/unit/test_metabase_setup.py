import importlib.util
import json
import re
import sys

from tests.conftest import ROOT

_spec = importlib.util.spec_from_file_location("metabase_setup", ROOT / "scripts/metabase_setup.py")
mb = importlib.util.module_from_spec(_spec)
sys.modules["metabase_setup"] = mb  # dataclasses resolve their module via sys.modules
_spec.loader.exec_module(mb)

SAMPLE = """
### How the euro moved this year (%)
<!-- card: {"display": "row", "x": "currency", "y": ["ytd_change_pct"], "row": 5, "col": 0, "w": 10, "h": 8,
     "columns": {"currency": "Currency", "ytd_change_pct": {"title": "Year to date", "decimals": 1, "suffix": " %"}},
     "colors": {"ytd_change_pct": "#1E3A8A"}} -->
```sql
select currency, ytd_change_pct
from marts.mart_fx_performance
```

<!-- text: {"text": "## Currencies", "row": 3, "col": 0, "w": 24, "h": 2} -->

### Hours since the newest rate
<!-- card: {"display": "scalar", "row": 46, "col": 0, "w": 6, "h": 4} -->
```sql
select 1 as x
```
"""


def test_parse_cards_with_layout_titles_and_colours():
    cards = mb.parse_dashboard_md(SAMPLE)
    assert [c.name for c in cards] == ["How the euro moved this year (%)", "Hours since the newest rate"]
    bar = cards[0]
    assert (bar.display, bar.x, bar.y, bar.row, bar.col, bar.w, bar.h) == (
        "row", "currency", ["ytd_change_pct"], 5, 0, 10, 8,
    )  # fmt: skip
    assert bar.sql.startswith("select currency") and "```" not in bar.sql
    vs = bar.visualization_settings()
    assert vs["graph.dimensions"] == ["currency"] and vs["graph.metrics"] == ["ytd_change_pct"]
    assert vs["column_settings"][json.dumps(["name", "ytd_change_pct"])] == {
        "column_title": "Year to date", "decimals": 1, "suffix": " %",
    }  # fmt: skip
    assert vs["column_settings"][json.dumps(["name", "currency"])] == {"column_title": "Currency"}
    assert vs["series_settings"]["ytd_change_pct"] == {"title": "Year to date", "color": "#1E3A8A"}
    assert cards[1].visualization_settings() == {"scalar.compact_primary_number": False}


def test_line_charts_are_not_pinned_to_zero():
    line = mb.Card(name="l", sql="select 1", display="line", x="d", y=["v"])
    assert line.visualization_settings()["graph.y_axis.unpin_from_zero"] is True
    assert line.visualization_settings()["graph.y_axis.auto_split"] is False


def test_parse_text_cards():
    assert mb.parse_text_cards(SAMPLE) == [mb.TextCard("## Currencies", 3, 0, 24, 2)]


def test_real_dashboard_doc_is_plain_english_and_reads_marts_only():
    doc = (ROOT / "docs/dashboard.md").read_text(encoding="utf-8")
    cards, texts = mb.parse_dashboard_md(doc), mb.parse_text_cards(doc)
    assert len(cards) >= 12 and {t.text.split("\n")[0] for t in texts} >= {
        "## Currencies", "## Interest rates", "## Inflation", "## Data freshness",
    }  # fmt: skip
    for c in cards:
        assert not re.search(r"\bQ[1-4]\b", c.name), c.name  # no internal codes in titles
        assert not re.search(r"\b[a-z]+_[a-z0-9_]+\b", c.name), c.name
        schemas = set(re.findall(r"\b(raw|staging|intermediate|ops|snapshots|marts)\.", c.sql))
        assert schemas == {"marts"}, (c.name, schemas)
        assert c.col + c.w <= 24, c.name  # Metabase grid is 24 columns wide
        if c.display != "scalar":  # every visible column of charts and tables has a readable title
            names = c.y + ([c.x] if c.x else [])
            for col in names or c.columns:
                assert c.columns.get(col, {}).get("title"), (c.name, col)
    assert sum(1 for c in cards if c.display == "scalar" and c.row == 0) == 4  # headline row (§7)
