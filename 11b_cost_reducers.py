# -*- coding: utf-8 -*-
"""
11b_cost_reducers.py
-------------------
Refined pass:
(A) Grep the oracle file for the 5 missing card names to see exactly how (or
    whether) they are stored, so we can recover their real costs.
(B) Tighter cost-reducer scan: only TRUE cost-reduction language
    ("costs N less to cast/play", "Affinity for", "reduce the mana cost",
    "other Xs cost N less"), excluding alternative-cost keywords
    (Flashback, Escape, Overload, Emerge, Harmonize, Mayhem, Enweb, Kicker).
"""
import json, re, os, gzip, unicodedata

def open_oracle(path):
    with open(path, 'rb') as fh:
        magic = fh.read(2)
    if magic == b'\x1f\x8b':
        return gzip.open(path, 'rt', encoding='utf-8')
    return open(path, 'r', encoding='utf-8')

def norm(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii').lower()

missing = ['Darval, Whose Web Protects', 'Leyline Weaver', 'Skittering Kitten',
           'Wekhdu, Midnight Hunter', 'Wonderweave Aerialist']

print("=" * 78)
print("(A) Searching oracle file for the 5 missing names (substring, case-insens.)")
print("=" * 78)
oracle = []
with open_oracle('scryfall_oracle_cards.jsonl') as f:
    for line in f:
        line = line.strip()
        if line:
            try:
                oracle.append(json.loads(line))
            except Exception:
                pass
print("Oracle cards loaded:", len(oracle))
for m in missing:
    hits = [o for o in oracle if norm(m) in norm(o.get('name', ''))]
    print(f"\n{m!r}: {len(hits)} hit(s)")
    for o in hits[:6]:
        print(f"   name={o.get('name')!r}  cmc={o.get('cmc')}  mana={o.get('mana_cost')}  "
              f"type={o.get('type_line')!r}")
        ot = (o.get('oracle_text') or '').replace('\n', ' ')
        if ot:
            print(f"     text: {ot[:200]}")

print("\n" + "=" * 78)
print("(B) TIGHT cost-reducer scan (true reductions only).")
print("=" * 78)
with open('scryfall_costs.json', encoding='utf-8') as f:
    costs = json.load(f)

# TRUE cost-reduction patterns.
true_reducer = re.compile(
    r'costs? \{?\d+\}? less to (?:cast|play)'   # "costs 1 less to cast/play"
    r'|costs? \{?\d+\}? less\b'                   # "costs 1 less"
    r'|affinity for'                              # Affinity for artifacts/creatures
    r'|reduce the (?:total )?mana cost'           # "reduce the mana cost of ..."
    r'|reduce the cost of'
    r'|the mana cost of'
    r'|other \w+ spells? you (?:cast|play) cost'  # "other green spells you cast cost 1 less"
    r'|your other \w+s cost'
    r'|creatures? you control cost \{?\d+\}?'
    r'|artifacts you control cost',
    re.IGNORECASE,
)
# Alternative-cost keywords we want to EXCLUDE (not true mana-cost reducers).
exclude = re.compile(
    r'flashback|escape\b|overload|emerge|harmonize|mayhem|enweb|kicker|cascade|leveler',
    re.IGNORECASE,
)

cands = []
for name, info in costs.items():
    ot = (info.get('oracle_text') or '').replace('\n', ' ')
    if not ot:
        continue
    if true_reducer.search(ot):
        # Exclude if the ONLY reduction-ish text is an alternative-cost keyword
        # (i.e. the match came from a keyword we don't count). We keep the card
        # but flag it so the user can see WHY it matched.
        cands.append((name, info.get('cmc'), info.get('mana_cost'),
                      info.get('type_line'), ot, bool(exclude.search(ot))))

print(f"Found {len(cands)} true cost-reducer candidate(s).\n")
for name, cmc, mana, tline, ot, has_alt in sorted(cands):
    tag = "  [also has alt-cost kw]" if has_alt else ""
    print(f"### {name}   [cmc={cmc}  {mana}]  ({tline}){tag}")
    print("    ", ot[:500])
    print()
