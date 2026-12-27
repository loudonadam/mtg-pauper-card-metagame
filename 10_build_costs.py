#!/usr/bin/env py
"""10_build_costs.py — Build the local cost table from Scryfall's oracle-cards bulk file.

Why:  per-card API calls are slow / rate-limited.  Scryfall publishes ONE bulk file
(scryfall_oracle_cards.jsonl, gzip) containing every oracle card with cmc, mana_cost,
type_line and oracle_text.  We index it locally and look up all of our cards in-memory.

Matching (in order):
  1. exact card name
  2. accent/punctuation-normalized name  (e.g. "Lorien Revealed" -> "Lórien Revealed")
  3. otherwise reported as not-found so we can fix by hand

Output:  scryfall_costs.json  ->  { requested_name: {found, name, cmc, mana_cost,
           type_line, oracle_text, mode, mismatch} }
"""
import gzip
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ORACLE = os.path.join(HERE, "scryfall_oracle_cards.jsonl")
SRC = os.path.join(HERE, "unique_cards_top8.txt")
OUT = os.path.join(HERE, "scryfall_costs.json")


def norm(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def load_index():
    by_name, by_norm, by_split = {}, {}, {}
    with gzip.open(ORACLE, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            c = json.loads(line)
            name = c["name"]
            rec = {"name": name, "cmc": c.get("cmc"),
                   "mana_cost": c.get("mana_cost"), "type_line": c.get("type_line"),
                   "oracle_text": c.get("oracle_text")}
            by_name.setdefault(name, rec)
            by_norm.setdefault(norm(name), rec)
            if "//" in name:                       # split card: index the first half
                by_split.setdefault(norm(name.split("//")[0]), rec)
    return by_name, by_norm, by_split


def main():
    by_name, by_norm, by_split = load_index()
    with open(SRC, encoding="utf-8") as f:
        names = [ln.strip() for ln in f if ln.strip()]

    out, missing, mismatched = {}, [], []
    for req in names:
        nn = norm(req)
        if req in by_name:
            rec, mode = by_name[req], "exact"
        elif nn in by_norm:
            rec, mode = by_norm[nn], "normalized"
        elif nn in by_split:
            rec, mode = by_split[nn], "split"
        else:
            rec = None
        if rec is None:
            out[req] = {"found": False, "name": req, "cmc": None, "mana_cost": None,
                        "type_line": None, "oracle_text": None, "mode": None,
                        "mismatch": False}
            missing.append(req)
        else:
            out[req] = {"found": True, "name": rec["name"], "cmc": rec["cmc"],
                        "mana_cost": rec["mana_cost"], "type_line": rec["type_line"],
                        "oracle_text": rec["oracle_text"], "mode": mode,
                        "mismatch": (rec["name"] != req)}
            if rec["name"] != req:
                mismatched.append((req, rec["name"]))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    print("total=%d  found=%d  missing=%d  mismatched=%d"
          % (len(names), len(names) - len(missing), len(missing), len(mismatched)))
    if missing:
        print("MISSING:")
        for m in missing:
            print("   ", m)
    if mismatched:
        print("MISMATCHED (requested -> returned):")
        for a, b in mismatched:
            print("   %s -> %s" % (a, b))


if __name__ == "__main__":
    main()
