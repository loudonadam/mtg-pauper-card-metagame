# MTG Pauper Card Metagame Analysis

An analysis of the Magic: The Gathering **Pauper** metagame over time — which cards and
archetypes are rising and falling. A small Python pipeline scrapes public competitive
results, aggregates card usage, and renders a single **self-contained interactive
dashboard** (no CDN, no build step, no external requests).

**Live dashboard:** <https://loudonadam.github.io/mtg-pauper-card-metagame/> (once GitHub Pages is enabled)

---

## The main deliverable — Meta-Change Dashboard

`index.html` is one self-contained file you can open directly or host anywhere. It lets you:

- Compare **any two periods** (quarterly or monthly) from **Jan 2024 → Nov 2026** (complete periods only).
- See the **top 20 gainers and top 20 losers** by field-share change (percentage points).
- Toggle **board**: Mainboard / Main+Side / Sideboard-only.
- Filter **source**: All / MTGO / Paper, with per-source copy counts.
- **Paper weight** slider — reweight paper copies relative to MTGO.
- **Placement weight** slider — 0 = every deck counts equally, 1 = inverse-rank (1st place weighs most). A "competitive lens."
- **Top 20 cards** in each of the two selected periods.
- **Meta-shift** breakdown by primary type, secondary type, playstyle tags, and CMC, with top-contributor hover popups.
- **Timeline bar chart** (total copies per period, colored MTGO vs Paper) that doubles as the period selector — click a bar to set period A/B.
- **Card trend** chart (click any card in a table).
- **Events sidebar** — every MTGO + paper event in the selected periods.

The public build (`index.html`) **excludes** the local-only AI analysis button. A local
build that includes it (`dashboard_meta.html`) is produced separately and git-ignored.

---

## Data & scope

- **Periods:** Jan 2024 → Nov 2026 (complete months/quarters only — the in-progress month/quarter is excluded).
- **Sources:**
  - **MTGO** challenges — top 32 finishers per event.
  - **Paper** (MTGTop8) — events with **50+ players**, top 32.
- **Boards:** mainboard and sideboard, tracked separately and combined.
- **Counting:** by **copy** (a card run 4× counts 4×), not by deck.
- **Excluded:** basic lands.

### Metrics

- **Field share** of a card = its copies ÷ total copies in the period (under the current board / source / weight settings).
- **Gainers / Losers** = top 20 by change in field share (pp) from period A → B.
- **Placement weight** = `1/rank` (inverse-rank): 1st = 1.0, 2nd = 0.5, …, 32nd ≈ 0.03. Blended with equal-weight by the slider.

---

## Pipeline (Python)

Scripts run with `py` (Windows) from the project directory, numbered in execution order.

| Step | Script | Purpose |
|------|--------|---------|
| 01 | `01_crawl_index.py` | Crawl the MTGTop8 paper event index |
| 02 | `02_fetch_decks.py` | Fetch paper decklists |
| 03 | `03_fetch_mtgo.py` | Fetch MTGO challenge decklists + placements |
| 17 | `17_crawl_paper.py` / `17b_crawl_paper_parallel.py` | (Re)crawl paper events |
| 18 | `18_quarterly_delta.py` | Build period tables (main / main+side / side), deltas, monthly similarity |
| 19 | `19_dashboard.py` | **Build the dashboard HTML** |
| 20 | `20_recover_missing.py` / `20_recover_paper_winners.py` | Backfill missing decks/placements |
| 21 | `21_card_meta.py` | Build `card_meta.json` (Scryfall: CMC, types, colors, tags) |

Steps 04–16 are the earlier diversity / cost / price analyses (see below).

### Regenerating the dashboard

```bash
py 21_card_meta.py                              # refresh card metadata (optional)
py 18_quarterly_delta.py                        # rebuild period tables + CSVs
py 19_dashboard.py                              # local dashboard (with AI button) -> dashboard_meta.html
py 19_dashboard.py --no-ai --out index.html     # public dashboard (no AI)      -> index.html
```

### Key outputs

- `index.html` — public dashboard (AI-free).
- `deltas_quarterly.csv`, `deltas_monthly.csv` — per-period card deltas.
- `period_summary.csv`, `period_cards.csv`, `similarity_monthly.csv`.
- `meta_change_report.md` — written report of the meta change.

---

## Other analyses (earlier in the project)

| Topic | Dashboard | Focus |
|-------|-----------|-------|
| Diversity | `dashboard.html` | How concentrated / deep card usage is |
| Cost (CMC) | `cost_dashboard.html` | How fast / slow the meta is + cost-reducer model |
| USD price | `price_dashboard.html` | How much the meta costs, vs CPI-U inflation |

---

## Data files (not in this repo)

Large data artifacts are git-ignored to keep the repo lean. They are regenerated from
public sources by the pipeline:

- `pauper.db` (~70 MB SQLite) — all crawled decks/placements.
- `period_event_cards.csv` (~55 MB) — per-event, per-card copies.
- `scryfall_oracle_cards.jsonl` (~25 MB) — raw Scryfall oracle dump.
- `card_meta.json` (~4.5 MB) — per-card CMC / types / colors / tags.

---

## Hosting

Free and public via GitHub Pages:

1. Repo **Settings → Pages → Source: "Deploy from a branch"** → branch `main`, folder `/ (root)`.
2. Live at <https://loudonadam.github.io/mtg-pauper-card-metagame/>.

Anyone with the link can view it. To update, regenerate `index.html` and push.
