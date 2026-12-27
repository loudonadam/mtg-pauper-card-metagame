#!/usr/bin/env python3
"""
One-request probe: does an official mtgo.com decklist page include its decklist data in the
HTML it sends to a plain HTTP client (no browser)?

    py probe_mtgo.py
    py probe_mtgo.py https://www.mtgo.com/decklist/pauper-challenge-32-2026-10-2912857378

Makes ONE request. It stops on 403/429 and does not retry. The raw HTML is saved to
probe_mtgo.html so you can send me a snippet if the automatic detection finds nothing.
"""
import json
import re
import sys
from pathlib import Path

import requests

URL = sys.argv[1] if len(sys.argv) > 1 else \
    "https://www.mtgo.com/decklist/pauper-challenge-32-2026-10-2912857378"
UA = "pauper-meta-research/0.1 (personal analysis project; polite crawl)"


def summarize(obj, name="root", depth=0, max_depth=4):
    pad = "  " * depth
    if isinstance(obj, dict):
        print(f"{pad}{name}: dict with {len(obj)} keys: {list(obj)[:12]}")
        if depth < max_depth:
            for k, v in list(obj.items())[:12]:
                if isinstance(v, (dict, list)):
                    summarize(v, k, depth + 1, max_depth)
    elif isinstance(obj, list):
        print(f"{pad}{name}: list of {len(obj)}")
        if obj and depth < max_depth:
            summarize(obj[0], f"{name}[0]", depth + 1, max_depth)
    else:
        print(f"{pad}{name}: {type(obj).__name__} = {str(obj)[:60]!r}")


def find_embedded_json(html):
    """Look for `...decklists.data = {...}` or any JSON object assigned near 'main_deck'."""
    dec = json.JSONDecoder()
    for m in re.finditer(r"decklists\.data\s*=\s*", html):
        try:
            obj, _ = dec.raw_decode(html[m.end():])
            return obj, "decklists.data assignment"
        except ValueError:
            pass
    for kw in ('"main_deck"', '"card_attributes"', '"decklists"'):
        i = html.find(kw)
        if i != -1:
            j = html.rfind("{", 0, i)
            while j != -1:                         # walk back to an object that parses
                try:
                    obj, _ = dec.raw_decode(html[j:])
                    if isinstance(obj, dict) and len(json.dumps(obj)) > 2000:
                        return obj, f"JSON object around {kw}"
                except ValueError:
                    pass
                j = html.rfind("{", 0, j)
                if i - j > 400_000:
                    break
    return None, None


def main():
    print("GET", URL)
    r = requests.get(URL, headers={"User-Agent": UA}, timeout=30)
    print("HTTP status:", r.status_code, "| bytes:", len(r.text))
    if r.status_code in (403, 429):
        sys.exit("Blocked/rate-limited. Stop here - don't retry; tell me this result.")
    Path("probe_mtgo.html").write_text(r.text, encoding="utf-8")
    obj, how = find_embedded_json(r.text)
    if obj is None:
        scripts = re.findall(r"<script([^>]*)>(.{0,120})", r.text, flags=re.S)
        print("\nNo embedded decklist JSON found in the raw HTML.")
        print("Script tags seen:", len(scripts))
        for attrs, head in scripts[:12]:
            print("  ", attrs.strip()[:80], "|", " ".join(head.split())[:80])
        sys.exit("\nSaved raw HTML to probe_mtgo.html. The page probably builds its data with JavaScript "
                 "after load; send me this output.")
    print(f"\nFound embedded data via: {how}\n")
    summarize(obj)
    decks = next((v for v in obj.values() if isinstance(v, list) and v and isinstance(v[0], dict)
                  and any("deck" in k for k in v[0])), None) if isinstance(obj, dict) else None
    if decks:
        print(f"\nLooks like {len(decks)} decklists. First deck's keys: {list(decks[0])}")
        for k, v in decks[0].items():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                print(f"  {k}: {len(v)} entries, e.g. {json.dumps(v[0])[:160]}")


if __name__ == "__main__":
    main()
