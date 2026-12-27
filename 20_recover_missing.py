#!/usr/bin/env python3
"""
Stage 20: Recover MTGO deck data for events that have a row in mtgo_events but
zero rows in mtgo_decks (within the analysis window).

WHY A DEDICATED SCRIPT (2026-12-25)
-----------------------------------
The dashboard showed wildly different deck counts per month (e.g. Aug 2026 had
about half the copies of Jul/Sep 2026). Investigation found 162 "empty" events.
They split into two very different groups:

  1) DUPLICATES (~108): the same real MTGO event recorded under TWO different
     event_ids. MTGO builds the URL as pauper-challenge-32-<YYYY-MM-DD><id>, and
     the fetcher derives event_id from the trailing digits, so the URL's day gets
     fused in (e.g. real id 12607234 -> event_id 2112607234 on one source row and
     1512607234 on another). The decks are ALREADY counted under the sibling
     event_id. Re-inserting them would just MOVE rows (INSERT OR REPLACE) with no
     new data - this is why re-running 03_fetch_mtgo.py "recovered" almost nothing.

  2) GENUINELY MISSING (subset of the broken-cache group): the mtgo.com page was
     cached as a transient error page (an MTGO "browserErrors" landing page, no
     decklists.data payload) so the decks were never captured. A fresh fetch now
     returns the real data (verified: HTTP 200 + full payload).

STRATEGY (safe + idempotent)
-----------------------------
For each empty event:
  * valid cache   -> parse it (no network)
  * broken cache  -> fresh network fetch (polite sleep), then parse
  * INSERT OR IGNORE into mtgo_decks / mtgo_deck_cards, keyed on the stable
    decktournamentid primary key.
      - duplicate event  -> dtid already present -> row skipped (no double count)
      - missing event    -> dtid absent         -> row inserted (real recovery)
This recovers the missing data without ever double-counting the duplicates.

Usage:
  py 20_recover_missing.py                 # recover all empty events in window
  py 20_recover_missing.py --start 2026-08-01 --end 2026-08-31 --limit 5
  py 20_recover_missing.py --dry-run       # report what would happen, no writes
"""
import argparse
import importlib.util
import json
import re
import sqlite3
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

# ---- reuse the proven parse/http helpers from stage 3 (no re-implementation) ---
_spec = importlib.util.spec_from_file_location("f03", "03_fetch_mtgo.py")
f03 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(f03)

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def cache_is_valid(path):
    """True if the cached page actually contains a usable decklists payload."""
    if not path.exists():
        return False
    try:
        t = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    m = re.search(r"decklists\.data\s*=\s*", t)
    if not m:
        return False
    try:
        obj, _ = json.JSONDecoder().raw_decode(t[m.end():])
    except ValueError:
        return False
    return isinstance(obj, dict) and any(
        (dl.get("main_deck") or []) for dl in (obj.get("decklists") or []))


def fresh_fetch(url, path, sleep):
    """GET a fresh copy (ignoring any stale cache). Returns html or None.
    Hard-stops on 403/429 so we never hammer the site."""
    status, text = f03.http_get(url, sleep)
    if status in (403, 429):
        sys.exit(f"HTTP {status} from {url}. Stopping to avoid hammering mtgo.com. "
                 f"Raise --sleep and re-run.")
    if 200 <= status < 300 and text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text
    return None


def insert_event(con, ev_id, mtgo_url, name, event_date, meta, decks, dry_run):
    """INSERT OR IGNORE decks + cards keyed on decktournamentid. Returns (inserted, skipped)."""
    inserted = skipped = 0
    for dk in decks:
        dtid = dk.get("decktournamentid")
        if not dtid:
            skipped += 1
            continue
        exists = con.execute(
            "SELECT 1 FROM mtgo_decks WHERE decktournamentid=?", (dtid,)).fetchone()
        if exists:
            skipped += 1
            continue
        inserted += 1
        if dry_run:
            continue
        con.execute(
            "INSERT OR IGNORE INTO mtgo_decks "
            "(decktournamentid, event_id, player, final_rank, score, standings_rank, "
            " eliminated, wins, losses, main_count, side_count) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (dtid, ev_id, dk["player"], dk["final_rank"], dk["score"],
             dk["standings_rank"], dk["eliminated"], dk["wins"], dk["losses"],
             sum(dk["main"].values()), sum(dk["side"].values())))
        rows = []
        for nm, qty in dk["main"].items():
            a = dk["attrs"].get(nm, {})
            rows.append((dtid, nm, qty, 0, a.get("digitalobjectcatalogid"),
                         a.get("cardset"), a.get("rarity")))
        for nm, qty in dk["side"].items():
            a = dk["attrs"].get(nm, {})
            rows.append((dtid, nm, qty, 1, a.get("digitalobjectcatalogid"),
                         a.get("cardset"), a.get("rarity")))
        if rows:
            con.executemany("INSERT OR IGNORE INTO mtgo_deck_cards VALUES(?,?,?,?,?,?,?)", rows)
    if not dry_run:
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        con.execute(
            "UPDATE mtgo_events SET player_count=?, n_decklists=?, fetched_at=? "
            "WHERE event_id=? AND (n_decklists IS NULL OR n_decklists=0)",
            (meta.get("player_count"), meta.get("n_decklists"), now, ev_id))
    return inserted, skipped


def main():
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2024, 1, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=today)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    con = f03.init_db(args.db)
    cache = Path(args.cache_dir) / "mtgo_fetch"
    todo = con.execute(
        "SELECT e.event_id, e.mtgo_url, e.name, e.event_date FROM mtgo_events e "
        "WHERE e.event_date BETWEEN ? AND ? "
        "  AND e.mtgo_url IS NOT NULL "
        "  AND NOT EXISTS (SELECT 1 FROM mtgo_decks d WHERE d.event_id=e.event_id) "
        "ORDER BY e.event_date",
        (args.start.isoformat(), args.end.isoformat())).fetchall()
    if args.limit:
        todo = todo[:args.limit]

    mode = "DRY RUN" if args.dry_run else "recovering"
    print(f"{mode}: {len(todo)} empty events in window "
          f"{args.start} .. {args.end}")

    n_from_cache = n_fetched = n_failed = 0
    tot_inserted = tot_skipped = 0
    recovered_events = []
    t0 = time.time()
    for i, (ev_id, url, name, d) in enumerate(todo, 1):
        path = cache / f"{ev_id}.html"
        if cache_is_valid(path):
            html = path.read_text(encoding="utf-8", errors="replace")
            n_from_cache += 1
        else:
            if path.exists() and not cache_is_valid(path):
                path.unlink()  # drop the stale error page so we refetch clean
            html = fresh_fetch(url, path, args.sleep)
            n_fetched += 1

        obj = f03.extract_mtgo_json(html) if html else None
        if not obj:
            n_failed += 1
            print(f"  [{i}/{len(todo)}] {ev_id} {d}  FAILED (no payload)")
            continue
        meta, decks = f03.parse_mtgo_event(obj)
        ins, skip = insert_event(con, ev_id, url, name, d, meta, decks, args.dry_run)
        tot_inserted += ins
        tot_skipped += skip
        if ins > 0:
            recovered_events.append((ev_id, d, name, ins))
        if not args.dry_run:
            con.commit()
        if i % 10 == 0 or i == len(todo):
            print(f"  [{i}/{len(todo)}]  inserted={tot_inserted} "
                  f"skipped(dup)={tot_skipped} failed={n_failed} "
                  f"({(time.time()-t0):.0f}s)")

    if not args.dry_run:
        con.commit()
    print("\n=== SUMMARY ===")
    print(f"events processed:      {len(todo)}")
    print(f"  from valid cache:    {n_from_cache}")
    print(f"  fresh-fetched:       {n_fetched}")
    print(f"  failed (no payload): {n_failed}")
    print(f"decks inserted (new):  {tot_inserted}")
    print(f"decks skipped (dup):   {tot_skipped}")
    print(f"events with NEW data:  {len(recovered_events)}")
    if recovered_events:
        from collections import Counter
        print("  by month:", dict(Counter(r[1][:7] for r in recovered_events)))
        print("  e.g.:", recovered_events[:8])
    con.close()


if __name__ == "__main__":
    main()
