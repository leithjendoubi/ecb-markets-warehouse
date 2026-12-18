"""Create/update the Metabase dashboards from docs/dashboard.md via the Metabase REST API (idempotent).

    python scripts/metabase_setup.py            # make dashboard
    python scripts/metabase_setup.py --public   # also enable a public link (used for the screenshot)

Steps: first-run setup (admin user from .env) -> warehouse connection as the read-only user (marts only)
-> for each dashboard in docs/dashboard.md (split at `<!-- dashboard: {...} -->` markers; the part before the
first marker is "ECB Markets Monitor"): one native SQL question per `###` card (titles, column names, units and
colours from its JSON settings) -> section text cards -> dashboard layout -> run every card once and fail if any
query errors -> archive questions that are no longer defined. Prints the dashboard URLs (and public URLs with
--public) as JSON on the last line.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_MD = ROOT / "docs/dashboard.md"
DASHBOARD_NAME = "ECB Markets Monitor"
LEGACY_NAMES = ("ECB Markets Warehouse",)  # earlier name; renamed in place so the dashboard id stays stable
DATABASE_NAME = "ECB Warehouse (marts)"
DEFAULT_DESCRIPTION = (
    "Euro exchange rates, ECB interest rates and euro-area inflation from the ECB Data Portal. "
    "Defined in docs/dashboard.md, created by scripts/metabase_setup.py."
)

_CARD = re.compile(
    r"^###\s+(?P<name>.+?)\s*\n<!--\s*card:\s*(?P<meta>\{.*?\})\s*-->\s*\n```sql\n(?P<sql>.*?)```", re.M | re.S
)
_TEXT = re.compile(r"<!--\s*text:\s*(?P<meta>\{.*?\})\s*-->", re.S)
_DASHBOARD = re.compile(r"^<!--\s*dashboard:\s*(?P<meta>\{.*?\})\s*-->", re.M | re.S)


@dataclass
class Card:
    name: str
    sql: str
    display: str = "table"
    x: str | None = None
    y: list[str] = field(default_factory=list)
    row: int = 0
    col: int = 0
    w: int = 12
    h: int = 6
    columns: dict[str, dict] = field(default_factory=dict)  # column -> {title, decimals, suffix, prefix}
    colors: dict[str, str] = field(default_factory=dict)

    def visualization_settings(self) -> dict:
        settings: dict = {}
        column_settings = {}
        for col, spec in self.columns.items():
            cs = {"column_title": spec["title"]} if spec.get("title") else {}
            cs.update({k: spec[k] for k in ("decimals", "suffix", "prefix") if k in spec})
            column_settings[json.dumps(["name", col])] = cs
        if column_settings:
            settings["column_settings"] = column_settings
        if self.display in {"line", "bar", "row"} and self.x:
            settings["graph.dimensions"] = [self.x]
            settings["graph.metrics"] = self.y
            settings["graph.x_axis.title_text"] = self.columns.get(self.x, {}).get("title", "")
            settings["graph.y_axis.title_text"] = ""
            series = {}
            for metric in self.y:
                s = {}
                if self.columns.get(metric, {}).get("title"):
                    s["title"] = self.columns[metric]["title"]
                if metric in self.colors:
                    s["color"] = self.colors[metric]
                if s:
                    series[metric] = s
            if series:
                settings["series_settings"] = series
            if self.display == "line":
                settings["graph.y_axis.unpin_from_zero"] = True  # FX levels near 1.0 look flat from zero
                settings["graph.y_axis.auto_split"] = False  # one shared axis: the series are compared
        if self.display == "scalar":
            settings["scalar.compact_primary_number"] = False
        return settings


@dataclass
class TextCard:
    text: str
    row: int
    col: int
    w: int
    h: int


def _columns(raw: dict) -> dict[str, dict]:
    return {c: ({"title": v} if isinstance(v, str) else dict(v)) for c, v in raw.items()}


def parse_dashboard_md(text: str) -> list[Card]:
    cards = []
    for m in _CARD.finditer(text):
        meta = json.loads(m.group("meta"))
        cards.append(
            Card(
                name=m.group("name").strip(),
                sql=m.group("sql").strip(),
                display=meta.get("display", "table"),
                x=meta.get("x"),
                y=list(meta.get("y", [])),
                row=int(meta.get("row", 0)),
                col=int(meta.get("col", 0)),
                w=int(meta.get("w", 12)),
                h=int(meta.get("h", 6)),
                columns=_columns(meta.get("columns", {})),
                colors=dict(meta.get("colors", {})),
            )
        )
    return cards


def parse_text_cards(text: str) -> list[TextCard]:
    out = []
    for m in _TEXT.finditer(text):
        meta = json.loads(m.group("meta"))
        out.append(TextCard(meta["text"], int(meta["row"]), int(meta["col"]), int(meta["w"]), int(meta["h"])))
    return out


@dataclass
class Dashboard:
    name: str
    description: str
    cards: list[Card]
    texts: list[TextCard]


def parse_dashboards(text: str) -> list[Dashboard]:
    """Split the doc at `<!-- dashboard: {"name": ..., "description": ...} -->` markers into dashboards."""
    markers = list(_DASHBOARD.finditer(text))
    parts = [(DASHBOARD_NAME, DEFAULT_DESCRIPTION, text[: markers[0].start()] if markers else text)]
    for i, m in enumerate(markers):
        meta = json.loads(m.group("meta"))
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        parts.append((meta["name"], meta.get("description", ""), text[m.end() : end]))
    return [Dashboard(n, d, parse_dashboard_md(s), parse_text_cards(s)) for n, d, s in parts]


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines from .env into os.environ (existing variables win). No extra dependency."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set (see .env.example)")
    return value


class Metabase:
    def __init__(self, base_url: str) -> None:
        self.http = httpx.Client(base_url=base_url.rstrip("/"), timeout=120)

    def call(self, method: str, path: str, **kw) -> dict | list:
        resp = self.http.request(method, path, **kw)
        if resp.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {resp.status_code}: {resp.text[:500]}")
        return resp.json() if resp.content else {}

    def login_or_setup(self, email: str, password: str) -> None:
        props = self.call("GET", "/api/session/properties")
        if not props.get("has-user-setup"):
            self.call(
                "POST",
                "/api/setup",
                json={
                    "token": props["setup-token"],
                    "user": {"email": email, "password": password, "first_name": "Admin", "last_name": "Local",
                             "site_name": "ECB Markets Warehouse"},
                    "prefs": {"site_name": "ECB Markets Warehouse", "allow_tracking": False},
                },
            )  # fmt: skip
            print("metabase: initial setup done", file=sys.stderr)
        session = self.call("POST", "/api/session", json={"username": email, "password": password})
        self.http.headers["X-Metabase-Session"] = session["id"]

    def ensure_database(self) -> int:
        details = {
            "host": os.environ.get("METABASE_WAREHOUSE_HOST", "postgres"),
            "port": 5432,
            "dbname": _env("WAREHOUSE_DB"),
            "user": _env("WAREHOUSE_RO_USER"),
            "password": _env("WAREHOUSE_RO_PASSWORD"),
            "ssl": False,
            "schema-filters-type": "inclusion",
            "schema-filters-patterns": "marts",
        }
        dbs = self.call("GET", "/api/database")
        dbs = dbs.get("data", dbs) if isinstance(dbs, dict) else dbs
        for db in dbs:
            if db["name"] == DATABASE_NAME:
                self.call("PUT", f"/api/database/{db['id']}", json={"details": details})
                return int(db["id"])
        db = self.call("POST", "/api/database", json={"engine": "postgres", "name": DATABASE_NAME, "details": details})
        return int(db["id"])

    def ensure_collection(self) -> int:
        """Find the collection (also under a legacy name, then renamed) or create it."""
        for name in (DASHBOARD_NAME, *LEGACY_NAMES):
            for c in self.call("GET", "/api/collection"):
                if c.get("name") == name and not c.get("archived"):
                    if name != DASHBOARD_NAME:
                        self.call("PUT", f"/api/collection/{c['id']}", json={"name": DASHBOARD_NAME})
                    return int(c["id"])
        return int(self.call("POST", "/api/collection", json={"name": DASHBOARD_NAME, "color": "#509EE3"})["id"])

    def archive_stale_cards(self, collection_id: int, keep: set[int]) -> list[str]:
        """Archive questions in our collection that are no longer defined in docs/dashboard.md."""
        stale = [
            c for c in self.call("GET", "/api/card", params={"f": "all"})
            if c.get("collection_id") == collection_id and not c.get("archived") and int(c["id"]) not in keep
        ]  # fmt: skip
        for c in stale:
            self.call("PUT", f"/api/card/{c['id']}", json={"archived": True})
        return [c["name"] for c in stale]

    def upsert_card(self, card: Card, db_id: int, collection_id: int) -> int:
        body = {
            "name": card.name,
            "display": card.display,
            "collection_id": collection_id,
            "visualization_settings": card.visualization_settings(),
            "dataset_query": {"type": "native", "native": {"query": card.sql}, "database": db_id},
        }
        existing = [
            c for c in self.call("GET", "/api/card", params={"f": "all"})
            if c["name"] == card.name and c.get("collection_id") == collection_id and not c.get("archived")
        ]  # fmt: skip
        if existing:
            self.call("PUT", f"/api/card/{existing[0]['id']}", json=body)
            return int(existing[0]["id"])
        return int(self.call("POST", "/api/card", json=body)["id"])

    def check_card(self, card_id: int, name: str) -> int:
        res = self.call("POST", f"/api/card/{card_id}/query")
        if res.get("status") != "completed" or res.get("error"):
            raise RuntimeError(f"card {name!r} failed: {res.get('error')}")
        return int(res.get("row_count", 0))

    def upsert_dashboard(self, dashboard: Dashboard, cards: list[tuple[int, Card]], collection_id: int) -> int:
        name, texts = dashboard.name, dashboard.texts
        names = (name, *LEGACY_NAMES) if name == DASHBOARD_NAME else (name,)
        dash_id = None
        for d in self.call("GET", "/api/dashboard", params={"f": "all"}):
            if d["name"] in names and not d.get("archived"):
                dash_id = int(d["id"])
        if dash_id is None:
            dash_id = int(
                self.call(
                    "POST",
                    "/api/dashboard",
                    json={"name": name, "collection_id": collection_id},
                )["id"]
            )  # fmt: skip
        description = dashboard.description
        dashcards = [
            {"id": -(i + 1), "card_id": cid, "row": c.row, "col": c.col, "size_x": c.w, "size_y": c.h,
             "parameter_mappings": [], "visualization_settings": {}}
            for i, (cid, c) in enumerate(cards)
        ]  # fmt: skip
        for j, t in enumerate(texts):
            dashcards.append({
                "id": -(len(cards) + j + 1), "card_id": None, "row": t.row, "col": t.col, "size_x": t.w,
                "size_y": t.h, "parameter_mappings": [],
                "visualization_settings": {
                    "virtual_card": {"name": None, "display": "text", "visualization_settings": {},
                                     "dataset_query": {}, "archived": False},
                    "text": t.text,
                },
            })  # fmt: skip
        self.call(
            "PUT", f"/api/dashboard/{dash_id}",
            json={"name": name, "description": description, "dashcards": dashcards},
        )  # fmt: skip
        return dash_id

    def public_link(self, dash_id: int) -> str:
        self.call("PUT", "/api/setting/enable-public-sharing", json={"value": True})
        return str(self.call("POST", f"/api/dashboard/{dash_id}/public_link")["uuid"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", action="store_true", help="enable and print a public dashboard link")
    args = parser.parse_args(argv)
    load_dotenv()

    base = os.environ.get("METABASE_URL", f"http://localhost:{os.environ.get('METABASE_PORT', '3000')}")
    dashboards = parse_dashboards(DASHBOARD_MD.read_text(encoding="utf-8"))
    if not all(d.cards for d in dashboards):
        raise SystemExit("a dashboard in docs/dashboard.md has no cards")
    mb = Metabase(base)
    mb.login_or_setup(_env("METABASE_ADMIN_EMAIL"), _env("METABASE_ADMIN_PASSWORD"))
    db_id = mb.ensure_database()
    collection_id = mb.ensure_collection()
    shown = os.environ.get("METABASE_DISPLAY_URL", base)  # host URL when run inside a container
    keep: set[int] = set()
    result: dict = {"dashboards": {}}
    for dashboard in dashboards:
        placed = []
        for card in dashboard.cards:
            cid = mb.upsert_card(card, db_id, collection_id)
            rows = mb.check_card(cid, card.name)
            print(f"card ok ({rows} rows): {card.name}", file=sys.stderr)
            placed.append((cid, card))
        dash_id = mb.upsert_dashboard(dashboard, placed, collection_id)
        keep |= {cid for cid, _ in placed}
        entry = {"url": f"{shown}/dashboard/{dash_id}", "cards": len(placed)}
        if args.public:
            entry["public_url"] = f"{shown}/public/dashboard/{mb.public_link(dash_id)}"
        result["dashboards"][dashboard.name] = entry
    for name in mb.archive_stale_cards(collection_id, keep):
        print(f"archived old card: {name}", file=sys.stderr)
    main_entry = result["dashboards"][DASHBOARD_NAME]
    result["dashboard_url"] = main_entry["url"]  # kept for scripts that read the first dashboard
    if args.public:
        result["public_url"] = main_entry["public_url"]
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
