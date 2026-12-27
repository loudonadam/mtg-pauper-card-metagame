#!/usr/bin/env py
"""15_price_metrics.py — Weekly USD cost of the Pauper top-8 meta over time.

Uses the SAME deck selection / rolling window as 04_analyze.py / 13_cost_metrics.py
(top-8, 2024-2026, rolling 4-week window, mainboard vs main+side) but instead of
card count or CMC it prices every card in USD and tracks how the cost of the meta
has changed week to week.

Pricing source
--------------
Card Kingdom v2 pricelist snapshot (cached in the "Pauper Meta Price" project at
dashboard/ck_pricelist.json). Card Kingdom exposes no reliable long price-history
API, so this is a SINGLE CURRENT SNAPSHOT. That means week-to-week deck-cost
differences reflect the changing composition of the meta (which cards are played),
NOT actual price movement over time. This limitation is disclosed in the
dashboard and EXPLAINER.md.

Name -> price resolution reuses the robust logic from the Pauper Meta Price
project (dashboard/build_data.py): NFC/diacritic folding, slash-card handling,
named-variant + foil exclusion, and a fuzzy fallback (cutoff 0.90) for mojibake.

Inflation line
--------------
Real BLS CPI-U (all items, U.S. city average, NOT seasonally adjusted,
1982-84 = 100), monthly, Jan 2024 - Oct 2026. Each week is mapped to the CPI-U
for its calendar month (Nov/Dec 2026 hold the latest released value, Oct 2026).
The index is normalized to Jan 2024 = 100 so it can be compared on the same
chart as an indexed deck-cost line.

Metrics per week (rolling 4-week window, per variant):
  n_decks        number of top-8 decks in the window

  BY-CARD (primary, per directive #5 2026-11-30):
  avg_price_top25 / median_price_top25   copy-weighted avg/median price over the
                                          top 25% of the window's cards (rank cards
                                          by copy count, keep top 25% by card count)
  avg_price_top50 / median_price_top50   same over the top 50% of cards

  BY-DECK (alternative view):
  avg_deck       mean total deck cost (USD)
  median_deck    median total deck cost (USD)

  Baseline / coverage:
  avg_card       copy-weighted mean price per card = total spend / total copies
  priced_pct     % of card copies that resolved to a price (coverage)
  cpi_index      CPI-U inflation index (Jan 2024 = 100)

Unpriced cards count as $0 in every price metric (user-approved 2026-11-30).

Writes:
  price_top8.csv            one row per week, both variants + CPI-U index
  price_topcards_main.csv   top 10 cards by total spend per week (mainboard)
  price_topcards_ms.csv     top 10 cards by total spend per week (main+side)
Usage:
  py 15_price_metrics.py
"""
import calendar
import csv
import json
import os
import re
import sqlite3
import unicodedata
import difflib
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
PRICE_PROJECT = r"C:\Users\loudonadam\Desktop\Projects\Pauper Meta Price"
PRICE_CACHE = os.path.join(PRICE_PROJECT, "dashboard", "ck_pricelist.json")

BASIC_LAND_NAMES = [
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
]
START = date(2024, 1, 1)
END = date(2026, 11, 24)
SPAN = 4  # rolling weeks
FUZZY_CUTOFF = 0.90

# ---------------------------------------------------------------------------
# Name normalization + price resolution (copied from Pauper Meta Price build_data.py)
# ---------------------------------------------------------------------------

def fold(x):
    x = unicodedata.normalize("NFC", str(x))
    for a, b in [("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2026", "...")]:
        x = x.replace(a, b)
    x = re.sub(r"//|/", " ", x)
    d = unicodedata.normalize("NFKD", x)
    d = "".join(ch for ch in d if not unicodedata.combining(ch))
    return " ".join(d.lower().split())


def is_named_variant(v):
    if not v:
        return False
    return bool(re.search(r"[a-zA-Z]", str(v)))


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def entry_price(e):
    retail = to_float(e.get("price_retail"))
    buy = to_float(e.get("price_buy"))
    if retail is not None and retail > 0:
        return retail
    if buy is not None and buy > 0:
        return buy
    return None


class PriceResolver:
    def __init__(self, pricelist):
        self.best = {}
        for e in pricelist.get("data", []):
            nm = e.get("name")
            if not nm:
                continue
            if str(e.get("is_foil", "false")).lower() == "true":
                continue
            if is_named_variant(e.get("variation")):
                continue
            price = entry_price(e)
            if price is None:
                continue
            key = fold(nm)
            cur = self.best.get(key)
            if cur is None or price < cur:
                self.best[key] = price
        self._alpha_to_key = {}
        for k in self.best:
            a = re.sub(r"[^a-z]", "", k)
            if a and a not in self._alpha_to_key:
                self._alpha_to_key[a] = k
        self._alpha_names = sorted(self._alpha_to_key.keys())

    def __len__(self):
        return len(self.best)

    def resolve(self, name):
        key = fold(name)
        if key in self.best:
            return self.best[key], name, "exact"
        if self._alpha_names:
            a = re.sub(r"[^a-z]", "", key)
            match = difflib.get_close_matches(a, self._alpha_names, n=1, cutoff=FUZZY_CUTOFF)
            if match:
                folded = self._alpha_to_key[match[0]]
                return self.best[folded], folded, "fuzzy"
        return None, None, "miss"


# ---------------------------------------------------------------------------
# CPI-U (BLS, all items, U.S. city average, NOT seasonally adjusted, 1982-84=100)
# Monthly, Jan 2024 - Dec 2026. Oct 2025 interpolated (not published in source);
# Nov/Dec 2026 hold the latest released value (Oct 2026).
# ---------------------------------------------------------------------------
CPI_MONTHLY = {
    (2024, 1): 308.417, (2024, 2): 310.326, (2024, 3): 312.332, (2024, 4): 313.548,
    (2024, 5): 314.069, (2024, 6): 314.175, (2024, 7): 314.540, (2024, 8): 314.796,
    (2024, 9): 315.301, (2024, 10): 315.664, (2024, 11): 315.493, (2024, 12): 315.605,
    (2025, 1): 317.671, (2025, 2): 319.082, (2025, 3): 319.799, (2025, 4): 320.795,
    (2025, 5): 321.465, (2025, 6): 322.561, (2025, 7): 323.048, (2025, 8): 323.976,
    (2025, 9): 324.800, (2025, 10): 324.461, (2025, 11): 324.122, (2025, 12): 324.054,
    (2026, 1): 325.252, (2026, 2): 326.785, (2026, 3): 330.213, (2026, 4): 333.020,
    (2026, 5): 335.123, (2026, 6): 333.952, (2026, 7): 333.918, (2026, 8): 334.980,
    (2026, 9): 336.940, (2026, 10): 337.511, (2026, 11): 337.511, (2026, 12): 337.511,
}
CPI_BASE = CPI_MONTHLY[(2024, 1)]  # Jan 2024 = 100 index base


def cpi_interpolated(week_monday):
    """Raw CPI-U value, linearly interpolated within the month based on the week's day.
    Produces a smooth ramp instead of flat monthly steps."""
    y, m, d = week_monday.year, week_monday.month, week_monday.day
    curr = CPI_MONTHLY.get((y, m))
    if curr is None:
        for mm in range(m, 0, -1):
            if (y, mm) in CPI_MONTHLY:
                curr = CPI_MONTHLY[(y, mm)]
                break
        else:
            curr = CPI_MONTHLY[(y - 1, 12)]
    prev = CPI_MONTHLY.get((y, m - 1)) if m > 1 else CPI_MONTHLY.get((y - 1, 12), curr)
    if prev is None:
        prev = curr
    days_in_month = calendar.monthrange(y, m)[1]
    fraction = (d - 1) / max(days_in_month - 1, 1)
    return prev + fraction * (curr - prev)


# ---------------------------------------------------------------------------
# Deck loading
# ---------------------------------------------------------------------------

def load_decks(con, resolver):
    """Return (by_week, miss_main). by_week: week -> list of deck records, each
    with total costs, copy counts, and per-card spend lists for top-card ranking."""
    ph = ",".join("?" * len(BASIC_LAND_NAMES))
    sql = f"""
        SELECT e.event_date, c.decktournamentid, c.card_name, c.qty, c.is_sideboard
        FROM mtgo_deck_cards c
        JOIN mtgo_decks d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ?
          AND d.final_rank <= 8
          AND c.rarity <> 'BASIC_LAND'
          AND c.card_name NOT IN ({ph})
    """
    rows = con.execute(sql, [START.isoformat(), END.isoformat(), *BASIC_LAND_NAMES]).fetchall()

    decks = {}  # decktournamentid -> record
    miss_main = {}
    for d, dtid, name, qty, side in rows:
        rec = decks.setdefault(dtid, {"event_date": d, "main": [], "side": []})
        unit, matched, method = resolver.resolve(name)
        bucket = rec["main"] if side == 0 else rec["side"]
        if unit is None and side == 0:
            miss_main[name] = miss_main.get(name, 0) + int(qty)
        bucket.append((name, int(qty), unit))

    by_week = {}
    for dtid, rec in decks.items():
        try:
            dd = date.fromisoformat(rec["event_date"])
        except (TypeError, ValueError):
            continue
        ws = dd - timedelta(days=dd.weekday())

        def stats(cards):
            cost = sum((p or 0.0) * q for _, q, p in cards)
            copies = sum(q for _, q, _ in cards)
            priced = sum(q for _, q, p in cards if p is not None)
            return cost, copies, priced

        main_cost, main_copies, main_priced = stats(rec["main"])
        side_cost, side_copies, side_priced = stats(rec["side"])
        by_week.setdefault(ws, []).append({
            "main_cost": main_cost,
            "ms_cost": main_cost + side_cost,
            "main_copies": main_copies,
            "ms_copies": main_copies + side_copies,
            "main_priced_pct": (100.0 * main_priced / main_copies) if main_copies else 0.0,
            "ms_priced_pct": (100.0 * (main_priced + side_priced) / (main_copies + side_copies))
                            if (main_copies + side_copies) else 0.0,
            "main_cards": rec["main"],
            "side_cards": rec["side"],
        })
    return by_week, miss_main


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def window_decks(by_week, anchor):
    out = []
    for k in range(SPAN):
        out.extend(by_week.get(anchor - timedelta(weeks=k), []))
    return out


def card_window(ds, include_side):
    """Aggregate a window of decks into ({name: copies}, {name: unit_price|None}).
    Price resolution is deterministic per card name, so last-write-wins is safe."""
    copies = {}
    price = {}
    for d in ds:
        cards = d["main_cards"] + (d["side_cards"] if include_side else [])
        for name, q, p in cards:
            copies[name] = copies.get(name, 0) + q
            price[name] = p
    return copies, price


def weighted_median(pairs):
    """Copy-weighted median of (value, copies) pairs."""
    total = sum(n for _, n in pairs)
    if total <= 0:
        return None
    half = total / 2.0
    acc = 0.0
    for v, n in sorted(pairs):
        acc += n
        if acc >= half:
            return v
    return None


def top_price_stats(window, frac):
    """window: ({name: copies}, {name: price|None}). Returns (avg, median) of the
    copy-weighted price over the top `frac` of the window's cards (by copy count,
    top `frac` kept by card count), or (None, None) if empty. Unpriced cards
    count as $0 (user-approved). Mirrors 13_cost_metrics.py top25/top50."""
    copies, price = window
    if not copies:
        return None, None
    ranked = sorted(copies.items(), key=lambda kv: (-kv[1], kv[0]))
    k = max(1, int(round(len(ranked) * frac)))
    pairs = [(price.get(n) or 0.0, c) for n, c in ranked[:k]]
    total = sum(c for _, c in pairs)
    if total <= 0:
        return None, None
    avg = sum(p * c for p, c in pairs) / total
    return avg, weighted_median(pairs)


def top5_spend_share(window):
    """Percentage of total dollar spend held by the top-5 cards (by unit_price x copies).
    Returns None if no spend data."""
    copies, price = window
    if not copies:
        return None
    spends = [((price.get(n) or 0.0) * c, n) for n, c in copies.items()]
    total = sum(s for s, _ in spends)
    if total <= 0:
        return None
    spends.sort(key=lambda x: -x[0])
    top5 = sum(s for s, _ in spends[:5])
    return 100.0 * top5 / total


def main():
    print("Loading Card Kingdom pricelist ...")
    with open(PRICE_CACHE, encoding="utf-8") as f:
        pricelist = json.load(f)
    resolver = PriceResolver(pricelist)
    print("price map cards:", len(resolver))

    con = sqlite3.connect(os.path.join(HERE, "pauper.db"), timeout=60)
    by_week, miss_main = load_decks(con, resolver)
    all_weeks = sorted(by_week.keys())
    # Warm-up: skip anchors with <3 underlying weeks in the rolling window
    weeks = [ws for ws in all_weeks if sum(1 for k in range(SPAN) if (ws - timedelta(weeks=k)) in by_week) >= 3]
    print(f"weeks: {len(weeks)} (of {len(all_weeks)} total)   decks total: {sum(len(v) for v in by_week.values())}")
    # Precompute CPI index series (smooth, first week = 100)
    cpi_raw = {ws: cpi_interpolated(ws) for ws in weeks}
    cpi_base = cpi_raw[weeks[0]] if weeks else 1.0
    cpi_index = {ws: 100.0 * cpi_raw[ws] / cpi_base for ws in weeks}
    print("unpriced mainboard cards (name: copies):")
    for name, c in sorted(miss_main.items(), key=lambda kv: -kv[1])[:20]:
        print(f"   - {name}: {c}")

    # ---- weekly metrics ----
    def f4(v):
        return "" if v is None else f"{v:.4f}"

    out_path = os.path.join(HERE, "price_top8.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "week", "n_decks",
            "main_avg_price_top25", "main_median_price_top25",
            "main_avg_price_top50", "main_median_price_top50",
            "main_avg_deck", "main_median_deck", "main_avg_card", "main_priced_pct",
            "main_top5_spend_pct",
            "ms_avg_price_top25", "ms_median_price_top25",
            "ms_avg_price_top50", "ms_median_price_top50",
            "ms_avg_deck", "ms_median_deck", "ms_avg_card", "ms_priced_pct",
            "ms_top5_spend_pct",
            "cpi_index",
        ])
        for ws in weeks:
            ds = window_decks(by_week, ws)
            if not ds:
                continue
            # by-card (primary)
            main_pc = card_window(ds, include_side=False)
            ms_pc = card_window(ds, include_side=True)
            m25a, m25m = top_price_stats(main_pc, 0.25)
            m50a, m50m = top_price_stats(main_pc, 0.50)
            s25a, s25m = top_price_stats(ms_pc, 0.25)
            s50a, s50m = top_price_stats(ms_pc, 0.50)
            # by-deck (alternative view)
            main_costs = [d["main_cost"] for d in ds]
            ms_costs = [d["ms_cost"] for d in ds]
            main_spend = sum(d["main_cost"] for d in ds)
            main_copies = sum(d["main_copies"] for d in ds)
            ms_spend = sum(d["ms_cost"] for d in ds)
            ms_copies = sum(d["ms_copies"] for d in ds)
            # top-5 spend share
            main_t5 = top5_spend_share(main_pc)
            ms_t5 = top5_spend_share(ms_pc)
            w.writerow([
                ws.isoformat(), len(ds),
                f4(m25a), f4(m25m), f4(m50a), f4(m50m),
                f"{sum(main_costs) / len(main_costs):.4f}",
                f"{median(main_costs):.4f}",
                f"{(main_spend / main_copies) if main_copies else 0:.4f}",
                f"{sum(d['main_priced_pct'] for d in ds) / len(ds):.3f}",
                f4(main_t5),
                f4(s25a), f4(s25m), f4(s50a), f4(s50m),
                f"{sum(ms_costs) / len(ms_costs):.4f}",
                f"{median(ms_costs):.4f}",
                f"{(ms_spend / ms_copies) if ms_copies else 0:.4f}",
                f"{sum(d['ms_priced_pct'] for d in ds) / len(ds):.3f}",
                f4(ms_t5),
                f"{cpi_index[ws]:.3f}",
            ])
    print(f"Wrote {out_path}")

    # quick preview: first, middle, last week (main)
    for label, ws in [("first", weeks[0]), ("mid", weeks[len(weeks) // 2]), ("last", weeks[-1])]:
        ds = window_decks(by_week, ws)
        pc = card_window(ds, include_side=False)
        a25, m25 = top_price_stats(pc, 0.25)
        a50, m50 = top_price_stats(pc, 0.50)
        print(f"[main {label} {ws}] top25 avg=${a25:.2f} med=${m25:.2f} | "
              f"top50 avg=${a50:.2f} med=${m50:.2f} | "
              f"deck avg=${sum(d['main_cost'] for d in ds) / len(ds):.2f}")

    # ---- top spend cards per week ----
    def write_topcards(path, include_side):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["week", "rank", "card", "copies", "unit_price", "spend"])
            for ws in weeks:
                spend = {}
                copies = {}
                unit = {}
                for d in window_decks(by_week, ws):
                    cards = d["main_cards"] + (d["side_cards"] if include_side else [])
                    for name, q, p in cards:
                        copies[name] = copies.get(name, 0) + q
                        if p is not None:
                            spend[name] = spend.get(name, 0.0) + p * q
                            if name not in unit:
                                unit[name] = p
                ranked = sorted(spend.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
                for i, (name, sp) in enumerate(ranked, 1):
                    w.writerow([
                        ws.isoformat(), i, name, copies.get(name, 0),
                        f"{unit.get(name, 0):.4f}", f"{sp:.4f}",
                    ])
        print(f"Wrote {path}")

    write_topcards(os.path.join(HERE, "price_topcards_main.csv"), False)
    write_topcards(os.path.join(HERE, "price_topcards_ms.csv"), True)
    print("done")


if __name__ == "__main__":
    main()