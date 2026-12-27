# Step 4 — Metric calculations (shown by hand)

All four metrics are computed from the Step-3 table. Below, both variants. The same arithmetic is what `04_analyze.py` runs for all 146 weeks.


## Variant: main+side  (total copies = 13,514)

### 1) Top 5 %  — share of all copies held by the 5 most-played cards

| # | Card | Copies |
|---|---|---|
| 1 | Hydroblast | 370 |
| 2 | Lórien Revealed | 323 |
| 3 | Counterspell | 284 |
| 4 | Annul | 252 |
| 5 | Pyroblast | 252 |

Sum of top 5 = **1,481** copies → 1,481 / 13,514 = **10.96%**

### 2) Top 25 %  — share of all copies held by the 25 most-played cards

Sum of top 25 = **4,525** copies → 4,525 / 13,514 = **33.48%**

(The 25 cards are rows 1–25 of `window_counts.csv`.)

### 3) Cards to 50%  — how many distinct cards you need (starting from the most-played) to cover half of all copies

Target = 50% of 13,514 = **6,757** copies

Adding cards one by one in rank order, you reach 6,757 after **49 cards** (running total = 6,830).

So **Cards to 50% = 49**.

### 4) Simpson index  — 1 − Σ (share of each card)²

For each card, square its fraction of total copies, sum all of them, subtract from 1:

Σ p² = **0.007734**  →  Simpson = 1 − 0.007734 = **0.992266**

Interpretation: the probability that two randomly drawn card copies are *different* cards. 1.0 = perfectly even; lower = more concentrated.


## Variant: main only  (total copies = 10,294)

### 1) Top 5 %  — share of all copies held by the 5 most-played cards

| # | Card | Copies |
|---|---|---|
| 1 | Lórien Revealed | 323 |
| 2 | Counterspell | 284 |
| 3 | Baleful Strix | 220 |
| 4 | Snuff Out | 202 |
| 5 | Cast Down | 192 |

Sum of top 5 = **1,221** copies → 1,221 / 10,294 = **11.86%**

### 2) Top 25 %  — share of all copies held by the 25 most-played cards

Sum of top 25 = **3,703** copies → 3,703 / 10,294 = **35.97%**

(The 25 cards are rows 1–25 of `window_counts.csv`.)

### 3) Cards to 50%  — how many distinct cards you need (starting from the most-played) to cover half of all copies

Target = 50% of 10,294 = **5,147** copies

Adding cards one by one in rank order, you reach 5,147 after **43 cards** (running total = 5,189).

So **Cards to 50% = 43**.

### 4) Simpson index  — 1 − Σ (share of each card)²

For each card, square its fraction of total copies, sum all of them, subtract from 1:

Σ p² = **0.008744**  →  Simpson = 1 − 0.008744 = **0.991256**

Interpretation: the probability that two randomly drawn card copies are *different* cards. 1.0 = perfectly even; lower = more concentrated.


## Reading the four together

| Metric | This week (main+side) | Low value means… | High value means… |
|---|---|---|---|
| Top 5 % | 10.96% | meta is broad (no card dominates) | 5 cards carry the meta |
| Top 25 % | 33.48% | broad | a tight core of staples |
| Cards to 50% | 49 | few cards make up half the field | many cards needed = deep meta |
| Simpson | 0.9923 | concentrated (long tail of rare cards pushes this up slightly even when concentrated) | very even spread |