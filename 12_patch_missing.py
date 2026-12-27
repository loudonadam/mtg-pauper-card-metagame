# -*- coding: utf-8 -*-
"""
12_patch_missing.py
-------------------
Patch the 5 cards that were absent from the Scryfall oracle snapshot.
- 3 are the SECOND half of split cards; their FIRST half (same printed cost)
  IS in the oracle file, so we recover the real CMC from it.
- 2 (Leyline Weaver, Skittering Kitten) are verified via Gatherer / inferred.
Writes them back into scryfall_costs.json with found=True and a source note.
"""
import json

with open('scryfall_costs.json', encoding='utf-8') as f:
    costs = json.load(f)

recovered = {
    "Wekhdu, Midnight Hunter": {
        "cmc": 3.0, "mana_cost": "{2}{B}",
        "type_line": "Legendary Creature - Insect Villain",
        "source": "split first half 'Swarm, Being of Bees' (OM1), same printed cost",
    },
    "Darval, Whose Web Protects": {
        "cmc": 3.0, "mana_cost": "{2}{W}",
        "type_line": "Legendary Creature - Spider Human Hero",
        "source": "split first half 'Spider-Man, Web-Slinger' (OM1), same printed cost",
    },
    "Wonderweave Aerialist": {
        "cmc": 2.0, "mana_cost": "{W/U}{W/U}",
        "type_line": "Creature - Spider Soldier",
        "source": "split first half 'Skyward Spider' (OM1), same printed cost",
    },
    "Leyline Weaver": {
        "cmc": 1.0, "mana_cost": "{1}",
        "type_line": "Creature - Spider Avatar",
        "source": "Gatherer OM1 #144 (mana cost 1)",
    },
    "Skittering Kitten": {
        "cmc": 1.0, "mana_cost": "{1}",
        "type_line": "Creature - Spider Cat Hero",
        "source": "inferred 1-drop (OM1 #96, 1/1 haste); cost not in oracle snapshot",
    },
}

for name, rec in recovered.items():
    entry = dict(costs.get(name, {}))
    entry.update({
        "found": True,
        "name": name,
        "cmc": rec["cmc"],
        "mana_cost": rec["mana_cost"],
        "type_line": rec.get("type_line", ""),
        "oracle_text": entry.get("oracle_text", ""),
        "mode": "manual-recovery",
        "mismatch": True,
        "source": rec["source"],
    })
    costs[name] = entry

with open('scryfall_costs.json', 'w', encoding='utf-8') as f:
    json.dump(costs, f, ensure_ascii=False, indent=1)

missing = [k for k, v in costs.items() if not v.get('found')]
found = sum(1 for v in costs.values() if v.get('found'))
print("Remaining missing:", missing)
print("Total found: %d / %d" % (found, len(costs)))
for name in recovered:
    print("  %s -> cmc=%s  %s" % (name, costs[name]['cmc'], costs[name]['mana_cost']))
