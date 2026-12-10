# 0009: Public dashboard as a static page on GitHub Pages

**Context.** The Metabase dashboard answers Q1-Q4 but only runs on the developer's machine; reviewers cannot
see it without installing the stack (docs/dashboard-redesign.md §1). Hosting Metabase publicly would need a
server, a database reachable from the internet, credentials and ongoing cost.

**Decision.** Publish a single self-contained HTML page (inline CSS, JS, SVG charts and data; no CDN, no chart
library, no framework) built by `scripts/build_site.py` (`make site`) from the `marts` schema with the read-only
user, written to `docs/site/index.html` and served by GitHub Pages from `main` / `docs`. Metabase stays the
local, interactive tool and is relabelled to the same standard.

**Consequences.**
- Zero hosting: no server, no secrets, no public database; the page works from `file://` and offline.
- Reviewable and reproducible: the page is a build artefact of the warehouse; the numbers are traceable to
  marts queries, and an integration test builds it from the fixture-loaded database in CI.
- Not live: the page shows a snapshot and states "Data as of …" prominently. Refreshing it is a manual
  `make site` + commit (a scheduled rebuild could be added; publishing stays a deliberate step).
- Hand-written SVG charts are limited to four types with shared helpers to keep the code small.
