# -*- coding: utf-8 -*-
"""
11_cost_reducers.py
-------------------
Two jobs, both to finalize the cost dashboard:

(A) Recover the handful of "missing" cost lookups. Many of them are the
    SECOND half of a split card ("First // Second"); the earlier matcher only
    tried the first half, so the second halves dropped out. We re-scan the
    full Scryfall oracle file and match on EITHER half.

(B) Scan the oracle text of every card actually in the 2024-2026 top-8
    dataset for cost-reduction language, so we can build an explicit,
    reviewable list of cost reducers (e.g. Affinity-style "costs N less",
    Enweb/Mayhem alternative costs) for the user to approve.

Run:  py 11_cost_reducers.py
"""
import json, re, os, gzip, unicodedata


def open_oracle(path):
    """Open the oracle file transparently whether it is gzip or plain text."""
    with open(path, 'rb') as fh:
        magic = fh.read(2)
    if magic == b'\x1f\x8b':
        return gzip.open(path, 'rt', encoding='utf-8')
    return open(path, 'r', encoding='utf-8')

def norm(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii').lower()

# ---------------------------------------------------------------- load lookup
with open('scryfall_costs.json', encoding='utf-8') as f:
    costs = json.load(f)

print("Total cards in lookup table:", len(costs))
missing = [k for k, v in costs.items() if not v.get('found')]
print("Missing (found=False):", len(missing))
for m in missing:
    print("   -", repr(m))
print("=" * 70)

# ------------------------------------------- (A) recover missing split halves
recovered = {}
if os.path.exists('scryfall_oracle_cards.jsonl'):
    oracle = []
    with open_oracle('scryfall_oracle_cards.jsonl') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                oracle.append(json.loads(line))
            except Exception:
                pass
    print("(A) Oracle cards loaded:", len(oracle))

    for m in missing:
        nm = norm(m)
        hit = None
        for o in oracle:
            name = o.get('name', '')
            if '//' in name:
                for p in [x.strip() for x in name.split('//')]:
                    if norm(p) == nm:
                        hit = o
                        break
            if hit:
                break
        if hit:
            recovered[m] = {
                'found': True,
                'name': hit['name'],
                'cmc': hit.get('cmc'),
                'mana_cost': hit.get('mana_cost'),
                'type_line': hit.get('type_line'),
                'oracle_text': hit.get('oracle_text'),
                'mode': 'split-second-half',
                'mismatch': True,
            }
            print(f"   RECOVERED {m!r} -> {hit['name']!r}  cmc={hit.get('cmc')}  mana={hit.get('mana_cost')}")
        else:
            print(f"   STILL MISSING {m!r}  (will fall back to cmc=1 assumption)")

    # persist the recoveries back into the lookup table
    if recovered:
        changed = False
        for m, rec in recovered.items():
            if not costs.get(m, {}).get('found'):
                costs[m] = rec
                changed = True
        if changed:
            with open('scryfall_costs.json', 'w', encoding='utf-8') as f:
                json.dump(costs, f, ensure_ascii=False, indent=1)
            print("   -> wrote %d recovered cards back into scryfall_costs.json" % len(recovered))
else:
    print("(A) scryfall_oracle_cards.jsonl not found; skipping recovery.")

print("=" * 70)

# ----------------------------------------------- (B) scan for cost reducers
print("(B) Cost-reducer candidates (cards in dataset with reduction language)")
print("    in their oracle text. Review each before finalizing the dashboard.")
print("=" * 70)

# Broad, high-recall keyword net for cost-reduction / alternative-cost text.
kw = re.compile(
    r'cost \{?\d+\}? less'
    r'|costs? \{?\d+\}? less'
    r'|less to cast|less to play'
    r'|reduce the mana cost|reduce the cost'
    r'|reduce the total mana cost'
    r'|the mana cost of'
    r'|you may cast this (?:spell|card|creature)'
    r'|cast this spell for|cast this card for'
    r'|for each artifact|for each creature|for each enchantment'
    r'|for each basic land|for each land|for each permanent'
    r'|costs? \{0\} to cast|for \{0\}',
    re.IGNORECASE,
)

cands = []
for name, info in costs.items():
    ot = (info.get('oracle_text') or '').replace('\n', ' ')
    if ot and kw.search(ot):
        cands.append((name, info.get('cmc'), info.get('mana_cost'), info.get('type_line'), ot))

print(f"Found {len(cands)} candidate card(s).\n")
for name, cmc, mana, tline, ot in sorted(cands):
    print(f"### {name}   [cmc={cmc}  {mana}]  ({tline})")
    print("    ", ot[:420])
    print()
