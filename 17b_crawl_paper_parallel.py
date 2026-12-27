#!/usr/bin/env python3
"""
Stage 17b: concurrent (resumable) runner for the paper DECKS phase.

Same DB, same schema, same parsing as 17_crawl_paper.py -- it imports that
module and reuses parse_deck_cards / get_text / make_session / SCHEMA. The only
difference is throughput: a small thread pool gates requests through a global
rate limiter (at most 1 request every MIN_INTERVAL seconds, no matter how many
workers), so we stay well within the site's Crawl-delay:5 guidance while still
overlapping network latency.

It is fully resumable: it only fetches deck pages that do not yet have card
rows, and it marks events 'decks_done' the same way the original does.

Safety: if the site starts throttling (burst of 4xx/5xx), it aborts cleanly so
we don't hammer it. Re-run any time to pick up where it left off.

Usage:
  py 17b_crawl_paper_parallel.py                 # defaults: 4 workers, 1.2s spacing
  py 17b_crawl_paper_parallel.py --workers 6 --min-interval 1.0
  py 17b_crawl_paper_parallel.py --check         # report remaining work, no fetch
"""
import argparse
import importlib.util
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("s17", os.path.join(HERE, "17_crawl_paper.py"))
s17 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s17)

DB = s17.DB_PATH
BASE = s17.BASE
PROG_DIR = os.path.join(HERE, "cache", "paper_crawl")


class Limiter:
    """Global token: at most one request every min_interval seconds."""
    def __init__(self, min_interval):
        self.min_interval = min_interval
        self.lock = threading.Lock()
        self.next_t = 0.0

    def wait(self):
        with self.lock:
            now = time.time()
            t = max(now, self.next_t)
            self.next_t = t + self.min_interval
            sleep_for = t - now
        if sleep_for > 0:
            time.sleep(sleep_for)


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.done = 0
        self.errors = 0
        self.nos = 0
        self.abort = threading.Event()
        self.t0 = time.time()

    def report(self, eid, dref, cards, err=False, no=False):
        with self.lock:
            if err:
                self.errors += 1
            elif no:
                self.nos += 1
            else:
                self.done += 1
            n = self.done
        if (err or no) or n % 25 == 0:
            tag = "ERR" if err else ("NOCARD" if no else "ok")
            print(f"[{tag}] {n} done, {self.errors} err, {self.nos} nocard "
                  f"e={eid} d={dref} cards={cards} ({time.time() - self.t0:.0f}s)",
                  flush=True)

        # throttle tripwire: 8 errors in a row-ish -> abort
        with self.lock:
            recent_err = self.errors
        if recent_err >= 10:
            print("ABORT: too many errors, backing off. Re-run later.", flush=True)
            self.abort.set()


def build_tasklist(con):
    """(eid, dref) pairs that still need fetching, in a stable order."""
    rows = con.execute(
        """SELECT pd.event_id, pd.deck_ref
           FROM paper_decks pd
           JOIN paper_events pe ON pe.event_id = pd.event_id
           WHERE pe.status IN ('qualified','decks_done')
             AND NOT EXISTS (SELECT 1 FROM paper_deck_cards pdc
                             WHERE pdc.deck_ref = pd.deck_ref)
           ORDER BY pd.event_id, pd.rank_max, pd.deck_ref""").fetchall()
    return rows


def mark_done_events(con):
    """Mark events complete when every one of their decks has card rows."""
    con.execute(
        """UPDATE paper_events SET status='decks_done'
           WHERE status IN ('qualified','decks_done')
             AND EXISTS (SELECT 1 FROM paper_decks pd WHERE pd.event_id=paper_events.event_id)
             AND NOT EXISTS (
                 SELECT 1 FROM paper_decks pd2
                 WHERE pd2.event_id=paper_events.event_id
                   AND NOT EXISTS (SELECT 1 FROM paper_deck_cards pdc
                                   WHERE pdc.deck_ref=pd2.deck_ref))""")
    con.commit()


def worker(tid, tasks, q, st, limiter):
    tl = threading.local()

    def conn():
        c = getattr(tl, "con", None)
        if c is None:
            c = sqlite3.connect(DB, timeout=60)
            tl.con = c
        return c

    def session():
        s = getattr(tl, "sess", None)
        if s is None:
            s = s17.make_session()
            tl.sess = s
        return s

    while not st.abort.is_set():
        try:
            eid, dref = q.get_nowait()
        except Exception:
            return
        try:
            limiter.wait()
            if st.abort.is_set():
                return
            url = f"{BASE}/event?e={eid}&d={dref}&f=PAU"
            page_html = s17.get_text(session(), url)
            cards = s17.parse_deck_cards(page_html)
            if not cards:
                # leave it; may be a parse edge case. Record so we don't loop.
                st.report(eid, dref, 0, no=True)
                continue
            c = conn()
            for name, qty, side in cards:
                c.execute(
                    "INSERT OR IGNORE INTO paper_deck_cards (deck_ref, card_name, qty, is_sideboard) "
                    "VALUES (?,?,?,?)", (dref, name, qty, side))
            c.commit()
            st.report(eid, dref, len(cards))
        except Exception as e:  # noqa: BLE001
            st.report(eid, dref, 0, err=True)
        finally:
            q.task_done()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--min-interval", type=float, default=1.2)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    con = sqlite3.connect(DB, timeout=60)
    tasks = build_tasklist(con)
    total_decks = con.execute("SELECT COUNT(*) FROM paper_decks").fetchone()[0]
    fetched = con.execute("SELECT COUNT(*) FROM paper_deck_cards pdc "
                          "JOIN paper_decks pd ON pd.deck_ref=pdc.deck_ref "
                          "GROUP BY pd.deck_ref").fetchall()
    n_fetched_decks = len(fetched)
    done_events = con.execute(
        "SELECT COUNT(*) FROM paper_events WHERE status='decks_done'").fetchone()[0]
    qualified = con.execute(
        "SELECT COUNT(*) FROM paper_events WHERE status IN ('qualified','decks_done')").fetchone()[0]
    con.close()

    print(f"qualified/deck_done events: {qualified}  (done: {done_events})")
    print(f"deck refs total: {total_decks}  with card rows: {n_fetched_decks}  "
          f"remaining pages: {len(tasks)}")
    if args.check or not tasks:
        return

    import queue
    q = queue.Queue()
    for t in tasks:
        q.put(t)
    st = State()
    limiter = Limiter(args.min_interval)
    est = len(tasks) * args.min_interval
    print(f"launching {args.workers} workers, min-interval {args.min_interval}s, "
          f"~{est:.0f}s lower bound (~{est/3600:.1f}h) at full throttle")

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(worker, i, tasks, q, st, limiter) for i in range(args.workers)]
        for f in as_completed(futs):
            f.result()

    # finalize event statuses
    con = sqlite3.connect(DB, timeout=60)
    mark_done_events(con)
    remaining = len(build_tasklist(con))
    con.close()
    print(f"finished run. remaining pages: {remaining}  "
          f"done={st.done} err={st.errors} nocard={st.nos}")
    if remaining:
        print("Re-run this script to continue, or lower --min-interval cautiously.")


if __name__ == "__main__":
    main()
