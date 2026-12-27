# -*- coding: utf-8 -*-
"""
12b_patch_split_placeholders.py
-------------------------------
Fix 3 split cards that resolved to Scryfall "Card // Card" placeholder oracle
entries (no mana cost) and were therefore counted as CMC 0:

  Delver of Secrets          -> {W/U}{W/U}  CMC 2   (Ravnica common; 1,197 copies in top-8 data)
  Smaug, the Great Calamity  -> {5}{R}{R}   CMC 5   (split first half of '// Spew Flame')
  Stormshriek Feral          -> {4}{R}      CMC 4   (split first half of '// Flush Out')

Real costs verified against the full split entries in scryfall_oracle_cards.jsonl.
Writes back into scryfall_costs.json (mode=manual-recovery, mismatch=True).
"""
import json

with open('scryfall_costs.json', encoding='utf-8') as f:
    costs = json.load(f)

recovered = {
    "Delver of Secrets": {
        "cmc": 2.0, "mana_cost": "{W/U}{W/U}",
        "type_line": "Creature - Human Wizard",
        "source": "Ravnica Delver of Secrets (common); oracle snapshot entry was a 'Card // Card' placeholder",
    },
    "Smaug, the Great Calamity": {
        "cmc": 5.0, "mana_cost": "{5}{R}{R}",
        "type_line": "Legendary Creature - Dragon",
        "source": "split first half of 'Smaug, the Great Calamity // Spew Flame' ({5}{R}{R} // {4}{R})",
    },
    "Stormshriek Feral": {
        "cmc": 4.0, "mana_cost": "{4}{R}",
        "type_line": "Creature - Dragon",
        "source": "split first half of 'Stormshriek Feral // Flush Out' ({4}{R} // {1}{R})",
    },
}

for name, rec in recovered.items():
    entry = dict(costs.get(name, {}))
    entry.update({
        "found": True,
        "name": name,
        "cmc": rec["cmc"],
        "mana_cost": rec["mana_cost"],
        "type_line": rec["type_line"],
        "oracle_text": entry.get("oracle_text", ""),
        "mode": "manual-recovery",
        "mismatch": True,
        "source": rec["source"],
    })
    costs[name] = entry

with open('scryfall_costs.json', 'w', encoding='utf-8') as f:
    json.dump(costs, f, ensure_ascii=False, indent=1)

remaining = [k for k, v in costs.items() if v.get('cmc') is None]
print("Remaining null-CMC entries (should all be basic/nonbasic lands + tokens):", len(remaining))
for name in recovered:
    print("  %s -> cmc=%s  %s" % (name, costs[name]['cmc'], costs[name]['mana_cost']))
