#!/usr/bin/env py
"""07_dashboard.py — Build a self-contained interactive HTML dashboard.

Reads:
  analysis_top8.csv          (per-week metrics, both variants)
  topN_top8_main.csv         (per-week top-10 cards, mainboard)
  topN_top8_main+side.csv    (per-week top-10 cards, main+side)

Writes:
  dashboard.html             (single file, no external dependencies)

Usage:
  py 07_dashboard.py
"""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

METRIC_COLS = [
    "top5_pct", "top10_pct", "top25_pct", "top100_pct",
    "unique_cards", "eff_species", "gini", "shannon", "simpson",
    "cards_for_50pct", "cards_for_75pct", "cards_for_90pct",
    "cards_gt_50", "cards_gt_100",
]
CONTEXT_COLS = ["n_events", "n_decks", "total_copies"]
DEFAULT_ON = ["top5_pct", "top25_pct", "cards_for_50pct", "simpson"]


def read_metrics(path):
    weeks = []
    by_variant = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            v = row["variant"]
            if v not in by_variant:
                by_variant[v] = {}
            d = by_variant[v]
            if row["week"] not in weeks:
                weeks.append(row["week"])
            d[row["week"]] = row
    weeks.sort()
    return weeks, by_variant


def read_topcards(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            out.setdefault(row["week"], []).append(
                [row["card"], int(row["copies"]), float(row["pct_of_total"])])
    return out


# --- Diversity composite (higher = more diverse) ---
# Single 4-metric set (user-approved). Each signal is min-max normalized across
# the variant's weeks, direction-adjusted so higher = more diverse, averaged,
# then rescaled to 0-100.
#   top5_pct        lower  = more diverse  -> -1
#   top25_pct       lower  = more diverse  -> -1
#   cards_for_50pct higher = more diverse  -> +1
#   simpson         higher = more diverse  -> +1
DIVERSITY_SIGNALS = [("top5_pct", -1), ("top25_pct", -1),
                     ("cards_for_50pct", 1), ("simpson", 1)]


def _minmax(vals):
    lo = min(vals)
    hi = max(vals)
    if hi - lo < 1e-9:
        return [0.5] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


def diversity_scores(by_variant, weeks):
    out = {}
    for v, d in by_variant.items():
        def col(k):
            outv = []
            for w in weeks:
                r = d.get(w)
                outv.append(float(r[k]) if r and r.get(k) not in (None, "") else 0.0)
            return outv
        norms = {k: _minmax(col(k)) for k, _ in DIVERSITY_SIGNALS}
        raw = [sum(s * norms[k][i] for k, s in DIVERSITY_SIGNALS) / len(DIVERSITY_SIGNALS)
               for i in range(len(weeks))]
        lo, hi = min(raw), max(raw)
        if hi - lo < 1e-9:
            out[v] = [50.0] * len(weeks)
        else:
            out[v] = [round((x - lo) / (hi - lo) * 100, 2) for x in raw]
    return out


def build():
    weeks, by_variant = read_metrics(os.path.join(HERE, "analysis_top8.csv"))
    top_main = read_topcards(os.path.join(HERE, "topN_top8_main.csv"))
    top_ms = read_topcards(os.path.join(HERE, "topN_top8_main+side.csv"))

    data = {
        "weeks": weeks,
        "variants": {},
        "topcards": {"main": top_main, "main+side": top_ms},
        "metricLabels": {
            "top5_pct": "Top 5 %", "top10_pct": "Top 10 %", "top25_pct": "Top 25 %",
            "top100_pct": "Top 100 %", "unique_cards": "Unique cards",
            "eff_species": "Effective species", "gini": "Gini",
            "shannon": "Shannon", "simpson": "Simpson",
            "cards_for_50pct": "Cards to 50%", "cards_for_75pct": "Cards to 75%",
            "cards_for_90pct": "Cards to 90%", "cards_gt_50": "Cards >50",
            "cards_gt_100": "Cards >100",
        },
        "metricUnit": {
            "top5_pct": "%", "top10_pct": "%", "top25_pct": "%", "top100_pct": "%",
            "unique_cards": "", "eff_species": "", "gini": "", "shannon": "",
            "simpson": "", "cards_for_50pct": "", "cards_for_75pct": "",
            "cards_for_90pct": "", "cards_gt_50": "", "cards_gt_100": "",
        },
        "defaultOn": DEFAULT_ON,
    }

    for v, d in by_variant.items():
        metrics = {c: [] for c in METRIC_COLS}
        context = {c: [] for c in CONTEXT_COLS}
        for w in weeks:
            row = d.get(w)
            for c in METRIC_COLS:
                metrics[c].append(float(row[c]) if row else None)
            for c in CONTEXT_COLS:
                context[c].append(int(row[c]) if row else None)
        data["variants"][v] = {"metrics": metrics, "context": context}

    data["diversity"] = diversity_scores(by_variant, weeks)

    payload = json.dumps(data, separators=(",", ":"))

    html = HTML_TEMPLATE.replace("__DATA_JSON__", payload)
    out = os.path.join(HERE, "dashboard.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {out} ({len(weeks)} weeks, variants={list(by_variant)})")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Pauper Meta Dashboard</title>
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
  /* legend / metric chips */
  .chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .chip{display:inline-flex;align-items:center;gap:7px;padding:6px 11px;border-radius:20px;
    border:1px solid var(--line);background:var(--panel2);cursor:pointer;user-select:none;
    font-size:13px;font-weight:600;transition:opacity .12s}
  .chip .sw{width:12px;height:12px;border-radius:3px;display:inline-block}
  .chip.off{opacity:.4}
  .chip.off .sw{background:transparent !important;border:2px solid var(--muted)}
  .hint{color:var(--muted);font-size:12px;margin-top:10px}
  /* chart */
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
  /* detail */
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
  .band-hi{fill:#39c07f;opacity:.16}
  .band-lo{fill:#ff5d5d;opacity:.16}
  .legend{display:flex;gap:18px;flex-wrap:wrap;margin-top:12px;font-size:12.5px;color:var(--muted);align-items:center}
  .legend .sw{width:14px;height:11px;border-radius:3px;display:inline-block;margin-right:6px;vertical-align:middle}
  .divrow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:14px;padding-top:14px;border-top:1px solid var(--line)}
  .divrow .lbl{margin-right:0}
  .sumlist{display:grid;grid-template-columns:1fr 1fr;gap:16px}
  @media(max-width:680px){.sumlist{grid-template-columns:1fr}}
  .sumlist h3{font-size:13px;margin:0 0 8px;display:flex;align-items:center;gap:8px;font-weight:700}
  .sumitem{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 11px;border:1px solid var(--line);border-radius:8px;margin-bottom:7px;cursor:pointer;background:var(--panel2);font-size:13px;transition:border-color .12s}
  .sumitem:hover{border-color:var(--accent)}
  .sumitem .sc{font-weight:700;font-variant-numeric:tabular-nums}
  .sumitem .dk{color:var(--muted);font-size:12px}
  .dot-hi{width:11px;height:11px;border-radius:3px;background:#39c07f;display:inline-block}
  .dot-lo{width:11px;height:11px;border-radius:3px;background:#ff5d5d;display:inline-block}
  .caveat{color:var(--muted);font-size:12.5px;margin-top:8px;line-height:1.55}
</style>
</head>
<body>
<div class="wrap">
  <h1>Pauper Meta Dashboard</h1>
  <div class="sub">MTGO top-8 finishes &middot; rolling 4-week window &middot; <span id="range"></span> &middot;
    <a href="EXPLAINER.md">methodology &amp; metric guide</a></div>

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
          <button data-s="norm" class="active">Compare shape</button>
          <button data-s="abs">Absolute</button>
        </div>
      </div>
      <div class="spacer"></div>
      <button class="btn" id="resetZoom">Reset zoom</button>
    </div>
    <div class="chips" id="chips"></div>
    <div class="hint">Click a point to inspect a week &middot; drag across the chart to zoom &middot;
      <span class="kbd">&larr;</span> <span class="kbd">&rarr;</span> step weeks &middot;
      <span class="kbd">R</span> reset zoom. "Compare shape" normalizes each metric to its own range so
      lines are comparable; "Absolute" plots them on a shared axis (best for same-unit metrics).</div>
    <div class="chartbox" id="chartbox">
      <svg id="chart" viewBox="0 0 1080 440" preserveAspectRatio="xMidYMid meet"></svg>
      <div class="tooltip" id="tip"></div>
    </div>

    <div class="divrow">
      <span class="lbl">Diversity highlight</span>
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
    <div class="selhead"><h2>Most &amp; least diverse periods</h2><div class="spacer"></div></div>
    <div class="caveat" id="divNote"></div>
    <div class="sumlist" style="margin-top:12px">
      <div><h3><span class="dot-hi"></span>Most diverse</h3><div id="divHi"></div></div>
      <div><h3><span class="dot-lo"></span>Least diverse</h3><div id="divLo"></div></div>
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
      week's stats, week-over-week change, and top cards.</div></div>
  </div>

  <div class="foot">
    Source: Magic Online event results via MTGGoldfish index &rarr; MTGO embedded JSON &rarr; SQLite.
    Basic lands excluded. <a href="walkthrough_2026-10-19.md">Raw-data walkthrough (Oct 2026)</a>.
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
  var COLORS = {
    top5_pct:"#ff5d5d", top10_pct:"#ff9f45", top25_pct:"#b98cff", top100_pct:"#7f8ea3",
    unique_cards:"#4f9dff", eff_species:"#39c07f", gini:"#e0b040", shannon:"#37b6c9",
    simpson:"#c98a5b", cards_for_50pct:"#4fd0e0", cards_for_75pct:"#9b6cff",
    cards_for_90pct:"#c96a4b", cards_gt_50:"#d64f8a", cards_gt_100:"#5fd08a"
  };
  var state = {
    variant:"main", scale:"norm",
    on: DATA.defaultOn.slice(),
    x0:0, x1:N-1,          // visible index range
    hover:null, sel:null,  // selected week index
    divOn:true, bandPct:10
  };
  if (state.sel === null) state.sel = N-1; // default to latest week

  var svg = document.getElementById('chart');
  var tip = document.getElementById('tip');
  var box = document.getElementById('chartbox');
  var VW=1080, VH=440, M={l:56,r:18,t:20,b:40};
  var plotW = VW-M.l-M.r, plotH = VH-M.t-M.b;

  function fmt(v, unit){
    if (v===null||v===undefined||isNaN(v)) return "–";
    if (unit==="%") return v.toFixed(1)+"%";
    if (Math.abs(v)>=100) return Math.round(v).toLocaleString();
    return (Math.round(v*100)/100).toString();
  }
  function seriesVals(metric){ return DATA.variants[state.variant].metrics[metric]; }
  function ctx(){ return DATA.variants[state.variant].context; }
  function divArr(){ return DATA.diversity[state.variant]; }
  function divBands(){
    var a=divArr();
    var vals=a.slice().sort(function(x,y){return x-y;});
    function thr(q){ return vals[Math.min(vals.length-1, Math.floor(q*vals.length))]; }
    var hiT=thr(1-state.bandPct/100), loT=thr(state.bandPct/100);
    var hi=[], lo=[];
    for(var i=0;i<a.length;i++){ if(a[i]>=hiT) hi.push(i); if(a[i]<=loT) lo.push(i); }
    return {hi:hi, lo:lo, hiT:hiT, loT:loT};
  }

  // x position for index i within visible range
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
    var visible = METRICS.filter(function(m){return state.on.indexOf(m)>=0;});
    var parts = [];
    if(state.divOn){
      var bands=divBands();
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
    // compute scales
    var yMin=Infinity,yMax=-Infinity;
    var perScale={};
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
    // gridlines + y ticks
    var ticks=5;
    for(var k=0;k<=ticks;k++){
      var yy=M.t+(k/ticks)*plotH;
      parts.push('<line class="gridline" x1="'+M.l+'" y1="'+yy+'" x2="'+(VW-M.r)+'" y2="'+yy+'"/>');
      var lab;
      if(state.scale==="abs"){ var val=yMax-(k/ticks)*(yMax-yMin); lab=fmt(val,""); }
      else { lab=Math.round(100-(k/ticks)*100)+"%"; }
      parts.push('<text class="axis" x="'+(M.l-8)+'" y="'+(yy+4)+'" text-anchor="end">'+lab+'</text>');
    }
    // x ticks (~8)
    var span=state.x1-state.x0;
    var xt=Math.min(8, span+1);
    for(var j=0;j<xt;j++){
      var idx=state.x0+Math.round(j*(span/(xt-1||1)));
      var xx=xPos(idx);
      parts.push('<line class="gridline" x1="'+xx+'" y1="'+(M.t+plotH)+'" x2="'+xx+'" y2="'+(M.t+plotH+5)+'"/>');
      parts.push('<text class="axis" x="'+xx+'" y="'+(M.t+plotH+18)+'" text-anchor="middle">'+WEEKS[idx].slice(0,7)+'</text>');
    }
    // series
    visible.forEach(function(m){
      var pts=[];
      for(var i=state.x0;i<=state.x1;i++){ var v=seriesVals(m)[i]; if(v!==null) pts.push(xPos(i).toFixed(1)+","+(yPos(m,v)).toFixed(1)); }
      if(pts.length>1) parts.push('<polyline class="series" stroke="'+COLORS[m]+'" points="'+pts.join(' ')+'"/>');
    });
    // selection marker
    if(state.sel!==null && state.sel>=state.x0 && state.sel<=state.x1){
      var sx=xPos(state.sel);
      parts.push('<line class="selmark" x1="'+sx+'" y1="'+M.t+'" x2="'+sx+'" y2="'+(M.t+plotH)+'"/>');
      visible.forEach(function(m){ var v=seriesVals(m)[state.sel]; if(v!==null){
        parts.push('<circle cx="'+sx+'" cy="'+yPos(m,v)+'" r="4.5" fill="'+COLORS[m]+'" stroke="#0f1216" stroke-width="1.5"/>'); } });
    }
    // hover crosshair
    if(state.hover!==null && state.hover>=state.x0 && state.hover<=state.x1){
      var hx=xPos(state.hover);
      parts.push('<line class="crosshair" x1="'+hx+'" y1="'+M.t+'" x2="'+hx+'" y2="'+(M.t+plotH)+'"/>');
      visible.forEach(function(m){ var v=seriesVals(m)[state.hover]; if(v!==null){
        parts.push('<circle cx="'+hx+'" cy="'+yPos(m,v)+'" r="3.5" fill="#fff" stroke="'+COLORS[m]+'" stroke-width="2"/>'); } });
    }
    svg.innerHTML = parts.join('');
  }

  // ---- chips ----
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

  // ---- diversity UI ----
  function buildDivLegend(){
    var el=document.getElementById('divLegend');
    if(!state.divOn){ el.innerHTML=""; return; }
    var bands=divBands();
    el.innerHTML='<span><span class="sw" style="background:#39c07f;opacity:.55"></span>Most diverse (score &ge; '+Math.round(bands.hiT)+')</span>'+
      '<span><span class="sw" style="background:#ff5d5d;opacity:.55"></span>Least diverse (score &le; '+Math.round(bands.loT)+')</span>'+
      '<span>Score = avg of Top 5 %, Top 25 %, Cards-to-50 %, Simpson (direction-adjusted) &middot; higher = more diverse</span>';
  }
  function buildDivSummary(){
    var a=divArr();
    var order=a.map(function(s,i){return [i,s];});
    var hi=order.slice().sort(function(x,y){return y[1]-x[1];}).slice(0,5);
    var lo=order.slice().sort(function(x,y){return x[1]-y[1];}).slice(0,5);
    var dk=ctx().n_decks;
    function item(i,s){
      return '<div class="sumitem" data-i="'+i+'"><span>'+WEEKS[i]+' <span class="dk">(~'+(dk[i]==null?"?":dk[i])+' decks)</span></span><span class="sc">'+Math.round(s)+'</span></div>';
    }
    document.getElementById('divHi').innerHTML=hi.map(function(x){return item(x[0],x[1]);}).join('');
    document.getElementById('divLo').innerHTML=lo.map(function(x){return item(x[0],x[1]);}).join('');
    Array.prototype.forEach.call(document.querySelectorAll('.sumitem'),function(el){
      el.onclick=function(){ selectWeek(parseInt(el.dataset.i,10)); };
    });
  }
  function buildDivNote(){
    var el=document.getElementById('divNote');
    el.innerHTML='Highlighted weeks are the top/bottom '+state.bandPct+'% by the <b>4-metric</b> diversity score '
      +'(Top 5 %, Top 25 %, Cards-to-50 %, Simpson; higher = more diverse). '
      +'<b>Caveat:</b> low-activity weeks (few decks) tend to look less diverse - check the deck count next to each period.';
  }

  // ---- detail ----
  function delta(cur,prev){
    if(cur===null||prev===null||isNaN(cur)||isNaN(prev)) return {cls:"flat",txt:""};
    var diff=cur-prev; if(Math.abs(diff)<1e-9) return {cls:"flat",txt:"—"};
    var up=diff>0; return {cls:up?"up":"down", txt:(up?"▲ ":"▼ ")+fmt(Math.abs(diff),"")};
  }
  function renderDetail(){
    var i=state.sel; if(i===null) return;
    var w=WEEKS[i];
    document.getElementById('dTitle').textContent="Week of "+w;
    var body=document.getElementById('detailBody');
    var m=DATA.variants[state.variant].metrics;
    var c=ctx();
    var prev=i>0?i-1:null;
    // hero top card
    var top=DATA.topcards[state.variant][w]||[];
    var heroHtml="";
    if(top.length){
      heroHtml='<div class="topcard-hero"><div class="rankbadge">1</div><div>'+
        '<div class="name">'+top[0][0]+'</div>'+
        '<div class="meta">'+top[0][1]+' copies &middot; '+top[0][2].toFixed(2)+'% of all copies this window</div></div></div>';
    }
    // stats grid (context)
    var ctxStats=[
      ["Events",c.n_events[i],null],["Decks (top8)",c.n_decks[i],null],
      ["Total copies",c.total_copies[i],null]
    ];
    var grid='<div class="grid">';
    ctxStats.forEach(function(s){ grid+='<div class="stat"><div class="k">'+s[0]+'</div><div class="v">'+(s[1]==null?"–":s[1].toLocaleString())+'</div></div>'; });
    // diversity score + rank
    var dv=divArr(); var dsc=dv[i]; var above=dv.filter(function(s){return s>dsc;}).length; var drank=above+1;
    var dcol=dsc>=70?"var(--up)":(dsc<=32?"var(--down)":"var(--muted)");
    grid+='<div class="stat" style="border-color:'+dcol+'"><div class="k">Diversity</div>'+
      '<div class="v" style="color:'+dcol+'">'+Math.round(dsc)+'<span style="font-size:13px;color:var(--muted)">/100</span></div>'+
      '<div class="d flat">rank #'+drank+' of '+N+'</div></div>';
    // metric stats with delta
    METRICS.forEach(function(mk){
      var cur=m[mk][i]; var pv=prev!==null?m[mk][prev]:null;
      var d=delta(cur,pv);
      grid+='<div class="stat"><div class="k">'+DATA.metricLabels[mk]+'</div>'+
        '<div class="v">'+fmt(cur,DATA.metricUnit[mk])+'</div>'+
        (prev!==null?'<div class="d '+d.cls+'">'+d.txt+' vs prev wk</div>':'')+'</div>';
    });
    grid+='</div>';
    // top cards table
    var tbl="";
    if(top.length){
      var maxc=top[0][1];
      tbl='<div style="margin-top:16px"><div class="lbl">Top 10 cards this window ('+state.variant+')</div><table><thead><tr>'+
        '<th>#</th><th>Card</th><th class="num">Copies</th><th class="num">% of total</th><th style="width:140px"></th></tr></thead><tbody>';
      top.forEach(function(r,k){
        tbl+='<tr><td>'+(k+1)+'</td><td>'+r[0]+'</td><td class="num">'+r[1]+'</td><td class="num">'+r[2].toFixed(2)+'%</td>'+
          '<td><div class="barwrap"><div class="bar" style="width:'+Math.round(r[1]/maxc*100)+'%"></div></div></td></tr>';
      });
      tbl+='</tbody></table></div>';
    }
    body.innerHTML=heroHtml+grid+tbl;
  }

  // ---- interactions ----
  function svgPoint(e){
    var r=svg.getBoundingClientRect();
    var x=(e.clientX-r.left)/r.width*VW;
    return x;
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
    if(moved<6){ // click -> select
      var i=idxFromX(svgPoint(e)); selectWeek(i);
    } else { // zoom
      var i0=idxFromX(a), i1=idxFromX(b);
      if(i1-i0>=1){ state.x0=Math.min(i0,i1); state.x1=Math.max(i0,i1); render(); }
    }
  });
  function showTip(e,i){
    var vis=METRICS.filter(function(m){return state.on.indexOf(m)>=0;});
    if(!vis.length){tip.style.display="none";return;}
    var m=DATA.variants[state.variant].metrics;
    var html='<div class="wk">'+WEEKS[i]+'</div>';
    vis.forEach(function(mk){
      var v=m[mk][i];
      html+='<div class="tr"><span class="n"><span class="sw" style="background:'+COLORS[mk]+'"></span>'+DATA.metricLabels[mk]+'</span><b>'+fmt(v,DATA.metricUnit[mk])+'</b></div>';
    });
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

  // variant + scale segments
  document.getElementById('variantSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.variant=b.dataset.v;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    render(); renderDetail(); buildDivLegend(); buildDivSummary(); buildDivNote();
  });
  document.getElementById('scaleSeg').addEventListener('click',function(e){
    var b=e.target.closest('button'); if(!b) return;
    state.scale=b.dataset.s;
    this.querySelectorAll('button').forEach(function(x){x.classList.toggle('active',x===b);});
    render();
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

  document.getElementById('range').textContent=WEEKS[0]+" → "+WEEKS[N-1];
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
