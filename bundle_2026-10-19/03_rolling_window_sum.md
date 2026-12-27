# Step 3 — Rolling 4-week sum

The analysis unit is the **rolling window**: the anchor week plus the previous 3 weeks. Every card's copies are summed across all **216** top-8 decks in the window.

| Variant | Total copies | Unique cards |
|---|---|---|
| main+side | 13,514 | 420 |
| main only | 10,294 | 342 |

This single `card -> copies` table is the input to every metric in Step 4. The full table is in `window_counts.csv` (machine-readable) and below (top 50 shown).

**Top 50 cards in the window (main+side):**

| # | Card | Copies | % of total |
|---|---|---|---|
| 1 | Hydroblast | 370 | 2.74% |
| 2 | Lórien Revealed | 323 | 2.39% |
| 3 | Counterspell | 284 | 2.10% |
| 4 | Annul | 252 | 1.86% |
| 5 | Pyroblast | 252 | 1.86% |
| 6 | Baleful Strix | 220 | 1.63% |
| 7 | Blue Elemental Blast | 214 | 1.58% |
| 8 | Snuff Out | 210 | 1.55% |
| 9 | Cast Down | 192 | 1.42% |
| 10 | Brainstorm | 183 | 1.35% |
| 11 | Lightning Bolt | 178 | 1.32% |
| 12 | Relic of Progenitus | 176 | 1.30% |
| 13 | Sneaky Snacker | 148 | 1.10% |
| 14 | Nihil Spellbomb | 139 | 1.03% |
| 15 | Voldaren Epicure | 134 | 0.99% |
| 16 | Plunder the Trollshaws | 132 | 0.98% |
| 17 | Highway Robbery | 131 | 0.97% |
| 18 | Grab the Prize | 130 | 0.96% |
| 19 | Fiery Temper | 128 | 0.95% |
| 20 | Weather the Storm | 128 | 0.95% |
| 21 | Lava Dart | 127 | 0.94% |
| 22 | Murmuring Mystic | 124 | 0.92% |
| 23 | Refurbished Familiar | 120 | 0.89% |
| 24 | Faithless Looting | 115 | 0.85% |
| 25 | Red Elemental Blast | 115 | 0.85% |
| 26 | Dispel | 113 | 0.84% |
| 27 | Thorn of the Black Rose | 113 | 0.84% |
| 28 | Guttersnipe | 112 | 0.83% |
| 29 | Campfire | 109 | 0.81% |
| 30 | Thoughtcast | 108 | 0.80% |
| 31 | Ichor Wellspring | 106 | 0.78% |
| 32 | Fireblast | 104 | 0.77% |
| 33 | Preordain | 102 | 0.75% |
| 34 | Vault of Whispers | 102 | 0.75% |
| 35 | Extract a Confession | 99 | 0.73% |
| 36 | Smash to Smithereens | 99 | 0.73% |
| 37 | Bojuka Bog | 97 | 0.72% |
| 38 | Mistvault Bridge | 95 | 0.70% |
| 39 | Galvanic Blast | 94 | 0.70% |
| 40 | Myr Enforcer | 92 | 0.68% |
| 41 | Kessig Flamebreather | 90 | 0.67% |
| 42 | Seat of the Synod | 87 | 0.64% |
| 43 | Spellstutter Sprite | 85 | 0.63% |
| 44 | Utrom Monitor | 85 | 0.63% |
| 45 | Arms of Hadar | 84 | 0.62% |
| 46 | Dust to Dust | 84 | 0.62% |
| 47 | Tolarian Terror | 83 | 0.61% |
| 48 | Ponder | 82 | 0.61% |
| 49 | Cryptic Serpent | 80 | 0.59% |
| 50 | Mental Note | 80 | 0.59% |