#!/usr/bin/env python3
"""
Stage 20: recover the missing 1st-place (winner) decklist for paper events.

Background (verified 2026-12-25): MTGTop8 shows the event winner in a
w_title banner, not a standard hover_tr deck row, so stage 17's
parse_event_page() systematically skipped it. Every qualified paper event
therefore stored ranks 2..8 (or 2..16) but not rank 1. The winner's deck
page is always at deck_ref = MIN(stored deck_ref) - 1 (verified on
51038, 51099, 51240, 51513).

This script, for every qualified paper event that has no rank_label='1'
deck yet:
  1. fetches  event?e=<eid>&d=<min_ref - 1>&f=PAU
  2. verifies it parses as a deck page (has mainboard rows)
  3. reads deck name / player from the page <title> ("Deck - Player")
  4. inserts paper_decks (rank_label='1', rank_max=1) + paper_deck_cards
  5. bumps paper_events.n_decklists by 1

Resumable: progress lives in cache/paper_crawl/winner_progress.json and in
the DB itself (events that already have a rank 1 deck are skipped).

Usage:
  py 20_recover_paper_winners.py --only-event 51038   # test one
  py 20_recover_paper_winners.py                       # all (resumable)
  py 20_recover_paper_winners.py --limit 50            # stop after 50 new fetches
"""
import argparse
import html as htmllib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Windows console is cp1252; card/deck names can carry non-ASCII (e.g. 'ł').
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(errors="replace")

# Reuse the stage-17 module (its filename starts with a digit -> importlib).
_spec = importlib.util.spec_from_file_location("crawl17", os.path.join(HERE, "17_crawl_paper.py"))
crawl17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(crawl17)

DB_PATH = crawl17.DB_PATH
PROG_DIR = os.path.join(HERE, "cache", "paper_crawl")
PROG_PATH = os.path.join(PROG_DIR, "winner_progress.json")


def load_progress():
    if os.path.exists(PROG_PATH):
        return json.load(open(PROG_PATH, encoding="utf-8"))
    return {}


def save_progress(prog):
    os.makedirs(PROG_DIR, exist_ok=True)
    with open(PROG_PATH, "w", encoding="utf-8") as f:
        json.dump(prog, f)


def parse_title(page_html):
    """Deck page <title> is 'Deck Name - Player' (or just the deck name)."""
    m = re.search(r"<title>([^<]+)</title>", page_html)
    if not m:
        return "", ""
    t = htmllib.unescape(m.group(1)).strip()
    t = re.sub(r"\s*@\s*mtgtop8\.com\s*$", "", t).strip()
    if " - " in t:
        name, player = t.split(" - ", 1)
        return name.strip(), player.strip()
    return t, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=5.0)
    ap.add_argument("--only-event", type=int, default=None)
    ap.add_argument("--limit", type=int, default=None,
                    help="stop after this many newly fetched winner decks")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.executescript(crawl17.SCHEMA)
    session = crawl17.make_session()
    prog = load_progress()

    todo = con.execute(
        """SELECT pe.event_id, (SELECT MIN(deck_ref) FROM paper_decks pd
                               WHERE pd.event_id = pe.event_id) AS min_ref
           FROM paper_events pe
           WHERE pe.status IN ('qualified','decks_done')
             AND NOT EXISTS (SELECT 1 FROM paper_decks pd
                             WHERE pd.event_id = pe.event_id AND pd.rank_max = 1)
           ORDER BY pe.event_id"""
    ).fetchall()
    if args.only_event:
        todo = [(args.only_event, min_ref) for eid, min_ref in todo if eid == args.only_event]
        if not todo:
            print(f"event {args.only_event} not in the todo list (maybe already has rank 1)")
            return
    print(f"{len(todo)} events missing a rank-1 deck")

    fetched = skipped = failed = 0
    t0 = time.time()
    for eid, min_ref in todo:
        if min_ref is None:
            print(f"  e={eid}: no stored decks at all, skipping")
            continue
        wref = min_ref - 1
        if str(eid) in prog:
            continue
        url = f"{crawl17.BASE}/event?e={eid}&d={wref}&f=PAU"
        try:
            page_html = crawl17.get_text(session, url)
        except RuntimeError as e:
            failed += 1
            prog[str(eid)] = {"status": "error", "err": str(e),
                              "at": datetime.now().isoformat(timespec="seconds")}
            save_progress(prog)
            print(f"  e={eid} d={wref} FETCH ERROR {e}")
            time.sleep(args.delay)
            continue
        cards = crawl17.parse_deck_cards(page_html)
        if not any(side == 0 for _n, _q, side in cards):
            failed += 1
            prog[str(eid)] = {"status": "not_a_deck_page", "d": wref,
                              "at": datetime.now().isoformat(timespec="seconds")}
            save_progress(prog)
            print(f"  e={eid} d={wref} NOT A DECK PAGE (no mainboard rows) - skipped")
            time.sleep(args.delay)
            continue
        deck_name, player = parse_title(page_html)
        now = datetime.now().isoformat(timespec="seconds")
        con.execute(
            """INSERT INTO paper_decks
               (deck_ref, event_id, rank_label, rank_max, deck_name, player, fetched_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(deck_ref) DO UPDATE SET
                 event_id=excluded.event_id, rank_label=excluded.rank_label,
                 rank_max=excluded.rank_max, deck_name=excluded.deck_name,
                 player=excluded.player, fetched_at=excluded.fetched_at""",
            (wref, eid, "1", 1, deck_name, player, now),
        )
        for name, qty, side in cards:
            con.execute(
                "INSERT OR IGNORE INTO paper_deck_cards (deck_ref, card_name, qty, is_sideboard) "
                "VALUES (?,?,?,?)",
                (wref, name, qty, side),
            )
        con.execute("UPDATE paper_events SET n_decklists = n_decklists + 1 WHERE event_id=?",
                    (eid,))
        con.commit()
        prog[str(eid)] = {"status": "ok", "d": wref, "cards": len(cards),
                          "deck": deck_name, "player": player,
                          "at": datetime.now().isoformat(timespec="seconds")}
        save_progress(prog)
        fetched += 1
        print(f"  [{fetched}/{len(todo)}] e={eid} d={wref} cards={len(cards)} "
              f"deck={deck_name[:40]!r} player={player[:25]!r} ({time.time() - t0:.0f}s)")
        if args.limit and fetched >= args.limit:
            print(f"hit --limit {args.limit}; stop (resumable)")
            break
        time.sleep(args.delay)

    ok_now = con.execute(
        "SELECT COUNT(*) FROM paper_decks pd JOIN paper_events pe ON pe.event_id=pd.event_id "
        "WHERE pe.status IN ('qualified','decks_done') AND pd.rank_max=1").fetchone()[0]
    tot = con.execute(
        "SELECT COUNT(*) FROM paper_events WHERE status IN ('qualified','decks_done')").fetchone()[0]
    print(f"done. fetched={fetched} failed={failed} "
          f"events with rank-1 deck: {ok_now}/{tot}")
    con.close()


if __name__ == "__main__":
    main()
