#!/usr/bin/env py
"""16_price_dashboard.py — Build a self-contained interactive PRICE (USD) dashboard.

Reads:
  price_top8.csv             (per-week USD metrics, both variants + CPI-U index)
  price_topcards_main.csv    (per-week top-10 cards by total spend, mainboard)
  price_topcards_ms.csv      (per-week top-10 cards by total spend, main+side)

Writes:
  price_dashboard.html       (single file, no external dependencies)

Usage:
  py 16_price_dashboard.py

Notes
-----
- Prices come from a SINGLE Card Kingdom v2 snapshot (2026-09-09). Card Kingdom
  exposes no reliable long price-history API, so week-to-week deck-cost differences
  reflect meta composition change, NOT price movement over time. Disclosed on-page.
- The CPI-U line is a real BLS series (all items, US city average, not seasonally
  adjusted, 1982-84=100), indexed to Jan 2024 = 100. In "Absolute" scale it is
  plotted on its own right-hand axis; in "Compare shape" scale every line is
  normalized to its own range so the deck-cost trend can be read against inflation.
"""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# price_top8.csv columns per variant.
# BY-CARD metrics are PRIMARY (directive #5, 2026-11-30): rank the window's cards
# by copy count, keep the top 25%/50% by card count, copy-weighted avg/median
# price of that subset. BY-DECK metrics (avg_deck/median_deck) remain available
# as an alternative view via the metric chips.
VARIANT_COLS = {
    "main": {
        "avg_price_top25": "main_avg_price_top25",
        "median_price_top25": "main_median_price_top25",
        "avg_price_top50": "main_avg_price_top50",
        "median_price_top50": "main_median_price_top50",
        "avg_deck": "main_avg_deck", "median_deck": "main_median_deck",
        "avg_card": "main_avg_card", "priced_pct": "main_priced_pct",
        "top5_spend_pct": "main_top5_spend_pct",
    },
    "main+side": {
        "avg_price_top25": "ms_avg_price_top25",
        "median_price_top25": "ms_median_price_top25",
        "avg_price_top50": "ms_avg_price_top50",
        "median_price_top50": "ms_median_price_top50",
        "avg_deck": "ms_avg_deck", "median_deck": "ms_median_deck",
        "avg_card": "ms_avg_card", "priced_pct": "ms_priced_pct",
        "top5_spend_pct": "ms_top5_spend_pct",
    },
}
METRIC_COLS = ["avg_price_top25", "median_price_top25", "avg_price_top50",
               "median_price_top50", "avg_card", "avg_deck", "median_deck",
               "top5_spend_pct"]
PRIMARY_METRIC = "avg_price_top25"  # drives band highlighting, summary, rank
DEFAULT_ON = ["avg_price_top25", "avg_price_top50", "avg_card"]
SNAPSHOT_DATE = "2026-09-09"

# Unpriced mainboard cards (name, copies) — from the 15_price_metrics.py run.
# These resolve to no Card Kingdom price and count as $0 (slight understatement;
# together ~292 copies, well under 0.2% of all copies in the window).
UNPRICED = [
    ["Twinned Vision", 163],
    ["Darval, Whose Web Protects", 50],
    ["Wonderweave Aerialist", 38],
    ["Skittering Kitten", 25],
    ["Wekhdu, Midnight Hunter", 6],
    ["Goblin, Name Sticker", 4],
    ["Leyline Weaver", 2],
    ["Blessed Ghoul", 2],
    ["Spore Cloud", 1],
    ["Photosynthetic Physician", 1],
]


def read_price():
    by_week = {}
    with open(os.path.join(HERE, "price_top8.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            by_week[row["week"]] = row
    weeks = sorted(by_week.keys())
    data = {
        "weeks": weeks,
        "n_decks": [int(by_week[w]["n_decks"]) for w in weeks],
        "cpi": [float(by_week[w]["cpi_index"]) for w in weeks],
        "variants": {},
    }
    for v in ["main", "main+side"]:
        data["variants"][v] = {
            m: [_num(by_week[w][VARIANT_COLS[v][m]]) for w in weeks]
            for m in METRIC_COLS + ["priced_pct"]
        }
    return data


def _num(s):
    """CSV cell -> float, empty/None cell -> null (JS null)."""
    if s is None or s == "":
        return None
    return float(s)


def read_topcards(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out.setdefault(row["week"], []).append([
                row["card"],
                int(row["copies"]),
                float(row["unit_price"]),
                float(row["spend"]),
            ])
    return out


def build():
    data = read_price()
    data["topcards"] = {
        "main": read_topcards(os.path.join(HERE, "price_topcards_main.csv")),
        "main+side": read_topcards(os.path.join(HERE, "price_topcards_ms.csv")),
    }
    data["metricLabels"] = {
        "avg_price_top25": "Avg price \u00b7 top 25% cards",
        "median_price_top25": "Median price \u00b7 top 25% cards",
        "avg_price_top50": "Avg price \u00b7 top 50% cards",
        "median_price_top50": "Median price \u00b7 top 50% cards",
        "avg_card": "Avg price / card (all cards)",
        "avg_deck": "Avg deck cost (alt view)",
        "median_deck": "Median deck cost (alt view)",
        "top5_spend_pct": "Top-5 spend share (% of total $)",
    }
    data["metricUnit"] = {m: ("%" if m == "top5_spend_pct" else "$") for m in METRIC_COLS}
    data["primaryMetric"] = PRIMARY_METRIC
    data["defaultOn"] = DEFAULT_ON
    data["snapshotDate"] = SNAPSHOT_DATE
    data["unpriced"] = UNPRICED

    payload = json.dumps(data, separators=(",", ":"))
    html = HTML_TEMPLATE.replace("__DATA_JSON__", payload)
    out = os.path.join(HERE, "price_dashboard.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {out} ({len(data['weeks'])} weeks, variants={list(data['variants'])})")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Pauper Price Dashboard</title>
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
  .btn.active{background:var(--accent);color:#fff;border-color:var(--accent)}
  .lbl{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
  .chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px;align-items:center}
  .chip{display:inline-flex;align-items:center;gap:7px;padding:6px 11px;border-radius:20px;
    border:1px solid var(--line);background:var(--panel2);cursor:pointer;user-select:none;
    font-size:13px;font-weight:600;transition:opacity .12s}
  .chip .sw{width:12px;height:12px;border-radius:3px;display:inline-block}
  .chip.off{opacity:.4}
  .chip.off .sw{background:transparent !important;border:2px solid var(--muted)}
  .hint{color:var(--muted);font-size:12px;margin-top:10px;line-height:1.55}
  .chartbox{position:relative;width:100%}
  svg{display:block;width:100%;height:auto}
  .gridline{stroke:var(--line);stroke-width:1}
  .axis{fill:var(--muted);font-size:11px}
  .axis-r{fill:#ff9f45}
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
  .foot{color:var(--muted);font-size:12px;margin-top:6px;line-height:1.55}
  .kbd{background:var(--panel2);border:1px solid var(--line);border-radius:5px;padding:1px 6px;font-size:11px}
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
  .caveat b{color:var(--text)}
  .caveatbox{background:#241d12;border:1px solid #6b5320;border-radius:12px;padding:14px 16px;margin-bottom:16px}
  .caveatbox h2{font-size:15px;margin:0 0 8px;color:#ffcf7a}
  .caveatbox ul{margin:8px 0 0;padding-left:18px;color:var(--muted);font-size:12.5px;line-height:1.6}
  .caveatbox li{margin-bottom:4px}
  .caveatbox b{color:var(--text)}
  .pricebadge{display:inline-block;min-width:64px;text-align:center;padding:2px 8px;border-radius:6px;
    background:var(--panel);border:1px solid var(--line);font-weight:700;font-size:12px;font-variant-numeric:tabular-nums}
</style>
</head>
<body>
<div class="wrap">
  <h1>Pauper Price Dashboard</h1>
  <div class="sub">MTGO top-8 finishes &middot; rolling 4-week window &middot; USD cost of the meta
    (<b>primary: by card</b> &middot; alternative: by deck) &middot; Card Kingdom snapshot <span id="snapDate"></span>
    &middot; <span id="range"></span>
    &middot; <a href="EXPLAINER.md">methodology &amp; metric guide</a>
    &middot; <a href="dashboard.html">diversity</a> &middot; <a href="cost_dashboard.html">cost (CMC)</a></div>

  <div class="caveatbox">
    <h2>&#9888; Read this first &mdash; what this chart does and does not show</h2>
    <ul>
      <li><b>One snapshot, not a price history.</b> Prices are a single Card Kingdom list dated
        <b><span id="snapDate2"></span></b>. Card Kingdom has no reliable long price-history API, so the
        week-to-week movement you see reflects <b>which cards the meta plays changing</b> &mdash; it is
        <b>not</b> the same cards getting more/less expensive over time.</li>
      <li><b>Primary metric is by card, not by deck.</b> The default lines show the <b>average / median
        price of the top-25% (and top-50%) most-played cards</b> in each 4-week window &mdash; i.e. what the
        core of the meta costs per card. The <b>by-deck</b> lines (avg / median total deck cost) are kept as
        an alternative view &mdash; turn them on with the metric chips below.</li>
      <li><b>The CPI-U line is the real time-based inflation comparison.</b> It is a genuine BLS
        Consumer Price Index (all items, US city average, 1982&ndash;84 = 100), indexed so Jan 2024 = 100.
        Use "Compare shape" to read the cost trend against it on the same scale.</li>
      <li><b>A few obscure cards have no price</b> and count as $0 (a tiny understatement; &lt;0.2% of
        copies). Full list is in the detail view below.</li>
      <li>CPI notes: Oct 2025 value interpolated (not published in the source table); Nov/Dec 2026 held at
        the latest released value (Oct 2026).</li>
    </ul>
  </div>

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
        <div class="lbl">Scale</div>
        <div class="seg" id="scaleSeg">
          <button data-s="abs" class="active">Absolute ($)</button>
          <button data-s="norm">Compare shape</button>
        </div>
      </div>
      <div>
        <div class="lbl">Inflation line</div>
        <button class="btn active" id="cpiToggle">CPI-U: On</button>
      </div>
      <div class="spacer"></div>
      <button class="btn" id="resetZoom">Reset zoom</button>
    </div>
    <div class="chips" id="chips"></div>
    <div class="hint">Click a point to inspect a week &middot; drag across the chart to zoom &middot;
      <span class="kbd">&larr;</span> <span class="kbd">&rarr;</span> step weeks &middot;
      <span class="kbd">R</span> reset zoom. In <b>Absolute</b> scale, the $ cost lines are on the left
      ($ axis), the CPI-U index on the right (orange axis), and percent metrics like <b>Top-5 spend
      share</b> on their own 0&ndash;100% axis (red). In <b>Compare shape</b>, every line is
      normalized to its own range so you can read whether the meta is drifting up <i>faster or slower
      than</i> inflation.</div>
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
  </div>

  <div class="card" id="divCard">
    <div class="selhead"><h2>Most &amp; least expensive periods</h2><div class="spacer"></div></div>
    <div class="caveat" id="divNote"></div>
    <div class="sumlist" style="margin-top:12px">
      <div><h3><span class="dot-hi"></span>Most expensive (highest avg deck cost)</h3><div id="divHi"></div></div>
      <div><h3><span class="dot-lo"></span>Least expensive (lowest avg deck cost)</h3><div id="divLo"></div></div>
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
      week's cost stats (by card and by deck), week-over-week change, and the top-10 cards by total spend.</div></div>
  </div>

  <div class="foot">
    Source: Magic Online event results via MTGGoldfish index &rarr; MTGO embedded JSON &rarr; SQLite.
    Prices: Card Kingdom v2 pricelist snapshot (<span id="snapDate3"></span>) &mdash; see the caveat box
    above. Basic lands excluded; non-basic lands included (consistent with the other dashboards).
    CPI-U: BLS, all items, US city average, not seasonally adjusted, 1982&ndash;84 = 100, indexed to
    Jan 2024 = 100. Full method in <a href="EXPLAINER.md">EXPLAINER.md</a>.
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
  var CPI = DATA.cpi;
  var COLORS = {
    avg_price_top25:"#4f9dff", median_price_top25:"#39c07f",
    avg_price_top50:"#e0b040", median_price_top50:"#c78bff",
    avg_card:"#e57fb0", avg_deck:"#6f87a8", median_deck:"#4e617a",
    top5_spend_pct:"#ff6b6b", cpi:"#ff9f45"
  };
  var state = {
    variant:"main", scale:"abs", showCpi:true,
    on: DATA.defaultOn.slice(),
    x0:0, x1:N-1,
    hover:null, sel:null,
    divOn:true, bandPct:10
  };
  if (state.sel === null) state.sel = N-1;

  var svg = document.getElementById('chart');
  var tip = document.getElementById('tip');
  var box = document.getElementById('chartbox');
  var VW=1080, VH=440, M={l:58,r:76,t:20,b:40};
  var plotW = VW-M.l-M.r, plotH = VH-M.t-M.b;

  function fmt(v, unit){
    if (v===null||v===undefined||isNaN(v)) return "\u2013";
    if (unit==="$") return "$"+v.toFixed(2);
    if (unit==="%") return v.toFixed(1)+"%";
    if (unit==="idx") return v.toFixed(1);
    if (Math.abs(v)>=100) return Math.round(v).toLocaleString();
    return (Math.round(v*100)/100).toString();
  }
  function mset(){ return DATA.variants[state.variant]; }
  function seriesVals(metric){ return mset()[metric]; }
  // Primary metric (by-card) drives the band highlight, the most/least
  // expensive summary, and the weekly cost rank. By-deck lines are an
  // alternative view available via the chips.
  function costArr(){ return seriesVals(DATA.primaryMetric); }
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
    renderLines(parts);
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

  function gridline(yy){ return '<line class="gridline" x1="'+M.l+'" y1="'+yy+'" x2="'+(VW-M.r)+'" y2="'+yy+'"/>'; }

  function renderLines(parts){
    var onMetrics = METRICS.filter(function(m){return state.on.indexOf(m)>=0;});
    var dollarMetrics = onMetrics.filter(function(m){return DATA.metricUnit[m]==="$";});
    var pctMetrics = onMetrics.filter(function(m){return DATA.metricUnit[m]==="%";});
    var ticks=5;
    if(state.scale==="abs"){
      var dMin=Infinity,dMax=-Infinity;
      dollarMetrics.forEach(function(m){ seriesVals(m).forEach(function(v){
        if(v!==null){ if(v<dMin)dMin=v; if(v>dMax)dMax=v; } }); });
      if(!isFinite(dMin)){ dMin=0; dMax=1; }
      var dpad=(dMax-dMin)*0.08||1; dMin-=dpad; dMax+=dpad;
      var cMin=Infinity,cMax=-Infinity;
      if(state.showCpi){ CPI.forEach(function(v){ if(v!==null){ if(v<cMin)cMin=v; if(v>cMax)cMax=v; } }); cMin-=0.6; cMax+=0.6; }
      function yD(v){ return M.t + (1-(v-dMin)/(dMax-dMin))*plotH; }
      function yC(v){ return M.t + (1-(v-cMin)/(cMax-cMin))*plotH; }
      // % metrics (e.g. Top-5 spend share) get a fixed 0-100% scale on the right
      function yP(v){ return M.t + (1 - Math.max(0, Math.min(100, v)) / 100) * plotH; }
      for(var k=0;k<=ticks;k++){
        var yy=M.t+(k/ticks)*plotH;
        parts.push(gridline(yy));
        var val=dMax-(k/ticks)*(dMax-dMin);
        parts.push('<text class="axis" x="'+(M.l-8)+'" y="'+(yy+4)+'" text-anchor="end">$'+Math.round(val)+'</text>');
      }
      if(state.showCpi){
        for(var k2=0;k2<=ticks;k2++){
          var yy2=M.t+(k2/ticks)*plotH;
          var cval=cMax-(k2/ticks)*(cMax-cMin);
          parts.push('<text class="axis axis-r" x="'+(VW-M.r+8)+'" y="'+(yy2+4)+'" text-anchor="start">'+cval.toFixed(1)+'</text>');
        }
        parts.push('<text class="axis axis-r" x="'+(VW-M.r+8)+'" y="'+(M.t-6)+'" text-anchor="start">CPI</text>');
      }
      if(pctMetrics.length){
        var pxAxis = VW-M.r + (state.showCpi ? 42 : 8);
        var pctCol = COLORS[pctMetrics[0]] || "#8b98a5";
        for(var kp=0;kp<=ticks;kp++){
          var yyp=M.t+(kp/ticks)*plotH;
          parts.push('<text class="axis" x="'+pxAxis+'" y="'+(yyp+4)+'" text-anchor="start" style="fill:'+pctCol+'">'+Math.round(100-(kp/ticks)*100)+'%</text>');
        }
        parts.push('<text class="axis" x="'+pxAxis+'" y="'+(M.t-6)+'" text-anchor="start" style="fill:'+pctCol+'">%</text>');
      }
      xticks(parts);
      dollarMetrics.forEach(function(m){
        var pts=[];
        for(var i=state.x0;i<=state.x1;i++){ var v=seriesVals(m)[i]; if(v!==null) pts.push(xPos(i).toFixed(1)+","+yD(v).toFixed(1)); }
        if(pts.length>1) parts.push('<polyline class="series" stroke="'+COLORS[m]+'" points="'+pts.join(' ')+'"/>');
      });
      pctMetrics.forEach(function(m){
        var pts=[];
        for(var i=state.x0;i<=state.x1;i++){ var v=seriesVals(m)[i]; if(v!==null) pts.push(xPos(i).toFixed(1)+","+yP(v).toFixed(1)); }
        if(pts.length>1) parts.push('<polyline class="series" stroke="'+COLORS[m]+'" points="'+pts.join(' ')+'"/>');
      });
      if(state.showCpi){
        var cp=[];
        for(var i2=state.x0;i2<=state.x1;i2++){ var cv=CPI[i2]; if(cv!==null) cp.push(xPos(i2).toFixed(1)+","+yC(cv).toFixed(1)); }
        parts.push('<polyline class="series" stroke="'+COLORS.cpi+'" stroke-dasharray="7 4" points="'+cp.join(' ')+'"/>');
      }
      if(state.sel!==null && state.sel>=state.x0 && state.sel<=state.x1){
        dollarMetrics.forEach(function(m){ var v=seriesVals(m)[state.sel]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.sel)+'" cy="'+yD(v)+'" r="4.5" fill="'+COLORS[m]+'" stroke="#0f1216" stroke-width="1.5"/>'); } });
        pctMetrics.forEach(function(m){ var v=seriesVals(m)[state.sel]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.sel)+'" cy="'+yP(v)+'" r="4.5" fill="'+COLORS[m]+'" stroke="#0f1216" stroke-width="1.5"/>'); } });
        if(state.showCpi){ var cv=state.sel; parts.push('<circle cx="'+xPos(state.sel)+'" cy="'+yC(CPI[state.sel])+'" r="4.5" fill="'+COLORS.cpi+'" stroke="#0f1216" stroke-width="1.5"/>'); }
      }
      if(state.hover!==null && state.hover>=state.x0 && state.hover<=state.x1){
        dollarMetrics.forEach(function(m){ var v=seriesVals(m)[state.hover]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.hover)+'" cy="'+yD(v)+'" r="3.5" fill="#fff" stroke="'+COLORS[m]+'" stroke-width="2"/>'); } });
        pctMetrics.forEach(function(m){ var v=seriesVals(m)[state.hover]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.hover)+'" cy="'+yP(v)+'" r="3.5" fill="#fff" stroke="'+COLORS[m]+'" stroke-width="2"/>'); } });
        if(state.showCpi){ parts.push('<circle cx="'+xPos(state.hover)+'" cy="'+yC(CPI[state.hover])+'" r="3.5" fill="#fff" stroke="'+COLORS.cpi+'" stroke-width="2"/>'); }
      }
    } else {
      // Compare shape: normalize every visible line to its own [min,max] -> 0..100%
      var all = onMetrics.concat(state.showCpi?["cpi"]:[]);
      var perScale={};
      all.forEach(function(m){
        var a=(m==="cpi")?CPI:seriesVals(m); var lo=Infinity,hi=-Infinity;
        a.forEach(function(v){ if(v!==null){ if(v<lo)lo=v; if(v>hi)hi=v; } });
        if(hi-lo<1e-9){hi=lo+1;} perScale[m]={lo:lo,hi:hi};
      });
      function yN(m,v){ if(v===null)return null; var s=perScale[m]; var t=(v-s.lo)/(s.hi-s.lo||1); return M.t+(1-t)*plotH; }
      for(var kn=0;kn<=ticks;kn++){
        var yyn=M.t+(kn/ticks)*plotH;
        parts.push(gridline(yyn));
        parts.push('<text class="axis" x="'+(M.l-8)+'" y="'+(yyn+4)+'" text-anchor="end">'+Math.round(100-(kn/ticks)*100)+'%</text>');
      }
      xticks(parts);
      all.forEach(function(m){
        var arr=(m==="cpi")?CPI:seriesVals(m); var pts=[];
        for(var i3=state.x0;i3<=state.x1;i3++){ var v=arr[i3]; if(v!==null) pts.push(xPos(i3).toFixed(1)+","+yN(m,v).toFixed(1)); }
        if(pts.length>1) parts.push('<polyline class="series"'+(m==="cpi"?' stroke-dasharray="7 4"':'')+' stroke="'+COLORS[m]+'" points="'+pts.join(' ')+'"/>');
      });
      if(state.sel!==null && state.sel>=state.x0 && state.sel<=state.x1){
        all.forEach(function(m){ var arr=(m==="cpi")?CPI:seriesVals(m); var v=arr[state.sel]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.sel)+'" cy="'+yN(m,v)+'" r="4.5" fill="'+COLORS[m]+'" stroke="#0f1216" stroke-width="1.5"/>'); } });
      }
      if(state.hover!==null && state.hover>=state.x0 && state.hover<=state.x1){
        all.forEach(function(m){ var arr=(m==="cpi")?CPI:seriesVals(m); var v=arr[state.hover]; if(v!==null){
          parts.push('<circle cx="'+xPos(state.hover)+'" cy="'+yN(m,v)+'" r="3.5" fill="#fff" stroke="'+COLORS[m]+'" stroke-width="2"/>'); } });
      }
    }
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

  function buildDivLegend(){
    var el=document.getElementById('divLegend');
    if(!state.divOn){ el.innerHTML=""; return; }
    var bands=costBands();
    el.innerHTML='<span><span class="sw" style="background:#ff9f45;opacity:.55"></span>Most expensive (avg top-25% card price &ge; $'+bands.hiT.toFixed(2)+')</span>'+
      '<span><span class="sw" style="background:#39c07f;opacity:.55"></span>Least expensive (avg top-25% card price &le; $'+bands.loT.toFixed(2)+')</span>'+
      '<span>Based on the average price of the top-25% most-played cards for the selected variant</span>';
  }
  function buildDivSummary(){
    var a=costArr();
    var order=a.map(function(s,i){return [i,s];}).filter(function(x){return x[1]!==null;});
    var hi=order.slice().sort(function(x,y){return y[1]-x[1];}).slice(0,5);
    var lo=order.slice().sort(function(x,y){return x[1]-y[1];}).slice(0,5);
    var dk=DATA.n_decks;
    function item(i,s){
      return '<div class="sumitem" data-i="'+i+'"><span>'+WEEKS[i]+' <span class="dk">(~'+(dk[i]==null?"?":dk[i])+' decks)</span></span><span class="sc">$'+s.toFixed(2)+'</span></div>';
    }
    document.getElementById('divHi').innerHTML=hi.map(function(x){return item(x[0],x[1]);}).join('');
    document.getElementById('divLo').innerHTML=lo.map(function(x){return item(x[0],x[1]);}).join('');
    Array.prototype.forEach.call(document.querySelectorAll('.sumitem'),function(el){
      el.onclick=function(){ selectWeek(parseInt(el.dataset.i,10)); };
    });
  }
  function buildDivNote(){
    document.getElementById('divNote').innerHTML=
      'Highlighted weeks are the top/bottom '+state.bandPct+'% by <b>average price of the top-25% most-played cards</b> for the selected variant (the primary by-card metric). '+
      '<b>Remember:</b> this tracks <b>which cards</b> the meta plays (composition) under one fixed price list, '+
      '<b>not</b> price changes over time. Low-activity weeks (few decks) can look more extreme &mdash; check the deck count.';
  }

  function delta(cur,prev,unit){
    if(cur===null||prev===null||isNaN(cur)||isNaN(prev)) return {cls:"flat",txt:""};
    var diff=cur-prev; if(Math.abs(diff)<1e-9) return {cls:"flat",txt:"\u2014"};
    var up=diff>0; return {cls:up?"up":"down", txt:(up?"\u25b2 ":"\u25bc ")+fmt(Math.abs(diff),unit||"")};
  }

  function renderDetail(){
    var i=state.sel; if(i===null) return;
    var w=WEEKS[i];
    document.getElementById('dTitle').textContent="Week of "+w;
    var body=document.getElementById('detailBody');
    var prev=i>0?i-1:null;
    var top=DATA.topcards[state.variant][w]||[];
    var heroHtml="";
    if(top.length){
      var t0=top[0];
      heroHtml='<div class="topcard-hero"><div class="rankbadge">1</div><div>'+
        '<div class="name">'+t0[0]+' <span class="pricebadge">$'+t0[2].toFixed(2)+'</span></div>'+
        '<div class="meta">'+t0[1]+' copies &middot; $'+t0[3].toFixed(2)+' total spend this window &middot; biggest single cost driver</div></div></div>';
    }
    var grid='<div class="grid">';
    var stats=[
      ["Decks (top8)", DATA.n_decks[i], "", ""],
      ["Avg price \u00b7 top 25% cards", seriesVals("avg_price_top25")[i], "$", seriesVals("avg_price_top25")[prev]],
      ["Median price \u00b7 top 25% cards", seriesVals("median_price_top25")[i], "$", seriesVals("median_price_top25")[prev]],
      ["Avg price \u00b7 top 50% cards", seriesVals("avg_price_top50")[i], "$", seriesVals("avg_price_top50")[prev]],
      ["Median price \u00b7 top 50% cards", seriesVals("median_price_top50")[i], "$", seriesVals("median_price_top50")[prev]],
      ["Avg price / card (all cards)", seriesVals("avg_card")[i], "$", seriesVals("avg_card")[prev]],
      ["Avg deck cost (alt view)", seriesVals("avg_deck")[i], "$", seriesVals("avg_deck")[prev]],
      ["Median deck cost (alt view)", seriesVals("median_deck")[i], "$", seriesVals("median_deck")[prev]],
      ["Top-5 spend share", seriesVals("top5_spend_pct")[i], "%", seriesVals("top5_spend_pct")[prev]],
      ["Price coverage", seriesVals("priced_pct")[i], "%", seriesVals("priced_pct")[prev]],
      ["CPI-U index", CPI[i], "idx", prev!==null?CPI[prev]:null]
    ];
    stats.forEach(function(s){
      var cur=s[1], unit=s[2], pv=s[3];
      var d=(pv!==null&&pv!==undefined&&cur!==null)?delta(cur,pv,unit):{cls:"flat",txt:""};
      grid+='<div class="stat"><div class="k">'+s[0]+'</div>'+
        '<div class="v">'+(cur===null?"\u2013":fmt(cur,unit))+'</div>'+
        (prev!==null?'<div class="d '+d.cls+'">'+(d.txt||"\u2014")+(d.cls!=="flat"?" vs prev wk":"")+'</div>':'')+'</div>';
    });
    var cpiDelta = CPI[i]-100.0;
    grid+='<div class="stat"><div class="k">Inflation since Jan 2024</div>'+
      '<div class="v '+(cpiDelta>=0?"up":"down")+'">'+(cpiDelta>=0?"+":"")+cpiDelta.toFixed(1)+'%</div>'+
      '<div class="d flat">CPI-U index '+CPI[i].toFixed(1)+'</div></div>';
    // rank of the primary by-card metric
    var avgv=costArr()[i];
    var above=costArr().filter(function(s){return s!==null && s>avgv;}).length;
    var rank=above+1;
    var dcol=(rank<=Math.max(2,Math.round(N*0.1)))?"var(--down)":(rank>=N-Math.round(N*0.1)?"var(--up)":"var(--muted)");
    grid+='<div class="stat" style="border-color:'+dcol+'"><div class="k">Cost rank (avg top-25% card price, '+state.variant+')</div>'+
      '<div class="v" style="color:'+dcol+'">#'+rank+' / '+N+'</div>'+
      '<div class="d flat">1 = most expensive week</div></div>';
    grid+='</div>';

    var tbl="";
    if(top.length){
      var maxs=top[0][3];
      tbl='<div style="margin-top:16px"><div class="lbl">Top 10 cards by total spend this window ('+state.variant+')</div><table><thead><tr>'+
        '<th>#</th><th>Card</th><th class="num">Copies</th><th class="num">Unit price</th><th class="num">Total spend</th><th style="width:150px"></th></tr></thead><tbody>';
      top.forEach(function(r,k){
        tbl+='<tr><td>'+(k+1)+'</td><td>'+r[0]+'</td><td class="num">'+r[1]+'</td><td class="num">$'+r[2].toFixed(2)+'</td><td class="num"><b>$'+r[3].toFixed(2)+'</b></td>'+
          '<td><div class="barwrap"><div class="bar" style="width:'+Math.round(r[3]/maxs*100)+'%"></div></div></td></tr>';
      });
      tbl+='</tbody></table></div>';
    }
    body.innerHTML=heroHtml+grid+tbl;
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
    var vis=METRICS.filter(function(mk){return state.on.indexOf(mk)>=0;});
    if(!vis.length && !state.showCpi){tip.style.display="none";return;}
    var html='<div class="wk">'+WEEKS[i]+' &middot; '+state.variant+'</div>';
    vis.forEach(function(mk){
      var v=seriesVals(mk)[i];
      html+='<div class="tr"><span class="n"><span class="sw" style="background:'+COLORS[mk]+'"></span>'+DATA.metricLabels[mk]+'</span><b>'+fmt(v,DATA.metricUnit[mk])+'</b></div>';
    });
    if(state.showCpi){
      html+='<div class="tr"><span class="n"><span class="sw" style="background:'+COLORS.cpi+'"></span>CPI-U index</span><b>'+CPI[i].toFixed(1)+'</b></div>';
    }
    tip.innerHTML=html;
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
  document.getElementById('scaleSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.scale=b.dataset.s;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    render();
  });
  document.getElementById('cpiToggle').onclick=function(){
    state.showCpi=!state.showCpi;
    this.classList.toggle('active',state.showCpi);
    this.textContent="CPI-U: "+(state.showCpi?"On":"Off");
    render();
  };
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

  // snapshot date + range
  document.getElementById('snapDate').textContent=DATA.snapshotDate;
  document.getElementById('snapDate2').textContent=DATA.snapshotDate;
  document.getElementById('snapDate3').textContent=DATA.snapshotDate;
  document.getElementById('range').textContent=WEEKS[0]+" \u2192 "+WEEKS[N-1];

  buildChips();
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
