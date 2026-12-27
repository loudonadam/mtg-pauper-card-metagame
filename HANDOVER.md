# HANDOVER — Pauper Card Meta Analysis

> Written 2026-11-30 by the agent that resumed from the previous handoff.
> Read top to bottom. Everything marked **DONE** is verified and should not be redone.

---

## 1. Project overview

Analyze the MTG Pauper metagame using MTGO competitive results (top-8 finishes),
Jan 2024 – Nov 2026 (146 ISO weeks), rolling 4-week window, two variants
(mainboard vs main+sideboard), basic lands excluded, card copies counted (not decks).

Three analyses have been built, each with a self-contained interactive HTML dashboard:

1. **Diversity** — how concentrated/deep card usage is (Top 5/25, Cards-to-50%, Simpson).
2. **Cost (CMC)** — how fast/slow the meta is, with a "full reduction" cost-reducer model.
3. **USD price** — how much the meta costs to buy, with a CPI-U inflation comparison line.

The user is non-expert on technical detail: the agent drives technical decisions,
the user reviews/approves direction and deliverables. The user likes being asked
to approve metric sets and assumptions before finalizing.

---

## 2. User preferences & constraints (from the user's own messages)

- Scope: MTGO events, **top-8 finishes only**, **2024-01 → 2026-11** (146 ISO weeks),
  rolling 4-week window, `main` vs `main+side` variants, exclude basic lands,
  count copies not decks.
- Keep all events/decks in the raw data; filter later. Keep sideboard (compare with/without).
- Interactive **self-contained HTML dashboards** (no external dependencies), mirroring
  `dashboard.html` / `cost_dashboard.html`: click a week → stats + top cards below;
  check/uncheck metrics; scale toggle; highlight most/least extreme periods;
  drag-to-zoom; prev/next week buttons.
- **Diversity metrics narrowed to 4:** Top 5, Top 25, Cards-to-50%, Simpson (user instruction:
  "redo the analysis, but only using Top 5, Top 25, Cards to 50, and Simpson").
- **Cost-reducer handling:** "assume each card like this is getting the full cost reduction"
  + "share me a list of the assumptions you made for cost reducers to approve after"
  → 25-card list built and presented; **still pending user approval**.
- **New CMC metrics:** "I want to create better metrics of average CMC. Like avg/median of
  top 25/50 % of all cards." → implemented (see §6.1).
- **Third analysis (current):** USD cost of the Pauper meta over the same 146 weeks,
  price data from the **Pauper Meta Price** project, **must include a comparative
  inflation line**.
- User asked (earlier) to double-check assumptions/calculations and was surprised by
  week-to-week metric variation even with rolling windows — answer: variation is real
  (new formats/set releases, event count swings, decklist churn); rolling 4 weeks only
  smooths, doesn't eliminate. Small-event weeks have fewer decks → noisier.

---

## 3. Environment & tooling gotchas (IMPORTANT)

- **Windows console is cp1252** — avoid non-ASCII characters in `print()` statements;
  keep all files UTF-8.
- Run Python with `py` (not `python`). `shell_command` workdir must be exactly
  `C:/Users/loudonadam/Desktop/Projects/Pauper Card Meta Analysis`.
- **`run_python` sandbox cannot read host files by Windows path** — stage files in,
  or run host Python via `shell_command`.
- **Node v24.21.0 is available** — validate dashboard JS with `node --check`
  (extract the `<script>` body or test the generated HTML's inline script).
- **matplotlib/numpy NOT installed** in host Python — dashboards are hand-rolled SVG/JS
  (no charting libs), which is also why they're self-contained.
- **Scryfall API requires BOTH `User-Agent` AND `Accept` headers** (400 without both).
  Bulk file download is the robust path (already done — see `scryfall_costs.json`).
- **Pauper Meta Price project is read-only** (no write access granted; read access works).
- Card Kingdom API key (already embedded in the Pauper Meta Price project's code):
  `3698443f24854e37b7c5451168043770`. Not needed for our work — the 73 MB pricelist is
  **cached** at
  `C:\Users\loudonadam\Desktop\Projects\Pauper Meta Price\dashboard\ck_pricelist.json`
  (snapshot dated **2026-09-09**), so no re-fetch is needed.

---

## 4. Data foundation (DONE — do not redo)

### Pipeline
- `01_crawl_index.py`, `02_fetch_decks.py`, `03_fetch_mtgo.py` — MTGGoldfish event index
  → MTGO embedded JSON → SQLite.
- **`pauper.db`** (SQLite, ~57 MB):
  - `mtgo_events(event_id, mtgo_url, name, event_date, player_count, n_decklists, ...)`
  - `mtgo_decks(decktournamentid, event_id, player, final_rank, score, ..., main_count, side_count)` — 18,761 decks
  - `mtgo_deck_cards(decktournamentid, card_name, qty, is_sideboard (0/1), docid, cardset, rarity)` — 456,884 rows
- **`04_analyze.py`** — the diversity engine; **source of truth** for deck selection,
  rolling window, and variant logic. All later scripts reuse its exact SQL/selection rules:
  `final_rank <= 8`, `event_date BETWEEN '2024-01-01' AND '2026-11-24'`,
  `rarity <> 'BASIC_LAND'` + explicit basic-land name exclusion, `is_sideboard IN (0)` or `IN (0,1)`.
- **Top-8 population in range: 3,888 decks.**
- **`scryfall_costs.json`** — 1,227/1,227 unique top-8 cards with `cmc`, `mana_cost`,
  `oracle_text` (8 cards had costs manually recovered; see §9).

### Diversity outputs (DONE)
- `analysis_top8.csv`, `topN_top8_main.csv`, `topN_top8_main+side.csv` (top-10 cards/week)
- `dashboard.html` + `07_dashboard.py` (diversity dashboard)
- `report_top8.md`, `EXPLAINER.md`, `walkthrough_2026-10-19.md`, `bundle_2026-10-19/`
  (single-week walkthrough deliverable — user vetted the process)

---

## 5. Decisions — status

### User-approved
- Scope, variants, rolling window, dashboard style (see §2).
- Diversity metric set = Top 5, Top 25, Cards-to-50%, Simpson.
- "assume each card like this is getting the full cost reduction" concept.
- New CMC metrics idea (avg/median of top 25%/50% of cards).
- USD analysis using the Pauper Meta Price project + **inflation line required**.

### Agent-decided (flag to user where noted)
- **CMC top25/50 interpretation (implemented, NOT yet confirmed by user):**
  "top 25%/50% of cards" = rank the rolling window's distinct cards by copy count,
  keep the top 25% / top 50% **by card count**, then compute **copy-weighted** avg +
  median CMC over that subset. Alternative reading (top 25% of *copies*, cumulative
  threshold) was rejected as the default. State this clearly when presenting.
- **USD price source:** single current Card Kingdom snapshot (2026-09-09).
  **CRITICAL CAVEAT:** CK exposes no reliable long price-history API, so week-to-week
  deck-cost differences reflect **meta composition change, not price movement over time**.
  Must be disclosed in the price dashboard + EXPLAINER.
- **Inflation line:** real BLS CPI-U (all items, U.S. city average, **not** seasonally
  adjusted, 1982-84=100), monthly Jan 2024–Oct 2026, each week mapped to its calendar
  month, indexed to **Jan 2024 = 100**. (Oct 2025 interpolated — not published in the
  source table; Nov/Dec 2026 hold the Oct 2026 value. Documented in `15_price_metrics.py`.)
- **USD metric set (implemented):** per week per variant: `n_decks`, `avg_deck` (mean
  total deck cost), `median_deck`, `avg_card` (copy-weighted spend/copies),
  `priced_pct` (coverage), plus `cpi_index`. Plus top-10 cards by **total spend** per week.

### Still pending user approval
1. Reducer assumptions (25 cards, full-reduction, floor-at-1) — presented, no response yet.
2. CMC top25/50 card-count interpretation — implemented, needs confirmation.
3. Single-snapshot price source caveat — needs acknowledgment.
4. CPI approach (real BLS data, Jan 2024 = 100) — implemented, needs acknowledgment.

---

## 6. Current task — state of work

### 6.1 Better CMC metrics — **DONE (engine + CSV)**
- `13_cost_metrics.py` extended with `avg_cmc_top25`, `median_cmc_top25`,
  `avg_cmc_top50`, `median_cmc_top50` (and the `_r` reduced-model variants),
  for both variants, 146 weeks.
- **`cost_top8.csv` regenerated and verified** (146 weeks × 2 variants, 0 null CMC).
  Spot check (mainboard, printed): first week avg=2.21 / top25=2.47 / top50=2.26;
  mid 2025 avg=2.08 / top25=2.10 / top50=2.08; last week avg=2.18 / top25=2.29 / top50=2.24.
  Reduced model runs ~0.4–0.5 lower.
- **NOT done:** `14_cost_dashboard.py` does **not** yet include the 4 new metrics
  (missing from `METRIC_COLS`, `metricLabels`, `metricUnit`, `COLORS`, chips).
  `cost_dashboard.html` is the older metric set.

### 6.2 USD price analysis — **DONE (metrics + CSVs), dashboard NOT built**
- **`15_price_metrics.py`** created and **run successfully** (4 s; loads 73 MB pricelist,
  builds a 33,456-card price map).
  - Reuses the Pauper Meta Price project's `PriceResolver` logic verbatim
    (fold/normalize, foil + named-variant exclusion, fuzzy fallback cutoff 0.90).
  - Per-deck costs computed from `pauper.db` (same 3,888 top-8 decks), rolling 4-week
    window, both variants.
  - CPI-U monthly table embedded (source: BLS release 2026-10-14 + cpichart.com
    cross-check; values 308.417 Jan 2024 → 337.511 Oct 2026).
  - **Outputs written & spot-checked:**
    - `price_top8.csv` — 146 weeks. Sample: 2024-01-01 main avg deck **$131.29**,
      median $128.36, avg card $2.68, coverage 100%, CPI 100.0; 2026-11-23 main avg
      $129.12, median $137.22, avg card $2.66, coverage 98.97%, CPI 109.43.
      main+side runs ~$70 higher (e.g. $200–207).
    - `price_topcards_main.csv` / `price_topcards_ms.csv` — top-10 cards by **total
      spend** per week (name, copies, unit price, spend). Week-1 top: Lórien Revealed
      ($239.60), Mental Note ($194.85), Counterspell ($175.56), Lotus Petal ($171.96).
  - **Unpriced cards (mainboard copies 2024–26):** Twinned Vision (163),
    Darval, Whose Web Protects (50), Wonderweave Aerialist (38), Skittering Kitten (25),
    Wekhdu, Midnight Hunter (6), "Name Sticker" Goblin (4), Leyline Weaver (2),
    Blessed Ghoul (2), Spore Cloud (1), Photosynthetic Physician (1).
    These are mostly the same obscure/errata cards whose CMC was manually recovered
    (§9). Coverage is ~99%+ of copies; they count as $0 in deck totals (slight
    understatement). **Decision point:** either document as-is, or assign manual
    prices (e.g. from TCGplayer) — ask user if they care (impact is tiny).
- **NOT done:** the price dashboard (would be `16_price_dashboard.py` →
  `price_dashboard.html`), mirroring `cost_dashboard.html` but with:
  - USD metric lines (avg_deck, median_deck, avg_card) + **CPI index line** as the
    comparative inflation line (its own axis or indexed comparison — design call);
  - most/least expensive period highlighting;
  - click-a-week detail with the top-10 spend cards (name, unit price, copies, spend);
  - variant toggle (main / main+side);
  - prominent caveat box: single CK snapshot (composition-over-time, not price-over-time),
    snapshot date 2026-09-09, unpriced-card list, CPI notes (Oct 2025 interpolated,
    Nov/Dec 2026 held flat).
- **NOT done:** EXPLAINER.md section for the USD analysis (data source, snapshot
  caveat, CPI methodology, metric definitions in layman + technical terms).

---

## 7. Immediate next steps (in order)

1. **Extend `14_cost_dashboard.py`** with the 4 new CMC metrics:
   add `avg_cmc_top25`, `median_cmc_top25`, `avg_cmc_top50`, `median_cmc_top50`
   to `METRIC_COLS`, `metricLabels`, `metricUnit` (units: "" for all four),
   `COLORS` (pick 4 new hex colors), and the chip UI; re-run `py 14_cost_dashboard.py`;
   validate JS with `node --check`.
2. **Build the price dashboard** (`16_price_dashboard.py` → `price_dashboard.html`)
   per the spec in §6.2. Reuse the HTML/JS structure of `14_cost_dashboard.py`
   (SVG chart engine, zoom, crosshair, chips, band highlighting, detail card).
   CPI line needs its own scale handling (range ~100–110 vs deck cost ~$100–210 —
   either dual-axis or index both to Jan 2024 = 100 for direct comparison; the
   "compare shape" normalization toggle already in the cost dashboard handles this).
3. **Update `EXPLAINER.md`**: add the USD/price section (source, snapshot caveat,
   CPI methodology, metrics) + the new top25/50 CMC metric definitions.
4. **Present to user for approval:** reducer list (25 cards), top25/50
   interpretation, snapshot caveat, CPI approach, USD metric set (see §5).
5. Optional: manual prices for the 10 unpriced cards if user wants 100% coverage.

---

## 8. File inventory

### Pauper Card Meta Analysis (working dir — writable)
| File | Status | Notes |
|---|---|---|
| `01_crawl_index.py` `02_fetch_decks.py` `03_fetch_mtgo.py` | DONE | data pipeline |
| `pauper.db` | DONE | SQLite: events / decks (18,761) / deck_cards (456,884) |
| `04_analyze.py` | DONE | diversity engine; **source of truth** for selection rules |
| `analysis_top8.csv` `topN_top8_*.csv` | DONE | diversity outputs (4 metrics) |
| `05_walkthrough.py` `08_bundle.py` `bundle_2026-10-19/` `walkthrough_2026-10-19.md` | DONE | single-week vetting deliverable |
| `07_dashboard.py` → `dashboard.html` | DONE | diversity dashboard |
| `09_fetch_costs.py` `10_build_costs.py` | DONE | Scryfall CMC fetch/build |
| `11_cost_reducers.py` `11b_cost_reducers.py` | DONE | reducer scan (25-card list) |
| `12_patch_missing.py` `12b_patch_split_placeholders.py` | DONE | CMC recovery for 8 cards |
| `scryfall_costs.json` | DONE | 1,227/1,227 cards: cmc, mana_cost, oracle_text |
| `13_cost_metrics.py` | **DONE (extended)** | CMC engine incl. new top25/50 metrics |
| `cost_top8.csv` | **DONE (regenerated)** | 146 wks × 2 variants, printed + `_r` reduced |
| `14_cost_dashboard.py` | **PARTIAL** | needs the 4 new CMC metrics added |
| `cost_dashboard.html` | STALE | regenerate after step 1 |
| `15_price_metrics.py` | **DONE (new)** | USD engine + CPI; runs clean |
| `price_top8.csv` | **DONE (new)** | 146 wks, both variants + cpi_index |
| `price_topcards_main.csv` `price_topcards_ms.csv` | **DONE (new)** | top-10 spend cards/week |
| `16_price_dashboard.py` / `price_dashboard.html` | **TODO** | see §7 step 2 |
| `EXPLAINER.md` | PARTIAL | needs USD section + top25/50 CMC defs |
| `HANDOVER.md` | this file | |

### Pauper Meta Price (read-only reference)
| File | Use |
|---|---|
| `dashboard/ck_pricelist.json` | 73 MB CK v2 snapshot (2026-09-09) — **price source** |
| `dashboard/build_data.py` | `PriceResolver`, `fold()`, `entry_price()`, `is_named_variant()` — logic copied into `15_price_metrics.py` |
| `README.md` | documents snapshot-only pricing limitation |

---

## 9. Reference data needed for continuation

### Cost-reducer list (25 cards — verified against oracle text, pending user approval)
All self-reducing, full-reduction model, floor 1 for -X cards:
- **Affinity (→1):** Refurbished Familiar (4), Myr Enforcer (7), Thoughtcast (5),
  Utrom Monitor (5), Frogmite (4), Salt Road Packbeast (6), Gearseeker Serpent (7),
  Somber Hoverguard (6), Spire Golem (6), Steelfin Whale (6)
- **Graveyard (→1):** Tolarian Terror (7), Cryptic Serpent (7), Chitin Gravestalker (6),
  Writhing Necromass (7)
- **Draw/attack (→1):** Deem Inferior (4), Search Party Captain (4)
- **Color/category incl. itself:** Sunscape Familiar (2→1), Goblin Anarchomancer (2→1),
  Thornscape Familiar (2→1), Foundry Inspector (3→2)
- **Fixed conditional:** Of One Mind (3→1), Ride's End (5→2), Out of Air (4→2),
  Focus the Mind (5→3), Temporal Intervention (3→1)

The 8 recovered-cost cards (all real CMC, written into `scryfall_costs.json`):
Wekhdu, Midnight Hunter (3); Darval, Whose Web Protects (3); Wonderweave Aerialist (2);
Leyline Weaver (1); Skittering Kitten (1); Delver of Secrets (2);
Smaug, the Great Calamity (5); Stormshriek Feral (4).

### CPI-U monthly values used (1982-84=100, embedded in `15_price_metrics.py`)
2024: 308.417, 310.326, 312.332, 313.548, 314.069, 314.175, 314.540, 314.796,
315.301, 315.664, 315.493, 315.605
2025: 317.671, 319.082, 319.799, 320.795, 321.465, 322.561, 323.048, 323.976,
324.800, **324.461 (interpolated)**, 324.122, 324.054
2026: 325.252, 326.785, 330.213, 333.020, 335.123, 333.952, 333.918, 334.980,
336.940, 337.511, (Nov/Dec held at 337.511)
Indexed: Jan 2024 = 100.0 → Oct 2026 = 109.43.

### Verified numbers (for sanity checks when continuing)
- 146 weeks, 3,888 top-8 decks in range, 1,227 unique cards.
- CMC printed avg: 2.08–2.21 across the range (main); reduced: 1.69–1.90.
- Deck cost (main, printed prices): ~$102–131 avg; main+side: ~$165–207.
- Price coverage: 98.9–100% of copies.

---

## 10. Open questions for the user (carry forward)

1. **CMC top25/50 interpretation** — card-count reading implemented; confirm.
2. **Price source** — single CK snapshot (composition-over-time)? Acknowledge caveat?
3. **Inflation line** — real BLS CPI-U, Jan 2024 = 100; OK?
4. **Reducer assumptions** — approve the 25-card full-reduction list + floor-1 rule?
5. **USD metrics** — approve avg_deck / median_deck / avg_card + top-10 spend cards?
6. (Optional) Manual prices for the 10 unpriced cards?
