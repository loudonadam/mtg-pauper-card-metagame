#!/usr/bin/env python3
"""
Stage 18: Pauper meta CHANGES over time — quarterly (primary) and monthly (secondary).

Combines two sources, both cut to the top 32 placed decklists per event:
  * MTGO  — pauper.db tables mtgo_events / mtgo_decks / mtgo_deck_cards
            (final_rank <= 32; every 2024+ event records exactly 32 decklists)
  * Paper — pauper.db tables paper_events / paper_decks / paper_deck_cards
            (events with >= 50 players, status qualified/decks_done;
             only decks with rank_max <= 32 were stored)

Counting rules (user-approved):
  * mainboard AND sideboard are both counted (two variants: "main" and "main+side")
  * counted BY COPY — a card played 4x in one deck counts 4; summed across decks
  * a card is in the comparison universe if it has >= 10 copies in EITHER period
    (threshold computed within the selected source scope: All / MTGO / Paper)

Primary metric for change: share of the period's total copies (% of field),
delta = pct(period B) - pct(period A) in percentage points. Absolute copies are
reported alongside. (Raw copies would fake growth, because the number of
recorded MTGO events grows over time.)

Outputs (written to --out, default "."):
  period_summary.csv        events/decks/copies per period, variant, source
  period_cards.csv          per period x variant x source x card: copies, pct
  period_event_cards.csv    finest grain: period x variant x source x event x card
  deltas_quarterly.csv      consecutive-quarter gainers/losers (top N each)
  deltas_monthly.csv        consecutive-month gainers/losers (top N each)
  similarity_monthly.csv    adjacent-vs-far month similarity (Spearman + Jaccard)
  meta_change_report.md     human-readable report (quarterly headline, monthly
                            secondary, per-source appendix, paper-events-per-quarter,
                            similarity analysis)

Any-two-period comparison:
  py 18_quarterly_delta.py --compare-a 2025-Q3 --compare-b 2026-Q1

Example:
  py 18_quarterly_delta.py --top 10 --min-copies 10
"""
import argparse
import csv
import math
import os
import sqlite3
import sys
from datetime import date

BASIC_LAND_NAMES = [
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
]
VARIANTS = ("main", "main+side", "side")
SOURCES = ("MTGO", "Paper")


# --------------------------------------------------------------------------- loading
def load_all(con, start, end):
    """Return rows: (date, variant, source, event_id, event_name, card, copies).

    A mainboard row contributes to main and main+side; a sideboard row to side and
    main+side. The three variants are mutually exclusive card sets (main, side, or both).
    """
    ph = ",".join("?" * len(BASIC_LAND_NAMES))
    rows = []

    sql_mtgo = f"""
        SELECT e.event_date, e.event_id, e.name, c.card_name, c.qty, c.is_sideboard
        FROM mtgo_deck_cards c
        JOIN mtgo_decks   d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events  e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ?
          AND d.final_rank <= 32
          AND c.rarity <> 'BASIC_LAND'
          AND c.card_name NOT IN ({ph})
    """
    for d, eid, ename, name, qty, side in con.execute(sql_mtgo,
                                                      [start, end, *BASIC_LAND_NAMES]):
        rows.append((d, "main+side", "MTGO", eid, ename, name, int(qty)))
        if side == 0:
            rows.append((d, "main", "MTGO", eid, ename, name, int(qty)))
        else:
            rows.append((d, "side", "MTGO", eid, ename, name, int(qty)))

    sql_paper = f"""
        SELECT pe.event_date, pe.event_id, pe.name, pdc.card_name, pdc.qty, pdc.is_sideboard
        FROM paper_deck_cards pdc
        JOIN paper_decks  pd ON pd.deck_ref = pdc.deck_ref
        JOIN paper_events pe ON pe.event_id = pd.event_id
        WHERE pe.status IN ('qualified', 'decks_done')
          AND pe.event_date BETWEEN ? AND ?
          AND pdc.card_name NOT IN ({ph})
    """
    for d, eid, ename, name, qty, side in con.execute(sql_paper, [start, end, *BASIC_LAND_NAMES]):
        rows.append((d, "main+side", "Paper", eid, ename, name, int(qty)))
        if side == 0:
            rows.append((d, "main", "Paper", eid, ename, name, int(qty)))
        else:
            rows.append((d, "side", "Paper", eid, ename, name, int(qty)))

    return rows


def load_all_ranked(con, start, end):
    """Same shape as load_all, but each card's copies are weighted by 1/rank.

    MTGO rank = final_rank (1-32). Paper rank = rank_max (the upper bound of the
    recorded placement bucket, e.g. a top-8 finish is rank 8). This is the
    "competitive lens": a 1st-place finish counts more than a 32nd. The dashboard
    blends equal-weight (load_all) and this inverse-rank data via a slider; because
    the per-deck weight is linear in the slider, the blend is exact client-side.
    """
    ph = ",".join("?" * len(BASIC_LAND_NAMES))
    rows = []

    sql_mtgo = f"""
        SELECT e.event_date, e.event_id, e.name, c.card_name, c.qty, c.is_sideboard, d.final_rank
        FROM mtgo_deck_cards c
        JOIN mtgo_decks   d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events  e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ?
          AND d.final_rank BETWEEN 1 AND 32
          AND c.rarity <> 'BASIC_LAND'
          AND c.card_name NOT IN ({ph})
    """
    for d, eid, ename, name, qty, side, rank in con.execute(sql_mtgo,
                                                            [start, end, *BASIC_LAND_NAMES]):
        w = int(qty) / float(rank)
        rows.append((d, "main+side", "MTGO", eid, ename, name, w))
        if side == 0:
            rows.append((d, "main", "MTGO", eid, ename, name, w))
        else:
            rows.append((d, "side", "MTGO", eid, ename, name, w))

    sql_paper = f"""
        SELECT pe.event_date, pe.event_id, pe.name, pdc.card_name, pdc.qty, pdc.is_sideboard, pd.rank_max
        FROM paper_deck_cards pdc
        JOIN paper_decks  pd ON pd.deck_ref = pdc.deck_ref
        JOIN paper_events pe ON pe.event_id = pd.event_id
        WHERE pe.status IN ('qualified', 'decks_done')
          AND pe.event_date BETWEEN ? AND ?
          AND pd.rank_max BETWEEN 1 AND 32
          AND pdc.card_name NOT IN ({ph})
    """
    for d, eid, ename, name, qty, side, rank in con.execute(sql_paper,
                                                            [start, end, *BASIC_LAND_NAMES]):
        w = int(qty) / float(rank)
        rows.append((d, "main+side", "Paper", eid, ename, name, w))
        if side == 0:
            rows.append((d, "main", "Paper", eid, ename, name, w))
        else:
            rows.append((d, "side", "Paper", eid, ename, name, w))

    return rows


# --------------------------------------------------------------------------- aggregate
def build_tables(rows):
    """Aggregate rows into the structures used by every output."""
    period_cards = {}      # (period, variant, source, card) -> copies
    period_event = {}      # (period, variant, source, event_id, event_name, card) -> copies
    period_events = {}     # (period, variant, source) -> set of event_ids
    for d, variant, source, eid, ename, name, qty in rows:
        q = f"{d[:4]}-Q{(int(d[5:7]) - 1) // 3 + 1}"
        m = d[:7]
        for period in (q, m):
            pc = (period, variant, source, name)
            period_cards[pc] = period_cards.get(pc, 0) + qty
            pe = (period, variant, source, eid, ename, name)
            period_event[pe] = period_event.get(pe, 0) + qty
            period_events.setdefault((period, variant, source), set()).add(eid)

    # Precomputed totals: (period, variant, source) -> total copies, source in MTGO/Paper/All
    totals = {}
    for (period, variant, source, card), c in period_cards.items():
        totals[(period, variant, source)] = totals.get((period, variant, source), 0) + c
    for period in {p for (p, v, s) in totals}:
        for variant in VARIANTS:
            for source in SOURCES:
                if (period, variant, source) in totals:
                    totals[(period, variant, "All")] = (
                        totals.get((period, variant, "All"), 0)
                        + totals[(period, variant, source)])
    return period_cards, period_event, period_events, totals


def card_copies(period_cards, period, variant, source, card):
    if source == "All":
        return (period_cards.get((period, variant, "MTGO", card), 0)
                + period_cards.get((period, variant, "Paper", card), 0))
    return period_cards.get((period, variant, source, card), 0)


# --------------------------------------------------------------------------- deltas
def gainers_losers(period_cards, totals, pa, pb, variant, source, top_n, min_copies):
    """Top-N gainers and losers between period pa -> pb.

    Universe: cards with >= min_copies in EITHER period (within this source scope).
    Delta: percentage points of field share.
    """
    ta = totals.get((pa, variant, source), 0)
    tb = totals.get((pb, variant, source), 0)
    cards = set()
    for (p, v, s, c) in period_cards:
        if v != variant or p not in (pa, pb):
            continue
        if source != "All" and s != source:
            continue
        if (card_copies(period_cards, p, variant, source, c) >= min_copies):
            cards.add(c)
    recs = []
    for card in cards:
        ca = card_copies(period_cards, pa, variant, source, card)
        cb = card_copies(period_cards, pb, variant, source, card)
        pa_pct = 100.0 * ca / ta if ta else 0.0
        pb_pct = 100.0 * cb / tb if tb else 0.0
        recs.append({
            "card": card,
            "copies_a": ca, "pct_a": pa_pct,
            "copies_b": cb, "pct_b": pb_pct,
            "delta_pp": pb_pct - pa_pct,
        })
    recs.sort(key=lambda r: (-r["delta_pp"], r["card"]))
    gainers = recs[:top_n]
    losers = list(reversed(recs[-top_n:])) if len(recs) >= top_n else list(reversed(recs))
    return gainers, losers, ta, tb


# --------------------------------------------------------------------- similarity
def spearman(xs, ys):
    """Spearman rank correlation with average-rank tie handling."""
    n = len(xs)
    if n < 3:
        return None

    def ranks(vals):
        order = sorted(range(n), key=lambda i: vals[i])
        rk = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                rk[order[k]] = avg
            i = j + 1
        return rk

    rx, ry = ranks(xs), ranks(ys)
    mx = sum(rx) / n
    my = sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    vy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if vx == 0 or vy == 0:
        return None
    return cov / (vx * vy)


def month_similarity(period_cards, months, variant, top_set=50, vec_k=150):
    """For each lag 1..max, average Spearman (union of top-`vec_k` cards) and Jaccard
    of top-`top_set` card sets over all month pairs at that lag."""
    # Precompute per-month sorted card lists once (All sources combined).
    month_set = set(months)
    month_map = {}
    for (p, v, s, c), copies in period_cards.items():
        if v == variant and p in month_set:
            month_map.setdefault(p, {})[c] = month_map.get(p, {}).get(c, 0) + copies
    month_items = {p: sorted(items.items(), key=lambda kv: (-kv[1], kv[0]))
                   for p, items in month_map.items()}

    def topk(p, k):
        return month_items.get(p, [])[:k]

    n = len(months)
    max_lag = min(12, n - 1)
    out = []
    for lag in range(1, max_lag + 1):
        sps, jac = [], []
        for i in range(n - lag):
            ma, mb = months[i], months[i + lag]
            va = topk(ma, vec_k)
            vb = topk(mb, vec_k)
            union = sorted({c for c, _ in va} | {c for c, _ in vb})
            if len(union) < 10:
                continue
            ma_map = dict(month_items.get(ma, []))
            mb_map = dict(month_items.get(mb, []))
            xs = [ma_map.get(c, 0) for c in union]
            ys = [mb_map.get(c, 0) for c in union]
            sp = spearman(xs, ys)
            if sp is not None:
                sps.append(sp)
            sa = {c for c, _ in topk(ma, top_set)}
            sb = {c for c, _ in topk(mb, top_set)}
            if sa or sb:
                jac.append(len(sa & sb) / len(sa | sb))
        out.append({
            "lag": lag,
            "n_pairs": len(sps),
            "spearman": sum(sps) / len(sps) if sps else None,
            "jaccard": sum(jac) / len(jac) if jac else None,
        })
    return out


# --------------------------------------------------------------------------- output
def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def fmt_pct(x):
    return f"{x:.2f}"


def delta_table(L, period_cards, totals, pa, pb, variant, source, top_n, min_copies):
    g, l, ta, tb = gainers_losers(period_cards, totals, pa, pb, variant, source,
                                  top_n, min_copies)
    L.append(f"### {pa} → {pb} · {variant} · {source}")
    L.append("")
    L.append(f"Field: {ta:,} copies → {tb:,} copies")
    L.append("")
    L.append("| # | Gainer | pct A | pct B | Δ pp | | # | Loser | pct A | pct B | Δ pp |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for i in range(max(len(g), len(l))):
        gr = g[i] if i < len(g) else None
        lr = l[i] if i < len(l) else None
        if not gr and not lr:
            continue
        if gr and lr:
            L.append(f"| {i+1} | {gr['card']} | {gr['pct_a']:.2f}% | {gr['pct_b']:.2f}% | "
                     f"**{gr['delta_pp']:+.2f}** | | {i+1} | {lr['card']} | "
                     f"{lr['pct_a']:.2f}% | {lr['pct_b']:.2f}% | **{lr['delta_pp']:+.2f}** |")
        elif gr:
            L.append(f"| {i+1} | {gr['card']} | {gr['pct_a']:.2f}% | {gr['pct_b']:.2f}% | "
                     f"**{gr['delta_pp']:+.2f}** | | | | | | |")
        else:
            L.append(f"| | | | | | | {i+1} | {lr['card']} | {lr['pct_a']:.2f}% | "
                     f"{lr['pct_b']:.2f}% | **{lr['delta_pp']:+.2f}** |")
    L.append("")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--out", default=".", help="output directory")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--top", type=int, default=10, help="gainers/losers per period pair")
    ap.add_argument("--min-copies", type=int, default=10,
                    help="universe threshold: copies in either period")
    ap.add_argument("--compare-a", default=None, help="any-two-period: first period key")
    ap.add_argument("--compare-b", default=None, help="any-two-period: second period key")
    args = ap.parse_args()

    con = sqlite3.connect(args.db, timeout=60)
    rows = load_all(con, args.start, args.end)
    con.close()
    if not rows:
        sys.exit("No card rows in range. Check the crawl / date range.")

    period_cards, period_event, period_events, totals = build_tables(rows)
    quarters = sorted({p for (p, v, s) in period_events if "-Q" in p})
    months = sorted({p for (p, v, s) in period_events if "-Q" not in p})
    if not quarters or not months:
        sys.exit("Could not derive periods from the data.")

    out = args.out
    os.makedirs(out, exist_ok=True)
    # ------------------------------------------------------------- period summary
    summ = []
    for period in quarters + months:
        for variant in VARIANTS:
            for source in SOURCES:
                evs = period_events.get((period, variant, source), set())
                total = totals.get((period, variant, source), 0)
                uniq = sum(1 for (p, v, s, c) in period_cards
                           if p == period and v == variant and s == source)
                summ.append([period, variant, source, len(evs), total, uniq])
    write_csv(f"{out}/period_summary.csv",
              ["period", "variant", "source", "n_events", "total_copies", "unique_cards"],
              summ)

    # --------------------------------------------------------------- period cards
    pc_rows = []
    for (period, variant, source, card), copies in sorted(period_cards.items()):
        total = totals.get((period, variant, source), 0)
        pc_rows.append([period, variant, source, card, copies,
                        fmt_pct(100.0 * copies / total if total else 0.0)])
    write_csv(f"{out}/period_cards.csv",
              ["period", "variant", "source", "card", "copies", "pct_of_field"],
              pc_rows)

    # ------------------------------------------------------- period x event x card
    pe_rows = [[p, v, s, eid, ename, card, copies]
               for (p, v, s, eid, ename, card), copies in sorted(period_event.items())]
    write_csv(f"{out}/period_event_cards.csv",
              ["period", "variant", "source", "event_id", "event_name", "card", "copies"],
              pe_rows)

    # ------------------------------------------------------------- delta reports
    def delta_rows(periods, label):
        rr = []
        for i in range(len(periods) - 1):
            pa, pb = periods[i], periods[i + 1]
            for variant in VARIANTS:
                for source in ("All", "MTGO", "Paper"):
                    g, l, ta, tb = gainers_losers(
                        period_cards, totals, pa, pb, variant, source,
                        args.top, args.min_copies)
                    for kind, recs in (("gainer", g), ("loser", l)):
                        for rank, r in enumerate(recs, 1):
                            rr.append([label, pa, pb, variant, source, kind, rank,
                                       r["card"], r["copies_a"], fmt_pct(r["pct_a"]),
                                       r["copies_b"], fmt_pct(r["pct_b"]),
                                       fmt_pct(r["delta_pp"])])
        return rr

    write_csv(f"{out}/deltas_quarterly.csv",
              ["granularity", "period_a", "period_b", "variant", "source", "direction",
               "rank", "card", "copies_a", "pct_a", "copies_b", "pct_b", "delta_pp"],
              delta_rows(quarters, "quarterly"))
    write_csv(f"{out}/deltas_monthly.csv",
              ["granularity", "period_a", "period_b", "variant", "source", "direction",
               "rank", "card", "copies_a", "pct_a", "copies_b", "pct_b", "delta_pp"],
              delta_rows(months, "monthly"))

    # ---------------------------------------------------------------- similarity
    sim_rows = []
    for variant in VARIANTS:
        for r in month_similarity(period_cards, months, variant):
            sim_rows.append([variant, r["lag"], r["n_pairs"],
                             f"{r['spearman']:.4f}" if r["spearman"] is not None else "",
                             f"{r['jaccard']:.4f}" if r["jaccard"] is not None else ""])
    write_csv(f"{out}/similarity_monthly.csv",
              ["variant", "lag_months", "n_pairs", "spearman_top150", "jaccard_top50"],
              sim_rows)

    # ------------------------------------------------------------ any-two compare
    compare = None
    if args.compare_a and args.compare_b:
        if args.compare_a not in quarters + months or args.compare_b not in quarters + months:
            sys.exit(f"Unknown period key. Quarters: {quarters}\nMonths: {months}")
        compare = (args.compare_a, args.compare_b)

    # ------------------------------------------------------------------- report
    write_report(f"{out}/meta_change_report.md", quarters, months,
                 period_cards, totals, period_events, args, compare,
                 [r for r in sim_rows if r[0] == "main+side"])

    print(f"Quarters: {quarters[0]} .. {quarters[-1]} ({len(quarters)})")
    print(f"Months:   {months[0]} .. {months[-1]} ({len(months)})")
    for name in ("period_summary.csv", "period_cards.csv", "period_event_cards.csv",
                 "deltas_quarterly.csv", "deltas_monthly.csv",
                 "similarity_monthly.csv", "meta_change_report.md"):
        print(f"Wrote {out}/{name}")
    if compare:
        pa, pb = compare
        g, l, ta, tb = gainers_losers(period_cards, totals, pa, pb, "main+side", "All",
                                      args.top, args.min_copies)
        print(f"\nCompare {pa} -> {pb} (main+side, All):")
        print("  Gainers:")
        for r in g:
            print(f"    {r['card']:<28} {r['pct_a']:6.2f}% -> {r['pct_b']:6.2f}%  ({r['delta_pp']:+.2f}pp)")
        print("  Losers:")
        for r in l:
            print(f"    {r['card']:<28} {r['pct_a']:6.2f}% -> {r['pct_b']:6.2f}%  ({r['delta_pp']:+.2f}pp)")


# --------------------------------------------------------------------------- report
def write_report(path, quarters, months, period_cards, totals, period_events,
                 args, compare, sim_mss):
    L = []
    L.append("# Pauper Meta Change Report — quarterly winners & losers")
    L.append("")
    L.append(f"Range: **{args.start} → {args.end}** · "
             f"{quarters[0]} → {quarters[-1]} ({len(quarters)} quarters), "
             f"{months[0]} → {months[-1]} ({len(months)} months)")
    L.append("")
    L.append("**Sources** (both cut to the top 32 placed decklists per event):")
    L.append("")
    L.append("- **MTGO** — all 32 recorded decklists per event (MTGO fields are 24–88 players, "
             "so top 32 ≈ top 40–70% of the field).")
    L.append("- **Paper** — MTGTop8 events with 50+ players; only the recorded top-32 cut "
             "(placement groups like 17–32 qualify; 33–64 excluded).")
    L.append("")
    L.append("**Counting:** mainboard + sideboard both counted (two variants shown), **by copy** "
             "(4 copies in one deck = 4).")
    L.append("")
    L.append(f"**Universe:** cards with ≥ {args.min_copies} copies in either period (within the "
             "selected source scope). **Delta metric:** percentage points of field share "
             "(`% of total copies in period B − % in A`). Raw copies are shown alongside but "
             "are NOT the ranking metric — the number of recorded MTGO events grows over time, "
             "so raw copies would fake growth.")
    L.append("")

    # ---- coverage
    L.append("## Coverage")
    L.append("")
    L.append("| quarter | MTGO events | Paper events |")
    L.append("|---|---|---|")
    for q in quarters:
        mtgo_n = len(period_events.get((q, "main", "MTGO"), set()))
        paper_n = len(period_events.get((q, "main", "Paper"), set()))
        L.append(f"| {q} | {mtgo_n} | {paper_n} |")
    avg = (sum(len(period_events.get((q, "main", "Paper"), set())) for q in quarters)
           / len(quarters)) if quarters else 0
    L.append("")
    L.append(f"**Average paper events per quarter: {avg:.1f}**")
    L.append("")

    # ---- quarterly headline
    L.append("## Quarterly — biggest movers (main + sideboard, all sources)")
    L.append("")
    for i in range(len(quarters) - 1):
        delta_table(L, period_cards, totals, quarters[i], quarters[i + 1],
                    "main+side", "All", args.top, args.min_copies)

    if compare:
        L.append("## Requested comparison")
        L.append("")
        delta_table(L, period_cards, totals, compare[0], compare[1], "main+side", "All",
                    args.top, args.min_copies)
        delta_table(L, period_cards, totals, compare[0], compare[1], "main", "All",
                    args.top, args.min_copies)

    # ---- mainboard-only appendix
    L.append("## Appendix — mainboard only (all sources)")
    L.append("")
    for i in range(len(quarters) - 1):
        delta_table(L, period_cards, totals, quarters[i], quarters[i + 1],
                    "main", "All", args.top, args.min_copies)

    # ---- per-source appendix
    L.append("## Appendix — by source (main + sideboard)")
    L.append("")
    for source in ("MTGO", "Paper"):
        L.append(f"### {source} only")
        L.append("")
        for i in range(len(quarters) - 1):
            delta_table(L, period_cards, totals, quarters[i], quarters[i + 1],
                        "main+side", source, args.top, args.min_copies)

    # ---- monthly secondary
    L.append("## Monthly (secondary view)")
    L.append("")
    L.append("Monthly movers are noisier than quarterly — see the similarity analysis below "
             "for how much month-to-month signal there is.")
    L.append("")
    for i in range(len(months) - 1):
        delta_table(L, period_cards, totals, months[i], months[i + 1],
                    "main+side", "All", args.top, args.min_copies)

    # ---- similarity
    L.append("## Adjacent-vs-far month similarity")
    L.append("")
    L.append("For each lag (1–12 months), the average **Spearman rank correlation** of per-card "
             "copy totals (over the union of each pair's top-150 cards) and the average "
             "**Jaccard overlap of each pair's top-50 card sets**, across all month pairs at "
             "that lag (main + sideboard, all sources).")
    L.append("")
    L.append("| lag | pairs | Spearman (top-150) | Jaccard (top-50) |")
    L.append("|---|---|---|---|")
    for r in sim_mss:
        L.append(f"| {r[1]} | {r[2]} | {r[3]} | {r[4]} |")
    L.append("")
    if len(sim_mss) >= 3:
        lag1 = float(sim_mss[0][3]) if sim_mss[0][3] else 0.0
        far = [float(r[3]) for r in sim_mss[2:] if r[3]]
        far_avg = sum(far) / len(far) if far else 0.0
        verdict = ("Monthly granularity carries real signal: adjacent months are clearly more "
                   "similar to each other than months farther apart."
                   if lag1 - far_avg >= 0.05 else
                   "Monthly granularity is borderline: adjacent months are only slightly more "
                   "similar than distant ones — monthly movers will be noisier than quarterly.")
        L.append(f"**Verdict:** lag-1 Spearman = {lag1:.3f} vs far-lag average = {far_avg:.3f} "
                 f"(gap {lag1 - far_avg:+.3f}). {verdict}")
        L.append("")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    main()