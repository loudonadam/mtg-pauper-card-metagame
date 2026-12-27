#!/usr/bin/env py
"""14_cost_dashboard.py — Build a self-contained interactive COST dashboard.

Reads:
  cost_top8.csv             (per-week cost metrics, both variants)
  topN_top8_main.csv        (per-week top-10 cards, mainboard)
  topN_top8_main+side.csv   (per-week top-10 cards, main+side)
  scryfall_costs.json       (CMC + mana cost for top-card badges)

Writes:
  cost_dashboard.html       (single file, no external dependencies)

Usage:
  py 14_cost_dashboard.py
"""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

METRIC_COLS = ["avg_cmc", "median_cmc", "avg_cmc_top25", "median_cmc_top25", "avg_cmc_top50", "median_cmc_top50", "pct_cmc_le2", "pct_cmc_3", "pct_cmc_ge4"]
CURVE_COLS = ["curve_0", "curve_1", "curve_2", "curve_3", "curve_4", "curve_5", "curve_6", "curve_7"]
CONTEXT_COLS = ["n_decks", "total_copies", "unique_cards"]
DEFAULT_ON = ["avg_cmc", "pct_cmc_ge4"]


def read_metrics(path):
    weeks = []
    by_variant = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            v = row["variant"]
            by_variant.setdefault(v, {})
            if row["week"] not in weeks:
                weeks.append(row["week"])
            by_variant[v][row["week"]] = row
    weeks.sort()
    return weeks, by_variant


def read_costs():
    with open(os.path.join(HERE, "scryfall_costs.json"), encoding="utf-8") as f:
        raw = json.load(f)
    return {k: {"cmc": v.get("cmc"), "mana": v.get("mana_cost") or ""} for k, v in raw.items()}


def read_topcards(path, costs):
    out = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            card = row["card"]
            c = costs.get(card, {})
            cmc = c.get("cmc")
            out.setdefault(row["week"], []).append([
                card,
                int(row["copies"]),
                float(row["pct_of_total"]),
                None if cmc is None else float(cmc),
                c.get("mana", ""),
            ])
    return out


# Cost-reducer cards found in the top-8 data (printed CMC, copies 2024-2026 top8
# main+side, assumed reduced CMC, category). All 25 reduce their OWN cast cost
# (verified against oracle text in scryfall_costs.json; the color/category
# "spells you cast cost less" cards include themselves in their own criteria).
# Format: [name, printed_cmc, copies, reduction_text, reduced_cmc, category]
REDUCERS = [
    ["Tolarian Terror", 7.0, 2211, "-1 per instant/sorcery in your graveyard", 1.0, "graveyard"],
    ["Refurbished Familiar", 4.0, 2172, "Affinity for artifacts", 1.0, "affinity"],
    ["Myr Enforcer", 7.0, 1516, "Affinity for artifacts", 1.0, "affinity"],
    ["Cryptic Serpent", 7.0, 1489, "-1 per instant/sorcery in your graveyard", 1.0, "graveyard"],
    ["Thoughtcast", 5.0, 1393, "Affinity for artifacts", 1.0, "affinity"],
    ["Deem Inferior", 4.0, 898, "-1 per card you've drawn this turn", 1.0, "draw"],
    ["Of One Mind", 3.0, 525, "-2 if you control a Human and a non-Human creature", 1.0, "fixed"],
    ["Utrom Monitor", 5.0, 374, "Affinity for artifacts", 1.0, "affinity"],
    ["Sunscape Familiar", 2.0, 258, "Green & blue spells you cast cost {1} less (incl. itself)", 1.0, "color"],
    ["Goblin Anarchomancer", 2.0, 156, "Red & green spells you cast cost {1} less (incl. itself)", 1.0, "color"],
    ["Thornscape Familiar", 2.0, 156, "Red & white spells you cast cost {1} less (incl. itself)", 1.0, "color"],
    ["Frogmite", 4.0, 125, "Affinity for artifacts", 1.0, "affinity"],
    ["Salt Road Packbeast", 6.0, 110, "Affinity for creatures", 1.0, "affinity"],
    ["Search Party Captain", 4.0, 82, "-1 per creature you attacked with this turn", 1.0, "attack"],
    ["Gearseeker Serpent", 7.0, 47, "Affinity for artifacts", 1.0, "affinity"],
    ["Ride's End", 5.0, 45, "-3 if it targets a tapped permanent", 2.0, "fixed"],
    ["Somber Hoverguard", 6.0, 28, "Affinity for artifacts", 1.0, "affinity"],
    ["Spire Golem", 6.0, 16, "Affinity for Islands", 1.0, "affinity"],
    ["Chitin Gravestalker", 6.0, 12, "-1 per artifact/creature card in your graveyard", 1.0, "graveyard"],
    ["Foundry Inspector", 3.0, 11, "Artifact spells you cast cost {1} less (incl. itself)", 2.0, "color"],
    ["Focus the Mind", 5.0, 9, "-2 if you cast another spell this turn", 3.0, "fixed"],
    ["Out of Air", 4.0, 5, "-2 if it targets a creature spell", 2.0, "fixed"],
    ["Temporal Intervention", 3.0, 4, "-2 if a nonland permanent left the battlefield or a spell was warped this turn", 1.0, "fixed"],
    ["Steelfin Whale", 6.0, 3, "Affinity for artifacts", 1.0, "affinity"],
    ["Writhing Necromass", 7.0, 2, "-1 per creature card in your graveyard", 1.0, "graveyard"],
]


def build():
    weeks, by_variant = read_metrics(os.path.join(HERE, "cost_top8.csv"))
    costs = read_costs()
    top_main = read_topcards(os.path.join(HERE, "topN_top8_main.csv"), costs)
    top_ms = read_topcards(os.path.join(HERE, "topN_top8_main+side.csv"), costs)

    data = {
        "weeks": weeks,
        "variants": {},
        "topcards": {"main": top_main, "main+side": top_ms},
        "metricLabels": {
            "avg_cmc": "Avg CMC", "median_cmc": "Median CMC",
            "avg_cmc_top25": "Avg CMC (top 25% cards)", "median_cmc_top25": "Median CMC (top 25% cards)",
            "avg_cmc_top50": "Avg CMC (top 50% cards)", "median_cmc_top50": "Median CMC (top 50% cards)",
            "pct_cmc_le2": "% CMC <= 2", "pct_cmc_3": "% CMC = 3",
            "pct_cmc_ge4": "% CMC >= 4",
        },
        "metricUnit": {
            "avg_cmc": "", "median_cmc": "",
            "avg_cmc_top25": "", "median_cmc_top25": "", "avg_cmc_top50": "", "median_cmc_top50": "",
            "pct_cmc_le2": "%", "pct_cmc_3": "%", "pct_cmc_ge4": "%",
        },
        "curveLabels": ["CMC 0", "CMC 1", "CMC 2", "CMC 3", "CMC 4", "CMC 5", "CMC 6", "CMC 7+"],
        "defaultOn": DEFAULT_ON,
        "reducers": REDUCERS,
    }

    for v, d in by_variant.items():
        metrics = {c: [] for c in METRIC_COLS + CURVE_COLS}
        metrics_r = {c: [] for c in METRIC_COLS + CURVE_COLS}
        context = {c: [] for c in CONTEXT_COLS}
        for w in weeks:
            row = d.get(w)
            for c in METRIC_COLS + CURVE_COLS:
                metrics[c].append(float(row[c]) if row and row.get(c) not in (None, "") else None)
                metrics_r[c].append(float(row[c + "_r"]) if row and row.get(c + "_r") not in (None, "") else None)
            for c in CONTEXT_COLS:
                context[c].append(int(float(row[c])) if row and row.get(c) not in (None, "") else None)
        data["variants"][v] = {"metrics": metrics, "metrics_r": metrics_r, "context": context}

    data["reducedCmc"] = {r[0]: r[4] for r in REDUCERS}

    payload = json.dumps(data, separators=(",", ":"))
    html = HTML_TEMPLATE.replace("__DATA_JSON__", payload)
    out = os.path.join(HERE, "cost_dashboard.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {out} ({len(weeks)} weeks, variants={list(by_variant)})")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Pauper Cost Dashboard</title>
<style>
  :root{
    --bg:#0f1216; --panel:#171c22; --panel2:#1d242d; --line:#2a333d;
    --text:#e8edf2; --muted:#8b98a5; --accent:#4f9dff; --up:#39c07f; --down:#ff5d5d;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);
    font-family:"Segoe UI",system-ui,Arial,sans-serif;font-size:14px}
  .wrap{max-width:1180px;margin:0 auto;padding:18px 20px 60px}
  h1{font-size:22px;margin:6px 0 2px;font-weight:700}
  .sub{color:var(--muted);font-size:13px;margin-bottom:16px}
  .card{background:var(--panel);border:1px solid var(--line);border-radius:12px;
    padding:14px 16px;margin-bottom:16px}
  .row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
  .spacer{flex:1}
  .seg{display:inline-flex;background:var(--panel2);border:1px solid var(--line);
    border-radius:9px;overflow:hidden}
  .seg button{background:transparent;border:0;color:var(--muted);padding:7px 13px;
    cursor:pointer;font-size:13px;font-weight:600}
  .seg button.active{background:var(--accent);color:#fff}
  .btn{background:var(--panel2);border:1px solid var(--line);color:var(--text);
    padding:7px 12px;border-radius:8px;cursor:pointer;font-size:13px}
  .btn:hover{border-color:var(--accent)}
  .lbl{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
  .chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .chip{display:inline-flex;align-items:center;gap:7px;padding:6px 11px;border-radius:20px;
    border:1px solid var(--line);background:var(--panel2);cursor:pointer;user-select:none;
    font-size:13px;font-weight:600;transition:opacity .12s}
  .chip .sw{width:12px;height:12px;border-radius:3px;display:inline-block}
  .chip.off{opacity:.4}
  .chip.off .sw{background:transparent !important;border:2px solid var(--muted)}
  .hint{color:var(--muted);font-size:12px;margin-top:10px}
  .chartbox{position:relative;width:100%}
  svg{display:block;width:100%;height:auto}
  .gridline{stroke:var(--line);stroke-width:1}
  .axis{fill:var(--muted);font-size:11px}
  .series{fill:none;stroke-width:2.2;stroke-linejoin:round;stroke-linecap:round}
  .crosshair{stroke:#ffffff55;stroke-width:1;stroke-dasharray:4 4}
  .selmark{stroke:var(--accent);stroke-width:2}
  .tooltip{position:absolute;pointer-events:none;background:#0b0e12ee;border:1px solid var(--line);
    border-radius:9px;padding:9px 11px;font-size:12.5px;min-width:150px;box-shadow:0 8px 24px #0008;
    display:none;z-index:5}
  .tooltip .wk{font-weight:700;margin-bottom:6px;font-size:13px}
  .tooltip .tr{display:flex;justify-content:space-between;gap:14px}
  .tooltip .tr .n{display:flex;align-items:center;gap:6px;color:var(--muted)}
  .tooltip .tr .sw{width:9px;height:9px;border-radius:2px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
  .stat{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:11px 12px}
  .stat .k{color:var(--muted);font-size:11.5px;margin-bottom:4px}
  .stat .v{font-size:20px;font-weight:700}
  .stat .d{font-size:12px;margin-top:3px}
  .up{color:var(--up)} .down{color:var(--down)} .flat{color:var(--muted)}
  .topcard-hero{display:flex;align-items:center;gap:14px;background:linear-gradient(90deg,#1b2530,#171c22);
    border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:14px}
  .rankbadge{width:44px;height:44px;border-radius:10px;background:var(--accent);color:#fff;
    display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:800;flex:0 0 auto}
  .topcard-hero .name{font-size:19px;font-weight:700}
  .topcard-hero .meta{color:var(--muted);font-size:13px;margin-top:2px}
  table{width:100%;border-collapse:collapse;margin-top:6px}
  th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);font-size:13px}
  th{color:var(--muted);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.04em}
  td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
  .barwrap{background:var(--panel2);border-radius:4px;height:8px;width:120px;overflow:hidden}
  .bar{height:100%;background:var(--accent)}
  .selhead{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}
  .selhead h2{font-size:17px;margin:0}
  .empty{color:var(--muted);font-size:13px;padding:8px 0}
  a{color:var(--accent);text-decoration:none}
  .foot{color:var(--muted);font-size:12px;margin-top:6px}
  .kbd{background:var(--panel2);border:1px solid var(--line);border-radius:5px;padding:1px 6px;font-size:11px}
  .btn.active{background:var(--accent);color:#fff;border-color:var(--accent)}
  .band-hi{fill:#ff9f45;opacity:.16}
  .band-lo{fill:#39c07f;opacity:.16}
  .legend{display:flex;gap:18px;flex-wrap:wrap;margin-top:12px;font-size:12.5px;color:var(--muted);align-items:center}
  .legend .sw{width:14px;height:11px;border-radius:3px;display:inline-block;margin-right:6px;vertical-align:middle}
  .divrow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:14px;padding-top:14px;border-top:1px solid var(--line)}
  .sumlist{display:grid;grid-template-columns:1fr 1fr;gap:16px}
  @media(max-width:680px){.sumlist{grid-template-columns:1fr}}
  .sumlist h3{font-size:13px;margin:0 0 8px;display:flex;align-items:center;gap:8px;font-weight:700}
  .sumitem{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 11px;border:1px solid var(--line);border-radius:8px;margin-bottom:7px;cursor:pointer;background:var(--panel2);font-size:13px;transition:border-color .12s}
  .sumitem:hover{border-color:var(--accent)}
  .sumitem .sc{font-weight:700;font-variant-numeric:tabular-nums}
  .sumitem .dk{color:var(--muted);font-size:12px}
  .dot-hi{width:11px;height:11px;border-radius:3px;background:#ff9f45;display:inline-block}
  .dot-lo{width:11px;height:11px;border-radius:3px;background:#39c07f;display:inline-block}
  .caveat{color:var(--muted);font-size:12.5px;margin-top:8px;line-height:1.55}
  .cmcbadge{display:inline-block;min-width:26px;text-align:center;padding:2px 7px;border-radius:6px;
    background:var(--panel);border:1px solid var(--line);font-weight:700;font-size:12px;font-variant-numeric:tabular-nums}
  .minicurve{display:flex;align-items:flex-end;gap:4px;height:64px;margin-top:14px;padding-top:8px;border-top:1px solid var(--line)}
  .minicurve .col{flex:1;display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end}
  .minicurve .cbar{width:100%;border-radius:3px 3px 0 0;min-height:2px}
  .minicurve .ck{font-size:10.5px;color:var(--muted)}
  .minicurve .cv{font-size:10.5px;font-weight:700;font-variant-numeric:tabular-nums}
  details.reducers{margin-top:14px;border:1px solid var(--line);border-radius:10px;background:var(--panel2);padding:10px 14px}
  details.reducers summary{cursor:pointer;font-weight:700;font-size:13.5px}
  details.reducers .body{margin-top:10px}
  .curvelg{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px;font-size:12.5px;color:var(--muted)}
  .curvelg .sw{width:12px;height:12px;border-radius:3px;display:inline-block;margin-right:5px;vertical-align:middle}
</style>
</head>
<body>
<div class="wrap">
  <h1>Pauper Cost Dashboard</h1>
  <div class="sub">MTGO top-8 finishes &middot; rolling 4-week window &middot; mana costs (Scryfall) with a
    printed-cost baseline and an optional full-reduction model &middot;
    <span id="range"></span> &middot; <a href="EXPLAINER.md">methodology &amp; metric guide</a>
    &middot; <a href="dashboard.html">diversity dashboard</a></div>

  <div class="card">
    <div class="row">
      <div>
        <div class="lbl">Variant</div>
        <div class="seg" id="variantSeg">
          <button data-v="main" class="active">Mainboard</button>
          <button data-v="main+side">Main + Side</button>
        </div>
      </div>
      <div>
        <div class="lbl">Cost model</div>
        <div class="seg" id="costSeg">
          <button data-c="printed" class="active">Printed cost</button>
          <button data-c="reduced">Full reduction</button>
        </div>
      </div>
      <div>
        <div class="lbl">Chart</div>
        <div class="seg" id="modeSeg">
          <button data-m="lines" class="active">Metric lines</button>
          <button data-m="curve">Cost curve</button>
        </div>
      </div>
      <div>
        <div class="lbl">Scale</div>
        <div class="seg" id="scaleSeg">
          <button data-s="norm" class="active">Compare shape</button>
          <button data-s="abs">Absolute</button>
        </div>
      </div>
      <div class="spacer"></div>
      <button class="btn" id="resetZoom">Reset zoom</button>
    </div>
    <div class="chips" id="chips"></div>
    <div class="curvelg" id="curveLegend"></div>
    <div class="hint">Click a point to inspect a week &middot; drag across the chart to zoom &middot;
      <span class="kbd">&larr;</span> <span class="kbd">&rarr;</span> step weeks &middot;
      <span class="kbd">R</span> reset zoom. "Cost curve" shows each week's share of copies at each CMC
      (CMC 0 is mostly non-basic lands). "Compare shape" normalizes each metric to its own range.
      <b>Top 25%/50% cards</b> = rank the window's distinct cards by copy count, keep the top 25% / top 50%
      <i>by card count</i>, then compute the copy-weighted avg / median CMC of that subset.
      <b>Full reduction</b> assumes each of the 25 cost-reducer cards is cast at its cheapest realistic
      cost (see the assumptions table below).</div>
    <div class="chartbox" id="chartbox">
      <svg id="chart" viewBox="0 0 1080 440" preserveAspectRatio="xMidYMid meet"></svg>
      <div class="tooltip" id="tip"></div>
    </div>

    <div class="divrow">
      <span class="lbl">Cost highlight</span>
      <button class="btn active" id="divToggle">On</button>
      <span class="lbl">Bands</span>
      <div class="seg" id="bandSeg">
        <button data-b="5">5%</button>
        <button data-b="10" class="active">10%</button>
        <button data-b="20">20%</button>
      </div>
    </div>
    <div class="legend" id="divLegend"></div>

    <details class="reducers" open>
      <summary>Cost-reducer assumptions (25 cards &mdash; please review &amp; approve)</summary>
      <div class="body">
        <div class="caveat">The <b>Printed cost</b> model uses raw Scryfall mana costs. The <b>Full
          reduction</b> model assumes each of these 25 self-reducing cards is cast at its cheapest
          realistic cost (the condition is met; -X cards floor at CMC 1). All 25 reduce their
          <i>own</i> cast cost &mdash; verified against oracle text, including the color/category
          "spells you cast cost less" cards, which include themselves in their own criteria.
          Together they are ~4.7% of all copies in the window (11,647 / 246,659).</div>
        <table style="margin-top:10px">
          <thead><tr><th>Card</th><th class="num">Printed CMC</th><th class="num">Assumed CMC</th><th class="num">Copies (top8, 2024-26)</th><th>Reduction</th><th>Category</th></tr></thead>
          <tbody id="reducerRows"></tbody>
        </table>
      </div>
    </details>
  </div>

  <div class="card" id="divCard">
    <div class="selhead"><h2>Most &amp; least expensive periods</h2><div class="spacer"></div></div>
    <div class="caveat" id="divNote"></div>
    <div class="sumlist" style="margin-top:12px">
      <div><h3><span class="dot-hi"></span>Most expensive (highest avg CMC)</h3><div id="divHi"></div></div>
      <div><h3><span class="dot-lo"></span>Least expensive (lowest avg CMC)</h3><div id="divLo"></div></div>
    </div>
  </div>

  <div class="card" id="detailCard">
    <div class="selhead">
      <h2 id="dTitle">Select a week on the chart</h2>
      <div class="spacer"></div>
      <button class="btn" id="dPrev">&larr; Prev</button>
      <button class="btn" id="dNext">Next &rarr;</button>
    </div>
    <div id="detailBody"><div class="empty">Click any point on the chart (or use Prev / Next) to see that
      week's cost stats, week-over-week change, and top cards.</div></div>
  </div>

  <div class="foot">
    Source: Magic Online event results via MTGGoldfish index &rarr; MTGO embedded JSON &rarr; SQLite.
    Costs: Scryfall oracle cards (bulk file), 1,227/1,227 cards resolved. Basic lands excluded;
    non-basic lands included at CMC 0 (consistent with the diversity dashboard).
    <a href="walkthrough_2026-10-19.md">Raw-data walkthrough (Oct 2026)</a>.
    Full method in <a href="EXPLAINER.md">EXPLAINER.md</a>.
  </div>
</div>

<script id="data" type="application/json">__DATA_JSON__</script>
<script>
(function(){
  "use strict";
  var DATA = JSON.parse(document.getElementById('data').textContent);
  var WEEKS = DATA.weeks;
  var N = WEEKS.length;
  var METRICS = Object.keys(DATA.metricLabels);
  var CURVE = DATA.curveLabels;
  var COLORS = {
    avg_cmc:"#4f9dff", median_cmc:"#39c07f",
    avg_cmc_top25:"#b98cff", median_cmc_top25:"#ff9f45",
    avg_cmc_top50:"#e5639a", median_cmc_top50:"#2fbfa0",
    pct_cmc_le2:"#4fd0e0", pct_cmc_3:"#e0b040", pct_cmc_ge4:"#ff5d5d"
  };
  var CURVE_COLORS = ["#39c07f","#5fd08a","#4fd0e0","#4f9dff","#b98cff","#e0b040","#ff9f45","#ff5d5d"];
  var state = {
    variant:"main", mode:"lines", scale:"norm", costMode:"printed",
    on: DATA.defaultOn.slice(),
    x0:0, x1:N-1,
    hover:null, sel:null,
    divOn:true, bandPct:10
  };
  if (state.sel === null) state.sel = N-1;

  var svg = document.getElementById('chart');
  var tip = document.getElementById('tip');
  var box = document.getElementById('chartbox');
  var VW=1080, VH=440, M={l:56,r:18,t:20,b:40};
  var plotW = VW-M.l-M.r, plotH = VH-M.t-M.b;

  function fmt(v, unit){
    if (v===null||v===undefined||isNaN(v)) return "\u2013";
    if (unit==="%") return v.toFixed(1)+"%";
    if (Math.abs(v)>=100) return Math.round(v).toLocaleString();
    return (Math.round(v*100)/100).toString();
  }
  function mset(){ return DATA.variants[state.variant][state.costMode==="reduced"?"metrics_r":"metrics"]; }
  function seriesVals(metric){ return mset()[metric]; }
  function ctx(){ return DATA.variants[state.variant].context; }
  function cmcOf(name, printed){
    if(state.costMode==="reduced" && DATA.reducedCmc[name]!==undefined) return DATA.reducedCmc[name];
    return printed;
  }
  function costArr(){ return seriesVals("avg_cmc"); }
  function costBands(){
    var a=costArr().filter(function(v){return v!==null;});
    a=a.slice().sort(function(x,y){return x-y;});
    function thr(q){ return a[Math.min(a.length-1, Math.floor(q*a.length))]; }
    var hiT=thr(1-state.bandPct/100), loT=thr(state.bandPct/100);
    var hi=[], lo=[];
    for(var i=0;i<N;i++){ var v=costArr()[i]; if(v===null)continue;
      if(v>=hiT) hi.push(i); if(v<=loT) lo.push(i); }
    return {hi:hi, lo:lo, hiT:hiT, loT:loT};
  }

  function xPos(i){
    var span = state.x1-state.x0 || 1;
    return M.l + ((i-state.x0)/span)*plotW;
  }
  function idxFromX(px){
    var t = (px-M.l)/plotW;
    var i = Math.round(state.x0 + t*(state.x1-state.x0));
    return Math.max(state.x0, Math.min(state.x1, i));
  }

  function render(){
    var parts = [];
    if(state.divOn){
      var bands=costBands();
      var sp=plotW/((state.x1-state.x0)||1);
      function bandRects(idxs, cls){
        idxs=idxs.filter(function(i){return i>=state.x0-1 && i<=state.x1+1;}).sort(function(a,b){return a-b;});
        var runs=[]; var s=null,p=null;
        idxs.forEach(function(i){ if(s===null){s=i;p=i;} else if(i===p+1){p=i;} else {runs.push([s,p]); s=i; p=i;} });
        if(s!==null) runs.push([s,p]);
        return runs.map(function(r){
          var x0=Math.max(M.l, xPos(r[0])-sp/2);
          var x1=Math.min(VW-M.r, xPos(r[1])+sp/2);
          return '<rect class="'+cls+'" x="'+x0.toFixed(1)+'" y="'+M.t+'" width="'+(x1-x0).toFixed(1)+'" height="'+plotH+'"/>';
        }).join('');
      }
      parts.push(bandRects(bands.hi,'band-hi'));
      parts.push(bandRects(bands.lo,'band-lo'));
    }
    if(state.mode==="curve"){
      renderCurve(parts);
    } else {
      renderLines(parts);
    }
    // selection marker
    if(state.sel!==null && state.sel>=state.x0 && state.sel<=state.x1){
      var sx=xPos(state.sel);
      parts.push('<line class="selmark" x1="'+sx+'" y1="'+M.t+'" x2="'+sx+'" y2="'+(M.t+plotH)+'"/>');
    }
    if(state.hover!==null && state.hover>=state.x0 && state.hover<=state.x1){
      var hx=xPos(state.hover);
      parts.push('<line class="crosshair" x1="'+hx+'" y1="'+M.t+'" x2="'+hx+'" y2="'+(M.t+plotH)+'"/>');
    }
    svg.innerHTML = parts.join('');
  }

  function renderLines(parts){
    var visible = METRICS.filter(function(m){return state.on.indexOf(m)>=0;});
    var yMin=Infinity,yMax=-Infinity, perScale={};
    if (state.scale==="abs"){
      visible.forEach(function(m){ seriesVals(m).forEach(function(v){
        if(v!==null){ if(v<yMin)yMin=v; if(v>yMax)yMax=v; } }); });
    } else {
      visible.forEach(function(m){ var a=seriesVals(m); var lo=Infinity,hi=-Infinity;
        a.forEach(function(v){ if(v!==null){ if(v<lo)lo=v; if(v>hi)hi=v; } });
        if(hi-lo<1e-9){hi=lo+1;} perScale[m]={lo:lo,hi:hi};
      });
      if(!visible.length){yMin=0;yMax=1;}
    }
    function yPos(m,v){
      if(v===null) return null;
      var t;
      if(state.scale==="abs"){ t=(v-yMin)/(yMax-yMin||1); }
      else { var s=perScale[m]; t=(v-s.lo)/(s.hi-s.lo||1); }
      return M.t + (1-t)*plotH;
    }
    var ticks=5;
    for(var k=0;k<=ticks;k++){
      var yy=M.t+(k/ticks)*plotH;
      parts.push('<line class="gridline" x1="'+M.l+'" y1="'+yy+'" x2="'+(VW-M.r)+'" y2="'+yy+'"/>');
      var lab;
      if(state.scale==="abs"){ var val=yMax-(k/ticks)*(yMax-yMin); lab=fmt(val,""); }
      else { lab=Math.round(100-(k/ticks)*100)+"%"; }
      parts.push('<text class="axis" x="'+(M.l-8)+'" y="'+(yy+4)+'" text-anchor="end">'+lab+'</text>');
    }
    xticks(parts);
    visible.forEach(function(m){
      var pts=[];
      for(var i=state.x0;i<=state.x1;i++){ var v=seriesVals(m)[i]; if(v!==null) pts.push(xPos(i).toFixed(1)+","+(yPos(m,v)).toFixed(1)); }
      if(pts.length>1) parts.push('<polyline class="series" stroke="'+COLORS[m]+'" points="'+pts.join(' ')+'"/>');
    });
    if(state.sel!==null && state.sel>=state.x0 && state.sel<=state.x1){
      visible.forEach(function(m){ var v=seriesVals(m)[state.sel]; if(v!==null){
        parts.push('<circle cx="'+xPos(state.sel)+'" cy="'+yPos(m,v)+'" r="4.5" fill="'+COLORS[m]+'" stroke="#0f1216" stroke-width="1.5"/>'); } });
    }
    if(state.hover!==null && state.hover>=state.x0 && state.hover<=state.x1){
      visible.forEach(function(m){ var v=seriesVals(m)[state.hover]; if(v!==null){
        parts.push('<circle cx="'+xPos(state.hover)+'" cy="'+yPos(m,v)+'" r="3.5" fill="#fff" stroke="'+COLORS[m]+'" stroke-width="2"/>'); } });
    }
  }

  function renderCurve(parts){
    // stacked area: share of copies at each CMC (sums to 100)
    var keys=["curve_0","curve_1","curve_2","curve_3","curve_4","curve_5","curve_6","curve_7"];
    var i0=state.x0, i1=state.x1;
    var base=new Array(i1-i0+1).fill(0);
    for(var b=0;b<keys.length;b++){
      var lower=base.slice();
      var upper=[];
      for(var i=i0;i<=i1;i++){
        var v=seriesVals(keys[b])[i];
        if(v===null) v=0;
        upper.push(lower[i-i0]+v);
      }
      function y(v){ return M.t + (1-v/100)*plotH; }
      var ptsF=[], ptsB=[];
      for(var i2=i0;i2<=i1;i2++){ ptsF.push(xPos(i2).toFixed(1)+","+y(upper[i2-i0]).toFixed(1)); }
      for(var i3=i1;i3>=i0;i3--){ ptsB.push(xPos(i3).toFixed(1)+","+y(lower[i3-i0]).toFixed(1)); }
      parts.push('<polygon points="'+ptsF.concat(ptsB).join(' ')+'" fill="'+CURVE_COLORS[b]+'" opacity="0.82"/>');
      base=upper;
    }
    for(var k=0;k<=4;k++){
      var val=100-(k/4)*100, yy=M.t+(k/4)*plotH;
      parts.push('<line class="gridline" x1="'+M.l+'" y1="'+yy+'" x2="'+(VW-M.r)+'" y2="'+yy+'"/>');
      parts.push('<text class="axis" x="'+(M.l-8)+'" y="'+(yy+4)+'" text-anchor="end">'+Math.round(val)+'%</text>');
    }
    xticks(parts);
  }

  function xticks(parts){
    var span=state.x1-state.x0;
    var xt=Math.min(8, span+1);
    for(var j=0;j<xt;j++){
      var idx=state.x0+Math.round(j*(span/(xt-1||1)));
      var xx=xPos(idx);
      parts.push('<line class="gridline" x1="'+xx+'" y1="'+(M.t+plotH)+'" x2="'+xx+'" y2="'+(M.t+plotH+5)+'"/>');
      parts.push('<text class="axis" x="'+xx+'" y="'+(M.t+plotH+18)+'" text-anchor="middle">'+WEEKS[idx].slice(0,7)+'</text>');
    }
  }

  function buildChips(){
    var c=document.getElementById('chips'); c.innerHTML="";
    METRICS.forEach(function(m){
      var el=document.createElement('div');
      el.className="chip"+(state.on.indexOf(m)>=0?"":" off");
      el.innerHTML='<span class="sw" style="background:'+COLORS[m]+'"></span>'+DATA.metricLabels[m];
      el.onclick=function(){
        var ix=state.on.indexOf(m);
        if(ix>=0) state.on.splice(ix,1); else state.on.push(m);
        el.className="chip"+(state.on.indexOf(m)>=0?"":" off");
        render();
      };
      c.appendChild(el);
    });
  }
  function buildCurveLegend(){
    var el=document.getElementById('curveLegend');
    if(state.mode!=="curve"){ el.style.display="none"; return; }
    el.style.display="flex";
    el.innerHTML=CURVE.map(function(l,i){
      return '<span><span class="sw" style="background:'+CURVE_COLORS[i]+'"></span>'+l+'</span>';
    }).join('');
  }

  function buildDivLegend(){
    var el=document.getElementById('divLegend');
    if(!state.divOn){ el.innerHTML=""; return; }
    var bands=costBands();
    el.innerHTML='<span><span class="sw" style="background:#ff9f45;opacity:.55"></span>Most expensive (avg CMC &ge; '+bands.hiT.toFixed(2)+')</span>'+
      '<span><span class="sw" style="background:#39c07f;opacity:.55"></span>Least expensive (avg CMC &le; '+bands.loT.toFixed(2)+')</span>'+
      '<span>Based on the copy-weighted average CMC for the selected variant</span>';
  }
  function buildDivSummary(){
    var a=costArr();
    var order=a.map(function(s,i){return [i,s];}).filter(function(x){return x[1]!==null;});
    var hi=order.slice().sort(function(x,y){return y[1]-x[1];}).slice(0,5);
    var lo=order.slice().sort(function(x,y){return x[1]-y[1];}).slice(0,5);
    var dk=ctx().n_decks;
    function item(i,s){
      return '<div class="sumitem" data-i="'+i+'"><span>'+WEEKS[i]+' <span class="dk">(~'+(dk[i]==null?"?":dk[i])+' decks)</span></span><span class="sc">'+s.toFixed(2)+'</span></div>';
    }
    document.getElementById('divHi').innerHTML=hi.map(function(x){return item(x[0],x[1]);}).join('');
    document.getElementById('divLo').innerHTML=lo.map(function(x){return item(x[0],x[1]);}).join('');
    Array.prototype.forEach.call(document.querySelectorAll('.sumitem'),function(el){
      el.onclick=function(){ selectWeek(parseInt(el.dataset.i,10)); };
    });
  }
  function buildDivNote(){
    document.getElementById('divNote').innerHTML=
      'Highlighted weeks are the top/bottom '+state.bandPct+'% by <b>average CMC</b> (copy-weighted) for the selected variant. '+
      '<b>Caveat:</b> low-activity weeks (few decks) can look more extreme &mdash; check the deck count next to each period.';
  }

  function delta(cur,prev){
    if(cur===null||prev===null||isNaN(cur)||isNaN(prev)) return {cls:"flat",txt:""};
    var diff=cur-prev; if(Math.abs(diff)<1e-9) return {cls:"flat",txt:"\u2014"};
    var up=diff>0; return {cls:up?"up":"down", txt:(up?"\u25b2 ":"\u25bc ")+fmt(Math.abs(diff),"")};
  }

  function minicurveHtml(curve){
    var maxv=Math.max.apply(null,curve.concat([1]));
    return '<div class="minicurve">'+curve.map(function(v,i){
      var h=Math.round(v/maxv*52);
      return '<div class="col"><span class="cv">'+(v? v.toFixed(1):'')+'</span>'+
        '<div class="cbar" style="height:'+Math.max(2,h)+'px;background:'+CURVE_COLORS[i]+'"></div>'+
        '<span class="ck">'+CURVE[i].replace('CMC ','')+'</span></div>';
    }).join('')+'</div>';
  }

  function renderDetail(){
    var i=state.sel; if(i===null) return;
    var w=WEEKS[i];
    document.getElementById('dTitle').textContent="Week of "+w;
    var body=document.getElementById('detailBody');
    var c=ctx();
    var prev=i>0?i-1:null;
    var top=DATA.topcards[state.variant][w]||[];
    var heroHtml="";
    if(top.length){
      var t0=top[0];
      var t0cmc=cmcOf(t0[0],t0[3]);
      var t0badge=(t0cmc!==null&&t0cmc!==undefined)?' <span class="cmcbadge">CMC '+t0cmc+'</span>':'';
      if(state.costMode==="reduced" && t0[3]!==null && t0cmc!==t0[3]) t0badge=' <span class="cmcbadge">CMC '+t0cmc+' (printed '+t0[3]+')</span>';
      heroHtml='<div class="topcard-hero"><div class="rankbadge">1</div><div>'+
        '<div class="name">'+t0[0]+t0badge+'</div>'+
        '<div class="meta">'+t0[1]+' copies &middot; '+t0[2].toFixed(2)+'% of all copies this window'+(t0[4]?' &middot; '+t0[4]:'')+'</div></div></div>';
    }
    var ctxStats=[
      ["Decks (top8)",c.n_decks[i],""],["Total copies",c.total_copies[i],""],["Unique cards",c.unique_cards[i],null]
    ];
    var grid='<div class="grid">';
    ctxStats.forEach(function(s){ grid+='<div class="stat"><div class="k">'+s[0]+'</div><div class="v">'+(s[1]==null?"\u2013":s[1].toLocaleString())+'</div></div>'; });
    var avgv=seriesVals("avg_cmc")[i];
    var above=costArr().filter(function(s){return s!==null && s>avgv;}).length;
    var rank=above+1;
    var dcol=(rank<=Math.max(2,Math.round(N*0.1)))?"var(--down)":(rank>=N-Math.round(N*0.1)?"var(--up)":"var(--muted)");
    grid+='<div class="stat" style="border-color:'+dcol+'"><div class="k">Avg CMC (cost score, '+state.costMode+' cost model)</div>'+
      '<div class="v" style="color:'+dcol+'">'+fmt(avgv,"")+'</div>'+
      '<div class="d flat">rank #'+rank+' of '+N+' (higher = slower meta)</div></div>';
    METRICS.forEach(function(mk){
      var cur=seriesVals(mk)[i]; var pv=prev!==null?seriesVals(mk)[prev]:null;
      var d=delta(cur,pv);
      grid+='<div class="stat"><div class="k">'+DATA.metricLabels[mk]+'</div>'+
        '<div class="v">'+fmt(cur,DATA.metricUnit[mk])+'</div>'+
        (prev!==null?'<div class="d '+d.cls+'">'+d.txt+' vs prev wk</div>':'')+'</div>';
    });
    grid+='</div>';
    var curve=["curve_0","curve_1","curve_2","curve_3","curve_4","curve_5","curve_6","curve_7"].map(function(k){return seriesVals(k)[i];});
    var tbl="";
    if(top.length){
      var maxc=top[0][1];
      tbl='<div style="margin-top:16px"><div class="lbl">Top 10 cards this window ('+state.variant+')</div><table><thead><tr>'+
        '<th>#</th><th>Card</th><th class="num">CMC</th><th class="num">Copies</th><th class="num">% of total</th><th style="width:140px"></th></tr></thead><tbody>';
      top.forEach(function(r,k){
        var rc=cmcOf(r[0],r[3]);
        var cmcTxt=(rc===null||rc===undefined)?"\u2013":rc;
        if(state.costMode==="reduced" && r[3]!==null && rc!==r[3]) cmcTxt=rc+' (p.'+r[3]+')';
        tbl+='<tr><td>'+(k+1)+'</td><td>'+r[0]+'</td><td class="num">'+cmcTxt+'</td><td class="num">'+r[1]+'</td><td class="num">'+r[2].toFixed(2)+'%</td>'+
          '<td><div class="barwrap"><div class="bar" style="width:'+Math.round(r[1]/maxc*100)+'%"></div></div></td></tr>';
      });
      tbl+='</tbody></table></div>';
    }
    body.innerHTML=heroHtml+grid+minicurveHtml(curve)+tbl;
  }

  function svgPoint(e){
    var r=svg.getBoundingClientRect();
    return (e.clientX-r.left)/r.width*VW;
  }
  var drag=null;
  svg.addEventListener('mousemove',function(e){
    var x=svgPoint(e);
    if(drag){ drag.cur=x; }
    var i=idxFromX(x);
    if(state.hover!==i){ state.hover=i; render(); }
    showTip(e,i);
  });
  svg.addEventListener('mouseleave',function(){ state.hover=null; tip.style.display="none"; render(); });
  svg.addEventListener('mousedown',function(e){ drag={start:svgPoint(e),cur:svgPoint(e)}; });
  window.addEventListener('mouseup',function(e){
    if(!drag) return;
    var a=Math.min(drag.start,drag.cur), b=Math.max(drag.start,drag.cur);
    var moved=b-a;
    drag=null;
    if(moved<6){
      var i=idxFromX(svgPoint(e)); selectWeek(i);
    } else {
      var i0=idxFromX(a), i1=idxFromX(b);
      if(i1-i0>=1){ state.x0=Math.min(i0,i1); state.x1=Math.max(i0,i1); render(); }
    }
  });
  function showTip(e,i){
    if(state.mode==="curve"){
      var keys=["curve_0","curve_1","curve_2","curve_3","curve_4","curve_5","curve_6","curve_7"];
      var html='<div class="wk">'+WEEKS[i]+' &middot; '+state.costMode+' cost</div>';
      keys.forEach(function(k,b){
        var v=seriesVals(k)[i]; if(v===null||v<0.05) return;
        html+='<div class="tr"><span class="n"><span class="sw" style="background:'+CURVE_COLORS[b]+'"></span>'+CURVE[b]+'</span><b>'+v.toFixed(1)+'%</b></div>';
      });
      tip.innerHTML=html;
    } else {
      var vis=METRICS.filter(function(mk){return state.on.indexOf(mk)>=0;});
      if(!vis.length){tip.style.display="none";return;}
      var html2='<div class="wk">'+WEEKS[i]+' &middot; '+state.costMode+' cost</div>';
      vis.forEach(function(mk){
        var v=seriesVals(mk)[i];
        html2+='<div class="tr"><span class="n"><span class="sw" style="background:'+COLORS[mk]+'"></span>'+DATA.metricLabels[mk]+'</span><b>'+fmt(v,DATA.metricUnit[mk])+'</b></div>';
      });
      tip.innerHTML=html2;
    }
    tip.style.display="block";
    var br=box.getBoundingClientRect();
    var x=e.clientX-br.left, y=e.clientY-br.top;
    var tw=tip.offsetWidth, th=tip.offsetHeight;
    var px=x+16; if(px+tw>br.width) px=x-tw-16;
    var py=y-th/2; if(py<0)py=6; if(py+th>br.height)py=br.height-th-6;
    tip.style.left=px+"px"; tip.style.top=py+"px";
  }
  function selectWeek(i){ state.sel=i; render(); renderDetail(); }

  function refreshAll(){ render(); renderDetail(); buildDivLegend(); buildDivSummary(); buildDivNote(); }
  document.getElementById('variantSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.variant=b.dataset.v;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    refreshAll();
  });
  document.getElementById('modeSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.mode=b.dataset.m;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    buildCurveLegend(); render();
  });
  document.getElementById('scaleSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.scale=b.dataset.s;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    render();
  });
  document.getElementById('costSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.costMode=b.dataset.c;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    refreshAll();
  });
  document.getElementById('divToggle').onclick=function(){
    state.divOn=!state.divOn;
    this.classList.toggle('active',state.divOn);
    this.textContent=state.divOn?"On":"Off";
    render(); buildDivLegend();
  };
  document.getElementById('bandSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.bandPct=parseInt(b.dataset.b,10);
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    render(); buildDivLegend(); buildDivNote();
  });
  document.getElementById('resetZoom').onclick=function(){ state.x0=0; state.x1=N-1; render(); };
  document.getElementById('dPrev').onclick=function(){ selectWeek(Math.max(0,state.sel-1)); };
  document.getElementById('dNext').onclick=function(){ selectWeek(Math.min(N-1,state.sel+1)); };
  window.addEventListener('keydown',function(e){
    if(e.key==='ArrowLeft'){ selectWeek(Math.max(0,state.sel-1)); }
    else if(e.key==='ArrowRight'){ selectWeek(Math.min(N-1,state.sel+1)); }
    else if(e.key==='r'||e.key==='R'){ state.x0=0; state.x1=N-1; render(); }
  });

  // reducer table
  var CAT_LABEL={affinity:"Affinity",graveyard:"Graveyard",draw:"Draw scaling",attack:"Attack scaling",color:"Color/category",fixed:"Fixed conditional"};
  document.getElementById('reducerRows').innerHTML=DATA.reducers.map(function(r){
    return '<tr><td>'+r[0]+'</td><td class="num">'+r[1]+'</td><td class="num"><b>'+r[4]+'</b></td><td class="num">'+r[2].toLocaleString()+'</td><td>'+r[3]+'</td><td>'+CAT_LABEL[r[5]]+'</td></tr>';
  }).join('');

  document.getElementById('range').textContent=WEEKS[0]+" \u2192 "+WEEKS[N-1];
  buildChips();
  buildCurveLegend();
  buildDivLegend();
  buildDivSummary();
  buildDivNote();
  render();
  renderDetail();
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    build()
