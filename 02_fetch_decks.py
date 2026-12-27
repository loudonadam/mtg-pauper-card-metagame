#!/usr/bin/env python3
"""
Stage 2: turn the event list from stage 1 into decklists. Run the phases IN ORDER:

  python 02_fetch_decks.py probe          # ~3 requests: check my URL/format assumptions on real pages
  python 02_fetch_decks.py tournaments    # ~500 requests: deck ids/places/pilots per event + duplicate-event check
  python 02_fetch_decks.py decks          # ~16k requests (minus duplicates): the actual card lists
  python 02_fetch_decks.py validate       # sanity checks on what was loaded

Everything is cached on disk (cache/tournaments/*.html, cache/decks/*.txt) and every phase is
resumable: kill it any time and re-run. Common options: --db pauper.db --sleep 1.5 --start/--end.

Why `tournaments` runs before `decks`: MTGGoldfish seems to list some events twice (a
"(1)"-suffixed twin with the same placings). Finding those from ~500 cheap pages first means
we never download the same decklists twice, and they can't double-count in the analysis.

UNVERIFIED ASSUMPTIONS (the probe phase exists to check them):
  * deck list as text at /deck/download/<id>  (this returned HTTP 403 in your first probe, so the
    script now skips it after one failure and reads the normal deck page instead)
  * deck page: list in a hidden input id="deck_input_deck", else the visible card table
  * tournament page rows link to /deck/<id> and /player/<name>
"""
import argparse
import hashlib
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://www.mtggoldfish.com"
USER_AGENT = "pauper-meta-research/0.1 (personal analysis project; polite crawl)"
DECK_HREF = re.compile(r"^/deck/(\d+)$")
CARD_RE = re.compile(r"^(\d+)\s*x?\s+(.+?)\s*$", re.I)
SET_SUFFIX_RE = re.compile(r"\s+\([A-Za-z0-9]{2,6}\)(\s+\S+)?$")   # "Lightning Bolt (FCA) 40"


# ----------------------------------------------------------------------------- http
def http_get_status(url, sleep):
    """Polite GET with retries on network errors / 5xx. Returns (status_code, text). Never exits."""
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


def http_get(url, sleep):
    """Like http_get_status, but returns text only: None on 404, hard stop on 403/429."""
    status, text = http_get_status(url, sleep)
    if status in (403, 429):
        sys.exit(f"HTTP {status} from {url}. Stopping rather than hammering the site. "
                 f"Wait, raise --sleep, and re-run; cached pages are kept.")
    if status == 404:
        return None
    if 200 <= status < 300:
        return text
    sys.exit(f"Failed after retries (last status {status}): {url}")


def cached_get(url, path, sleep):
    if path.exists():
        return path.read_text(encoding="utf-8")
    text = http_get(url, sleep)
    if text is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return text


def href_path(h):
    return urlparse(h).path


# --------------------------------------------------------------------------- parsing
def parse_tournament(html):
    """-> list of {deck_id, place, archetype, pilot} from a tournament page."""
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for tr in soup.find_all("tr"):
        a = tr.find("a", href=lambda h: bool(h) and DECK_HREF.match(href_path(h)))
        if not a:
            continue
        did = int(DECK_HREF.match(href_path(a["href"])).group(1))
        if did in seen:
            continue
        seen.add(did)
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
        pl = tr.find("a", href=lambda h: bool(h) and href_path(h).startswith("/player/"))
        out.append({"deck_id": did,
                    "place": cells[0] if cells else None,
                    "archetype": " ".join(a.get_text(" ", strip=True).split()),
                    "pilot": pl.get_text(strip=True) if pl else None})
    return out


def parse_decklist(text):
    """Plain-text list -> (main, side) dicts {card_name: qty}. Tolerant of header lines."""
    main, side = defaultdict(int), defaultdict(int)
    cur = main
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            if main:                       # blank line after the main deck starts the sideboard
                cur = side
            continue
        low = line.lower().rstrip(":")
        if low in ("sideboard", "sb"):
            cur = side
            continue
        if low in ("deck", "main", "maindeck", "mainboard"):
            cur = main
            continue
        target = cur
        if line.upper().startswith("SB:"):
            line, target = line[3:].strip(), side
        m = CARD_RE.match(line)
        if not m:
            continue
        name = SET_SUFFIX_RE.sub("", m.group(2)).strip()
        target[name] += int(m.group(1))
    return dict(main), dict(side)


def parse_deck_page(html):
    """Fallback: pull the list out of the deck page's hidden input / textarea."""
    soup = BeautifulSoup(html, "html.parser")
    el = soup.find("input", id="deck_input_deck")
    if el and el.get("value"):
        return el["value"]
    ta = soup.find("textarea", id="deck_input_deck") or soup.find("textarea")
    return ta.get_text() if ta else None


VARIANT_RE = re.compile(r"\s+#\d+.*$")      # "Lightning Bolt #40 Thrum Of The Vestige" -> "Lightning Bolt"


def parse_deck_table(html):
    """Fallback 2: rebuild a text list from the visible card table on a deck page.

    Looks for rows with a quantity cell (digits only) followed by a cell with a card link.
    A row whose text starts with "Sideboard" switches to the sideboard.
    """
    soup = BeautifulSoup(html, "html.parser")
    lines, in_side, n_cards = [], False, 0
    for tr in soup.find_all("tr"):
        txt = " ".join(tr.get_text(" ", strip=True).split())
        if re.match(r"^(sideboard|companion)\b", txt, re.I):
            if not in_side and lines:
                lines.append("")
            in_side = True
            continue
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        qty = tds[0].get_text(strip=True)
        a = tds[1].find("a")
        if qty.isdigit() and a:
            name = VARIANT_RE.sub("", " ".join(a.get_text(" ", strip=True).split())).strip()
            lines.append(f"{qty} {name}")
            n_cards += 1
    return "\n".join(lines) if n_cards else None


def describe_deck_page(html):
    """Diagnostics for probe mode when no parser could find the list."""
    soup = BeautifulSoup(html, "html.parser")
    print("    page length:", len(html), "| <title>:", (soup.title.get_text(strip=True) if soup.title else None))
    for el in soup.find_all(["input", "textarea"])[:15]:
        print("    form element:", el.name, {k: (str(v)[:60]) for k, v in el.attrs.items() if k in ("id", "name", "type", "value")})
    hits = [a["href"] for a in soup.find_all("a", href=True)
            if any(k in a["href"].lower() for k in ("download", "export", "arena", "mtgo"))]
    print("    links mentioning download/export/arena/mtgo:", hits[:8])
    print("    table rows:", len(soup.find_all("tr")))


DOWNLOAD_BLOCKED = False


def get_decklist_text(deck_id, cache, sleep, diag_dir=None):
    """-> (text, source). Tries, in order: text download endpoint (skipped for good after the
    first 403/404), hidden input on the deck page, visible card table on the deck page."""
    global DOWNLOAD_BLOCKED
    p = cache / "decks" / f"{deck_id}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8"), "cache"
    txt, src = None, None
    if not DOWNLOAD_BLOCKED:
        status, t = http_get_status(f"{BASE}/deck/download/{deck_id}", sleep)
        if status == 429:
            sys.exit("HTTP 429 (rate limited). Stopping; wait, raise --sleep, and re-run.")
        if status == 200 and t and sum(parse_decklist(t)[0].values()) > 0:
            txt, src = t, "download"
        else:
            DOWNLOAD_BLOCKED = True
            print(f"  note: download endpoint returned HTTP {status}; using deck pages instead from now on")
    if txt is None:
        html = http_get(f"{BASE}/deck/{deck_id}", sleep)      # hard stop on 403/429
        if html:
            for fn, label in ((parse_deck_page, "page-input"), (parse_deck_table, "page-table")):
                cand = fn(html)
                if cand and sum(parse_decklist(cand)[0].values()) > 0:
                    txt, src = cand, label
                    break
            if txt is None and diag_dir is not None:
                diag_dir.mkdir(parents=True, exist_ok=True)
                (diag_dir / f"deck_{deck_id}.html").write_text(html, encoding="utf-8")
                describe_deck_page(html)
    if not txt:
        return None, "failed"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")
    return txt, src


# ------------------------------------------------------------------------------- db
def init_db(path):
    con = sqlite3.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(tournaments)")}
    if not cols:
        sys.exit("No `tournaments` table - run 01_crawl_index.py first.")
    for c in ("pages_fetched_at TEXT", "dup_of TEXT", "n_deck_ids INTEGER"):
        if c.split()[0] not in cols:
            con.execute(f"ALTER TABLE tournaments ADD COLUMN {c}")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS decks (
            deck_id        INTEGER PRIMARY KEY,
            tournament_url TEXT NOT NULL,
            place          TEXT,
            archetype      TEXT,
            pilot          TEXT,
            main_count     INTEGER,      -- NULL until the list has been fetched
            side_count     INTEGER,
            fetched_at     TEXT
        );
        CREATE TABLE IF NOT EXISTS deck_cards (
            deck_id      INTEGER NOT NULL,
            card_name    TEXT NOT NULL,
            qty          INTEGER NOT NULL,
            is_sideboard INTEGER NOT NULL,
            PRIMARY KEY (deck_id, card_name, is_sideboard)
        );
        CREATE INDEX IF NOT EXISTS idx_decks_tourn ON decks(tournament_url);
    """)
    con.commit()
    return con


def events_in_window(con, start, end, include_dups=False):
    q = ("SELECT url, tournament_id, name, event_date, n_decks FROM tournaments "
         "WHERE event_date BETWEEN ? AND ?" + ("" if include_dups else " AND dup_of IS NULL") +
         " ORDER BY event_date, tournament_id")
    return con.execute(q, (start.isoformat(), end.isoformat())).fetchall()


def tkey(url, tid):
    return str(tid) if tid is not None else url.rstrip("/").split("/")[-1]


# ----------------------------------------------------------------------------- phases
def phase_probe(args):
    cache = Path(args.cache_dir) / "probe"
    con = init_db(args.db)
    ev = con.execute("SELECT url, name, event_date, n_decks FROM tournaments "
                     "WHERE n_decks >= 8 ORDER BY event_date DESC LIMIT 1").fetchone()
    if not ev:
        sys.exit("No events in DB.")
    url, name, d, n = ev
    print(f"Probing event: {name} ({d}), index says {n} decks\n  {url}")
    html = cached_get(url, cache / "tournament.html", args.sleep)
    decks = parse_tournament(html)
    print(f"  tournament page -> parsed {len(decks)} deck rows")
    if not decks:
        sys.exit(f"  PROBLEM: no /deck/<id> rows parsed. Inspect {cache / 'tournament.html'} and send me a snippet "
                 f"of one results row.")
    for dk in decks[:3]:
        print("   ", dk)
    for dk in decks[:2]:
        txt, src = get_decklist_text(dk["deck_id"], Path(args.cache_dir) / "probe", args.sleep,
                                     diag_dir=Path(args.cache_dir) / "probe")
        if not txt:
            print(f"  deck {dk['deck_id']}: PROBLEM - could not get a list from either endpoint. "
                  f"The page HTML was saved in {Path(args.cache_dir) / 'probe'} - send me the diagnostics "
                  f"printed above.")
            continue
        main, side = parse_decklist(txt)
        print(f"  deck {dk['deck_id']} via {src}: main={sum(main.values())} side={sum(side.values())} "
              f"(expect main >= 60, side <= 15)")
        for c, q in list(main.items())[:5]:
            print(f"      {q} {c}")
    print("\nIf main counts are 60 and card names look clean, proceed to the `tournaments` phase.")


def dedupe_events(con, start, end):
    """Flag twin events: same date AND identical (place, pilot, archetype) fingerprint."""
    rows = con.execute(
        "SELECT t.url, t.tournament_id, t.name, t.event_date, d.place, d.pilot, d.archetype "
        "FROM tournaments t JOIN decks d ON d.tournament_url = t.url "
        "WHERE t.event_date BETWEEN ? AND ?", (start.isoformat(), end.isoformat())).fetchall()
    per = defaultdict(list)
    meta = {}
    for url, tid, name, d, pl, pi, ar in rows:
        per[url].append(f"{pl}|{pi}|{ar}")
        meta[url] = (tid if tid is not None else 10**12, name, d)
    groups = defaultdict(list)
    for url, items in per.items():
        fp = hashlib.md5("\n".join(sorted(items)).encode()).hexdigest()
        groups[(meta[url][2], fp)].append(url)
    n_flagged = 0
    for (d, _), urls in groups.items():
        if len(urls) < 2:
            continue
        urls.sort(key=lambda u: meta[u][0])           # keep the lowest id as the original
        keep = urls[0]
        for u in urls[1:]:
            con.execute("UPDATE tournaments SET dup_of=? WHERE url=?", (keep, u))
            n_flagged += 1
            print(f"  duplicate: '{meta[u][1]}' duplicates '{meta[keep][1]}' ({d})")
    con.commit()
    return n_flagged


def phase_tournaments(args):
    con = init_db(args.db)
    cache = Path(args.cache_dir)
    todo = [e for e in events_in_window(con, args.start, args.end, include_dups=True)
            if not con.execute("SELECT pages_fetched_at FROM tournaments WHERE url=?", (e[0],)).fetchone()[0]]
    print(f"{len(todo)} event pages to fetch")
    zero, mismatch = [], []
    t0 = time.time()
    for i, (url, tid, name, d, n_decks) in enumerate(todo, 1):
        html = cached_get(url, cache / "tournaments" / f"{tkey(url, tid)}.html", args.sleep)
        decks = parse_tournament(html) if html else []
        for dk in decks:
            con.execute("INSERT OR IGNORE INTO decks(deck_id, tournament_url, place, archetype, pilot) "
                        "VALUES(?,?,?,?,?)", (dk["deck_id"], url, dk["place"], dk["archetype"], dk["pilot"]))
        con.execute("UPDATE tournaments SET pages_fetched_at=?, n_deck_ids=? WHERE url=?",
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"), len(decks), url))
        con.commit()
        if not decks:
            zero.append(name)
        elif n_decks is not None and len(decks) != n_decks:
            mismatch.append((name, n_decks, len(decks)))
        if i % 25 == 0 or i == len(todo):
            rate = (time.time() - t0) / i
            print(f"  {i}/{len(todo)} events  (~{rate * (len(todo) - i) / 60:.0f} min left)")
    print(f"\nEvents with no parsed decks: {len(zero)}" + (f"  e.g. {zero[:5]}" if zero else ""))
    print(f"Events where parsed deck count != index count: {len(mismatch)}" +
          (f"  e.g. {mismatch[:5]}" if mismatch else ""))
    print("\nChecking for duplicate (twin) events ...")
    n = dedupe_events(con, args.start, args.end)
    ndecks = con.execute(
        "SELECT COUNT(*) FROM decks d JOIN tournaments t ON t.url=d.tournament_url "
        "WHERE t.dup_of IS NULL AND t.event_date BETWEEN ? AND ?",
        (args.start.isoformat(), args.end.isoformat())).fetchone()[0]
    print(f"Flagged {n} duplicate events (kept the original of each pair). "
          f"Decks to fetch in the next phase: {ndecks}")
    print("To undo a flag:  UPDATE tournaments SET dup_of=NULL WHERE url='...';")


def phase_decks(args):
    con = init_db(args.db)
    cache = Path(args.cache_dir)
    todo = con.execute(
        "SELECT d.deck_id FROM decks d JOIN tournaments t ON t.url=d.tournament_url "
        "WHERE t.dup_of IS NULL AND d.main_count IS NULL AND t.event_date BETWEEN ? AND ? "
        "ORDER BY t.event_date, d.deck_id", (args.start.isoformat(), args.end.isoformat())).fetchall()
    todo = [r[0] for r in todo]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(todo)} decklists to fetch (est. {len(todo) * (args.sleep + 0.3) / 3600:.1f} h)")
    failed, t0 = [], time.time()
    for i, did in enumerate(todo, 1):
        txt, src = get_decklist_text(did, cache, args.sleep)
        if not txt:
            failed.append(did)
            continue
        main, side = parse_decklist(txt)
        con.execute("DELETE FROM deck_cards WHERE deck_id=?", (did,))
        con.executemany("INSERT INTO deck_cards VALUES(?,?,?,?)",
                        [(did, c, q, 0) for c, q in main.items()] + [(did, c, q, 1) for c, q in side.items()])
        con.execute("UPDATE decks SET main_count=?, side_count=?, fetched_at=? WHERE deck_id=?",
                    (sum(main.values()), sum(side.values()),
                     datetime.now(timezone.utc).isoformat(timespec="seconds"), did))
        if i % 100 == 0:
            con.commit()
            rate = (time.time() - t0) / i
            print(f"  {i}/{len(todo)}  (~{rate * (len(todo) - i) / 60:.0f} min left)")
    con.commit()
    print(f"Done. Failed decks: {len(failed)}" + (f"  e.g. {failed[:10]}" if failed else ""))


def phase_validate(args):
    con = init_db(args.db)
    s, e = args.start.isoformat(), args.end.isoformat()
    q = lambda sql, *p: con.execute(sql, p).fetchall()
    base = "FROM decks d JOIN tournaments t ON t.url=d.tournament_url WHERE t.dup_of IS NULL AND t.event_date BETWEEN ? AND ?"
    total, fetched = q(f"SELECT COUNT(*), SUM(d.main_count IS NOT NULL) {base}", s, e)[0]
    print(f"Decks (non-duplicate events): {total}, with lists fetched: {fetched}")
    short = q(f"SELECT COUNT(*) {base} AND d.main_count IS NOT NULL AND d.main_count < 60", s, e)[0][0]
    long_ = q(f"SELECT COUNT(*) {base} AND d.main_count > 60", s, e)[0][0]
    bigside = q(f"SELECT COUNT(*) {base} AND d.side_count > 15", s, e)[0][0]
    print(f"Mainboards < 60 cards: {short}   > 60: {long_}   sideboards > 15: {bigside}")
    for r in q(f"SELECT d.deck_id, d.main_count, d.side_count, t.name {base} AND d.main_count < 60 LIMIT 5", s, e):
        print("   short example:", r)
    dups = q("SELECT COUNT(*) FROM decks GROUP BY tournament_url, pilot, place HAVING COUNT(*) > 1")
    print(f"Repeated (event, pilot, place) rows inside an event: {len(dups)}")
    nofetch = q("SELECT COUNT(*) FROM tournaments WHERE pages_fetched_at IS NULL AND dup_of IS NULL "
                "AND event_date BETWEEN ? AND ?", s, e)[0][0]
    print(f"Events whose page hasn't been fetched: {nofetch}")
    print(f"Duplicate events flagged: {q('SELECT COUNT(*) FROM tournaments WHERE dup_of IS NOT NULL')[0][0]}")


def main():
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phase", nargs="?", default="probe", choices=["probe", "tournaments", "decks", "validate"],
                    help="which phase to run (default: probe, so pressing F5 in VS Code is safe)")
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument("--sleep", type=float, default=1.5)
    ap.add_argument("--start", type=date.fromisoformat, default=today - timedelta(days=730))
    ap.add_argument("--end", type=date.fromisoformat, default=today)
    ap.add_argument("--limit", type=int, default=0, help="decks phase: only fetch the first N (for testing)")
    args = ap.parse_args()
    {"probe": phase_probe, "tournaments": phase_tournaments,
     "decks": phase_decks, "validate": phase_validate}[args.phase](args)


if __name__ == "__main__":
    main()
