#!/usr/bin/env python3
"""
Stage 4: weekly Pauper meta analysis over the MTGO deck/card data in pauper.db.

For each week (rolling 4-week trailing window = the week + the previous 3 weeks), this
aggregates every NON-BASIC-LAND card copy across the selected decks (a card played 4x in
one deck counts as 4; summed across all decks), then reports:

  * a top-N list (default 10) with copy counts and % of total
  * a battery of diversity / concentration / depth metrics

Two variants are always produced and compared side by side:
  main  = mainboard only      (is_sideboard = 0)
  main+side = main + sideboard (is_sideboard in 0,1)

Deck selection (--decks):
  all        every deck in the window (default)
  top4       final_rank <= 4
  top8       final_rank <= 8
  top16      final_rank <= 16
  five_zero  wins >= 5 AND losses = 0   (a "5-0")
  eliminated eliminated = 1

Weeks are keyed by their Monday date. The rolling window for a week with Monday M is
[M - 21 days, M + 6 days] = exactly the 4 ISO weeks ending on M's Sunday, so transitions
between weeks are smooth (each week overlaps the prior 3).

Outputs (written next to the DB unless overridden):
  analysis_<decks>.csv   one row per week, all metrics, both variants (long format)
  topN_<decks>_<variant>.csv   the top-N card list for each week+variant
  report_<decks>.md       a human-readable report

Example:
  py 04_analyze.py --decks all --top 10
  py 04_analyze.py --decks five_zero --start 2024-01-01 --end 2026-11-24
"""
import argparse
import csv
import math
import sqlite3
import sys
from datetime import date, timedelta

# The 10 "real" basic lands. MTGO also marks ~37 landframe duals (Ice Tunnel, Urza's Mine,
# ...) as rarity BASIC_LAND, which we exclude via the rarity filter. These 10 names are
# excluded by NAME too, because MTGO stores some of them under COMMON/RARE for other set
# printings (e.g. Snow-Covered Mountain as a Coldsnap common) and we still want them out.
BASIC_LAND_NAMES = [
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
]


# --------------------------------------------------------------------------- metrics
def top_n_pct(counts_desc, total, n):
    """% of total copies held by the top n cards. counts_desc is sorted descending."""
    if total <= 0:
        return 0.0
    return 100.0 * sum(counts_desc[:n]) / total


def simpson(counts):
    """Simpson's Diversity Index 1 - sum(p^2). 0 = one card dominates, ->1 = perfectly even."""
    total = sum(counts)
    if total <= 0:
        return 0.0
    ps = (c / total for c in counts if c > 0)
    return 1.0 - sum(p * p for p in ps)


def shannon(counts):
    """Shannon entropy H = -sum(p ln p), in nats."""
    total = sum(counts)
    if total <= 0:
        return 0.0
    H = 0.0
    for c in counts:
        if c > 0:
            p = c / total
            H -= p * math.log(p)
    return H


def effective_species(counts):
    """exp(H): 'how many equally-common cards' the usage is equivalent to."""
    return math.exp(shannon(counts))


def gini(counts):
    """Gini coefficient of the copy distribution. 0 = perfectly even, 1 = one card has all."""
    xs = [c for c in counts if c > 0]
    n = len(xs)
    total = sum(xs)
    if n == 0 or total <= 0:
        return 0.0
    xs.sort()
    # (2 * sum_{i=1..n} i * x_i) / (n * total) - (n + 1) / n   (x sorted ascending, 1-indexed)
    return (2.0 * sum((i + 1) * x for i, x in enumerate(xs))) / (n * total) - (n + 1) / n


def cards_for_percentile(counts_desc, total, frac):
    """Number of cards needed to make up the top `frac` (e.g. 0.5) of all copies."""
    if total <= 0:
        return 0
    running = 0
    for i, c in enumerate(counts_desc, 1):
        running += c
        if running >= frac * total:
            return i
    return len(counts_desc)


def compute_metrics(counts_desc):
    """counts_desc: list of per-card copy counts sorted descending. Returns a dict of metrics."""
    total = sum(counts_desc)
    return {
        "total_copies": total,
        "unique_cards": len(counts_desc),
        "top5_pct": top_n_pct(counts_desc, total, 5),
        "top10_pct": top_n_pct(counts_desc, total, 10),
        "top25_pct": top_n_pct(counts_desc, total, 25),
        "top100_pct": top_n_pct(counts_desc, total, 100),
        "simpson": simpson(counts_desc),
        "shannon": shannon(counts_desc),
        "eff_species": effective_species(counts_desc),
        "gini": gini(counts_desc),
        "cards_gt_50": sum(1 for c in counts_desc if c > 50),
        "cards_gt_100": sum(1 for c in counts_desc if c > 100),
        "cards_for_50pct": cards_for_percentile(counts_desc, total, 0.50),
        "cards_for_75pct": cards_for_percentile(counts_desc, total, 0.75),
        "cards_for_90pct": cards_for_percentile(counts_desc, total, 0.90),
    }


# --------------------------------------------------------------------------- queries
def deck_filter_sql(kind):
    return {
        "all": "",
        "top4": " AND d.final_rank <= 4",
        "top8": " AND d.final_rank <= 8",
        "top16": " AND d.final_rank <= 16",
        "five_zero": " AND d.wins >= 5 AND d.losses = 0",
        "eliminated": " AND d.eliminated = 1",
    }.get(kind, "")


def load_week_data(con, start, end, include_sideboard, deck_filter):
    """ONE query per variant. Returns {week_start: {card_name: copies}} for single weeks.

    We aggregate per event-date in SQL, then bucket each date into its Monday week in
    Python. Doing the windowing in Python (rather than re-running the join per week) is
    the key performance fix: 1 query instead of ~4 x (number of weeks).
    """
    ph = ",".join("?" * len(BASIC_LAND_NAMES))
    side = "0,1" if include_sideboard else "0"
    sql = f"""
        SELECT e.event_date, c.card_name, SUM(c.qty) AS copies
        FROM mtgo_deck_cards c
        JOIN mtgo_decks d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ?
          AND c.is_sideboard IN ({side})
          AND c.rarity <> 'BASIC_LAND'
          AND c.card_name NOT IN ({ph})
          {deck_filter}
        GROUP BY e.event_date, c.card_name
    """
    rows = con.execute(sql, [start.isoformat(), end.isoformat(), *BASIC_LAND_NAMES]).fetchall()
    weekdata = {}
    for d, name, copies in rows:
        try:
            dd = date.fromisoformat(d)
        except (TypeError, ValueError):
            continue
        ws = dd - timedelta(days=dd.weekday())
        weekdata.setdefault(ws, {})[name] = weekdata.get(ws, {}).get(name, 0) + int(copies)
    return weekdata


def rolling_window(weekdata, anchor, span_weeks=4):
    """Sum the `span_weeks` single weeks ending at `anchor` (inclusive) into one dict."""
    out = {}
    for k in range(span_weeks):
        ws = anchor - timedelta(weeks=k)
        for name, copies in weekdata.get(ws, {}).items():
            out[name] = out.get(name, 0) + copies
    return out


def window_context(con, start, end, deck_filter):
    # Count events that actually have decks (one row per true MTGO event). Counting from
    # mtgo_events would over-count: ~107 of its URL rows are duplicate keys for events we
    # already have under a different key. mtgo_decks.event_id is unique per true event.
    n_events = con.execute(
        "SELECT COUNT(DISTINCT d.event_id) FROM mtgo_decks d "
        "JOIN mtgo_events e ON e.event_id = d.event_id "
        "WHERE e.event_date BETWEEN ? AND ?",
        (start.isoformat(), end.isoformat())).fetchone()[0]
    n_decks = con.execute(
        "SELECT COUNT(*) FROM mtgo_decks d JOIN mtgo_events e ON e.event_id = d.event_id "
        "WHERE e.event_date BETWEEN ? AND ? " + deck_filter,
        (start.isoformat(), end.isoformat())).fetchone()[0]
    return n_events, n_decks


def anchor_weeks(weekdata):
    """Distinct Monday week-starts present in the data, ordered chronologically."""
    return sorted(weekdata.keys())


# ----------------------------------------------------------------------------- main
def main():
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--decks", default="all",
                    choices=["all", "top4", "top8", "top16", "five_zero", "eliminated"])
    ap.add_argument("--top", type=int, default=10, help="size of the top-N card list")
    ap.add_argument("--start", type=date.fromisoformat, default=None,
                    help="first event date (default: earliest event in DB)")
    ap.add_argument("--end", type=date.fromisoformat, default=None,
                    help="last event date (default: latest event in DB)")
    ap.add_argument("--out", default=".", help="output directory for CSV/report files")
    args = ap.parse_args()

    con = sqlite3.connect(args.db, timeout=60)
    lo = con.execute("SELECT MIN(event_date) FROM mtgo_events WHERE mtgo_url IS NOT NULL").fetchone()[0]
    hi = con.execute("SELECT MAX(event_date) FROM mtgo_events WHERE mtgo_url IS NOT NULL").fetchone()[0]
    start = args.start or date.fromisoformat(lo)
    end = args.end or date.fromisoformat(hi)
    df = deck_filter_sql(args.decks)

    # Load each variant ONCE (single-week buckets), then window in Python.
    data = {
        "main": load_week_data(con, start, end, False, df),
        "main+side": load_week_data(con, start, end, True, df),
    }
    weeks = anchor_weeks(data["main"]) or anchor_weeks(data["main+side"])
    if not weeks:
        sys.exit("No events in the window. Check --start/--end or run 03_fetch_mtgo.py fetch first.")
    # Warm-up: skip anchors with <3 underlying weeks in the 4-week rolling window
    ref = data["main"] if data["main"] else data["main+side"]
    weeks = [ws for ws in weeks if sum(1 for k in range(4) if (ws - timedelta(weeks=k)) in ref) >= 3]

    def sorted_counts(variant, ws):
        rd = rolling_window(data[variant], ws)
        return sorted(rd.items(), key=lambda kv: (-kv[1], kv[0]))

    metric_keys = ["total_copies", "unique_cards", "top5_pct", "top10_pct", "top25_pct",
                   "top100_pct", "simpson", "shannon", "eff_species", "gini",
                   "cards_gt_50", "cards_gt_100", "cards_for_50pct", "cards_for_75pct",
                   "cards_for_90pct"]

    # ---- write long-format CSV (both variants) ----
    csv_path = f"{args.out}/analysis_{args.decks}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["week", "n_events", "n_decks", "variant", *metric_keys])
        for ws in weeks:
            win_start, win_end = ws - timedelta(days=21), ws + timedelta(days=6)
            n_ev, n_de = window_context(con, win_start, win_end, df)
            for variant in ("main", "main+side"):
                cards = sorted_counts(variant, ws)
                m = compute_metrics([c for _, c in cards])
                w.writerow([ws.isoformat(), n_ev, n_de, variant,
                            *[m[k] for k in metric_keys]])

    # ---- write top-N CSVs (both variants) ----
    for variant in ("main", "main+side"):
        tp = f"{args.out}/topN_{args.decks}_{variant}.csv"
        with open(tp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["week", "rank", "card", "copies", "pct_of_total"])
            for ws in weeks:
                cards = sorted_counts(variant, ws)
                total = sum(c for _, c in cards)
                for rank, (name, copies) in enumerate(cards[:args.top], 1):
                    w.writerow([ws.isoformat(), rank, name, copies,
                                f"{100.0 * copies / total:.2f}" if total else "0.00"])

    # ---- human-readable report (markdown) ----
    rp = f"{args.out}/report_{args.decks}.md"
    lines = []
    lines.append(f"# Pauper meta analysis — deck set: **{args.decks}**")
    lines.append("")
    lines.append(f"Window: rolling 4 weeks (week + prior 3). Range {start} → {end}. "
                 f"{len(weeks)} weeks with events.")
    lines.append("")
    lines.append("Two variants: **main** = mainboard only; **main+side** = mainboard + sideboard.")
    lines.append("")

    def fmt_row(ws, m):
        return (f"| {ws.isoformat()} | {m['total_copies']:,} | {m['unique_cards']} | "
                f"{m['top5_pct']:.1f}% | {m['top10_pct']:.1f}% | {m['top25_pct']:.1f}% | "
                f"{m['simpson']:.3f} | {m['eff_species']:.0f} | {m['gini']:.3f} | "
                f"{m['cards_for_50pct']} | {m['cards_for_90pct']} |")

    for variant in ("main", "main+side"):
        lines.append(f"## {variant}")
        lines.append("")
        lines.append("| week | total copies | unique cards | top5 % | top10 % | top25 % | Simpson | eff. species | Gini | cards→50% | cards→90% |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for ws in weeks:
            m = compute_metrics([c for _, c in sorted_counts(variant, ws)])
            lines.append(fmt_row(ws, m))
        lines.append("")
        last = weeks[-1]
        cards = sorted_counts(variant, last)
        total = sum(c for _, c in cards)
        lines.append(f"### Top {args.top} — most recent window (week of {last.isoformat()}, {variant})")
        lines.append("")
        lines.append("| # | card | copies | % of total |")
        lines.append("|---|---|---|---|")
        for rank, (name, copies) in enumerate(cards[:args.top], 1):
            lines.append(f"| {rank} | {name} | {copies:,} | {100.0 * copies / total:.2f}% |")
        lines.append("")

    with open(rp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    # ---- console summary ----
    print(f"Deck set: {args.decks}   Range: {start} -> {end}   Weeks: {len(weeks)}")
    print(f"Wrote: {csv_path}")
    print(f"  {args.out}/topN_{args.decks}_main.csv")
    print(f"  {args.out}/topN_{args.decks}_main+side.csv")
    print(f"  {rp}")
    print()
    last = weeks[-1]
    win_start, win_end = last - timedelta(days=21), last + timedelta(days=6)
    n_ev, n_de = window_context(con, win_start, win_end, df)
    print(f"Most recent window (week of {last.isoformat()}: {win_start} -> {win_end}): "
          f"{n_ev} events, {n_de} decks")
    for variant in ("main", "main+side"):
        cards = sorted_counts(variant, last)
        m = compute_metrics([c for _, c in cards])
        print(f"\n  [{variant}] top {args.top}:")
        total = m["total_copies"]
        for rank, (name, copies) in enumerate(cards[:args.top], 1):
            print(f"    {rank:>2}. {name:<28} {copies:>6,}  ({100.0 * copies / total:.2f}%)")
        print(f"      unique={m['unique_cards']}  top5%={m['top5_pct']:.1f}  "
              f"top25%={m['top25_pct']:.1f}  simpson={m['simpson']:.3f}  "
              f"gini={m['gini']:.3f}  eff_species={m['eff_species']:.0f}")


if __name__ == "__main__":
    main()
