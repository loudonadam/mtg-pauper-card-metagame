#!/usr/bin/env py
"""09_fetch_costs.py — Fetch Scryfall mana costs for every unique top-8 card.

Why:  pauper.db has card names but no mana cost. The cost dashboard needs each
card's converted mana cost (cmc). Scryfall provides cmc + the mana_cost string +
type_line (so we can tell artifacts apart for cost-reducer handling).

Matching:  try `exact=<name>` first, fall back to `fuzzy=<name>`.  We record the
name Scryfall actually returned so any mismatch (fuzzy picked the wrong card) is
visible for review.  Cards that match neither are stored with found=False.

Resumable:  progress is cached to scryfall_costs.json every 25 cards, so a
timeout / interruption just means re-running to continue.

Usage:    py 09_fetch_costs.py
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "unique_cards_top8.txt")
CACHE = os.path.join(HERE, "scryfall_costs.json")

HEADERS = {
    "User-Agent": "pauper-meta-analysis/1.0 (research)",
    "Accept": "application/json",
}
DELAY = 0.34          # seconds between requests (Scryfall limit ~1 per 300 ms)
RETRIES = 4           # per-URL retries on 429 / transient errors


def _get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    return json.load(urllib.request.urlopen(req, timeout=20))


def fetch(name):
    """Return (record_dict, mode) or (None, None) if not found."""
    for mode in ("exact", "fuzzy"):
        url = ("https://api.scryfall.com/cards/named?" + mode + "="
               + urllib.parse.quote(name))
        for attempt in range(RETRIES):
            try:
                d = _get(url)
                return d, mode
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    break                      # not found in this mode -> next mode
                if e.code == 429:              # rate limited -> back off & retry
                    time.sleep(3 * (attempt + 1))
                    continue
                if 500 <= e.code < 600:        # server hiccup -> retry
                    time.sleep(2)
                    continue
                break                          # other client error -> give up on mode
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(2)                  # network blip -> retry
        # exhausted retries for this mode
    return None, None


def main():
    with open(SRC, encoding="utf-8") as f:
        names = [ln.strip() for ln in f if ln.strip()]

    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            cache = json.load(f)

    todo = [n for n in names if n not in cache]
    print("total=%d  cached=%d  todo=%d" % (len(names), len(names) - len(todo), len(todo)))

    for i, name in enumerate(todo, 1):
        d, mode = fetch(name)
        if d is None:
            cache[name] = {"found": False, "name": name, "cmc": None,
                           "mana_cost": None, "type_line": None,
                           "oracle_text": None, "mode": None, "mismatch": False}
        else:
            cache[name] = {
                "found": True,
                "name": d.get("name"),
                "cmc": d.get("cmc"),
                "mana_cost": d.get("mana_cost"),
                "type_line": d.get("type_line"),
                "oracle_text": d.get("oracle_text"),
                "mode": mode,
                "mismatch": (d.get("name") != name),
            }
        if i % 25 == 0:
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(cache, f, ensure_ascii=False)
            print("progress %d/%d" % (i, len(todo)), flush=True)
        time.sleep(DELAY)

    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)

    found = sum(1 for v in cache.values() if v["found"])
    mismatched = [k for k, v in cache.items() if v.get("mismatch")]
    missing = [k for k, v in cache.items() if not v["found"]]
    print("done. cached=%d  found=%d  missing=%d  mismatched=%d"
          % (len(cache), found, len(missing), len(mismatched)))
    if missing:
        print("MISSING:", ", ".join(missing[:40]))
    if mismatched:
        print("MISMATCHED (requested -> returned):")
        for k in mismatched[:40]:
            print("   %s -> %s" % (k, cache[k]["name"]))


if __name__ == "__main__":
    main()
