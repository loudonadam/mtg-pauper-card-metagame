# Single-week walkthrough bundle — week of 2026-10-19

This bundle traces **one week** of the Pauper meta analysis from raw MTGO results to the final metrics, so the process and the underlying data can be vetted.

## How to read it

| File | What it shows |
|---|---|
| `01_raw_decks.md` / `.csv` | Every top-8 deck in the window, with full mainboard + sideboard lists (the raw input) |
| `02_per_week_aggregation.md` | Each of the 4 weeks aggregated separately |
| `03_rolling_window_sum.md` / `window_counts.csv` | The 4 weeks summed into one card→copies table (the analysis input) |
| `04_metrics.md` | Top 5 %, Top 25 %, Cards-to-50 %, Simpson — computed by hand from that table |
| `05_top10.md` | The final top-10 lists |

## The pipeline in one paragraph

MTGO event results (fetched via the MTGGoldfish index) are stored in `pauper.db`. For the week of **2026-10-19**, we take the rolling 4-week window (2026-09-28, 2026-10-05, 2026-10-12, 2026-10-19), keep every **top-8 finish** (216 decks), drop basic lands, and sum each card's copies across all decks (main+side and main-only variants). The four diversity metrics and the top-10 list are then computed from that single card→copies table.


## Notes & exclusions

- **Top-8 finishes only** (`final_rank <= 8`), per the agreed scope.

- **Basic lands excluded** (the 10 basic land names, incl. snow-covered).

- Sideboards are **included** in the main+side variant and **excluded** in the main-only variant.

- Weeks are anchored on **Mondays** (the week an MTGO event's date falls in); the window spans from the first Monday to 6 days after the anchor.

- A card's `qty` is the number of copies in the deck (1, 2, or 4), counted as-is.


## Where the numbers come from

- Raw fetch: `03_fetch_mtgo.py` → `pauper.db` (tables `mtgo_events`, `mtgo_decks`, `mtgo_deck_cards`).

- Metric engine (all 146 weeks): `04_analyze.py` → `analysis_top8.csv`.

- This bundle: `08_bundle.py` (the script that generated these files).
