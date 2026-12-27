#!/usr/bin/env python3
"""
Stage 17: crawl MTGTop8 for Pauper PAPER events (2024-01 -> 2026-12) and their
top-32 decklists, storing them alongside the MTGO data in pauper.db.

Why: the quarterly/monthly meta-change analysis combines MTGO (already in
pauper.db) with big paper events (Paupergeddon, UK Nationals, Lega Roma, IPTs,
other 50+ player events). User-approved rules:

  * cut      : top 32 decks per event (rank label max <= 32)
  * size     : 50+ players
  * boards   : mainboard AND sideboard
  * counting : by copy (qty)
  * tagging  : source='paper', event id/name, player_count, rank label

Discovery mechanics (verified 2026-12-24):
  * per-year listings: https://mtgtop8.com/format.php?f=PAU&meta=<M>&cp=<page>
      meta 282 = All 2024 Decks   (~1000 events, 50 pages)
      meta 311 = All 2025 Decks   (~2000 events, 100 pages)
      meta 342 = All 2026 Decks   (~3000 events, 150 pages)
    20 events per page, newest first. Rows carry: icon (paper/other/mtgo),
    star rating (star.png x N, or bigstar.png for the biggest events), date.
  * event page: https://mtgtop8.com/event?e=<id>&f=PAU
    header: "<N> players - DD/MM/YY"; deck list with rank labels (1, 2, 3-4,
    5-8, 9-16, 17-32) and per-deck links event?e=<id>&d=<ref>&f=PAU.
  * deck page: https://mtgtop8.com/event?e=<id>&d=<ref>&f=PAU
    rows: <div id=md<code> ...>QTY <span class=L14>Card Name</span> (main)
          <div id=sb<code> ...>QTY <span class=L14>Card Name</span> (side)

Site is ISO-8859-1. robots.txt: Crawl-delay 5, only /compare disallowed.
This crawler sleeps --delay (default 5s) between every request and is fully
resumable: progress lives in pauper.db (paper_events / paper_decks /
paper_deck_cards) plus a small progress JSON under cache/paper_crawl/.

Phases (run in order, or --phase all):
  discover : walk the per-year listings, store every event (id/name/date/icon/stars)
  events   : fetch event pages for candidate events (2+ stars, paper/other icon),
             record player_count + source; mark events >= --min-players qualified
  decks    : for qualified events, fetch the top-32 deck pages and store cards

Usage:
  py 17_crawl_paper.py --phase discover
  py 17_crawl_paper.py --phase events
  py 17_crawl_paper.py --phase decks
  py 17_crawl_paper.py --phase all
  py 17_crawl_paper.py --phase decks --only-event 61926   # test one event
"""
import argparse
import html as htmllib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

import requests

BASE = "https://mtgtop8.com"
UA = {"User-Agent": "pauper-meta-research/0.1 (personal analysis project; polite crawl)"}

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "pauper.db")
PROG_DIR = os.path.join(HERE, "cache", "paper_crawl")

YEAR_METAS = [(282, "2024"), (311, "2025"), (342, "2026")]

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_events (
  event_id    INTEGER PRIMARY KEY,
  name        TEXT,
  venue       TEXT,
  event_date  TEXT,          -- YYYY-MM-DD
  icon        TEXT,          -- paper | other | mtgo
  stars       INTEGER,       -- star.png count (bigstar = 4)
  player_count INTEGER,
  source      TEXT,          -- e.g. melee.gg (from event page)
  n_decklists INTEGER,
  status      TEXT,          -- discovered | fetched | qualified | decks_done | skipped_small | error
  fetched_at  TEXT
);
CREATE TABLE IF NOT EXISTS paper_decks (
  deck_ref    INTEGER PRIMARY KEY,
  event_id    INTEGER,
  rank_label  TEXT,          -- as shown: 1 | 2 | 3-4 | 17-32
  rank_max    INTEGER,
  deck_name   TEXT,
  player      TEXT,
  fetched_at  TEXT
);
CREATE TABLE IF NOT EXISTS paper_deck_cards (
  deck_ref    INTEGER,
  card_name   TEXT,
  qty         INTEGER,
  is_sideboard INTEGER
);
CREATE INDEX IF NOT EXISTS idx_pdc_deck ON paper_deck_cards(deck_ref);
CREATE INDEX IF NOT EXISTS idx_pd_event ON paper_decks(event_id);
"""


# ------------------------------------------------------------------ http helpers
def make_session():
    s = requests.Session()
    s.headers.update(UA)
    return s


def get_text(session, url, retries=3):
    """GET and decode as ISO-8859-1 (the site's declared charset)."""
    last_err = None
    for attempt in range(retries):
        try:
            r = session.get(url, timeout=45)
            if r.status_code == 200:
                return r.content.decode("iso-8859-1", "replace")
            last_err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
        wait = 15 * (attempt + 1)
        print(f"    retry {attempt + 1}/{retries} for {url} ({last_err}); sleeping {wait}s")
        time.sleep(wait)
    raise RuntimeError(f"failed to fetch {url}: {last_err}")


# ------------------------------------------------------------------ discovery
# Deck rows on event pages are <div class=hover_tr>; listing rows are <tr class=hover_tr>.
ROW_SPLIT = re.compile(r"class=hover_tr")
EV_LINK = re.compile(r'<a href=event\?e=(\d+)&f=PAU>([^<]+)</a>')
ICON = re.compile(r"online/(\w+)\.png")
DATE = re.compile(r"class=S12>(\d{2}/\d{2}/\d{2})<")


def parse_listing_rows(page_html):
    out = []
    for row in ROW_SPLIT.split(page_html)[1:]:
        m = EV_LINK.search(row)
        if not m:
            continue
        icon_m = ICON.search(row)
        stars = row.count("/graph/star.png")
        if "/graph/bigstar.png" in row:
            stars = 4
        d_m = DATE.search(row)
        if not d_m:
            continue
        dd, mm, yy = d_m.group(1).split("/")
        date_iso = f"20{yy}-{mm}-{dd}"
        venue = ""
        v = re.search(r'</a> @ <a class=und href=event\?e=\d+&f=PAU>([^<]+)</a>', row)
        if v:
            venue = v.group(1)
        out.append({
            "event_id": int(m.group(1)),
            "name": htmllib.unescape(m.group(2)).strip(),
            "venue": htmllib.unescape(venue).strip(),
            "event_date": date_iso,
            "icon": icon_m.group(1) if icon_m else "?",
            "stars": stars,
        })
    return out


def phase_discover(session, delay):
    os.makedirs(PROG_DIR, exist_ok=True)
    prog_path = os.path.join(PROG_DIR, "discover_progress.json")
    prog = {}
    if os.path.exists(prog_path):
        prog = json.load(open(prog_path, encoding="utf-8"))
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    t0 = time.time()
    for meta, year in YEAR_METAS:
        cp = 1
        seen_page_idsets = set()  # exact event-id sets already served this year
        while True:
            key = f"{meta}:{cp}"
            if key in prog:
                cp += 1
                continue
            url = f"{BASE}/format.php?f=PAU&meta={meta}&cp={cp}"
            page_html = get_text(session, url)
            rows = parse_listing_rows(page_html)
            idset = frozenset(r["event_id"] for r in rows)
            if idset in seen_page_idsets:
                # Past the last real page: the site keeps its counter climbing but
                # re-serves an earlier page's rows. Stop here.
                print(f"[discover] {year} cp={cp}: duplicate page served -> end of listing")
                break
            seen_page_idsets.add(idset)
            for r in rows:
                con.execute(
                    """INSERT INTO paper_events
                       (event_id, name, venue, event_date, icon, stars, status)
                       VALUES (?,?,?,?,?,?, 'discovered')
                       ON CONFLICT(event_id) DO UPDATE SET
                         name=excluded.name, venue=excluded.venue,
                         event_date=excluded.event_date, icon=excluded.icon,
                         stars=excluded.stars""",
                    (r["event_id"], r["name"], r["venue"], r["event_date"],
                     r["icon"], r["stars"]),
                )
            con.commit()
            # stop when the page has no event rows (past the end of the year)
            if not rows:
                break
            prog[key] = datetime.now().isoformat(timespec="seconds")
            with open(prog_path, "w", encoding="utf-8") as f:
                json.dump(prog, f)
            print(f"[discover] {year} cp={cp}: {len(rows)} events "
                  f"({time.time() - t0:.0f}s elapsed)")
            cp += 1
            time.sleep(delay)
    n = con.execute("SELECT COUNT(*) FROM paper_events").fetchone()[0]
    print(f"[discover] done. paper_events rows: {n}")
    con.close()


# ------------------------------------------------------------------ event pages
def parse_event_page(page_html):
    """Return dict with player_count, source, and the deck list (rank + ref)."""
    info = {"player_count": None, "source": None, "decks": []}
    m = re.search(r"(\d+)\s+players?\s*-\s*(\d{2}/\d{2}/\d{2})", page_html)
    if m:
        info["player_count"] = int(m.group(1))
    s = re.search(r"Source:\s*<a[^>]*>([^<]+)</a>", page_html)
    if s:
        info["source"] = htmllib.unescape(s.group(1)).strip()
    # deck rows: rank label cell, then deck link, then player link
    for row in ROW_SPLIT.split(page_html)[1:]:
        d = re.search(r'href=[\"\']?\?e=\d+&d=(\d+)&f=PAU[^>]*>([^<]+)</a>', row)
        if not d:
            continue
        rk = re.search(r"align=center class=S14>(\d+(?:-\d+)?)</div>", row)
        pl = re.search(r"player href=search\?player=[^>]*>([^<]+)</a>", row)
        rank_label = rk.group(1) if rk else "?"
        rank_max = int(rank_label.split("-")[-1]) if rk else 999
        info["decks"].append({
            "deck_ref": int(d.group(1)),
            "deck_name": htmllib.unescape(d.group(2)).strip(),
            "rank_label": rank_label,
            "rank_max": rank_max,
            "player": htmllib.unescape(pl.group(1)).strip() if pl else "",
        })
    return info


def phase_events(session, delay, min_players):
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    # candidates: 2+ stars, paper or other icon (mtgo icon is already in MTGO tables)
    todo = con.execute(
        """SELECT event_id FROM paper_events
           WHERE status = 'discovered' AND stars >= 2 AND icon IN ('paper','other')
           ORDER BY event_id"""
    ).fetchall()
    print(f"[events] {len(todo)} candidate events to fetch")
    t0 = time.time()
    for i, (eid,) in enumerate(todo, 1):
        url = f"{BASE}/event?e={eid}&f=PAU"
        try:
            page_html = get_text(session, url)
        except RuntimeError as e:
            con.execute("UPDATE paper_events SET status='error' WHERE event_id=?", (eid,))
            con.commit()
            print(f"[events] {i}/{len(todo)} e={eid} ERROR {e}")
            time.sleep(delay)
            continue
        info = parse_event_page(page_html)
        pc = info["player_count"]
        qualified = pc is not None and pc >= min_players
        status = "qualified" if qualified else "skipped_small"
        n_decks = len(info["decks"])
        con.execute(
            """UPDATE paper_events SET status=?, player_count=?, source=?,
               n_decklists=?, fetched_at=? WHERE event_id=?""",
            (status, pc, info["source"], n_decks,
             datetime.now().isoformat(timespec="seconds"), eid),
        )
        # store the deck list for qualified events now (decks phase fetches cards)
        if qualified:
            for d in info["decks"]:
                if d["rank_max"] > 32:
                    continue
                con.execute(
                    """INSERT INTO paper_decks
                       (deck_ref, event_id, rank_label, rank_max, deck_name, player, fetched_at)
                       VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(deck_ref) DO UPDATE SET
                         rank_label=excluded.rank_label, rank_max=excluded.rank_max,
                         deck_name=excluded.deck_name, player=excluded.player""",
                    (d["deck_ref"], eid, d["rank_label"], d["rank_max"],
                     d["deck_name"], d["player"],
                     datetime.now().isoformat(timespec="seconds")),
                )
        con.commit()
        print(f"[events] {i}/{len(todo)} e={eid} players={pc} "
              f"decks={n_decks} -> {status} ({time.time() - t0:.0f}s)")
        time.sleep(delay)
    q = con.execute(
        "SELECT COUNT(*) FROM paper_events WHERE status='qualified'").fetchone()[0]
    print(f"[events] done. qualified (>= {min_players} players): {q}")
    con.close()


# ------------------------------------------------------------------ deck pages
MD_ROW = re.compile(r'<div id=md(\w+)[^>]*>(\d+)\s*<span class=L14>([^<]+)</span>')
SB_ROW = re.compile(r'<div id=sb(\w+)[^>]*>(\d+)\s*<span class=L14>([^<]+)</span>')


def parse_deck_cards(page_html):
    cards = []
    for m in MD_ROW.finditer(page_html):
        cards.append((htmllib.unescape(m.group(3)).strip(), int(m.group(2)), 0))
    for m in SB_ROW.finditer(page_html):
        cards.append((htmllib.unescape(m.group(3)).strip(), int(m.group(2)), 1))
    return cards


def phase_decks(session, delay, only_event=None):
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    ev_sql = "SELECT event_id FROM paper_events WHERE status='qualified'"
    ev_args = []
    if only_event:
        ev_sql += " AND event_id = ?"
        ev_args.append(only_event)
    events = [r[0] for r in con.execute(ev_sql, ev_args).fetchall()]
    total = con.execute(
        "SELECT COUNT(*) FROM paper_decks pd JOIN paper_events pe "
        "ON pe.event_id=pd.event_id WHERE pe.status='qualified'"
        + (" AND pe.event_id=?" if only_event else "")
        + " AND NOT EXISTS (SELECT 1 FROM paper_deck_cards pdc WHERE pdc.deck_ref=pd.deck_ref)",
        ev_args,
    ).fetchone()[0]
    print(f"[decks] {len(events)} qualified events, {total} deck pages to fetch")
    t0 = time.time()
    done = 0
    for eid in events:
        # decks already fetched for this event?
        have = con.execute(
            "SELECT COUNT(*) FROM paper_deck_cards pdc JOIN paper_decks pd "
            "ON pd.deck_ref=pdc.deck_ref WHERE pd.event_id=?", (eid,)).fetchone()[0]
        want = con.execute(
            "SELECT COUNT(*) FROM paper_decks WHERE event_id=?", (eid,)).fetchone()[0]
        if want and have >= want * 1:  # every deck has >= 1 card row
            # verify all decks present, not just row count
            missing = con.execute(
                "SELECT COUNT(*) FROM paper_decks pd WHERE event_id=? AND "
                "NOT EXISTS (SELECT 1 FROM paper_deck_cards pdc WHERE pdc.deck_ref=pd.deck_ref)",
                (eid,)).fetchone()[0]
            if missing == 0:
                con.execute("UPDATE paper_events SET status='decks_done' WHERE event_id=?", (eid,))
                con.commit()
                print(f"[decks] e={eid} already complete ({want} decks)")
                continue
        decks = con.execute(
            "SELECT deck_ref FROM paper_decks WHERE event_id=? ORDER BY rank_max, deck_ref",
            (eid,)).fetchall()
        for (dref,) in decks:
            if con.execute(
                "SELECT 1 FROM paper_deck_cards WHERE deck_ref=?", (dref,)).fetchone():
                continue
            url = f"{BASE}/event?e={eid}&d={dref}&f=PAU"
            try:
                page_html = get_text(session, url)
            except RuntimeError as e:
                print(f"[decks] e={eid} d={dref} ERROR {e}")
                time.sleep(delay)
                continue
            cards = parse_deck_cards(page_html)
            if not cards:
                print(f"[decks] e={eid} d={dref} NO CARDS PARSED (page structure?)")
            for name, qty, side in cards:
                con.execute(
                    "INSERT OR IGNORE INTO paper_deck_cards (deck_ref, card_name, qty, is_sideboard) "
                    "VALUES (?,?,?,?)",
                    (dref, name, qty, side),
                )
            con.commit()
            done += 1
            print(f"[decks] {done}/{total} e={eid} d={dref} cards={len(cards)} "
                  f"({time.time() - t0:.0f}s)")
            time.sleep(delay)
        con.execute("UPDATE paper_events SET status='decks_done' WHERE event_id=?", (eid,))
        con.commit()
    print("[decks] done.")
    con.close()


# ------------------------------------------------------------------ summary
def summary():
    con = sqlite3.connect(DB_PATH)
    con.executescript(SCHEMA)
    print("== paper_events by status ==")
    for row in con.execute(
            "SELECT status, COUNT(*) FROM paper_events GROUP BY status ORDER BY 2 DESC"):
        print(f"  {row[0]}: {row[1]}")
    print("== qualified events ==")
    for row in con.execute(
            """SELECT event_id, event_date, name, player_count, n_decklists, source
               FROM paper_events WHERE status IN ('qualified','decks_done')
               ORDER BY event_date"""):
        print(f"  {row[1]}  e={row[0]}  {row[3]}p  decks={row[4]}  {row[2][:60]}  ({row[5]})")
    decks = con.execute("SELECT COUNT(*) FROM paper_decks").fetchone()[0]
    cards = con.execute("SELECT COUNT(*) FROM paper_deck_cards").fetchone()[0]
    print(f"== paper_decks: {decks}  paper_deck_cards: {cards} ==")
    con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["discover", "events", "decks", "all", "summary"],
                    default="all")
    ap.add_argument("--delay", type=float, default=5.0)
    ap.add_argument("--min-players", type=int, default=50)
    ap.add_argument("--only-event", type=int, default=None)
    args = ap.parse_args()

    if args.phase == "summary":
        summary()
        return

    session = make_session()
    if args.phase in ("discover", "all"):
        phase_discover(session, args.delay)
    if args.phase in ("events", "all"):
        phase_events(session, args.delay, args.min_players)
    if args.phase in ("decks", "all"):
        phase_decks(session, args.delay, args.only_event)
    if args.phase == "all":
        print()
        summary()


if __name__ == "__main__":
    main()
