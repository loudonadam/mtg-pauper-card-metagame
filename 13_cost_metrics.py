#!/usr/bin/env py
"""13_cost_metrics.py — Weekly cost (CMC) metrics for the Pauper top-8 meta.

Uses the same deck selection / rolling window as 04_analyze.py (top8, 2024-2026,
rolling 4-week window, main vs main+side), but instead of diversity metrics it
computes the COST profile of the meta each week:

  avg_cmc        copy-weighted mean converted mana cost
  median_cmc     copy-weighted median CMC
  pct_cmc_le2    % of all card copies with CMC <= 2   (the "fast" share)
  pct_cmc_3      % of all card copies with CMC == 3
  pct_cmc_ge4    % of all card copies with CMC >= 4   (the "slow" share)
  cost_curve_0.. cost share at each integer CMC (0,1,2,3,4,5,6,7+)

Top-card cost metrics (the "core" of the meta, not the long tail):
  avg_cmc_top25    copy-weighted mean CMC over the top 25% of cards (by copies)
  median_cmc_top25 copy-weighted median CMC over the top 25% of cards
  avg_cmc_top50    copy-weighted mean CMC over the top 50% of cards
  median_cmc_top50 copy-weighted median CMC over the top 50% of cards
  "top 25%/50% of cards" = rank the window's cards by copy count and keep the
  top 25% / top 50% of the distinct cards (by card count); the avg/median are
  then copy-weighted over that subset. This isolates the cost of the cards that
  actually define the meta from the low-count long tail.

CMC source: scryfall_costs.json (all 1,227 unique top-8 cards resolved; 5 were
manually recovered — see 12_patch_missing.py). Cards whose CMC is null are
counted as CMC 0 and reported in the coverage summary.

Two cost views are written for every week (printed + a "self-reduction" model):
  printed  the raw Scryfall mana cost, as-is (the defensible baseline)
  reduced  self-reduction model: ONLY cards that reduce their OWN cost are
           cast at their realistic minimum cost (floor 1 for per-occurrence
           "-1" scaling; printed - fixed for conditional fixed reductions).
           Enablers that reduce OTHER cards' costs (Sunscape Familiar, Goblin
           Anarchomancer, Thornscape Familiar, Foundry Inspector) are NOT
           reduced. See REDUCERS_FULL. Approved by user 2026-11-30.

Writes: cost_top8.csv   (one row per week, both variants; printed cols + _r cols)
Usage:  py 13_cost_metrics.py
"""
import csv
import json
import os
import sqlite3
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))

BASIC_LAND_NAMES = [
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
]
START = date(2024, 1, 1)
END = date(2026, 11, 24)
SPAN = 4  # rolling weeks

# Self-reduction model (user-approved 2026-11-30): ONLY cards whose own oracle
# text reduces THEIR OWN cost. -X cards (Affinity / graveyard / draw / attack)
# are floored at CMC 1; fixed-reduction cards use printed - fixed. Verified
# against the real oracle text in scryfall_costs.json (all 21 reduce their OWN
# cost; full scan in 11b_cost_reducers.py). Enablers that reduce OTHER cards'
# costs are excluded: Sunscape Familiar, Goblin Anarchomancer, Thornscape
# Familiar, Foundry Inspector.
REDUCERS_FULL = {
    # Affinity for artifacts/creatures/Islands (-1 per relevant permanent) -> 1
    "Refurbished Familiar": 1, "Myr Enforcer": 1, "Thoughtcast": 1,
    "Utrom Monitor": 1, "Frogmite": 1, "Salt Road Packbeast": 1,
    "Gearseeker Serpent": 1, "Somber Hoverguard": 1, "Spire Golem": 1,
    "Steelfin Whale": 1,
    # -1 per instant/sorcery (or creature/artifact) in your graveyard -> 1
    "Tolarian Terror": 1, "Cryptic Serpent": 1, "Chitin Gravestalker": 1,
    "Writhing Necromass": 1,
    # -1 per card drawn / creature attacked this turn -> 1
    "Deem Inferior": 1, "Search Party Captain": 1,
    # Fixed conditional self-reduction (printed - fixed)
    "Of One Mind": 1,           # 3 - 2 (control a Human + a non-Human creature)
    "Ride's End": 2,            # 5 - 3 (targets a tapped permanent)
    "Out of Air": 2,            # 4 - 2 (targets a creature spell)
    "Focus the Mind": 3,        # 5 - 2 (cast another spell this turn)
    "Temporal Intervention": 1, # 3 - 2 (nonland left / spell warped this turn)
}


def load_costs():
    with open(os.path.join(HERE, "scryfall_costs.json"), encoding="utf-8") as f:
        raw = json.load(f)
    cmc = {}
    nulls = []
    for name, rec in raw.items():
        c = rec.get("cmc")
        if c is None:
            nulls.append(name)
            cmc[name] = 0.0
        else:
            cmc[name] = float(c)
    return cmc, nulls


def load_week_data(con, include_sideboard):
    side = "0,1" if include_sideboard else "0"
    ph = ",".join("?" * len(BASIC_LAND_NAMES))
    sql = f"""
        SELECT e.event_date, c.card_name, SUM(c.qty) AS copies
        FROM mtgo_deck_cards c
        JOIN mtgo_decks d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ?
          AND d.final_rank <= 8
          AND c.is_sideboard IN ({side})
          AND c.rarity <> 'BASIC_LAND'
          AND c.card_name NOT IN ({ph})
        GROUP BY e.event_date, c.card_name
    """
    rows = con.execute(sql, [START.isoformat(), END.isoformat(), *BASIC_LAND_NAMES]).fetchall()
    weekdata = {}
    for d, name, copies in rows:
        try:
            dd = date.fromisoformat(d)
        except (TypeError, ValueError):
            continue
        ws = dd - timedelta(days=dd.weekday())
        weekdata.setdefault(ws, {})[name] = weekdata.get(ws, {}).get(name, 0) + int(copies)
    return weekdata


def rolling(weekdata, anchor):
    out = {}
    for k in range(SPAN):
        ws = anchor - timedelta(weeks=k)
        for name, copies in weekdata.get(ws, {}).items():
            out[name] = out.get(name, 0) + copies
    return out


def weighted_median(pairs):
    """pairs: list of (value, weight). Returns weighted median value."""
    items = sorted((v, w) for v, w in pairs if w > 0)
    total = sum(w for _, w in items)
    if total <= 0:
        return None
    half = total / 2.0
    run = 0.0
    for v, w in items:
        run += w
        if run >= half:
            return v
    return items[-1][0] if items else None


def top_card_names(window, frac):
    """Return the set of card names in the top `frac` (e.g. 0.25) of the window's
    distinct cards, ranked by copy count (desc). At least 1 card is kept."""
    if not window:
        return set()
    ranked = sorted(window.items(), key=lambda kv: (-kv[1], kv[0]))
    k = max(1, int(round(len(ranked) * frac)))
    return {name for name, _ in ranked[:k]}


def subset_cost(pairs):
    """pairs: list of (cmc, copies) for a card subset. Returns (avg, median) or
    (None, None) if empty."""
    total = sum(n for _, n in pairs)
    if total <= 0:
        return None, None
    avg = sum(c * n for c, n in pairs) / total
    return avg, weighted_median(pairs)


def cost_metrics(window, cmc):
    total = sum(window.values())
    if total <= 0:
        return None
    weighted_cmc = []      # (cmc, copies)
    bucket = {}            # int_cmc -> copies
    for name, copies in window.items():
        c = cmc.get(name, 0.0)
        weighted_cmc.append((c, copies))
        key = min(int(round(c)), 7)
        bucket[key] = bucket.get(key, 0) + copies
    avg = sum(c * n for c, n in weighted_cmc) / total
    med = weighted_median(weighted_cmc)
    le2 = sum(n for c, n in weighted_cmc if c <= 2 + 1e-9)
    eq3 = sum(n for c, n in weighted_cmc if 2.999 <= c <= 3.001)
    ge4 = sum(n for c, n in weighted_cmc if c >= 4 - 1e-9)
    curve = [100.0 * bucket.get(k, 0) / total for k in range(8)]

    # Top-card cost: isolate the core of the meta from the low-count long tail.
    def topblock(frac):
        names = top_card_names(window, frac)
        pairs = [(cmc.get(n, 0.0), window[n]) for n in names]
        return subset_cost(pairs)

    avg25, med25 = topblock(0.25)
    avg50, med50 = topblock(0.50)

    return {
        "total_copies": total,
        "unique_cards": len(window),
        "avg_cmc": avg,
        "median_cmc": med,
        "pct_cmc_le2": 100.0 * le2 / total,
        "pct_cmc_3": 100.0 * eq3 / total,
        "pct_cmc_ge4": 100.0 * ge4 / total,
        "avg_cmc_top25": avg25,
        "median_cmc_top25": med25,
        "avg_cmc_top50": avg50,
        "median_cmc_top50": med50,
        "curve": curve,
    }


def load_n_decks():
    """Week/variant -> n_decks, from the diversity analysis (same selection rules)."""
    n = {}
    with open(os.path.join(HERE, "analysis_top8.csv"), newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            n[(row["week"], row["variant"])] = int(row["n_decks"])
    return n


def main():
    cmc, nulls = load_costs()
    cmc_reduced = dict(cmc)
    for name, rc in REDUCERS_FULL.items():
        if name in cmc_reduced:
            cmc_reduced[name] = float(rc)
    n_decks_map = load_n_decks()
    con = sqlite3.connect(os.path.join(HERE, "pauper.db"), timeout=60)
    data = {
        "main": load_week_data(con, False),
        "main+side": load_week_data(con, True),
    }
    weeks = sorted(set(data["main"].keys()) | set(data["main+side"].keys()))
    # Warm-up: skip anchors with <3 underlying weeks in the rolling window
    weeks = [ws for ws in weeks if sum(1 for k in range(SPAN) if (ws - timedelta(weeks=k)) in data["main"]) >= 3]

    base_metric = ["avg_cmc", "median_cmc", "pct_cmc_le2", "pct_cmc_3", "pct_cmc_ge4",
                   "avg_cmc_top25", "median_cmc_top25", "avg_cmc_top50", "median_cmc_top50",
                   "curve_0", "curve_1", "curve_2", "curve_3", "curve_4",
                   "curve_5", "curve_6", "curve_7"]
    cols = (["week", "n_decks", "variant", "total_copies", "unique_cards"]
            + base_metric + [c + "_r" for c in base_metric])
    out_path = os.path.join(HERE, "cost_top8.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        def fmt_row(m):
            def opt(v):
                return "" if v is None else f"{v:.4f}"
            return [f"{m['avg_cmc']:.4f}", f"{m['median_cmc']:.1f}",
                    f"{m['pct_cmc_le2']:.3f}", f"{m['pct_cmc_3']:.3f}",
                    f"{m['pct_cmc_ge4']:.3f}",
                    opt(m['avg_cmc_top25']), f"{m['median_cmc_top25']:.1f}" if m['median_cmc_top25'] is not None else "",
                    opt(m['avg_cmc_top50']), f"{m['median_cmc_top50']:.1f}" if m['median_cmc_top50'] is not None else "",
                    *[f"{c:.3f}" for c in m["curve"]]]
        for ws in weeks:
            for variant in ("main", "main+side"):
                window = rolling(data[variant], ws)
                mp = cost_metrics(window, cmc)
                if mp is None:
                    continue
                mr = cost_metrics(window, cmc_reduced)
                w.writerow([
                    ws.isoformat(), n_decks_map.get((ws.isoformat(), variant), ""),
                    variant, mp["total_copies"], mp["unique_cards"],
                    *fmt_row(mp), *fmt_row(mr),
                ])
    print("null-CMC cards (counted as 0):", len(nulls))
    for n in nulls:
        print("   -", n)
    print(f"Wrote {out_path}  ({len(weeks)} weeks x 2 variants)")
    # quick preview: first, middle, last week (main) — printed vs reduced
    for label, ws in [("first", weeks[0]), ("mid", weeks[len(weeks) // 2]), ("last", weeks[-1])]:
        wp = rolling(data["main"], ws)
        mp = cost_metrics(wp, cmc); mr = cost_metrics(wp, cmc_reduced)
        print(f"[main {label} {ws}] PRINTED avg={mp['avg_cmc']:.2f} top25avg={mp['avg_cmc_top25']:.2f} top50avg={mp['avg_cmc_top50']:.2f} ge4={mp['pct_cmc_ge4']:.1f}% | "
              f"REDUCED avg={mr['avg_cmc']:.2f} top25avg={mr['avg_cmc_top25']:.2f} ge4={mr['pct_cmc_ge4']:.1f}%")


if __name__ == "__main__":
    main()
