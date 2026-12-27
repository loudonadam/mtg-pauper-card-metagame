#!/usr/bin/env py
"""08_bundle.py — Single-week deliverable bundle.

Walks through, step by step, how ONE week's analysis is assembled:

  Step 1  Raw data        : every top-8 deck in the rolling window (event, player,
                            rank, full mainboard + sideboard card lists)
  Step 2  Per-week counts : each week aggregated separately (card -> total copies)
  Step 3  Rolling window  : the 4 per-week tables summed into one card -> copies map
  Step 4  Metrics         : Top 5 %, Top 25 %, Cards-to-50 %, Simpson — computed
                            by hand from the step-3 table, shown step by step
  Step 5  Top 10          : the final ranked list

Both variants are produced (mainboard only, and main+sideboard).

Writes:  bundle_2026-10-19/   (markdown + CSV files, safe to open anywhere)

Usage:   py 08_bundle.py
"""
import csv
import os
import sqlite3
from collections import defaultdict
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "bundle_2026-10-19")

ANCHOR = date(2026, 10, 19)          # the week we are inspecting (a Monday)
SPAN_WEEKS = 4                        # rolling window = anchor + previous 3 weeks
TOP_N = 10
TOP_K = 25

BASIC_LANDS = {
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
}


# ---------------------------------------------------------------- helpers
def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def simpson(counts):
    total = sum(counts.values())
    return 1.0 - sum((c / total) ** 2 for c in counts.values() if c > 0)


def topk_pct(counts, k):
    cs = sorted(counts.values(), reverse=True)
    total = sum(cs)
    return 100.0 * sum(cs[:k]) / total


def cards_for_pct(counts, target):
    cs = sorted(counts.values(), reverse=True)
    total = sum(cs)
    run = 0
    for i, c in enumerate(cs, 1):
        run += c
        if run >= target * total:
            return i
    return len(cs)


# ---------------------------------------------------------------- load data
def load():
    con = sqlite3.connect(os.path.join(HERE, "pauper.db"))

    # Weeks in the rolling window (anchor + previous 3)
    weeks = [ANCHOR - timedelta(weeks=SPAN_WEEKS - 1 - i) for i in range(SPAN_WEEKS)]

    lo = (weeks[0]).isoformat()
    hi = (weeks[-1] + timedelta(days=6)).isoformat()

    # All top-8 decks in the window
    decks = con.execute(
        """SELECT d.decktournamentid, e.event_id, e.name, e.event_date,
                  d.player, d.final_rank, d.wins, d.losses
           FROM mtgo_decks d JOIN mtgo_events e ON e.event_id = d.event_id
           WHERE e.event_date BETWEEN ? AND ? AND d.final_rank <= 8
           ORDER BY e.event_date, d.final_rank""",
        (lo, hi)).fetchall()

    # All card rows for those decks
    ids = [d[0] for d in decks]
    cards = []
    if ids:
        ph = ",".join("?" * len(ids))
        cards = con.execute(
            f"""SELECT decktournamentid, card_name, qty, is_sideboard, rarity
                FROM mtgo_deck_cards WHERE decktournamentid IN ({ph})
                ORDER BY decktournamentid, is_sideboard, card_name""", ids).fetchall()
    con.close()
    return weeks, decks, cards


def aggregate(cards, deck_ids, side=None):
    """card_name -> total copies. side=None: both; 0: main; 1: sideboard.

    Exclusion matches 04_analyze.py exactly: a card is dropped if it is one of the
    10 basic-land names OR MTGO marks it rarity='BASIC_LAND' (which also covers the
    ~54 landframe duals such as Ice Tunnel / Contaminated Aquifer / Urza's Mine).
    """
    agg = defaultdict(int)
    for dtid, name, qty, is_sb, rarity in cards:
        if dtid not in deck_ids:
            continue
        if side is not None and is_sb != side:
            continue
        if name in BASIC_LANDS or rarity == "BASIC_LAND":
            continue
        agg[name] += qty
    return agg


# ---------------------------------------------------------------- steps
def step1_raw(weeks, decks, cards):
    """01_raw_decks.md + 01_raw_decks.csv"""
    by_deck = defaultdict(list)
    for dtid, name, qty, is_sb, rarity in cards:
        by_deck[dtid].append((name, qty, is_sb))

    lines = []
    lines.append(f"# Step 1 — Raw data: every top-8 deck in the window\n")
    lines.append(f"**Anchor week:** {ANCHOR.isoformat()}  ")
    lines.append(f"**Rolling window (4 weeks):** " +
                 ", ".join(w.isoformat() for w in weeks) + "  ")
    lines.append(f"**Filter:** `final_rank <= 8` (top 8 finishes), basic lands excluded from analysis "
                 f"(kept in the raw lists below for completeness).\n")
    lines.append(f"**Decks in window: {len(decks)}**\n")

    csv_rows = []
    cur_date = None
    for dtid, event_id, ev_name, ev_date, player, rank, wins, losses in decks:
        if ev_date != cur_date:
            cur_date = ev_date
            lines.append(f"\n## Event: {ev_name} — {ev_date}\n")
        d = by_deck[dtid]
        main = sorted([x for x in d if x[2] == 0], key=lambda x: x[0])
        side = sorted([x for x in d if x[2] == 1], key=lambda x: x[0])
        lines.append(f"### Rank {rank} — {player} ({wins}W–{losses}L)\n")
        lines.append("**Mainboard**\n")
        lines.append(md_table(["Qty", "Card"], [[q, n] for n, q, _ in main]))
        lines.append("\n**Sideboard**\n")
        lines.append(md_table(["Qty", "Card"], [[q, n] for n, q, _ in side]))
        lines.append("")
        for n, q, is_sb in d:
            csv_rows.append([dtid, ev_date, rank, player,
                             "main" if is_sb == 0 else "side", n, q])

    with open(os.path.join(OUT_DIR, "01_raw_decks.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["decktournamentid", "event_date", "rank", "player",
                    "board", "card", "qty"])
        w.writerows(csv_rows)
    with open(os.path.join(OUT_DIR, "01_raw_decks.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return len(decks)


def step2_per_week(weeks, decks, cards):
    """02_per_week_aggregation.md"""
    lines = []
    lines.append("# Step 2 — Per-week aggregation\n")
    lines.append("Each week is aggregated **separately**: for every non-basic-land card, "
                 "sum the copies across all top-8 decks that week (mainboard and sideboard "
                 "together, and mainboard only).\n")

    for w in weeks:
        lo = w.isoformat()
        hi = (w + timedelta(days=6)).isoformat()
        wdecks = [d for d in decks if lo <= d[3] <= hi]
        ids = {d[0] for d in wdecks}
        both = aggregate(cards, ids)
        main = aggregate(cards, ids, side=0)
        lines.append(f"\n## Week of {w.isoformat()} — {len(wdecks)} top-8 decks\n")
        lines.append(f"| Variant | Total copies | Unique cards |")
        lines.append(f"|---|---|---|")
        lines.append(f"| main+side | {sum(both.values()):,} | {len(both)} |")
        lines.append(f"| main only | {sum(main.values()):,} | {len(main)} |")
        top = sorted(both.items(), key=lambda x: -x[1])[:10]
        total = sum(both.values())
        lines.append("\n**Top 10 cards that week (main+side):**\n")
        lines.append(md_table(["#", "Card", "Copies", "% of week total"],
                              [[i + 1, n, c, f"{100 * c / total:.2f}%"]
                               for i, (n, c) in enumerate(top)]))
    with open(os.path.join(OUT_DIR, "02_per_week_aggregation.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def step3_window(cards, decks):
    """03_rolling_window_sum.md + window_counts.csv"""
    ids = {d[0] for d in decks}
    both = aggregate(cards, ids)
    main = aggregate(cards, ids, side=0)
    ranked = sorted(both.items(), key=lambda x: (-x[1], x[0]))

    lines = []
    lines.append("# Step 3 — Rolling 4-week sum\n")
    lines.append("The analysis unit is the **rolling window**: the anchor week plus the "
                 "previous 3 weeks. Every card's copies are summed across all "
                 f"**{len(decks)}** top-8 decks in the window.\n")
    lines.append(f"| Variant | Total copies | Unique cards |")
    lines.append(f"|---|---|---|")
    lines.append(f"| main+side | {sum(both.values()):,} | {len(both)} |")
    lines.append(f"| main only | {sum(main.values()):,} | {len(main)} |")
    lines.append("\nThis single `card -> copies` table is the input to every metric in Step 4. "
                 "The full table is in `window_counts.csv` (machine-readable) and below (top 50 shown).\n")
    lines.append("**Top 50 cards in the window (main+side):**\n")
    total = sum(both.values())
    lines.append(md_table(["#", "Card", "Copies", "% of total"],
                          [[i + 1, n, c, f"{100 * c / total:.2f}%"]
                           for i, (n, c) in enumerate(ranked[:50])]))

    with open(os.path.join(OUT_DIR, "window_counts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["card", "copies_main_plus_side", "copies_main_only"])
        for n, c in ranked:
            w.writerow([n, c, main.get(n, 0)])
    with open(os.path.join(OUT_DIR, "03_rolling_window_sum.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return both, main


def step4_metrics(both, main):
    """04_metrics.md — the four metrics, shown step by step."""
    lines = []
    lines.append("# Step 4 — Metric calculations (shown by hand)\n")
    lines.append("All four metrics are computed from the Step-3 table. "
                 "Below, both variants. The same arithmetic is what `04_analyze.py` runs for all 146 weeks.\n")

    for label, counts in (("main+side", both), ("main only", main)):
        total = sum(counts.values())
        ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))

        lines.append(f"\n## Variant: {label}  (total copies = {total:,})\n")

        # Top 5 %
        t5 = ranked[:5]
        s5 = sum(c for _, c in t5)
        lines.append("### 1) Top 5 %  — share of all copies held by the 5 most-played cards\n")
        lines.append(md_table(["#", "Card", "Copies"], [[i + 1, n, c] for i, (n, c) in enumerate(t5)]))
        lines.append(f"\nSum of top 5 = **{s5:,}** copies → {s5:,} / {total:,} = **{100 * s5 / total:.2f}%**\n")

        # Top 25 %
        t25 = ranked[:TOP_K]
        s25 = sum(c for _, c in t25)
        lines.append("### 2) Top 25 %  — share of all copies held by the 25 most-played cards\n")
        lines.append(f"Sum of top {TOP_K} = **{s25:,}** copies → {s25:,} / {total:,} = **{100 * s25 / total:.2f}%**\n")
        lines.append("(The 25 cards are rows 1–25 of `window_counts.csv`.)\n")

        # Cards to 50%
        target = 0.5 * total
        run = 0
        used = []
        for n, c in ranked:
            run += c
            used.append((n, c))
            if run >= target:
                break
        lines.append("### 3) Cards to 50%  — how many distinct cards you need (starting from the most-played) to cover half of all copies\n")
        lines.append(f"Target = 50% of {total:,} = **{target:,.0f}** copies\n")
        lines.append(f"Adding cards one by one in rank order, you reach {target:,.0f} after **{len(used)} cards** "
                     f"(running total = {run:,}).\n")
        lines.append(f"So **Cards to 50% = {len(used)}**.\n")

        # Simpson
        p2 = sum((c / total) ** 2 for _, c in ranked)
        simp = 1 - p2
        lines.append("### 4) Simpson index  — 1 − Σ (share of each card)²\n")
        lines.append("For each card, square its fraction of total copies, sum all of them, subtract from 1:\n")
        lines.append(f"Σ p² = **{p2:.6f}**  →  Simpson = 1 − {p2:.6f} = **{simp:.6f}**\n")
        lines.append("Interpretation: the probability that two randomly drawn card copies are "
                     "*different* cards. 1.0 = perfectly even; lower = more concentrated.\n")

    lines.append("\n## Reading the four together\n")
    lines.append("| Metric | This week (main+side) | Low value means… | High value means… |")
    lines.append("|---|---|---|---|")
    lines.append(f"| Top 5 % | {topk_pct(both,5):.2f}% | meta is broad (no card dominates) | 5 cards carry the meta |")
    lines.append(f"| Top 25 % | {topk_pct(both,25):.2f}% | broad | a tight core of staples |")
    lines.append(f"| Cards to 50% | {cards_for_pct(both,0.5)} | few cards make up half the field | many cards needed = deep meta |")
    lines.append(f"| Simpson | {simpson(both):.4f} | concentrated (long tail of rare cards pushes this up slightly even when concentrated) | very even spread |")
    with open(os.path.join(OUT_DIR, "04_metrics.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def step5_top10(both, main):
    """05_top10.md"""
    lines = []
    lines.append("# Step 5 — Final top-10 lists\n")
    for label, counts in (("main+side", both), ("main only", main)):
        total = sum(counts.values())
        ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:TOP_N]
        lines.append(f"\n## {label}\n")
        lines.append(md_table(["Rank", "Card", "Copies", "% of total"],
                              [[i + 1, n, c, f"{100 * c / total:.2f}%"]
                               for i, (n, c) in enumerate(ranked)]))
    with open(os.path.join(OUT_DIR, "05_top10.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def readme(n_decks):
    lines = []
    lines.append("# Single-week walkthrough bundle — week of 2026-10-19\n")
    lines.append("This bundle traces **one week** of the Pauper meta analysis from raw MTGO "
                 "results to the final metrics, so the process and the underlying data can be vetted.\n")
    lines.append("## How to read it\n")
    lines.append("| File | What it shows |")
    lines.append("|---|---|")
    lines.append("| `01_raw_decks.md` / `.csv` | Every top-8 deck in the window, with full mainboard + sideboard lists (the raw input) |")
    lines.append("| `02_per_week_aggregation.md` | Each of the 4 weeks aggregated separately |")
    lines.append("| `03_rolling_window_sum.md` / `window_counts.csv` | The 4 weeks summed into one card→copies table (the analysis input) |")
    lines.append("| `04_metrics.md` | Top 5 %, Top 25 %, Cards-to-50 %, Simpson — computed by hand from that table |")
    lines.append("| `05_top10.md` | The final top-10 lists |")
    lines.append("\n## The pipeline in one paragraph\n")
    lines.append(f"MTGO event results (fetched via the MTGGoldfish index) are stored in `pauper.db`. "
                 f"For the week of **{ANCHOR.isoformat()}**, we take the rolling 4-week window "
                 f"({', '.join(w.isoformat() for w in [ANCHOR - timedelta(weeks=i) for i in range(3, -1, -1)])}), "
                 f"keep every **top-8 finish** ({n_decks} decks), drop basic lands, and sum each card's copies "
                 f"across all decks (main+side and main-only variants). The four diversity metrics and the "
                 f"top-10 list are then computed from that single card→copies table.\n")
    lines.append("\n## Notes & exclusions\n")
    lines.append("- **Top-8 finishes only** (`final_rank <= 8`), per the agreed scope.\n")
    lines.append("- **Basic lands excluded** (the 10 basic land names, incl. snow-covered).\n")
    lines.append("- Sideboards are **included** in the main+side variant and **excluded** in the main-only variant.\n")
    lines.append("- Weeks are anchored on **Mondays** (the week an MTGO event's date falls in); the window "
                 "spans from the first Monday to 6 days after the anchor.\n")
    lines.append("- A card's `qty` is the number of copies in the deck (1, 2, or 4), counted as-is.\n")
    lines.append("\n## Where the numbers come from\n")
    lines.append("- Raw fetch: `03_fetch_mtgo.py` → `pauper.db` (tables `mtgo_events`, `mtgo_decks`, `mtgo_deck_cards`).\n")
    lines.append("- Metric engine (all 146 weeks): `04_analyze.py` → `analysis_top8.csv`.\n")
    lines.append("- This bundle: `08_bundle.py` (the script that generated these files).\n")
    with open(os.path.join(OUT_DIR, "README.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    weeks, decks, cards = load()
    n = step1_raw(weeks, decks, cards)
    step2_per_week(weeks, decks, cards)
    both, main = step3_window(cards, decks)
    step4_metrics(both, main)
    step5_top10(both, main)
    readme(n)
    print(f"Wrote {OUT_DIR}  ({n} decks, {len(both)} unique cards main+side)")


if __name__ == "__main__":
    main()
