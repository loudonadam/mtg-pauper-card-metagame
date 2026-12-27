#!/usr/bin/env python3
"""
Stage 21: build card_meta.json — per-card metadata for the Pauper card universe.

Source: the project's local Scryfall oracle_cards cache (scryfall_oracle_cards.jsonl,
gzipped). For any card in pauper.db missing from the cache (tokens, MTGO promos,
name variants), try a single Scryfall API lookup. Tokens/unknown cards stay out.

Fields per card:
  cmc      : converted mana cost (null for lands/tokens)
  type     : first word of type_line (Creature, Instant, Sorcery, ...)
  colors   : color identity (list, e.g. ["U","B"])
  tags     : derived playstyle tags (removal, draw, ramp, pump, tokens,
             counter, creature, artifact, instant, sorcery, enchantment,
             planeswalker, land) — from type_line + oracle_text keywords

Output: card_meta.json in the project root. Stage 19 (dashboard) reads it.

Usage:
  py 21_card_meta.py            # build (uses cache; fetches missing from API)
  py 21_card_meta.py --no-api   # cache only, no network
"""
import argparse
import gzip
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ORACLE_PATH = os.path.join(HERE, "scryfall_oracle_cards.jsonl")
OUT_PATH = os.path.join(HERE, "card_meta.json")

import sqlite3

TAG_RULES = [
    ("removal",   re.compile(r"destroy target|exile target|return target|bounce target", re.I)),
    ("draw",      re.compile(r"draw (a|two|an) card", re.I)),
    ("ramp",      re.compile(r"\{T\}: add|taps? to add|adds? two colorless", re.I)),
    ("pump",      re.compile(r"gets \+\d+/\+\d+|gain power", re.I)),
    ("tokens",    re.compile(r"create a .{0,40} token", re.I)),
    ("counter",   re.compile(r"counter target (non-)?spell", re.I)),
    ("mill",      re.compile(r"put the bottom card|put the top card of .*library", re.I)),
    ("tutors",    re.compile(r"search .{0,40}(library|hand|graveyard) for", re.I)),
]


# Supertypes / modifiers that precede the real primary type in a type line
# (e.g. "Legendary Enchantment — Aura", "Basic Land", "Token Instant").
TYPE_MODIFIERS = {"Legendary", "Basic", "Token", "Snow", "Frost", "Phenomenon",
                  "World", "Sage", "Legendary creature"}


def derive(type_line, oracle_text):
    type_line = type_line or ""
    oracle_text = oracle_text or ""
    # Primary type = first word that is an actual type (skip supertypes/modifiers).
    words = [w for w in type_line.split(" ") if w and w != "\u2014"]
    primary = next((w for w in words if w not in TYPE_MODIFIERS), words[0] if words else "")
    # Secondary type = first type word after the " — " separator
    # ("Creature — Enchantment" -> Enchantment, "Artifact Creature — Equipment" -> Equipment).
    # For split cards ("Sorcery // Instant") use the word after " // " instead.
    def _after(sep):
        if sep in type_line:
            rest = type_line.split(sep, 1)[1].split(" ", 1)
            if rest and rest[0] and rest[0] not in TYPE_MODIFIERS:
                return rest[0]
        return ""
    secondary = _after(" \u2014 ") or _after(" // ")
    first = primary
    tags = []
    if first == "Creature":
        tags.append("creature")
    if "Artifact" in type_line:
        tags.append("artifact")
    if first == "Instant":
        tags.append("instant")
    if first == "Sorcery":
        tags.append("sorcery")
    if first == "Enchantment":
        tags.append("enchantment")
    if first == "Planeswalker":
        tags.append("planeswalker")
    if first == "Land" or "Basic Land" in type_line:
        tags.append("land")
    if first == "Token":
        tags.append("token")
    for tag, rx in TAG_RULES:
        if rx.search(oracle_text):
            tags.append(tag)
    return first, secondary, tags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-api", action="store_true")
    args = ap.parse_args()

    con = sqlite3.connect(os.path.join(HERE, "pauper.db"))
    names = set(r[0] for r in con.execute("SELECT DISTINCT card_name FROM mtgo_deck_cards"))
    names |= set(r[0] for r in con.execute("SELECT DISTINCT card_name FROM paper_deck_cards"))
    con.close()
    print(f"card universe: {len(names)} distinct names")

    meta = {}
    # keep API-resolved cards from a previous run (the oracle cache is rebuilt fresh each time)
    if os.path.exists(OUT_PATH):
        try:
            meta.update(json.load(open(OUT_PATH, encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    if os.path.exists(ORACLE_PATH):
        with gzip.open(ORACLE_PATH, "rt", encoding="utf-8") as f:
            for line in f:
                o = json.loads(line)
                t, t2, tags = derive(o.get("type_line"), o.get("oracle_text"))
                meta[o["name"]] = {
                    "cmc": o.get("cmc"),
                    "type": t,
                    "type2": t2,
                    "colors": o.get("color_identity") or [],
                    "tags": tags,
                }
        print(f"from oracle cache: {len(meta)} cards")
    else:
        print("WARNING: oracle cache not found; relying on API only")

    missing = sorted(n for n in names if n not in meta)
    print(f"missing from cache: {len(missing)}")

    if missing and not args.no_api:
        import requests
        s = requests.Session()
        s.headers.update({"User-Agent": "pauper-meta-research/0.1",
                          "Accept": "application/json"})
        for i, name in enumerate(missing, 1):
            try:
                r = s.get(f"https://api.scryfall.com/cards/named?exact={name.replace(' ', '+')}",
                          timeout=20)
                if r.status_code == 200:
                    o = r.json()
                    t, t2, tags = derive(o.get("type_line"), o.get("oracle_text"))
                    meta[name] = {"cmc": o.get("cmc"), "type": t, "type2": t2,
                                  "colors": o.get("color_identity") or [], "tags": tags}
                    print(f"  [{i}/{len(missing)}] + {name}")
                    with open(OUT_PATH, "w", encoding="utf-8") as f:
                        json.dump(meta, f, ensure_ascii=True)
                elif r.status_code == 429:
                    wait = int(r.headers.get("Retry-After", "60") or 60)
                    print(f"  [{i}/{len(missing)}] 429 rate-limited; sleeping {wait}s (resumable)")
                    time.sleep(wait)
                    continue
                else:
                    print(f"  [{i}/{len(missing)}] - {name} (HTTP {r.status_code})")
            except Exception as e:  # noqa: BLE001
                print(f"  [{i}/{len(missing)}] ! {name} ({e})")
            time.sleep(2.2)  # stay under 30 req/min

    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=True)
    covered = sum(1 for n in names if n in meta)
    print(f"wrote {OUT_PATH}: {len(meta)} cards; universe coverage {covered}/{len(names)}")


if __name__ == "__main__":
    main()
