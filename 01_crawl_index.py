#!/usr/bin/env python3
"""
Stage 1: list every MTGO Pauper Challenge in a date window using MTGGoldfish's
Tournament Search (format=Pauper, date range, name filter), 20 results per page.

Writes one row per event to SQLite (table `tournaments`) and prints a coverage report
(events per month, decks per week, weeks with zero events) so you can sanity-check the
window before running the much bigger deck-fetching stage.

Raw result pages are cached on disk, so re-runs are free and resumable.

    pip install requests beautifulsoup4
    python 01_crawl_index.py                         # default: last 730 days
    python 01_crawl_index.py --start 2024-11-23 --sleep 2
    python 01_crawl_index.py --no-name-filter        # if the server-side name filter misbehaves
    python 01_crawl_index.py --report-only

Note: the "16"/"32" in event names is NOT the deck count (a "Challenge 16" can list ~30
decks). The real count comes from the search table's Decklists column -> `n_decks`.
"""
import argparse
import hashlib
import math
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.mtggoldfish.com"
SEARCH_URL = BASE + "/tournament_searches/create"
PER_PAGE = 20
USER_AGENT = "pauper-meta-research/0.1 (personal analysis project; polite crawl)"

NAME_RE = re.compile(r"^\s*Pauper Challenge\b\s*(\d+)?\s*(\d{4}-\d{2}-\d{2})?", re.I)
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
HREF_RE = re.compile(r"^/tournament/([^/?#]+)")


def href_path(h):
    """Accept relative or absolute hrefs; return just the path."""
    return urlparse(h).path
TOTAL_RE = re.compile(r"of\s+([\d,]+)\s+in total", re.I)


def build_params(start, end, name_filter, page):
    p = {
        "tournament_search[name]": name_filter,
        "tournament_search[format]": "pauper",
        "tournament_search[date_range]": f"{start:%m/%d/%Y} - {end:%m/%d/%Y}",
        "commit": "Search",
    }
    if page > 1:
        p["page"] = page
    return p


def fetch(url, params, cache_path, sleep, refresh=False):
    """GET with on-disk cache, retries, and a hard stop on blocking responses."""
    if cache_path.exists() and not refresh:
        return cache_path.read_text(encoding="utf-8")
    headers = {"User-Agent": USER_AGENT}
    for attempt in range(4):
        time.sleep(sleep)
        try:
            r = requests.get(url, params=params, headers=headers, timeout=30)
        except requests.RequestException as e:
            wait = 5 * (attempt + 1)
            print(f"  network error ({e}); retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
            continue
        if r.status_code in (403, 429):
            sys.exit(f"Got HTTP {r.status_code}. Stopping rather than hammering the site. "
                     f"Wait a while, raise --sleep, and re-run (cached pages are kept).")
        if r.status_code == 404:
            return None
        if r.ok:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(r.text, encoding="utf-8")
            return r.text
        time.sleep(5 * (attempt + 1))
    sys.exit("Failed to fetch a results page after retries.")


def parse_results(html):
    """-> (events, total_results_or_None, n_table_rows). Keeps only Pauper Challenge rows."""
    soup = BeautifulSoup(html, "html.parser")
    tm = TOTAL_RE.search(soup.get_text(" ", strip=True))
    total = int(tm.group(1).replace(",", "")) if tm else None
    events, n_rows = [], 0
    for tr in soup.find_all("tr"):
        a = tr.find("a", href=lambda h: bool(h) and HREF_RE.match(href_path(h)))
        if not a:
            continue
        n_rows += 1
        name = " ".join(a.get_text(" ", strip=True).split())
        nm = NAME_RE.match(name)
        if not nm:
            continue
        cells = [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all("td")]
        d = next((c for c in cells if DATE_RE.fullmatch(c)), None) or nm.group(2)
        n_decks = int(cells[-1]) if cells and cells[-1].isdigit() else None
        path = href_path(a["href"])
        key = HREF_RE.match(path).group(1)
        events.append({
            "url": BASE + path,
            "tournament_id": int(key) if key.isdigit() else None,
            "name": name,
            "size_label": int(nm.group(1)) if nm.group(1) else None,
            "n_decks": n_decks,
            "event_date": d,
        })
    return events, total, n_rows


def init_db(path):
    con = sqlite3.connect(path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS tournaments (
            url           TEXT PRIMARY KEY,
            tournament_id INTEGER,
            name          TEXT NOT NULL,
            size_label    INTEGER,     -- the 16/32 in the event name (NOT the deck count)
            n_decks       INTEGER,     -- Decklists column from the search table
            event_date    TEXT,
            indexed_at    TEXT NOT NULL
        )""")
    con.commit()
    return con


def report(con, start, end):
    rows = con.execute(
        "SELECT event_date, n_decks, size_label FROM tournaments "
        "WHERE event_date BETWEEN ? AND ? ORDER BY event_date",
        (start.isoformat(), end.isoformat())).fetchall()
    print(f"\n=== Coverage report: {start} to {end} ===")
    print(f"Pauper Challenges found: {len(rows)}")
    if not rows:
        return
    labels = Counter(s for _, _, s in rows)
    print("Name-label mix (16/32/...):", dict(sorted(labels.items(), key=lambda kv: (kv[0] is None, kv[0]))))
    decks = [n for _, n, _ in rows if n is not None]
    if decks:
        print(f"Decks per event: min {min(decks)}, median {sorted(decks)[len(decks)//2]}, "
              f"max {max(decks)}; TOTAL decks for stage 2: {sum(decks)}")

    by_month = Counter(d[:7] for d, _, _ in rows)
    print("\nEvents per month:")
    for ym in sorted(by_month):
        print(f"  {ym}  {by_month[ym]:3d}  " + "#" * min(by_month[ym], 60))

    ev_week, deck_week = Counter(), defaultdict(int)
    for d, n, _ in rows:
        y, w, _ = datetime.strptime(d, "%Y-%m-%d").isocalendar()
        ev_week[(y, w)] += 1
        deck_week[(y, w)] += n or 0
    cur, weeks = start - timedelta(days=start.weekday()), []
    while cur <= end:
        y, w, _ = cur.isocalendar()
        weeks.append((y, w))
        cur += timedelta(days=7)
    ev = [ev_week.get(k, 0) for k in weeks]
    dk = [deck_week.get(k, 0) for k in weeks]
    mid = lambda xs: sorted(xs)[len(xs) // 2]
    print(f"\nWeeks in window: {len(weeks)} | events/week min {min(ev)}, median {mid(ev)}, max {max(ev)}"
          f" | decks/week min {min(dk)}, median {mid(dk)}, max {max(dk)}")
    empty = [k for k, c in zip(weeks, ev) if c == 0]
    if empty:
        shown = ", ".join(f"{y}-W{w:02d}" for y, w in empty[:25])
        more = f" ... (+{len(empty) - 25} more)" if len(empty) > 25 else ""
        print(f"Weeks with ZERO events: {len(empty)} (real gaps or missing data?): {shown}{more}")


def main():
    today = date.today()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", type=date.fromisoformat, default=today - timedelta(days=730))
    ap.add_argument("--end", type=date.fromisoformat, default=today)
    ap.add_argument("--db", default="pauper.db")
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument("--sleep", type=float, default=1.5, help="seconds between live requests")
    ap.add_argument("--max-pages", type=int, default=400)
    ap.add_argument("--no-name-filter", action="store_true",
                    help="search all Pauper events and filter to Challenges client-side (more pages)")
    ap.add_argument("--refresh", action="store_true", help="ignore cached result pages")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    con = init_db(args.db)
    if args.report_only:
        report(con, args.start, args.end)
        return

    name_filter = "" if args.no_name_filter else "Pauper Challenge"
    tag = hashlib.md5(f"{args.start}|{args.end}|{name_filter}".encode()).hexdigest()[:8]
    cache = Path(args.cache_dir) / f"search_{tag}"
    print(f"Searching Pauper events {args.start}..{args.end}, name filter: {name_filter or '(none)'}")

    total_pages, stored, page = None, 0, 1
    while page <= min(args.max_pages, total_pages or args.max_pages):
        html = fetch(SEARCH_URL, build_params(args.start, args.end, name_filter, page),
                     cache / f"page_{page}.html", args.sleep, args.refresh)
        if html is None:
            print(f"page {page}: 404 - stopping")
            break
        events, total, n_rows = parse_results(html)
        if page == 1:
            if n_rows == 0:
                sys.exit(f"\nPage 1 had no tournament rows. Raw HTML saved at {cache / 'page_1.html'}.\n"
                         f"Try --no-name-filter, or check that the search URL still works in a browser.")
            if total:
                total_pages = math.ceil(total / PER_PAGE)
                print(f"Search reports {total} matching events -> {total_pages} pages")
        if n_rows == 0:
            print(f"page {page}: empty - end of results")
            break
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for e in events:
            con.execute(
                "INSERT INTO tournaments(url, tournament_id, name, size_label, n_decks, event_date, indexed_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET name=excluded.name, "
                "size_label=excluded.size_label, n_decks=excluded.n_decks, event_date=excluded.event_date",
                (e["url"], e["tournament_id"], e["name"], e["size_label"], e["n_decks"], e["event_date"], now))
        con.commit()
        stored += len(events)
        print(f"page {page}/{total_pages or '?'}: {n_rows} rows, {len(events)} Pauper Challenges")
        if total_pages is None and n_rows < PER_PAGE:
            break
        page += 1

    print(f"\nStored/updated {stored} events in {args.db}")
    report(con, args.start, args.end)


if __name__ == "__main__":
    main()
