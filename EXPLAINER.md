# Pauper Meta Analysis — Explainer

**Scope:** MTG Pauper, Magic Online (MTGO) events, top-8 finishes. Cost and price analyses: **January 2024 – November 2026**; diversity dashboard: full DB history (December 2021 – November 2026).
**Generated:** 2026-11-30

---

## 1. Data Collection

### 1.1 Where the data comes from

The base dataset is **Magic Online tournament event results**, specifically the decklists of players who finished in the **top 8** of each event. The data is sourced in two stages:

1. **Event discovery (MTGGoldfish).**
   MTGGoldfish maintains a searchable archive of MTGO Pauper tournament results. A scripted crawl (`01_crawl_index.py`) queries their tournament search page for Pauper events across the full date range (2021-11-27 → 2026-11-23) and collects the URL and metadata for each event. This produced **880 event records**.

2. **Deck retrieval (MTGO directly).**
   For each event, the script (`03_fetch_mtgo.py`) fetches the MTGO event page and extracts the embedded JSON (`decklists.data`) that contains every player's decklist, finish position, and win-loss record. Each deck is stored in a SQLite database (`pauper.db`) with its cards, copy counts, and a flag for mainboard vs. sideboard.

   - **Total stored:** 588 unique MTGO events, 18,761 decklists.
   - **Coverage by year:** 2021 (11 events / 352 decks), 2022 (81 / 2,592), 2023 (8 / 256 — sparse), 2024 (123 / 3,936), 2025 (155 / 4,960), 2026 (210 / 6,665).

### 1.2 Deduplication

MTGGoldfish occasionally lists the same MTGO event twice (e.g., under different search terms). The fetcher keys decks by the **true MTGO `event_id`** (from the embedded JSON), so duplicate entries are silently ignored — no double-counting. This was verified by spot-checking 5 duplicated events: stored dates matched MTGO's true JSON dates in every case.

### 1.3 Data quality notes

| Issue | Impact | Handling |
|---|---|---|
| **2023 gap** — only 8 events recovered | 2023 weeks have very small sample sizes | User chose to skip 2023; analysis window is 2024-01-01 → 2026-11-24 |
| **~67 dead MTGO event IDs** | Those events return a generic fallback page, no decks | Not recoverable; excluded from analysis (they simply have no decks in the DB) |
| **Sample-size variation** | Weeks with 6 events (~48 decks) vs. weeks with 27 events (~216 decks) produce different metric magnitudes | The rolling 4-week window smooths this; `total_copies` in the CSV tracks sample size per week |
| **Card name encoding** | Non-ASCII characters (e.g., "Lórien") are stored correctly in UTF-8 but may render as `L?rien` on cp1252 Windows consoles | All files are UTF-8; display artifacts are console-only |

---

## 2. Processing Pipeline

For each **rolling 4-week window** (Monday M covers `[M-21 days, M+6 days]`):

### Step 1 — Select decks
From `pauper.db`, pull all decklists where:
- The event date falls within the window, **and**
- The finish position is within **top 8**, **and**
- The format is **Pauper** (all events in this DB are Pauper).

### Step 2 — Extract card copies
For each selected deck, iterate over every card in the **mainboard** (or mainboard + sideboard, depending on the variant). For each card:
- **Exclude basic lands:** a card is excluded if its rarity is `BASIC_LAND` **or** its name matches one of the 10 classic/snow basic lands (Plains, Island, Swamp, Mountain, Forest, Snowy Plains, Snowy Island, Snowy Swamp, Snowy Mountain, Snowy Forest).
- **Count copies:** if a deck plays 4 copies of Counterspell, add 4 to Counterspell's running total. If it plays 1 copy, add 1.

### Step 3 — Build the ranked list
Sort all non-basic-land cards by total copies, descending. This produces a single ordered list for the window (e.g., 275 unique cards ranked 1st through 275th by total copies).

### Step 4 — Compute metrics
From the ranked list and the total number of copies, compute the metric battery (see Section 3).

### Step 5 — Output
One row per week per variant in `analysis_top8.csv`. Columns: `week, n_events, n_decks, variant, total_copies, unique_cards, top5_pct, top10_pct, top25_pct, top100_pct, simpson, shannon, eff_species, gini, cards_gt_50, cards_gt_100, cards_for_50pct, cards_for_75pct, cards_for_90pct`.

### Warm-up rule (≥3 underlying weeks)

A rolling 4-week window is only reported when **at least 3 of its 4 underlying single-week anchors actually have data** (user-approved 2026-11-30: "don't start the data until there are 3 weeks of data in each datapoint"). This removes the artificial jump at the start of each series, where the first window only has 1–2 weeks of data behind it. The rule is applied in `04_analyze.py`, `13_cost_metrics.py`, and `15_price_metrics.py`:

- **Cost & price analyses** (2024-01-01 → 2026-11-24): the 2024-01-01 and 2024-01-08 anchors are dropped, so `cost_top8.csv` and `price_top8.csv` start at **2024-01-15** (142 weeks).
- **Diversity analysis**: generated over the full DB range, so it starts at **2021-12-06** (188 weeks) — its earliest anchors are dropped the same way.

---

## 3. Metrics — What They Mean

The full battery had 14 metrics. A week-to-week variance analysis (coefficient of variation = std/mean across 146 weeks) showed that several metrics are **statistically flat** — they barely move from week to week, so they add little signal. The recommended **core set of 6** (plus 2 optional) is below.

### 3.1 Recommended Core 6

| # | Metric | Layman's terms | Technical definition |
|---|---|---|---|
| 1 | **unique_cards** | *How many different cards are people playing?* A high number means the meta is diverse — many different strategies. A low number means the meta has narrowed to a few "must-play" cards. | Count of distinct non-basic-land cards that appear at least once across all decks in the window. |
| 2 | **top5_pct** | *How much of the action is dominated by the top 5 cards?* If the top 5 cards account for 25% of all card copies, the meta is top-heavy — a few cards are doing most of the work. | (Sum of copies of the top 5 cards) / (total copies) × 100. |
| 3 | **top25_pct** | *How concentrated is the meta at the top quarter of the card list?* Catches the "second tier" of popular cards. A high value means even the top 25 cards are hogging the copies. | (Sum of copies of the top 25 cards) / (total copies) × 100. |
| 4 | **eff_species** | *The "effective number" of cards in play.* If every card were played equally often, this would equal the unique card count. A lower value (relative to unique_cards) means a few cards are over-represented. Think of it as "how many equally-common cards would produce the same concentration?" | Exponential of the Shannon entropy: exp(−Σ pᵢ ln pᵢ), where pᵢ = copies of card i / total copies. |
| 5 | **cards_for_50pct** | *How many cards do you need to reach half of all copies?* A small number (e.g., 30) means the meta is shallow — a handful of cards dominate. A large number (e.g., 80) means copies are spread across many cards. | Minimum k such that the sum of the top k cards' copies ≥ 50% of total copies. |
| 6 | **cards_for_90pct** | *How many cards to reach 90% of all copies?* Complements #5 by capturing the "long tail." A large gap between this and #5 means many cards are played only 1–2 times. | Minimum k such that the sum of the top k cards' copies ≥ 90% of total copies. |

### 3.2 Optional 2 (to reach 8)

| # | Metric | Layman's terms | Technical definition |
|---|---|---|---|
| 7 | **top10_pct** | *Top-10 concentration.* Sits between top5 and top25; useful if you want a mid-tier concentration read. | (Sum of copies of the top 10 cards) / (total copies) × 100. |
| 8 | **cards_gt_100** | *How many "staple" cards are there?* Cards with 100+ copies in the window are the true format staples. This count is small (typically 0–10) but spikes when a new card becomes ubiquitous. | Count of cards with total copies ≥ 100. |

### 3.3 Metrics that were evaluated and cut

| Metric | Why it was cut |
|---|---|
| **simpson** (dominance index) | CV = 0.1% — essentially a flat line at ~0.99 across all 146 weeks. Carries no week-to-week signal. |
| **shannon** (entropy) | CV = 2.7% — very stable. Redundant with `eff_species`, which is just exp(shannon) and is more interpretable. |
| **gini** (inequality coefficient) | CV = 5.4% — nearly flat. Redundant with the top-N% and cards_for_X% metrics. |
| **top100_pct** | CV = 5.2% — the top 100 cards always account for ~80% of copies; too stable to be useful. |
| **cards_for_75pct** | CV = 14.0% — moves, but is redundant with `cards_for_50pct` and `cards_for_90pct`. |
| **cards_gt_50** | CV = 57.6% — high variance, but it's essentially a count threshold that's less interpretable than `cards_gt_100`. |
| **total_copies** | High CV (34.8%) but this is just the number of decks in the window (sample size), not a diversity signal. |

### 3.4 Why these 6?

The core 6 cover **three orthogonal dimensions** of meta shape:

- **Top-heaviness** (concentration): `top5_pct`, `top25_pct` — how much power sits at the very top.
- **Breadth** (diversity): `unique_cards`, `eff_species` — how many distinct cards are in play and how evenly they're distributed.
- **Depth** (long tail): `cards_for_50pct`, `cards_for_90pct` — how far down the ranked list you need to go to capture most of the copies.

All six have CV ≈ 11–15% (they move meaningfully week-to-week), and none are redundant with each other.

---

## 4. Chart

The chart (`06_chart.py` → `chart_main.svg` / `chart_mainside.svg`) displays the core metrics over 188 weeks (full DB range) in three panels:

- **Panel A — Top-heaviness:** top5%, top10%, top25% (share of total copies)
- **Panel B — Breadth:** unique cards, effective species (count of cards)
- **Panel C — Depth:** cards to reach 50%, cards to reach 90% (count of cards)

Each panel's y-axis is auto-scaled to the data range. The x-axis spans 2021-12 through 2026-11. Two variants are rendered: **mainboard only** and **mainboard + sideboard**.

To regenerate: `py 06_chart.py --variant main --out chart_main.svg`

---

## 5. Cost Analysis — How Expensive Is the Meta Over Time?

**Goal:** track how the average card cost (mana cost / CMC) of the competitive Pauper meta has changed over time, using the same deck selection, rolling window, and variants as the diversity analysis.

### 5.1 Where the costs come from

- **Source:** Scryfall's **bulk oracle-cards file** (`scryfall_oracle_cards.jsonl`, gzip, 39,412 cards). The per-card API (`09_fetch_costs.py`) was tried first but is slow, rate-limited, and its `fuzzy` matching is dangerous (e.g., `fuzzy=Affinity` returns the wrong card), so the bulk file is the robust path.
- **Resolution:** all **1,227 / 1,227** unique top-8 cards have a CMC. Breakdown: 1,207 exact name matches, 14 split-card first-half matches (e.g., "Fire" → "Fire // Ice"), 1 normalized match, **8 manually recovered** (see below).
- **8 manually recovered cards** (written back into `scryfall_costs.json`, flagged `mismatch: true` + `source` note):
  - 5 absent from the oracle snapshot (OM1 / split-second-half cards): **Wekhdu, Midnight Hunter** (CMC 3), **Darval, Whose Web Protects** (CMC 3), **Wonderweave Aerialist** (CMC 2), **Leyline Weaver** (CMC 1), **Skittering Kitten** (CMC 1).
  - 3 that matched Scryfall "Card // Card" placeholder entries and were wrongly counted as CMC 0: **Delver of Secrets** (CMC 2 — 1,197 copies, the big one), **Smaug, the Great Calamity** (CMC 5), **Stormshriek Feral** (CMC 4). Real costs verified against the full split entries in the oracle file.

### 5.2 Assumptions

| Assumption | Detail |
|---|---|
| **Two cost models, both shown** | **Printed cost** (default) uses raw Scryfall mana costs — the defensible baseline. **Full reduction** assumes each of the 21 self-reducing cards (see below) is cast at its cheapest realistic cost: the condition is met, and -X cards (Affinity, graveyard/draw/attack scaling) floor at CMC 1. Both are computed for every week (`cost_top8.csv` has parallel `*_r` columns) and the dashboard has a **Cost model** toggle that switches all metrics, the cost curve, the highlights, and the top-card CMC badges. |
| **Only cards that reduce their *own* cost (21 cards)** | Per your instruction (2026-11-30), the reducer list was narrowed to cards like **Tolarian Terror** whose effect reduces *their own* cast cost — each is treated at its minimum cost. Cards that reduce **other** cards' costs (enablers: Sunscape Familiar, Thornscape Familiar, Goblin Anarchomancer, Foundry Inspector — "other spells you cast cost {1} less") are **excluded**, as is **Patrician's Scorn** (conditional free cast = alternative cost, not a mana-cost reduction). A full sweep of all 1,227 cards' oracle text confirmed these 21 are the only self-reducers in the dataset. |
| **Non-basic lands included at CMC 0** | Consistent with the diversity analysis (basic lands excluded, everything else counted). This is why CMC 0 is ~12–16% of copies — it's mostly fetches, duals, guild gates, and a few {0} artifacts (Everflowing Chalice, Lotus Petal, Tormod's Crypt). |
| **Copy-weighted** | A card played 4× counts 4×, same as the diversity metrics. |

**The 21 cost-reducer cards and their assumed costs** (full-reduction model; self-reducing cards only):

| Category | Cards (printed → assumed CMC) |
|---|---|
| **Affinity** (−1 per relevant permanent; floor 1) | Refurbished Familiar 4→1, Myr Enforcer 7→1, Thoughtcast 5→1, Utrom Monitor 5→1, Frogmite 4→1, Salt Road Packbeast 6→1, Gearseeker Serpent 7→1, Somber Hoverguard 6→1, Spire Golem 6→1 (Islands), Steelfin Whale 6→1 |
| **Graveyard scaling** (−1 per relevant card; floor 1) | Tolarian Terror 7→1, Cryptic Serpent 7→1, Chitin Gravestalker 6→1, Writhing Necromass 7→1 |
| **Draw/attack scaling** (−1 per card drawn / creature attacked; floor 1) | Deem Inferior 4→1, Search Party Captain 4→1 |
| **Fixed conditional** (printed − fixed amount) | Of One Mind 3→1 (Human + non-Human creature), Ride's End 5→2 (targets a tapped permanent), Out of Air 4→2 (targets a creature spell), Focus the Mind 5→3 (cast another spell this turn), Temporal Intervention 3→1 (nonland left / spell warped) |

**Excluded enablers** (reduce other cards' costs, not their own): Sunscape Familiar, Thornscape Familiar, Goblin Anarchomancer, Foundry Inspector. **Excluded alternative-cost:** Patrician's Scorn.

The full-reduction model shifts the mainboard avg CMC from ~2.08–2.21 (printed) to ~1.69–1.90 (reduced), and the CMC-4+ share drops by ~8–9 points (e.g., 24.3% → 14.8% in the first week). The *shape* of the trend is unchanged — the reduction is a roughly constant offset — so conclusions about how the meta's speed changes over time hold under both models.

> **Correction note:** an earlier draft of the assumptions mislabeled three cards' conditions (Of One Mind, Ride's End, Out of Air). On 2026-11-30 the list was further narrowed per your instruction: the four color/category enabler cards (Sunscape/Thornscape Familiar, Goblin Anarchomancer, Foundry Inspector) were **removed** because they reduce *other* cards' costs, not their own. The 21-card table above is the current version.

### 5.3 Cost metrics (what they mean)

| Metric | Layman's terms | Technical definition |
|---|---|---|
| **avg_cmc** | *The average cost of a card in the meta.* The headline number: ~2.0–2.2 means the Pauper meta is consistently fast. | Σ(CMCᵢ × copiesᵢ) / Σ(copiesᵢ) over all non-basic-land cards in the window. |
| **median_cmc** | *The "middle" card's cost.* Robust to a few expensive outliers; sits at 2 (main) / 1 (main+side) almost always. | Copy-weighted median CMC. |
| **avg_cmc_top25** | *The average cost of the meta's "core" cards.* Rank the window's distinct cards by how many copies they have, keep the top 25% of **cards** (not copies), and average their CMC. Tracks how fast the cards everyone actually plays are, ignoring the long tail of one-offs. | Copy-weighted mean CMC over the top 25% of distinct cards (ranked by copy count) in the window. |
| **median_cmc_top25** | *The "middle" cost among that core 25%.* More robust to a couple of expensive staples than the average above. | Copy-weighted median CMC over the same top-25%-of-cards subset. |
| **avg_cmc_top50** | *The average cost of the top half of the meta's cards.* Same idea as top25 but keeps the top 50% of distinct cards, so it's less sensitive to exactly which cards sit at the 25% boundary. | Copy-weighted mean CMC over the top 50% of distinct cards (ranked by copy count) in the window. |
| **median_cmc_top50** | *The "middle" cost among the top 50% of cards.* | Copy-weighted median CMC over the same top-50%-of-cards subset. |
| **pct_cmc_le2** | *The "fast" share.* % of all copies that cost 2 or less — the core of the Pauper identity. | Σ(copies with CMC ≤ 2) / total × 100. |
| **pct_cmc_3** | *The 3-drop slot.* The most volatile metric (2.7% → 8.4% across the window) — it tracks when the meta leans on 3-drops. | Σ(copies with CMC = 3) / total × 100. |
| **pct_cmc_ge4** | *The "slow" share.* % of all copies costing 4+ — the anti-Pauper feel; high when big creatures/spells trend. | Σ(copies with CMC ≥ 4) / total × 100. |
| **cost curve (0–7+)** | *The shape of the meta's cost profile.* An 8-bucket distribution; the "Cost curve" chart mode stacks it so you can see the whole shape per week. | For each bucket k: Σ(copies with CMC in bucket k) / total × 100. Bucket 7 = CMC 7+. |

### 5.4 Findings (2024-01 → 2026-11, mainboard)

- The meta is **consistently fast**: avg CMC stays in a narrow ~2.08–2.21 band (printed) or ~1.69–1.92 (full reduction, 21 self-reducing cards); median is 2 (printed) / 1 (reduced) every week.
- The **CMC-3 share is the most volatile** metric (2.7% → 8.4% → 7.7%) — the "slow" end (CMC 4+, ~17–24% printed, ~10–15% reduced) and the 3-drop slot are where week-to-week movement happens.
- **Main + side** runs ~0.15 lower avg CMC (sideboards add cheaper cards).
- The choice of cost model is a **constant offset**, not a trend: the most/least expensive *periods* are essentially the same under both models.
- Most/least expensive weeks are highlighted on the dashboard (orange = highest avg CMC, green = lowest) and the highlight follows the active cost model.

### 5.5 Cost dashboard (`cost_dashboard.html`)

Self-contained, no external deps. Features:

- **Two chart modes:** *Metric lines* (toggle avg/median/%≤2/%=3/%≥4 on-off) and *Cost curve* (stacked area of the 8-bucket distribution per week).
- **Cost model toggle:** *Printed cost* / *Full reduction* — switches every metric, the cost curve, the highlights, and the top-card CMC badges (reducer cards show "CMC 1 (printed 7)").
- **Compare shape / Absolute** scale toggle (same as the diversity dashboard).
- **Click a week** → stats with week-over-week deltas, a mini cost-curve bar, and the top-10 cards **with their CMC badges**.
- **Variant toggle** (Mainboard / Main + Side), **zoom** (drag), **Prev/Next** + arrow keys.
- **Most/least expensive periods** highlighted + ranked lists (top/bottom 5/10/20% bands), following the active cost model.
- **Cost-reducer assumptions panel** (open by default) listing all 21 self-reducing cards with printed CMC, assumed CMC, copies, reduction text, and category.

To regenerate: `py 13_cost_metrics.py` (CSV, both cost models) then `py 14_cost_dashboard.py` (HTML).

---

## 6. Price Analysis — How Expensive Is the Meta in USD?

**Goal:** track how much it costs to buy the competitive Pauper meta (in US dollars), and put that cost on the same footing as real-world inflation. Same deck selection, rolling window, and variants as the diversity and cost analyses.

### 6.1 Where the prices come from

- **Source:** a single **Card Kingdom v2 pricelist** snapshot dated **2026-09-09** (73 MB), provided by the companion **Pauper Meta Price** project. It resolves to a **33,456-card price map** (list price per card name).
- **Resolution logic** (reused from the Pauper Meta Price project's `PriceResolver`): card names are folded/normalized (case, punctuation, split-card first half, foil and named-variant suffixes stripped) and matched with a fuzzy cutoff of **0.90**, so near-miss spellings still resolve.
- **Coverage:** **98.9–100% of copies** across the window have a price. A handful of obscure cards (10 mainboard cards, 292 copies total) resolve to no price and count as **$0** — a tiny understatement. The full list is shown on the dashboard.

### 6.2 The key caveat — one snapshot, not a price history

> **This is the single most important thing to understand about this dashboard.**

Card Kingdom (and the other major price APIs) does **not** expose a reliable long price-history, so **every week is priced against the same 2026-09-09 list**. That means:

- The week-to-week movement you see is **which cards the meta plays changing** (composition), **not** the same cards getting more or less expensive over time. A week that "costs more" just means the meta was playing more expensive cards that week.
- It is a **relative** measure of meta composition, anchored to one point in time.
- To get a genuine time-based "cost is rising/falling" comparison, the dashboard overlays a **real inflation series** (CPI-U, below) so you can read the meta's cost trend against actual price-level change.

#### Price-history research (2026-11-30) — can we get week-by-week (or monthly) snapshots?

Every plausible free/cheap bulk source was probed for **Jan 2024 → Nov 2026** coverage of ~1,200 cards. None cleanly delivers it:

| Source | Verdict |
|---|---|
| Card Kingdom history API | ❌ 404 — no public history endpoint (only the live pricelist) |
| Wayback Machine (CDX) | ❌ no usable archived pricelist snapshots |
| TCGGraph | ❌ Magic price history only from 2026-08-01 |
| tcgapi.dev | ❌ history starts Mar 2025; bulk history is a paid (Business-tier) feature |
| TCGAPIs.com | ⚠️ credit-based API; 2024 depth unconfirmed — candidate for a live probe |
| Mythic Index | ❌ max 365 days of history |
| MTGJSON AllPrices | ❌ only the last 90 days |
| Cardmarket | ❌ not accepting new API applications |
| Scrydex | ⚠️ history depth unconfirmed |

**Status:** the single CK snapshot + CPI-U inflation line remains the price source. **Pending decision** (see open questions): (a) run one live probe of TCGAPIs.com to confirm 2024 depth and cost; (b) if it works, a hybrid — historical prices where available, CK snapshot as fallback; (c) otherwise keep the current single-snapshot approach.

### 6.3 The inflation line (CPI-U)

- **Source:** U.S. Bureau of Labor Statistics **Consumer Price Index for All Urban Consumers (CPI-U)**, all items, U.S. city average, **not seasonally adjusted**, 1982–84 = 100.
- **Smoothing (intra-month interpolation):** raw CPI-U is a stepped series — one value per month. To remove the steps, a week landing on day *d* of month *m* is valued at a linear ramp between the previous month's level and the current month's level: `prev + (d−1)/(days_in_month−1) × (curr − prev)`. The result is a smooth, near-monotonic line instead of 12 flat plateaus per year.
- **Indexing:** the smoothed series is **re-indexed so the first reported week (2024-01-15) = exactly 100.0**, so the line starts in line with the first data point (replaces the old "Jan 2024 = 100" flat-month anchor). January 2024 has no prior month in the series, so all of January sits at the base — the first three weeks read 100.000. End of window: **109.433** (~9.4% price-level increase, Jan 2024 → Oct 2026).
- **Gaps:** Oct 2025's value was **interpolated** (not present in the source table used); Nov/Dec 2026 are **held at the latest released value** (Oct 2026). Both are disclosed on the dashboard.
- The CPI-U line is the honest "inflation" comparison: it's the only series here that genuinely moves over calendar time.

### 6.4 Price metrics (what they mean)

Per your direction, the **primary view is by card, not by deck** — e.g. "the average price of the top 25% of cards". By-deck metrics are kept as an alternative view. The **primary metric is `avg_price_top25`** — it drives the band highlighting, the most/least-expensive summary, and the weekly cost rank.

A supplementary metric, **`top5_spend_pct`** (Top-5 Spend Share), measures how concentrated the meta's cost is in its priciest cards — see the table below.

| Metric | Layman's terms | Technical definition |
|---|---|---|
| **avg_price_top25** ⭐ *primary* | *What do the most-played cards cost?* The average price of the top 25% of cards in the window. ~$1.9–3.0 (mainboard). | Rank the window's distinct cards by copy count, keep the top 25% **by card count**, then take the **copy-weighted mean** unit price of that subset (unpriced = $0). Same construction as CMC top-25. |
| **median_price_top25** | Same, but the *typical* price in that top-25% set — robust to one very expensive card. | Copy-weighted **median** unit price of the top-25%-by-cards subset. |
| **avg_price_top50** | *What do the top half of cards cost?* A wider, softer version of the headline. ~$2.0–2.8 (mainboard). | Same as top25 but keeping the top 50% of cards by count. |
| **median_price_top50** | Same, median. | Copy-weighted median of the top-50%-by-cards subset. |
| **avg_card** | *What does an average card cost?* The all-cards baseline. ~$1.9–2.7 (mainboard). | Copy-weighted mean unit price = total spend / total copies (all cards). |
| **avg_deck** *(alternative view)* | *What does a full deck cost on average?* ~$93–131 (mainboard). | Mean over decks of (Σ per-card copies × unit price), non-basic-land cards. |
| **median_deck** *(alternative view)* | *The "typical" deck's cost.* Robust to a few very expensive outlier decks. | Median of the per-deck totals. |
| **priced_pct** | *How much of the meta can we actually price?* Coverage of copies that resolved to a Card Kingdom price (98.9–100%). | (copies with a price) / (total copies) × 100. |
| **top5_spend_pct** | *How concentrated is the cost?* The share of the window's total dollar spend held by the **5 most expensive cards** (ranked by copies × unit price). ~19.8–33.7% (mainboard): a few staples carry a third of the meta's cost. High = cost concentrated in a handful of priciest cards; low = spend spread across many mid-price cards. | (Σ spend of the top-5 cards by copies × unit price) / (total spend) × 100. Unpriced cards = $0. |
| **cpi_index** | *The real inflation baseline.* First week = 100.0; tracks actual U.S. price-level change. | BLS CPI-U (all items, US city avg, NSA, 1982–84=100), intra-month linear interpolation, re-indexed so the first reported week = 100.0. |
| **top-10 spend** | *Which cards are the biggest cost drivers?* The 10 cards that account for the most total spend in the window, ranked by copies × price. | Top 10 cards by (copies × unit price) in the window; shown per week in the detail view. |

### 6.5 Findings (2024-01 → 2026-11, mainboard)

- **Headline (by card):** the average price of the top-25% of cards runs **$1.89–3.04** (mainboard) — cheapest week **2024-06-24 ($1.89)**, most expensive **2026-11-23 ($3.04)**; median top-25% price $0.99–1.99. The top-50% average runs $1.96–2.77; the all-card baseline ($1.88–2.68) sits just below the top-25% line, as expected.
- **Alternative view (by deck):** average deck cost is **$92.94–131.29** (mainboard) — most expensive week **2024-01-01 ($131.29)**, cheapest **2024-06-24 ($92.94)**. Notably, the two views peak in *different* weeks: by-card peaks in the latest week (2026-11-23) while by-deck peaked early (2024-01-01) — deck cost depends on *how many* expensive copies a deck carries, card cost on *which* cards are popular.
- **Composition swings, not price swings:** the same fixed price list is applied to every week, so these ranges reflect which cards were popular, not market movement.
- The **CPI-U index rises 100.0 → 109.43** over the window (~9.4%): real-world prices did rise, but the cost lines are a different quantity (see §6.2) — use *Compare shape* to read the two trends against each other.
- **Cost concentration (Top-5 Spend Share):** the 5 priciest cards hold **19.8–33.7%** of the meta's total dollar spend (mainboard). It starts high (33.7% in 2024-01-15) and drifts down (26.4% by 2026-11-23) — cost is becoming more spread across many cards rather than dominated by a few expensive staples.
- A few **obscure cards have no price** and count as $0 (292 copies total, <0.2% of all copies) — a negligible understatement.

### 6.6 Price dashboard (`price_dashboard.html`)

Self-contained, no external deps. Features:

- **Metric chips:** toggle the **by-card** metrics (⭐ Avg top-25% card price — primary, Median top-25%, Avg top-50%, Median top-50%, Avg cost per card), the **by-deck** alternative view (Avg deck cost, Median deck cost), and the **Top-5 Spend Share** (% of total $ held by the 5 priciest cards) on-off. By-card chips are on by default.
- **CPI-U inflation line** (orange, dashed) — on by default, its own right-hand axis in *Absolute* mode; toggleable.
- **Scale toggle:** *Absolute ($)* (USD cost lines on the left axis + CPI on the right axis) / *Compare shape* (every line normalized to its own range so you can read the meta's cost trend against inflation on one scale). In *Absolute* mode, %-unit metrics (Top-5 Spend Share) get their own fixed **0–100% right axis** (red) so they stay readable alongside the $ lines.
- **Variant toggle** (Mainboard / Main + Side).
- **Click a week** → stats (decks, all four by-card metrics, avg/card, avg/median deck, Top-5 spend share, coverage, CPI, inflation-since-Jan-2024, cost rank by avg top-25% card price) with week-over-week deltas, plus a **top-10 cards-by-total-spend table** (copies, unit price, total spend).
- **Most/least expensive periods** highlighted + ranked lists (top/bottom 5/10/20% bands by the **by-card primary metric**, avg top-25% card price).
- **Prominent caveat box** up top explaining the single-snapshot limitation, the CPI interpolation/hold gaps, and the unpriced-card list.
- **Zoom** (drag), **Prev/Next** + arrow keys.

To regenerate: `py 15_price_metrics.py` (CSVs + CPI) then `py 16_price_dashboard.py` (HTML).

---

## 7. Raw Data Walkthrough

A full walkthrough for the week of **2026-10-19** is in [walkthrough_2026-10-19.md](walkthrough_2026-10-19.md). It shows:

- The rolling window (2026-09-28 → 2026-10-25), 27 events, 216 top8 decks, 10,294 non-basic-land copies.
- The top 10 cards with copies, % of total, and number of decks containing them.
- **Per-deck breakdowns** for the top 3 cards (Lórien Revealed, Counterspell, Baleful Strix): every deck that played the card, with event date, player name, finish position, W-L record, and copy count. The copies column sums to the total, proving the count is correct.
- A sample of the underlying 216 decks.
- What is excluded (basic lands, sideboard, non-top8, 2023).

---

## 8. File Map

| File | Purpose |
|---|---|
| `01_crawl_index.py` | Stage 1: crawl MTGGoldfish for Pauper event URLs |
| `03_fetch_mtgo.py` | Stage 2: fetch MTGO event pages, parse embedded JSON, store in SQLite |
| `04_analyze.py` | Stage 3: compute per-week metrics from the DB (the main analysis engine) |
| `05_walkthrough.py` | Generate the raw-data walkthrough for a single week |
| `06_chart.py` | Generate the 3-panel SVG chart from the CSV |
| `pauper.db` | SQLite database (588 events, 18,761 decks) |
| `cache/` | On-disk HTML cache (source of truth for fetched pages) |
| `analysis_top8.csv` | Per-week diversity metrics, top8, both variants — full DB range 2021-12-06 → 2026-11 (188 weeks × 2) |
| `topN_top8_main.csv` | Top-N card lists per week (mainboard) |
| `topN_top8_main+side.csv` | Top-N card lists per week (mainboard + sideboard) |
| `report_top8.md` | Markdown report with top-10 lists per week |
| `walkthrough_2026-10-19.md` | Raw-data walkthrough for the Oct 2026 example week |
| `chart_main.svg` / `chart_mainside.svg` | SVG charts (render to PNG via `svg.render`) |
| `probe_mtgo.py` / `probe_mtgo.html` | MTGO embedded-JSON reference (development aid) |
| `scryfall_oracle_cards.jsonl` | Scryfall bulk oracle-cards (gzip, 39,412 cards) — cost source |
| `scryfall_costs.json` | Resolved CMC/mana for all 1,227 top-8 cards (the cost lookup table) |
| `09_fetch_costs.py` | Earlier per-card API approach (superseded by bulk file) |
| `10_build_costs.py` | Build `scryfall_costs.json` from the bulk oracle file |
| `11_cost_reducers.py` | Broad cost-reducer scan (superseded by the tightened 11b scan) |
| `11b_cost_reducers.py` | Tight cost-reducer scan (self-reducing cards) |
| `12_patch_missing.py` | Recover the 5 oracle-absent cards' CMCs |
| `12b_patch_split_placeholders.py` | Fix 3 split cards wrongly resolved to CMC 0 |
| `13_cost_metrics.py` | Compute per-week cost metrics → `cost_top8.csv` |
| `cost_top8.csv` | Per-week cost metrics, 142 weeks × 2 variants (starts 2024-01-15; warm-up applied) |
| `14_cost_dashboard.py` | Build `cost_dashboard.html` |
| `cost_dashboard.html` | Interactive cost dashboard |
| `07_dashboard.py` / `dashboard.html` | Diversity dashboard generator + output (188 weeks, full DB range) |
| `15_price_metrics.py` | Compute per-week USD metrics (by-card top25/50 avg+median, by-deck, avg/card, coverage, Top-5 Spend Share) + smoothed CPI-U index (first week = 100) + ≥3-week warm-up → `price_top8.csv` |
| `price_top8.csv` | Per-week USD metrics, 142 weeks (starts 2024-01-15): by-card (primary) + by-deck + Top-5 Spend Share + CPI-U index |
| `price_topcards_main.csv` / `price_topcards_ms.csv` | Top-10 cards by total spend per week (mainboard / main+side) |
| `16_price_dashboard.py` | Build `price_dashboard.html` (includes the fixed 0–100% axis for %-unit metrics in Absolute mode) |
| `price_dashboard.html` | Interactive USD price dashboard |
| `ck_pricelist.json` (Pauper Meta Price) | Card Kingdom v2 snapshot (2026-09-09) — the price source |

---

## 9. How to Reproduce

```bash
# 1. (Already done) Crawl + fetch
# py 01_crawl_index.py
# py 03_fetch_mtgo.py

# 2. Run the analysis (top8, both variants). Current CSV spans the full DB range (2021-12 onward);
#    pass --start 2024-01-01 --end 2026-11-24 to clip to the 2024+ window
py 04_analyze.py --decks top8 --out analysis_top8.csv

# 3. Generate the walkthrough for a specific week
py 05_walkthrough.py --week 2026-10-19 --decks top8 --out walkthrough_2026-10-19.md

# 4. Generate the chart
py 06_chart.py --variant main --out chart_main.svg
py 06_chart.py --variant main+side --out chart_mainside.svg

# 5. Render SVG to PNG (via Bionic)
# bionic_tool(name="svg.render", args=["--source-path", "chart_main.svg", "--scale", "2"])

# 6. Cost analysis
py 12_patch_missing.py            # (already applied) recover 5 missing CMCs
py 12b_patch_split_placeholders.py # (already applied) fix 3 CMC-0 split cards
py 13_cost_metrics.py             # -> cost_top8.csv
py 14_cost_dashboard.py           # -> cost_dashboard.html

# 7. Diversity dashboard
py 07_dashboard.py                # -> dashboard.html

# 8. Price (USD) analysis
py 15_price_metrics.py            # -> price_top8.csv + price_topcards_*.csv
py 16_price_dashboard.py          # -> price_dashboard.html
```
