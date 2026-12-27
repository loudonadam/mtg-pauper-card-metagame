#!/usr/bin/env python3
"""
Stage 5: raw-data walkthrough for ONE week, to vet the underlying data and process.

For a chosen week (Monday date) it prints/writes the rolling 4-week window's:
  * summary: date range, #events, #decks (per --decks filter), total card slots
  * the top-N mainboard cards with copies, % of total, and # of decks containing each
  * for the top 3 cards, a per-deck breakdown (event date, player, finish, copies)
  * a sample of the underlying decks (event date, player, finish, W-L)
  * what is excluded (basic lands, sideboard in main view, non-top8 decks)

Example:
  py 05_walkthrough.py --week 2026-10-19 --decks top8 --top 10
"""
import argparse
import csv
import sqlite3
from datetime import date, timedelta

BASIC_LAND_NAMES = [
    "Plains", "Island", "Swamp", "Mountain", "Forest",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest",
]

DECK_FILTERS = {
    "all": "",
    "top4": " AND d.final_rank <= 4",
    "top8": " AND d.final_rank <= 8",
    "top16": " AND d.final_rank <= 16",
    "five_zero": " AND d.wins >= 5 AND d.losses = 0",
    "eliminated": " AND d.eliminated = 1",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--week", type=date.fromisoformat, required=True, help="Monday date of the week")
    ap.add_argument("--decks", default="top8", choices=list(DECK_FILTERS))
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--out", default=None, help="write markdown here (default: print only)")
    args = ap.parse_args()

    con = sqlite3.connect(args.db, timeout=60)
    M = args.week
    ws, we = M - timedelta(days=21), M + timedelta(days=6)
    df = DECK_FILTERS[args.decks]
    ph = ",".join("?" * len(BASIC_LAND_NAMES))

    n_events = con.execute(
        "SELECT COUNT(DISTINCT d.event_id) FROM mtgo_decks d JOIN mtgo_events e ON e.event_id=d.event_id "
        "WHERE e.event_date BETWEEN ? AND ?", (ws.isoformat(), we.isoformat())).fetchone()[0]
    n_decks = con.execute(
        "SELECT COUNT(*) FROM mtgo_decks d JOIN mtgo_events e ON e.event_id=d.event_id "
        "WHERE e.event_date BETWEEN ? AND ?" + df, (ws.isoformat(), we.isoformat())).fetchone()[0]

    # top-N mainboard cards
    top_sql = f"""
        SELECT c.card_name, SUM(c.qty) copies, COUNT(DISTINCT c.decktournamentid) decks
        FROM mtgo_deck_cards c
        JOIN mtgo_decks d ON d.decktournamentid = c.decktournamentid
        JOIN mtgo_events e ON e.event_id = d.event_id
        WHERE e.event_date BETWEEN ? AND ? AND c.is_sideboard = 0
          AND c.rarity <> 'BASIC_LAND' AND c.card_name NOT IN ({ph}) {df}
        GROUP BY c.card_name ORDER BY copies DESC, c.card_name LIMIT ?
    """
    top = con.execute(top_sql, [ws.isoformat(), we.isoformat(), *BASIC_LAND_NAMES, args.top]).fetchall()
    total = con.execute(
        f"SELECT SUM(c.qty) FROM mtgo_deck_cards c JOIN mtgo_decks d ON d.decktournamentid=c.decktournamentid "
        f"JOIN mtgo_events e ON e.event_id=d.event_id WHERE e.event_date BETWEEN ? AND ? AND c.is_sideboard=0 "
        f"AND c.rarity<>'BASIC_LAND' AND c.card_name NOT IN ({ph}) {df}",
        [ws.isoformat(), we.isoformat(), *BASIC_LAND_NAMES]).fetchone()[0]

    L = []
    L.append(f"# Raw data walkthrough — week of **{M.isoformat()}** (deck set: {args.decks})")
    L.append("")
    L.append(f"**Rolling 4-week window:** {ws.isoformat()} → {we.isoformat()}  ")
    L.append(f"**Events:** {n_events}   **Decks ({args.decks}):** {n_decks}   "
             f"**Mainboard card slots:** {n_decks*60:,} (≈ {n_decks} × 60)   "
             f"**Non-basic-land copies counted:** {total:,}")
    L.append("")
    L.append(f"## Top {args.top} mainboard cards")
    L.append("")
    L.append("| # | Card | Copies | % of total | In N decks |")
    L.append("|---|---|---|---|---|")
    for i, (name, copies, decks) in enumerate(top, 1):
        L.append(f"| {i} | {name} | {copies:,} | {100.0*copies/total:.2f}% | {decks} |")
    L.append("")

    # per-deck breakdown for top 3 cards
    L.append("## How the count is built — top 3 cards, deck by deck")
    L.append("")
    L.append("Each row is one deck that played that card. `copies` is how many of that card the deck ran "
             "(1–4). The **Copies** column sums to the card's total above. Basic lands are excluded; "
             "this is the mainboard only.")
    for name, copies, decks in top[:3]:
        L.append("")
        L.append(f"### {name} — {copies:,} copies across {decks} decks")
        L.append("")
        rows = con.execute(
            f"SELECT e.event_date, d.player, d.final_rank, d.wins, d.losses, c.qty "
            f"FROM mtgo_deck_cards c JOIN mtgo_decks d ON d.decktournamentid=c.decktournamentid "
            f"JOIN mtgo_events e ON e.event_id=d.event_id "
            f"WHERE c.card_name=? AND c.is_sideboard=0 AND e.event_date BETWEEN ? AND ? {df} "
            f"ORDER BY e.event_date, d.final_rank",
            (name, ws.isoformat(), we.isoformat())).fetchall()
        L.append("| Event date | Player | Finish | W-L | Copies |")
        L.append("|---|---|---|---|---|")
        s = 0
        for ed, player, rank, w, l, qty in rows:
            s += qty
            L.append(f"| {ed} | {player} | {rank} | {w}-{l} | {qty} |")
        L.append(f"| **sum** | | | | **{s:,}** |")

    # sample of underlying decks
    L.append("")
    L.append(f"## Sample of the underlying decks ({args.decks})")
    L.append("")
    L.append("A slice of the actual MTGO event results behind the counts (first 20, by date then finish):")
    L.append("")
    decks = con.execute(
        f"SELECT e.event_date, d.player, d.final_rank, d.wins, d.losses "
        f"FROM mtgo_decks d JOIN mtgo_events e ON e.event_id=d.event_id "
        f"WHERE e.event_date BETWEEN ? AND ? {df} ORDER BY e.event_date, d.final_rank LIMIT 20",
        (ws.isoformat(), we.isoformat())).fetchall()
    L.append("| Event date | Player | Finish | W-L |")
    L.append("|---|---|---|---|")
    for ed, player, rank, w, l in decks:
        L.append(f"| {ed} | {player} | {rank} | {w}-{l} |")
    L.append("")
    L.append(f"*({n_decks} total {args.decks} decks in this window; {len(decks)} shown.)*")
    L.append("")
    L.append("## What is excluded from these counts")
    L.append("")
    L.append("- **Basic lands** — the 10 classic/snow basics plus landframe duals MTGO tags as `BASIC_LAND`.")
    L.append("- **Sideboard** — this view is mainboard only (`is_sideboard = 0`).")
    L.append(f"- **Decks outside {args.decks}** — only decks matching the filter are counted.")
    L.append("- **2023** — largely absent from the dataset (no MTGO URLs recovered for it).")

    text = "\n".join(L)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Wrote {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
