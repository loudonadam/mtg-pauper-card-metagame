#!/usr/bin/env python3
"""
Stage 3 (the good path): pull full decklists + placements straight from mtgo.com.

Why this instead of 02_fetch_decks.py: an mtgo.com decklist page ships its ENTIRE dataset
embedded in the raw HTML as `decklists.data = {...}` (verified in probe_mtgo.html). That JSON
has, per event, all 32 decklists (player + every card with qty and attributes), plus
standings, final_rank (exact placement) and winloss (exact W-L). One request per event,
clean card names, official placements. ~880 events => ~880 requests, vs ~30k deck pages.

Two phases, run in order (each is cached + resumable, so kill and re-run any time):

  py 03_fetch_mtgo.py map       # fetch each MTGGoldfish tournament page, grab its
                                #   "Source:" mtgo.com/decklist/... URL  (~880 requests)
  py 03_fetch_mtgo.py fetch     # fetch each mtgo.com decklist page, parse the JSON,
                                #   store decks + cards + placements          (~880 requests)
  py 03_fetch_mtgo.py validate  # sanity checks on what was loaded

Common options: --db pauper.db --cache-dir cache --sleep 1.0 --start/--end --limit N

Notes:
  * Some events have no "Source:" link on the MTGGoldfish page (manual entry / very old);
    those are skipped in `fetch` and reported in `validate`.
  * A 403/429 from either site stops the run rather than hammering it; cached pages are kept.
  * Cards are stored keyed by (deck, card_name, sideboard) with qty summed, which is exactly
    the unit the weekly analysis aggregates on.
"""
import argparse
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_GF = "https://www.mtggoldfish.com"
USER_AGENT = "pauper-meta-research/0.1 (personal analysis project; polite crawl)"
MTGO_URL_RE = re.compile(r'href="(https://www\.mtgo\.com/decklist/[^"]+)"')
MTGO_ID_RE = re.compile(r"(\d+)$")


# ----------------------------------------------------------------------------- http
def http_get(url, sleep):
    """Polite GET. Returns (status, text). Never exits; caller decides on 403/429."""
    status, text = 0, None
    for attempt in range(4):
        time.sleep(sleep)
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        except requests.RequestException as e:
            wait = 5 * (attempt + 1)
            print(f"  network error ({e}); retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
            continue
        status, text = r.status_code, r.text
        if status < 500:
            return status, text
        time.sleep(5 * (attempt + 1))
    return status, text


def cached_get(url, path, sleep):
    """GET with on-disk cache. Hard-stops on 403/429. Returns text (None on 404)."""
    if path.exists():
        return path.read_text(encoding="utf-8")
    status, text = http_get(url, sleep)
    if status in (403, 429):
        sys.exit(f"HTTP {status} from {url}. Stopping rather than hammering the site. "
                 f"Wait, raise --sleep, and re-run (cached pages are kept).")
    if status == 404:
        return None
    if 200 <= status < 300:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text
    return None


# --------------------------------------------------------------------------- parsing
def extract_mtgo_url(html):
    """First mtgo.com/decklist link on an MTGGoldfish tournament page (the 'Source:' link)."""
    m = MTGO_URL_RE.search(html)
    return m.group(1) if m else None


def extract_mtgo_json(html):
    """Pull the `decklists.data = {...}` object out of an mtgo.com decklist page."""
    dec = json.JSONDecoder()
    m = re.search(r"decklists\.data\s*=\s*", html)
    if m:
        try:
            obj, _ = dec.raw_decode(html[m.end():])
            if isinstance(obj, dict) and "decklists" in obj:
                return obj
        except ValueError:
            pass
    # Fallback: find the largest JSON object that mentions a decklist.
    for kw in ('"decklists"', '"main_deck"'):
        i = html.find(kw)
        if i == -1:
            continue
        j = html.rfind("{", 0, i)
        while j != -1:
            try:
                obj, _ = dec.raw_decode(html[j:])
                if isinstance(obj, dict) and "decklists" in obj:
                    return obj
            except ValueError:
                pass
            j = html.rfind("{", 0, j)
            if i - j > 600_000:
                break
    return None


def i_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def parse_mtgo_event(obj):
    """-> (event_meta, decks) where decks is a list of dicts with card lists resolved."""
    by_login = {}
    for coll, field in (("standings", "standings"), ("winloss", "winloss"),
                        ("final_rank", "final_rank")):
        for row in obj.get(coll, []) or []:
            li = row.get("loginid")
            if li is None:
                continue
            by_login.setdefault(li, {})[field] = row

    decks = []
    for dl in obj.get("decklists", []) or []:
        li = dl.get("loginid")
        extra = by_login.get(li, {})
        st = extra.get("standings", {})
        wl = extra.get("winloss", {})
        fr = extra.get("final_rank", {})

        main = defaultdict(int)
        side = defaultdict(int)
        attrs = {}
        for c in dl.get("main_deck", []) or []:
            name = (c.get("card_attributes") or {}).get("card_name") or c.get("docid") or "?"
            main[name] += i_or_none(c.get("qty")) or 0
            attrs.setdefault(name, c.get("card_attributes") or {})
        for c in dl.get("sideboard_deck", []) or []:
            name = (c.get("card_attributes") or {}).get("card_name") or c.get("docid") or "?"
            side[name] += i_or_none(c.get("qty")) or 0
            attrs.setdefault(name, c.get("card_attributes") or {})

        decks.append({
            "decktournamentid": dl.get("decktournamentid"),
            "player": dl.get("player"),
            "final_rank": i_or_none(fr.get("rank")),
            "score": i_or_none(st.get("score")),
            "standings_rank": i_or_none(st.get("rank")),
            "eliminated": 1 if str(st.get("eliminated", "")).lower() == "true" else 0,
            "wins": i_or_none(wl.get("wins")),
            "losses": i_or_none(wl.get("losses")),
            "main": dict(main),
            "side": dict(side),
            "attrs": attrs,
        })

    meta = {
        "event_id": obj.get("event_id"),
        "name": obj.get("description"),
        "event_date": (obj.get("starttime") or "")[:10] or None,
        "player_count": i_or_none((obj.get("player_count") or {}).get("players")),
        "format": obj.get("format"),
        "n_decklists": len(decks),
    }
    return meta, decks


# ------------------------------------------------------------------------------- db
def init_db(path):
    con = sqlite3.connect(path)
    if not {r[1] for r in con.execute("PRAGMA table_info(tournaments)")}:
        sys.exit("No `tournaments` table - run 01_crawl_index.py first.")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS mtgo_events (
            event_id      TEXT PRIMARY KEY,   -- MTGO numeric event id
            mtgo_url      TEXT,
            name          TEXT,
            event_date    TEXT,
            player_count  INTEGER,
            n_decklists   INTEGER,
            src_tourn_url TEXT,              -- MTGGoldfish tournament url (provenance)
            mapped_at     TEXT,
            fetched_at    TEXT
        );
        CREATE TABLE IF NOT EXISTS mtgo_decks (
            decktournamentid TEXT PRIMARY KEY,
            event_id         TEXT,
            player           TEXT,
            final_rank       INTEGER,
            score            INTEGER,
            standings_rank   INTEGER,
            eliminated       INTEGER,
            wins             INTEGER,
            losses           INTEGER,
            main_count       INTEGER,
            side_count       INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_mtgo_decks_event ON mtgo_decks(event_id);
        CREATE TABLE IF NOT EXISTS mtgo_deck_cards (
            decktournamentid TEXT NOT NULL,
            card_name        TEXT NOT NULL,
            qty              INTEGER NOT NULL,
            is_sideboard     INTEGER NOT NULL,
            docid           TEXT,
            cardset         TEXT,
            rarity          TEXT,
            PRIMARY KEY (decktournamentid, card_name, is_sideboard)
        );
        CREATE INDEX IF NOT EXISTS idx_mtgo_cards_name ON mtgo_deck_cards(card_name);
    """)
    # provenance link: which MTGGoldfish tournament url produced this event
    cols = {r[1] for r in con.execute("PRAGMA table_info(mtgo_events)")}
    con.commit()
    return con


def events_in_window(con, start, end):
    return con.execute(
        "SELECT url, name, event_date FROM tournaments "
        "WHERE event_date BETWEEN ? AND ? ORDER BY event_date, url",
        (start.isoformat(), end.isoformat())).fetchall()


# ----------------------------------------------------------------------------- phases
NAME_ID_RE = re.compile(r"#(\d+)")


def phase_map(args):
    con = init_db(args.db)
    cache = Path(args.cache_dir) / "mtgo_map"
    todo = events_in_window(con, args.start, args.end)
    if args.limit:
        todo = todo[:args.limit]
    print(f"Mapping {len(todo)} MTGGoldfish events -> mtgo.com decklist URLs")
    mapped, missing, t0 = 0, [], time.time()
    for i, (url, name, d) in enumerate(todo, 1):
        # already mapped? (key by src url)
        row = con.execute("SELECT event_id FROM mtgo_events WHERE src_tourn_url=?", (url,)).fetchone()
        if row:
            mapped += 1
            continue
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # 1) ID is in the name ("Pauper Challenge #12359636") -> construct URL, no page fetch.
        nm = NAME_ID_RE.search(name)
        if nm:
            ev_id = nm.group(1)
            mtgo_url = f"https://www.mtgo.com/decklist/pauper-challenge-32-{d}{ev_id}"
        else:
            # 2) fetch the MTGGoldfish page and read its 'Source:' mtgo.com link.
            html = cached_get(url, cache / f"gf_{url.rstrip('/').split('/')[-1]}.html", args.sleep)
            mtgo_url = extract_mtgo_url(html) if html else None
            ev_id = MTGO_ID_RE.search(mtgo_url.rstrip("/")).group(1) if mtgo_url else None
        if not ev_id:
            missing.append((name, d))
            con.execute("INSERT OR IGNORE INTO mtgo_events(event_id, mtgo_url, name, event_date, "
                        "src_tourn_url, mapped_at) VALUES(?,?,?,?,?,?)",
                        ("MISSING_" + url.rstrip("/").split("/")[-1], None, name, d, url, now))
            continue
        con.execute("INSERT INTO mtgo_events(event_id, mtgo_url, name, event_date, src_tourn_url, mapped_at) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET mtgo_url=excluded.mtgo_url",
                    (ev_id, mtgo_url, name, d, url, now))
        con.commit()
        mapped += 1
        if i % 50 == 0 or i == len(todo):
            rate = (time.time() - t0) / i
            print(f"  {i}/{len(todo)}  mapped so far {mapped}  (~{rate * (len(todo) - i) / 60:.0f} min left)")
    print(f"\nMapped {mapped} events. Missing: {len(missing)}" +
          (f"  e.g. {missing[:5]}" if missing else ""))


def phase_fetch(args):
    con = init_db(args.db)
    cache = Path(args.cache_dir) / "mtgo_fetch"
    todo = con.execute(
        "SELECT e.event_id, e.mtgo_url, e.name, e.event_date FROM mtgo_events e "
        "JOIN tournaments t ON t.url = e.src_tourn_url "
        "WHERE e.mtgo_url IS NOT NULL AND t.event_date BETWEEN ? AND ? "
        "AND NOT EXISTS (SELECT 1 FROM mtgo_decks d WHERE d.event_id = e.event_id) "
        "ORDER BY e.event_date", (args.start.isoformat(), args.end.isoformat())).fetchall()
    if args.limit:
        todo = todo[:args.limit]
    print(f"Fetching {len(todo)} mtgo.com decklist pages (est. {len(todo) * (args.sleep + 0.4) / 60:.0f} min)")
    failed, t0 = [], time.time()
    for i, (ev_id, mtgo_url, name, d) in enumerate(todo, 1):
        html = cached_get(mtgo_url, cache / f"{ev_id}.html", args.sleep)
        obj = extract_mtgo_json(html) if html else None
        if not obj:
            failed.append((ev_id, name, d))
            continue
        meta, decks = parse_mtgo_event(obj)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        con.execute("INSERT INTO mtgo_events(event_id, mtgo_url, name, event_date, player_count, "
                    "n_decklists, fetched_at) VALUES(?,?,?,?,?,?,?) "
                    "ON CONFLICT(event_id) DO UPDATE SET name=excluded.name, event_date=excluded.event_date, "
                    "player_count=excluded.player_count, n_decklists=excluded.n_decklists, "
                    "fetched_at=excluded.fetched_at",
                    (ev_id, mtgo_url, meta["name"] or name, meta["event_date"] or d,
                     meta["player_count"], meta["n_decklists"], now))
        for dk in decks:
            if not dk["decktournamentid"]:
                continue
            con.execute(
                "INSERT OR REPLACE INTO mtgo_decks "
                "(decktournamentid, event_id, player, final_rank, score, standings_rank, eliminated, "
                "wins, losses, main_count, side_count) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (dk["decktournamentid"], ev_id, dk["player"], dk["final_rank"], dk["score"],
                 dk["standings_rank"], dk["eliminated"], dk["wins"], dk["losses"],
                 sum(dk["main"].values()), sum(dk["side"].values())))
            con.execute("DELETE FROM mtgo_deck_cards WHERE decktournamentid=?", (dk["decktournamentid"],))
            rows = []
            for name2, qty in dk["main"].items():
                a = dk["attrs"].get(name2, {})
                rows.append((dk["decktournamentid"], name2, qty, 0, a.get("digitalobjectcatalogid"),
                             a.get("cardset"), a.get("rarity")))
            for name2, qty in dk["side"].items():
                a = dk["attrs"].get(name2, {})
                rows.append((dk["decktournamentid"], name2, qty, 1, a.get("digitalobjectcatalogid"),
                             a.get("cardset"), a.get("rarity")))
            if rows:
                con.executemany("INSERT INTO mtgo_deck_cards VALUES(?,?,?,?,?,?,?)", rows)
        con.commit()
        if i % 25 == 0 or i == len(todo):
            rate = (time.time() - t0) / i
            print(f"  {i}/{len(todo)}  (~{rate * (len(todo) - i) / 60:.0f} min left)")
    print(f"\nDone. Failed pages: {len(failed)}" + (f"  e.g. {failed[:5]}" if failed else ""))


def phase_validate(args):
    con = init_db(args.db)
    s, e = args.start.isoformat(), args.end.isoformat()
    q = lambda sql, *p: con.execute(sql, *([p] if p else [])).fetchall()
    n_ev = q("SELECT COUNT(*) FROM mtgo_events WHERE mtgo_url IS NOT NULL AND src_tourn_url IN "
             "(SELECT url FROM tournaments WHERE event_date BETWEEN ? AND ?)", s, e)[0][0]
    n_deck = q("SELECT COUNT(*) FROM mtgo_decks d JOIN mtgo_events e ON e.event_id=d.event_id "
               "WHERE e.src_tourn_url IN (SELECT url FROM tournaments WHERE event_date BETWEEN ? AND ?)",
               s, e)[0][0]
    n_card = q("SELECT COUNT(*) FROM mtgo_deck_cards")[0][0]
    print(f"Events fetched: {n_ev}   Decks: {n_deck}   Card rows: {n_card}")
    short = q("SELECT COUNT(*) FROM mtgo_decks WHERE main_count IS NOT NULL AND main_count < 60")[0][0]
    long_ = q("SELECT COUNT(*) FROM mtgo_decks WHERE main_count > 60")[0][0]
    bigside = q("SELECT COUNT(*) FROM mtgo_decks WHERE side_count > 15")[0][0]
    print(f"Mainboards <60: {short}   >60: {long_}   sideboards >15: {bigside}")
    nopl = q("SELECT COUNT(*) FROM mtgo_decks WHERE final_rank IS NULL")[0][0]
    print(f"Decks with no final_rank: {nopl}")
    print("\nTop 10 most-played non-basic-land cards (mainboard, all time in DB):")
    for r in q("SELECT card_name, SUM(qty) n, COUNT(*) decks FROM mtgo_deck_cards "
               "WHERE is_sideboard=0 AND rarity != 'BASIC_LAND' "
               "GROUP BY card_name ORDER BY n DESC LIMIT 10"):
        print(f"   {r[1]:6d} copies in {r[2]:4d} decks   {r[0]}")


def main():
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", choices=["map", "fetch", "validate"], default="map")
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--start", type=date.fromisoformat, default=today - timedelta(days=5 * 365))
    ap.add_argument("--end", type=date.fromisoformat, default=today)
    ap.add_argument("--limit", type=int, default=0, help="only process the first N (testing)")
    args = ap.parse_args()
    {"map": phase_map, "fetch": phase_fetch, "validate": phase_validate}[args.phase](args)


if __name__ == "__main__":
    main()
