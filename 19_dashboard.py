#!/usr/bin/env python3
"""
Stage 19: Build the interactive meta-change dashboard (dashboard_meta.html).

Self-contained HTML (no external dependencies, no CDN). Reads pauper.db directly
so the dashboard always reflects the current crawl state.

Features (all user-approved):
  * Quarterly (primary) and monthly (secondary) granularity
  * Any two periods A/B, top-20 gainers + losers by field-share delta
  * Variant toggle: mainboard / main+side
  * Source filter: All / MTGO / Paper
  * Paper-weight slider (0.5x-5x): recomputes deltas with paper copies x weight
  * MTGO-vs-Paper share bars for both selected periods
  * Card trend chart (click any card in the tables)
  * Events sidebar: every MTGO + paper event in the data (optional A/B highlight)

Usage:
  py 19_dashboard.py
"""
import argparse
import importlib.util
import json
import os
import re
import sqlite3
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "pauper.db")
OUT = os.path.join(HERE, "dashboard_meta.html")

# Reuse the exact same queries + similarity code as stage 18 (single source of truth).
spec = importlib.util.spec_from_file_location("stage18", os.path.join(HERE, "18_quarterly_delta.py"))
stage18 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage18)

BASIC_LAND_NAMES = stage18.BASIC_LAND_NAMES
VARIANTS = stage18.VARIANTS


def build_payload(start, end):
    con = sqlite3.connect(DB, timeout=60)
    try:
        rows = stage18.load_all(con, start, end)
        rows_ranked = stage18.load_all_ranked(con, start, end)
        # Rich event list for the sidebar: every event actually in the analysis.
        event_list = []
        for row in con.execute(
                "SELECT e.event_date, COALESCE(e.name, 'Unknown'), e.player_count, "
                "COUNT(d.decktournamentid) "
                "FROM mtgo_events e JOIN mtgo_decks d ON d.event_id = e.event_id "
                "WHERE e.event_date BETWEEN ? AND ? "
                "GROUP BY e.event_id, e.event_date, e.name, e.player_count "
                "ORDER BY e.event_date", (start, end)):
            event_list.append({"source": "MTGO", "date": row[0], "name": row[1],
                               "players": row[2] or 0, "decks": row[3]})
        for row in con.execute(
                "SELECT p.event_date, COALESCE(p.name, 'Unknown'), p.player_count, "
                "COUNT(d.deck_ref) "
                "FROM paper_events p JOIN paper_decks d ON d.event_id = p.event_id "
                "WHERE p.event_date BETWEEN ? AND ? "
                "AND p.status IN ('decks_done','qualified') "
                "GROUP BY p.event_id, p.event_date, p.name, p.player_count "
                "ORDER BY p.event_date", (start, end)):
            event_list.append({"source": "Paper", "date": row[0], "name": row[1],
                               "players": row[2] or 0, "decks": row[3]})
    finally:
        con.close()
    if not rows:
        sys.exit("No card rows in range — run the crawls first.")

    period_cards, period_event, period_events, totals = stage18.build_tables(rows)
    months = sorted({p for (p, v, s) in period_events if "-Q" not in p})
    quarters = sorted({p for (p, v, s) in period_events if "-Q" in p})

    # month-level card maps: month -> variant -> source -> {card: copies}
    data = {}
    for (period, variant, source, card), copies in period_cards.items():
        if "-Q" in period:
            continue
        data.setdefault(period, {}).setdefault(variant, {}).setdefault(source, {})[card] = copies

    # Ranked (placement-weighted, 1/rank) maps — same shape as `data`. The dashboard
    # blends the two via the placement-weight slider w:
    #   value = (1 - w) * equal + w * ranked
    # This is exact because the per-deck weight is linear in w.
    period_cards_R, _pe, _pev, _tot = stage18.build_tables(rows_ranked)
    dataR = {}
    for (period, variant, source, card), copies in period_cards_R.items():
        if "-Q" in period:
            continue
        dataR.setdefault(period, {}).setdefault(variant, {}).setdefault(source, {})[card] = round(copies, 4)

    events = {}
    for (period, variant, source), evs in period_events.items():
        if "-Q" in period:
            continue
        events.setdefault(period, {})[source] = len(evs)

    sim = {}
    for variant in VARIANTS:
        sim[variant] = stage18.month_similarity(period_cards, months, variant)

    # #3: only complete periods are selectable. A month is complete once it is fully
    # in the past; a quarter is complete once its 3rd month is complete. (Today is
    # mid-month, so the current month and its quarter are excluded.)
    now = datetime.now()
    last_complete_month = (
        f"{now.year - 1}-12" if now.month == 1
        else f"{now.year}-{now.month - 1:02d}"
    )
    months = [m for m in months if m <= last_complete_month]
    quarters = [q for q in quarters
                if f"{q[:4]}-{int(q[6:]) * 3:02d}" <= last_complete_month]

    # Per-period totals (main+side, unweighted) for the period bar chart.
    period_totals = {}
    for (period, variant, source, card), copies in period_cards.items():
        if variant != "main+side":
            continue
        period_totals.setdefault(period, {"MTGO": 0, "Paper": 0})[source] += copies
    period_totals = {p: v for p, v in period_totals.items()
                     if ("-Q" not in p and p in months) or ("-Q" in p and p in quarters)}

    # Card metadata (cmc/type/colors/tags) from stage 21, restricted to the universe.
    cards = {}
    meta_path = os.path.join(HERE, "card_meta.json")
    if os.path.exists(meta_path):
        all_meta = json.load(open(meta_path, encoding="utf-8"))
        universe = set()
        for (period, variant, source, card) in period_cards.keys():
            universe.add(card)
        cards = {c: all_meta[c] for c in universe if c in all_meta}

    payload = {
        "months": months,
        "quarters": quarters,
        "data": data,
        "dataR": dataR,
        "events": events,
        "eventList": event_list,
        "similarity": sim,
        "periodTotals": period_totals,
        "cards": cards,
        "meta": {
            "start": start,
            "end": end,
            "top": 20,
            "minCopies": 10,
            "generated": datetime.now().isoformat(timespec="seconds"),
        },
    }
    return payload


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Pauper Meta Change Dashboard</title>
<style>
  :root{
    --bg:#f5f7fa; --panel:#ffffff; --panel2:#f0f3f8; --line:#dfe5ee;
    --text:#1a2332; --muted:#5c6a7d; --accent:#2563eb; --up:#15803d; --down:#dc2626;
    --mtgo:#2563eb; --paper:#d97706;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);
    font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;font-size:14px;line-height:1.5}
  .wrap{max-width:1440px;margin:0 auto;padding:24px 32px 80px}
  h1{font-size:26px;margin:8px 0 4px;font-weight:800;letter-spacing:-.02em}
  .sub{color:var(--muted);font-size:13px;margin-bottom:20px}
  .card{background:var(--panel);border:1px solid var(--line);border-radius:12px;
    padding:18px 22px;margin-bottom:18px;box-shadow:0 1px 3px rgba(15,23,42,.05)}
  .row{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-end}
  .lbl{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.07em;margin-bottom:6px;font-weight:600}
  .seg{display:inline-flex;background:var(--panel2);border:1px solid var(--line);
    border-radius:8px;overflow:hidden}
  .seg button{background:transparent;border:0;color:var(--muted);padding:8px 14px;
    cursor:pointer;font-size:13px;font-weight:600;transition:background .15s,color .15s}
  .seg button:hover{color:var(--text)}
  .seg button.active{background:var(--accent);color:#fff}
  select{background:var(--panel2);border:1px solid var(--line);color:var(--text);
    border-radius:8px;padding:8px 12px;font-size:13px}
  .weightbox{min-width:200px}
  input[type=range]{width:100%;accent-color:var(--accent)}
  .weightval{font-weight:700;font-variant-numeric:tabular-nums}
  .weights-panel{flex:0 0 auto;background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:232px;align-self:stretch}
  .weights-panel .wtitle{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);font-weight:700;margin-bottom:12px;display:flex;align-items:center;gap:6px}
  .weights-panel .wrow{margin-bottom:13px}
  .weights-panel .wrow:last-child{margin-bottom:0}
  .weights-panel .wrow .lbl{display:flex;align-items:center;gap:6px;margin-bottom:4px}
  .info{color:var(--accent);text-decoration:none;font-size:15px;line-height:1;width:18px;text-align:center;cursor:pointer}
  .info:hover{color:#1d4ed8}
  .tables{display:grid;grid-template-columns:1fr 1fr;gap:20px}
  @media(max-width:1000px){.tables{grid-template-columns:1fr}}
  .tables h3{font-size:15px;margin:0 0 10px;display:flex;align-items:center;gap:8px;font-weight:700}
  .dot-hi{width:10px;height:10px;border-radius:3px;background:var(--up);display:inline-block}
  .dot-lo{width:10px;height:10px;border-radius:3px;background:var(--down);display:inline-block}
  table{width:100%;border-collapse:collapse}
  th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);font-size:13px}
  th{color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.05em}
  td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
  tr.cardrow{cursor:pointer}
  tr.cardrow:hover td{background:var(--panel2)}
  tr.selcard td{background:#e3edfc}
  .pp-pos{color:var(--up);font-weight:700}
  .pp-neg{color:var(--down);font-weight:700}
  .legend{display:flex;gap:18px;margin-top:10px;font-size:12px;color:var(--muted);align-items:center;flex-wrap:wrap}
  .legend .sw{width:13px;height:10px;border-radius:3px;display:inline-block;margin-right:6px}
  .caveat{color:var(--muted);font-size:12px;margin-top:8px;line-height:1.5}
  .chartbox{position:relative;width:100%}
  svg{display:block;width:100%;height:auto}
  .gridline{stroke:var(--line);stroke-width:1}
  .axis{fill:var(--muted);font-size:11px}
  .series{fill:none;stroke-width:2.4;stroke-linejoin:round;stroke-linecap:round}
  .pt{fill:var(--accent)}
  .mark{stroke:#42506b;stroke-width:1.5;stroke-dasharray:4 4}
  .marklbl{fill:#42506b;font-size:11px;font-weight:700}
  .empty{color:var(--muted);font-size:13px;padding:12px 0}
  a{color:var(--accent);text-decoration:none}
  .foot{color:var(--muted);font-size:12px;margin-top:8px;line-height:1.6}
  .evlist{display:grid;grid-template-columns:1fr 1fr;gap:0 28px;max-height:400px;overflow:auto}
  .evcol h4{margin:10px 0 6px;font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);font-weight:600}
  .evrow{display:flex;justify-content:space-between;gap:10px;padding:5px 10px;border-radius:6px;font-size:12.5px}
  .evrow:hover{background:var(--panel2)}
  .evrow .evd{color:var(--muted);flex:0 0 72px;font-variant-numeric:tabular-nums}
  .evrow .evn{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .evrow .evs{color:var(--muted);flex:0 0 auto;font-variant-numeric:tabular-nums}
  @media(max-width:1000px){.evlist{grid-template-columns:1fr}}
  .aibtn{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:9px 16px;
    font-size:13px;font-weight:700;cursor:pointer;transition:filter .15s}
  .aibtn:disabled{opacity:.6;cursor:wait}
  .aibtn:hover{filter:brightness(.93)}
  .aiout{margin-top:12px;background:var(--panel2);border:1px solid var(--line);
    border-radius:8px;padding:14px 16px;line-height:1.6;font-size:13.5px;white-space:pre-wrap}
  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:14px}
  .statbox{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:12px 14px;box-shadow:0 1px 2px rgba(15,23,42,.04)}
  .statbox h4{margin:0 0 8px;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);font-weight:600}
  .statbox .srow2{display:flex;justify-content:space-between;font-size:12.5px;padding:2px 0}
  .statbox .srow2 .lbl2{color:var(--muted)}
  .statbox .srow2 .val-up{color:var(--up);font-weight:600}
  .statbox .srow2 .val-dn{color:var(--down);font-weight:600}
  .statbox .srow2 .val-net{font-weight:700}
  .trendline{display:flex;align-items:center;gap:8px;padding:4px 0;font-size:13px}
  .trendline .arrow{font-size:16px}
  .trendline .up{color:var(--up)}
  .trendline .dn{color:var(--down)}
  /* Card trend popup */
  .modal{position:fixed;inset:0;z-index:60;background:rgba(15,23,42,.45);display:flex;align-items:center;justify-content:center;padding:20px}
  .modal-card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px 22px;max-width:940px;width:100%;box-shadow:0 24px 70px rgba(15,23,42,.35)}
  .modal-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}
  .modal-head h3{margin:0;font-size:16px}
  .modal-close{background:none;border:0;font-size:28px;line-height:1;cursor:pointer;color:var(--muted);padding:0 6px;border-radius:6px}
  .modal-close:hover{color:var(--text);background:var(--panel2)}
  /* Timeline header + source breakdown (top-right) */
  .tl-top{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;flex-wrap:wrap}
  .tl-title{font-size:16px;font-weight:800;letter-spacing:-.01em}
  .tl-sub{color:var(--muted);font-size:12px;margin-top:2px}
  .tl-right{text-align:right;display:flex;flex-direction:column;gap:8px;align-items:flex-end}
  .tl-legend{display:flex;align-items:center;gap:12px;font-size:12px;color:var(--muted);flex-wrap:wrap;justify-content:flex-end}
  .tl-legend .lg{display:inline-flex;align-items:center;gap:6px}
  .tl-legend .lg .sw{width:12px;height:10px;border-radius:2px;display:inline-block}
  .tl-legend .lg-sep{width:1px;height:14px;background:var(--line)}
  .tl-legend .lg.a{color:var(--up);font-weight:800}
  .tl-legend .lg.b{color:#111827;font-weight:800}
  .tl-src{font-size:12.5px;line-height:1.9;font-variant-numeric:tabular-nums}
  .tl-src .sr{display:flex;align-items:center;gap:10px;justify-content:flex-end}
  .tl-src .badge{font-weight:800;width:16px;text-align:center}
  .tl-src .badge.a{color:var(--up)}
  .tl-src .badge.b{color:#111827}
  .tl-src .pl{color:var(--muted);min-width:74px;text-align:right}
  .tl-src .mt{color:var(--mtgo);font-weight:600;min-width:112px;text-align:right}
  .tl-src .pp{color:var(--paper);font-weight:600;min-width:96px;text-align:right}
  .tl-src .pct{color:var(--muted);min-width:84px;text-align:right}
  .tl-src .none{color:var(--muted)}
  /* Meta-shift stat rows + contributors tooltip + expand */
  .srow3{display:flex;align-items:baseline;gap:8px;font-size:12.5px;padding:3px 0}
  .srow3 .sk{flex:0 0 98px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .srow3 .sv{font-variant-numeric:tabular-nums;white-space:nowrap}
  .srow3 .sd{font-weight:700;min-width:54px;text-align:right;font-variant-numeric:tabular-nums}
  .contrib{cursor:help;color:var(--muted);font-size:13px;width:18px;text-align:center;flex:0 0 18px;line-height:1}
  .contrib:hover{color:var(--accent)}
  .expand{margin-top:8px;background:transparent;border:1px solid var(--line);color:var(--accent);
    border-radius:6px;padding:4px 11px;font-size:12px;font-weight:600;cursor:pointer;transition:background .15s}
  .expand:hover{background:var(--panel2)}
  .tip{position:absolute;z-index:60;display:none;background:#1a2332;color:#fff;
    border:1px solid #2b3a52;border-radius:8px;padding:10px 13px;font-size:12.5px;
    box-shadow:0 8px 24px rgba(15,23,42,.28);max-width:300px;pointer-events:none}
  .tip-title{font-size:10.5px;text-transform:uppercase;letter-spacing:.06em;color:#9fb0c9;margin-bottom:7px;font-weight:700}
  .tip-row{display:flex;justify-content:space-between;gap:16px;padding:2px 0}
  .tip-card{color:#e7edf5;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .tip-up{color:#4ade80;font-weight:700;font-variant-numeric:tabular-nums}
  .tip-dn{color:#f87171;font-weight:700;font-variant-numeric:tabular-nums}
  .aiwarn{color:#92400e;background:#fef3c7;border:1px solid #fde68a;border-radius:8px;
    padding:9px 12px;font-size:12.5px;margin-bottom:10px;line-height:1.5}
</style>
</head>
<body>
<div class="wrap">
  <h1>Pauper Meta Change Dashboard</h1>
  <div class="sub" id="subline"></div>

  <div class="card">
    <div class="tl-top">
      <div class="tl-left">
        <div class="tl-title">Timeline</div>
        <div class="tl-sub">Copies played per period &middot; click a bar to set A/B &middot; click a selected bar to remove it</div>
      </div>
      <div class="tl-right">
        <div class="tl-src" id="srcCounts"></div>
      </div>
    </div>
    <div class="row" style="margin-top:16px;align-items:stretch">
      <div style="flex:1;display:flex;flex-wrap:wrap;gap:16px;align-items:flex-end">
        <div>
          <div class="lbl">Granularity</div>
          <div class="seg" id="granSeg">
            <button data-g="quarter">Quarterly</button>
            <button data-g="month" class="active">Monthly</button>
          </div>
        </div>
        <div>
          <div class="lbl">Variant</div>
          <div class="seg" id="varSeg">
            <button data-v="main+side" class="active">Main + Side</button>
            <button data-v="main">Mainboard</button>
            <button data-v="side">Sideboard</button>
          </div>
        </div>
        <div>
          <div class="lbl">Source</div>
          <div class="seg" id="srcSeg">
            <button data-s="All" class="active">All</button>
            <button data-s="MTGO">MTGO</button>
            <button data-s="Paper">Paper</button>
          </div>
        </div>
        <div>
          <div class="lbl">Period A</div>
          <select id="selA"></select>
        </div>
        <div>
          <div class="lbl">Period B</div>
          <select id="selB"></select>
        </div>
      </div>
    </div>
    <div class="chartbox" style="margin-top:16px">
      <svg id="periodBars" viewBox="0 0 1080 170" preserveAspectRatio="xMidYMid meet"></svg>
    </div>
    <div class="caveat" id="scopeNote"></div>
  </div>

  <div class="tip" id="tip"></div>

  <div class="card">
    <div class="tables">
      <div>
        <h3><span class="dot-hi"></span>Gainers (A &rarr; B)</h3>
        <table id="gaintable">
          <thead><tr><th>#</th><th>Card</th><th>Type &middot; CMC</th><th class="num">Copies A&rarr;B</th><th class="num">pct A</th><th class="num">pct B</th><th class="num">&Delta; pp</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
      <div>
        <h3><span class="dot-lo"></span>Losers (A &rarr; B)</h3>
        <table id="losstable">
          <thead><tr><th>#</th><th>Card</th><th>Type &middot; CMC</th><th class="num">Copies A&rarr;B</th><th class="num">pct A</th><th class="num">pct B</th><th class="num">&Delta; pp</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </div>
    <div class="caveat">Top 20 by field-share change (pp). Click a card for its trend.</div>
  </div>

  <div class="card" id="statsCard" style="display:none">
    <h3 style="margin:0 0 4px;font-size:15px">Meta Shift: A &rarr; B (share of field)</h3>
    <div class="caveat" style="margin-bottom:12px">Each category's share of all copies, A vs B, with the change in pp. Weighted by copies, whole field (respects variant / source / weights).</div>
    <div class="stats" id="statsGrid"></div>
  </div>

  <div class="card" id="topCardsCard">
    <h3 style="margin:0 0 4px;font-size:15px">Top 25 cards per period</h3>
    <div class="caveat" style="margin-bottom:12px">Most-played cards in each selected period, by copies under current settings.</div>
    <div class="tables" id="topCardsGrid"></div>
  </div>

  <div class="card">
    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
      <button id="aiBtn" class="aibtn">AI analysis (local)</button>
      <span class="lbl" style="margin:0">port</span>
      <input id="aiPort" type="number" min="1" max="65535" value="1234" style="width:80px;background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:8px;padding:6px 10px;font-size:13px"/>
      <span class="lbl" style="margin:0">max tokens</span>
      <input id="aiMax" type="number" min="256" max="32768" step="256" value="4000" style="width:96px;background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:8px;padding:6px 10px;font-size:13px"/>
      <span class="lbl" style="margin:0">api key</span>
      <input id="aiKey" type="password" placeholder="(if set in LM Studio)" style="width:160px;background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:8px;padding:6px 10px;font-size:13px"/>
      <span class="caveat" style="margin:0">Local-only, no cloud.</span>
    </div>
    <details style="margin-top:8px">
      <summary style="cursor:pointer;color:var(--muted);font-size:12.5px">How to start the LM Studio local server</summary>
      <div class="caveat" style="margin-top:6px">
        1. In LM Studio, load a chat model (<b>Models</b> tab → pick a model → <b>Load</b>).<br/>
        2. Open the <b>Developer</b> tab (left sidebar) and start the <b>Local Server</b> (toggle it on). The default port is <b>1234</b>.<br/>
        3. Check the <b>Server Logs</b> for the line <span style="font-family:monospace">listening on http://127.0.0.1:PORT</span>. If it isn't 1234, type that port in the box above.<br/>
        4. If LM Studio has an <b>API key</b> enabled (Developer tab → Server settings), paste that key into the <b>api key</b> box — otherwise requests fail with <span style="font-family:monospace">401 Invalid API Key</span>.<br/>
        5. Keep the server running. Quick check: open <span style="font-family:monospace">http://localhost:PORT/v1/models</span> in a browser — should list your model(s).<br/>
        6. <b>Reasoning models</b> (e.g. QwQ, R1, DeepSeek-R1) spend tokens on hidden thinking before answering. If you get an empty answer, raise <b>max tokens</b> (e.g. 4000+) and try again.
      </div>
    </details>
    <div id="aiOut" class="aiout" style="display:none"></div>
  </div>

  <div class="modal" id="trendModal" style="display:none">
    <div class="modal-card">
      <div class="modal-head">
        <h3 id="trendTitle"></h3>
        <button id="trendClose" class="modal-close" title="Close" aria-label="Close">&times;</button>
      </div>
      <div class="chartbox">
        <svg id="trend" viewBox="0 0 1080 300" preserveAspectRatio="xMidYMid meet"></svg>
      </div>
      <div class="caveat" id="trendNote"></div>
    </div>
  </div>

  <div class="card">
    <h3 style="margin:0 0 6px;font-size:15px">Events <span id="evcount" style="color:var(--muted);font-weight:400;font-size:13px"></span></h3>
    <div class="evlist" id="evlist"></div>
  </div>

  <div class="weights-panel" style="max-width:520px">
    <div class="wtitle">Weights (power-user) <a class="info" href="#about-weights" title="What do these weights do?">&#9432;</a></div>
    <div class="wrow">
      <div class="lbl">Paper weight <span class="weightval" id="wval">1.00&times;</span></div>
      <input type="range" id="wslider" min="0.5" max="5" step="0.25" value="1"/>
    </div>
    <div class="wrow">
      <div class="lbl">Placement weight <span class="weightval" id="pval">0%</span></div>
      <input type="range" id="pslider" min="0" max="1" step="0.05" value="0"/>
    </div>
  </div>

  <div class="card" id="about-weights">
    <h3 style="margin:0 0 8px;font-size:15px">About the weights</h3>
    <div class="caveat">
      <b>Paper weight</b> &mdash; when Source is <b>All</b>, each paper copy counts this many times relative to one MTGO copy (default 1&times; = equal). Raise it to weigh paper events more heavily; it affects the bar chart, the source counts, and every table.<br/>
      <b>Placement weight</b> &mdash; 0% treats every finish equally (a 1st-place deck counts the same as a 16th). Higher values give better finishes more weight (a 1st place counts more than a 16th). 100% = maximum finish-weighting.
    </div>
  </div>

  <div class="foot" id="foot"></div>
</div>

<script id="data" type="application/json">__DATA_JSON__</script>
<script>
(function(){
  "use strict";
  var DATA = JSON.parse(document.getElementById("data").textContent);
  var MONTHS = DATA.months;
  var QUARTERS = DATA.quarters;
  var META = DATA.meta;
  var TOP = META.top, MINC = META.minCopies;
  var EVENTS = DATA.eventList || [];

  var state = {
    gran: "month",
    variant: "main+side",
    source: "All",
    weight: 1,
    pw: 0,
    a: null, b: null,
    selCard: null
  };

  // Shared tooltip + expand state (populated by renderStats / renderTopCards)
  var tipData = {};
  var expanded = {};
  var boxItems = {};

  function periods(){ return state.gran === "quarter" ? QUARTERS : MONTHS; }

  function periodList(p){
    // months contained in a period (quarter -> its 3 months; month -> itself)
    if (p.indexOf("-Q") >= 0) {
      var y = p.slice(0,4), q = parseInt(p.slice(6), 10);
      var out = [];
      for (var m = (q-1)*3+1; m <= q*3; m++) {
        var mm = (m < 10 ? "0" + m : "" + m);
        out.push(y + "-" + mm);
      }
      return out;
    }
    return [p];
  }

  // blended copies for one card in one month+source: (1-pw)*equal + pw*rank-weighted
  function msrc(m, src, card){
    var e = 0, r = 0;
    var d = DATA.data[m];
    if (d && d[state.variant] && d[state.variant][src]) e = d[state.variant][src][card] || 0;
    var dr = DATA.dataR[m];
    if (dr && dr[state.variant] && dr[state.variant][src]) r = dr[state.variant][src][card] || 0;
    return (1 - state.pw) * e + state.pw * r;
  }

  // weighted copies for one card in one period under current variant/source/weight
  function cardCopies(period, card){
    var tot = 0;
    periodList(period).forEach(function(m){
      if (state.source === "All") {
        tot += msrc(m, "MTGO", card) + state.weight * msrc(m, "Paper", card);
      } else {
        tot += msrc(m, state.source, card);
      }
    });
    return tot;
  }

  function periodCards(period){
    // map card -> weighted copies, for current variant/source/placement weight
    var out = {};
    periodList(period).forEach(function(m){
      var d = DATA.data[m];
      if (!d || !d[state.variant]) return;
      var add = function(src, w){
        var c = d[state.variant][src];
        if (!c) return;
        var dr = DATA.dataR[m];
        var cR = (dr && dr[state.variant] && dr[state.variant][src]) || {};
        for (var k in c) {
          var e = c[k], r = cR[k] || 0;
          out[k] = (out[k] || 0) + ((1 - state.pw) * e + state.pw * r) * w;
        }
      };
      if (state.source === "All") { add("MTGO", 1); add("Paper", state.weight); }
      else add(state.source, 1);
    });
    return out;
  }

  function totalOf(map){ var t = 0; for (var k in map) t += map[k]; return t; }

  function computePair(){
    var A = periodCards(state.a), B = periodCards(state.b);
    var tA = totalOf(A), tB = totalOf(B);
    var universe = {};
    for (var k in A) if (A[k] >= MINC) universe[k] = true;
    for (var j in B) if (B[j] >= MINC) universe[j] = true;
    var recs = [];
    for (var c in universe){
      var ca = A[c] || 0, cb = B[c] || 0;
      var pa = tA ? 100 * ca / tA : 0, pb = tB ? 100 * cb / tB : 0;
      recs.push({card: c, ca: ca, cb: cb, pa: pa, pb: pb, d: pb - pa});
    }
    recs.sort(function(x, y){ return (y.d - x.d) || (x.card < y.card ? -1 : 1); });
    return {A: A, B: B, tA: tA, tB: tB, recs: recs};
  }

  function esc(s){
    return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  }
  function fmt(n){ return Math.round(n).toLocaleString("en-US"); }

  function renderTables(res){
    var gainers = res.recs.slice(0, TOP);
    var losers = res.recs.slice(-TOP).reverse();
    function rows(list, id){
      var tb = document.querySelector("#" + id + " tbody");
      var html = "";
      list.forEach(function(r, i){
        var cls = (r.card === state.selCard) ? ' class="cardrow selcard"' : ' class="cardrow"';
        var cm = (DATA.cards && DATA.cards[r.card]) || null;
        var tcm = cm ? esc(cm.type || "?") + " &middot; " + (cm.cmc === undefined || cm.cmc === null ? "?" : cm.cmc) : "";
        html += "<tr" + cls + ' data-card="' + esc(r.card) + '">'
          + "<td>" + (i+1) + "</td>"
          + "<td>" + esc(r.card) + "</td>"
          + "<td style='color:var(--muted);white-space:nowrap;font-size:12px'>" + tcm + "</td>"
          + "<td class='num'>" + fmt(r.ca) + " &rarr; " + fmt(r.cb) + "</td>"
          + "<td class='num'>" + r.pa.toFixed(2) + "%</td>"
          + "<td class='num'>" + r.pb.toFixed(2) + "%</td>"
          + "<td class='num " + (r.d >= 0 ? "pp-pos" : "pp-neg") + "'>"
          + (r.d >= 0 ? "+" : "") + r.d.toFixed(2) + "</td></tr>";
      });
      if (!list.length) html = "<tr><td colspan='7' class='empty'>No cards meet the threshold.</td></tr>";
      tb.innerHTML = html;
    }
    rows(gainers, "gaintable");
    rows(losers, "losstable");
  }

  function renderStats(res){
    var cardEl = document.getElementById("statsCard");
    if (!cardEl) return;
    var tA = res.tA, tB = res.tB;
    if (!tA || !tB) { cardEl.style.display = "none"; return; }
    tipData = {};
    function meta(c){ return (DATA.cards && DATA.cards[c]) || null; }
    function cmcBucket(cm){
      if(cm.cmc == null) return "Land/0";
      var c = Math.round(cm.cmc);
      if(c <= 1) return "0-1"; if(c === 2) return "2"; if(c === 3) return "3";
      if(c === 4) return "4"; if(c === 5) return "5"; return "6+";
    }
    var CMC_ORDER = ["Land/0", "0-1", "2", "3", "4", "5", "6+"];
    var MINPP = 0.1;
    // Aggregate each category's copies across the WHOLE field for A and B.
    var agg = {};
    function add(group, key, r){
      var id = group + "|" + key;
      if(!agg[id]) agg[id] = { g: group, k: key, sA: 0, sB: 0, contrib: [] };
      agg[id].sA += r.ca; agg[id].sB += r.cb;
      agg[id].contrib.push(r);
    }
    res.recs.forEach(function(r){
      var cm = meta(r.card); if(!cm) return;
      if(cm.type) add("type", cm.type, r);
      if(cm.type2) add("type2", cm.type2, r);
      add("cmc", cmcBucket(cm), r);
      (cm.tags||[]).forEach(function(t){ add("tag", t, r); });
    });

    function rowsFor(group, order, minPP){
      var items = Object.keys(agg).filter(function(id){ return agg[id].g === group; })
        .map(function(id){
          var a = agg[id];
          var sA = 100*a.sA/tA, sB = 100*a.sB/tB;
          var top5 = a.contrib.slice().sort(function(x, y){ return Math.abs(y.d) - Math.abs(x.d); }).slice(0, 5);
          return { k: a.k, sA: sA, sB: sB, d: sB - sA, top5: top5 };
        })
        .filter(function(x){ return (x.sA + x.sB) > 0.0001 && Math.abs(x.d) > minPP; });
      items.sort(function(x, y){
        if (order) {
          var xi = order.indexOf(x.k), yi = order.indexOf(y.k);
          if (xi < 0) xi = 999; if (yi < 0) yi = 999;
          if (xi !== yi) return xi - yi;
        }
        return Math.abs(y.d) - Math.abs(x.d);
      });
      return items;
    }

    function fmtPP(x){ return (x >= 0 ? "+" : "") + x.toFixed(1) + "pp"; }
    function rowHtml(it, group){
      var cls = it.d > 0.005 ? "pp-pos" : (it.d < -0.005 ? "pp-neg" : "");
      return "<div class='srow3'>"
        + "<span class='sk'>" + esc(it.k) + "</span>"
        + "<span class='sv'>" + it.sA.toFixed(1) + "% &rarr; " + it.sB.toFixed(1) + "%</span>"
        + "<span class='sd " + cls + "'>" + fmtPP(it.d) + "</span>"
        + "<span class='contrib' data-g='" + esc(group) + "' data-k='" + esc(it.k) + "'>&#9432;</span>"
        + "</div>";
    }
    function boxBody(group, items){
      var limit = expanded[group] ? items.length : 6;
      var shown = items.slice(0, limit);
      var body = shown.length
        ? shown.map(function(it){ return rowHtml(it, group); }).join("")
        : "<div class='srow3'><span class='sk'>&mdash;</span></div>";
      var btn = "";
      if (items.length > 6) {
        var label = expanded[group] ? "Show less" : "Show all " + items.length;
        btn = "<button class='expand' data-g='" + esc(group) + "'>" + label + "</button>";
      }
      return body + btn;
    }
    function box(title, group, order, minPP){
      var items = rowsFor(group, order, minPP);
      items.forEach(function(it){
        tipData[group + "|" + it.k] = {
          title: it.k + " &middot; " + it.sA.toFixed(1) + "% &rarr; " + it.sB.toFixed(1) + "%",
          rows: it.top5
        };
      });
      boxItems[group] = { render: function(){ return boxBody(group, items); } };
      return "<div class='statbox' data-box='" + esc(group) + "'><h4>" + esc(title) + "</h4>"
        + "<div class='statbody'>" + boxBody(group, items) + "</div></div>";
    }

    // Top 5 meta trends as the 4th column (playstyle tags by |Δpp|, |Δ| > 0.1pp).
    function trendsBox(){
      var tagTrends = rowsFor("tag", null, MINPP).slice(0, 5);
      var body = tagTrends.length ? tagTrends.map(function(t){
        var up = t.d >= 0;
        return "<div class='srow3'>"
          + "<span class='sk'><span class='" + (up ? "pp-pos" : "pp-neg") + "'>" + (up ? "\u25b2" : "\u25bc") + "</span> " + esc(t.k) + "</span>"
          + "<span class='sv'>" + t.sA.toFixed(1) + "% &rarr; " + t.sB.toFixed(1) + "%</span>"
          + "<span class='sd " + (up ? "pp-pos" : "pp-neg") + "'>" + (up ? "+" : "") + t.d.toFixed(1) + "pp</span>"
          + "<span class='contrib' data-g='tag' data-k='" + esc(t.k) + "'>&#9432;</span>"
          + "</div>";
      }).join("") : "<div class='srow3'><span class='sk'>&mdash; No trends &mdash;</span></div>";
      return "<div class='statbox' data-box='trends'><h4>Top 5 meta trends</h4><div class='statbody'>" + body + "</div></div>";
    }

    document.getElementById("statsGrid").innerHTML =
      box("Primary type", "type", null, MINPP) +
      box("CMC", "cmc", CMC_ORDER, 0) +
      box("Playstyle tags", "tag", null, MINPP) +
      trendsBox();
    cardEl.style.display = "";
  }

  // Shared tooltip driver for .contrib markers (stats boxes + trend list)
  function tipShow(el, ev){
    var tip = document.getElementById("tip");
    var td = tipData[el.getAttribute("data-g") + "|" + el.getAttribute("data-k")];
    if (!tip || !td || !td.rows.length) return;
    var html = "<div class='tip-title'>" + td.title + " &middot; top contributors</div>";
    td.rows.forEach(function(r){
      html += "<div class='tip-row'><span class='tip-card'>" + esc(r.card) + "</span>"
        + "<span class='" + (r.d >= 0 ? "tip-up" : "tip-dn") + "'>" + (r.d >= 0 ? "+" : "") + r.d.toFixed(1) + "pp</span></div>";
    });
    tip.innerHTML = html;
    tip.style.display = "block";
    tipMove(ev);
  }
  function tipMove(ev){
    var tip = document.getElementById("tip");
    if (!tip || tip.style.display === "none") return;
    var pad = 14;
    var x = ev.pageX + pad, y = ev.pageY + pad;
    var vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
    var sw = window.pageXOffset, sh = window.pageYOffset;
    if (x + tip.offsetWidth > sw + vw - 8) x = ev.pageX - tip.offsetWidth - pad;
    if (y + tip.offsetHeight > sh + vh - 8) y = ev.pageY - tip.offsetHeight - pad;
    if (x < sw + 8) x = sw + 8;
    if (y < sh + 8) y = sh + 8;
    tip.style.left = x + "px";
    tip.style.top = y + "px";
  }
  function tipHide(){
    var tip = document.getElementById("tip");
    if (tip) tip.style.display = "none";
  }

  // Weighted MTGO vs Paper totals for a period, respecting variant / source / paper weight / placement weight.
  function srcTotals(period){
    var mt = 0, pp = 0;
    periodList(period).forEach(function(m){
      var d = DATA.data[m];
      if (!d || !d[state.variant]) return;
      var dr = DATA.dataR[m];
      function add(src, w){
        var c = d[state.variant][src];
        if (!c) return;
        var cR = (dr && dr[state.variant] && dr[state.variant][src]) || {};
        var s = 0;
        for (var k in c) { var e = c[k], r = cR[k] || 0; s += (1 - state.pw) * e + state.pw * r; }
        if (src === "MTGO") mt += s * w; else pp += s * w;
      }
      if (state.source === "All") { add("MTGO", 1); add("Paper", state.weight); }
      else if (state.source === "MTGO") { add("MTGO", 1); }
      else { add("Paper", 1); }
    });
    return { mt: mt, pp: pp };
  }

  function renderSrcCounts(){
    var el = document.getElementById("srcCounts");
    if (!el) return;
    function row(period, badge, cls){
      if (!period) return "";
      var c = srcTotals(period);
      var tot = c.mt + c.pp;
      var pct = tot ? Math.round(100 * c.mt / tot) : 0;
      return "<div class='sr'><span class='badge " + cls + "'>" + badge + "</span>"
        + "<span class='pl'>" + esc(period) + "</span>"
        + "<span class='mt'>" + fmt(c.mt) + " MTGO</span>"
        + "<span class='pp'>" + fmt(c.pp) + " Paper</span>"
        + "<span class='pct'>(" + pct + "% MTGO)</span></div>";
    }
    var html = row(state.a, "A", "a") + row(state.b, "B", "b");
    el.innerHTML = html || "<div class='sr'><span class='none'>Select periods to see source breakdown</span></div>";
  }

  function renderTrend(){
    var card = state.selCard;
    var cardEl = document.getElementById("trendModal");
    if (!card) { cardEl.style.display = "none"; return; }
    cardEl.style.display = "flex";
    document.getElementById("trendTitle").textContent =
      card + " — share of field, " + state.variant + " / " + state.source
      + (state.source === "All" && state.weight !== 1 ? " (paper weight " + state.weight + "x)" : "");
    var ps = periods();
    var pts = [];
    ps.forEach(function(p){
      var map = periodCards(p);
      var t = totalOf(map);
      pts.push({p: p, v: t ? 100 * (map[card] || 0) / t : 0});
    });
    var W = 1080, H = 300, L = 55, R = 20, T = 18, B = 46;
    var maxV = 0;
    pts.forEach(function(q){ if (q.v > maxV) maxV = q.v; });
    maxV = Math.max(maxV * 1.15, 0.5);
    function x(i){ return L + (ps.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (ps.length - 1)); }
    function y(v){ return T + (H - T - B) * (1 - v / maxV); }
    var svg = "";
    var steps = 4;
    for (var s = 0; s <= steps; s++) {
      var vv = maxV * s / steps, yy = y(vv);
      svg += "<line class='gridline' x1='" + L + "' y1='" + yy + "' x2='" + (W - R) + "' y2='" + yy + "'/>";
      svg += "<text class='axis' x='" + (L - 8) + "' y='" + (yy + 4) + "' text-anchor='end'>" + vv.toFixed(1) + "%</text>";
    }
    var every = Math.ceil(ps.length / 18);
    ps.forEach(function(p, i){
      if (i % every === 0) {
        svg += "<text class='axis' x='" + x(i) + "' y='" + (H - B + 18) + "' text-anchor='middle'>" + esc(p) + "</text>";
      }
    });
    var d = "";
    pts.forEach(function(q, i){ d += (i ? "L" : "M") + x(i).toFixed(1) + " " + y(q.v).toFixed(1) + " "; });
    svg += "<path class='series' d='" + d + "'/>";
    // A / B markers
    [state.a, state.b].forEach(function(p){
      var idx = ps.indexOf(p);
      if (idx < 0) return;
      var lab = p === state.a ? "A" : "B";
      svg += "<line class='mark' x1='" + x(idx) + "' y1='" + T + "' x2='" + x(idx) + "' y2='" + (H - B) + "'/>";
      svg += "<text class='marklbl' x='" + x(idx) + "' y='" + (T - 5) + "' text-anchor='middle'>" + lab + "</text>";
    });
    pts.forEach(function(q, i){ svg += "<circle class='pt' cx='" + x(i) + "' cy='" + y(q.v) + "' r='4'/>"; });
    document.getElementById("trend").innerHTML = svg;
    document.getElementById("trendNote").textContent =
      "Weighted copies under current settings (variant: " + state.variant +
      ", source: " + state.source + "). Dashed lines mark periods A and B.";
  }

  function fillPeriodSelects(){
    var ps = periods();
    var a = document.getElementById("selA"), b = document.getElementById("selB");
    var html = "<option value=''>—</option>";
    ps.forEach(function(p){ html += "<option value='" + p + "'>" + p + "</option>"; });
    a.innerHTML = html; b.innerHTML = html;
    // Default: last two complete periods
    if (!state.a) state.a = ps[ps.length - 2] || ps[0];
    if (!state.b) state.b = ps[ps.length - 1];
    a.value = state.a || ""; b.value = state.b || "";
  }

  function renderPeriodChart(){
    var ps = periods();
    var el = document.getElementById("periodBars");
    if (!el) return;
    var pt = {};
    ps.forEach(function(p){ pt[p] = srcTotals(p); });
    var W = 1080, H = 170, L = 58, R = 10, T = 18, B = 42;
    var plotW = W - L - R, plotH = H - T - B;
    var maxV = 0;
    ps.forEach(function(p){
      var t = pt[p] || {};
      var tot = (t.mt || 0) + (t.pp || 0);
      if (tot > maxV) maxV = tot;
    });
    if (maxV <= 0) maxV = 1;
    var n = ps.length;
    var bw = plotW / n;
    var barW = Math.min(bw * 0.7, 44);
    function y(v){ return T + plotH * (1 - v / maxV); }
    function tick(v){
      if (v >= 1000000) return (v / 1000000).toFixed(1) + "M";
      if (v >= 1000) return (v / 1000).toFixed(0) + "k";
      return String(Math.round(v));
    }
    var svg = "";
    for (var s = 0; s <= 4; s++) {
      var vv = maxV * s / 4, yy = y(vv);
      svg += "<line class='gridline' x1='" + L + "' y1='" + yy + "' x2='" + (W - R) + "' y2='" + yy + "'/>";
      svg += "<text class='axis' x='" + (L - 8) + "' y='" + (yy + 4) + "' text-anchor='end'>" + tick(vv) + "</text>";
    }
    function shortLabel(p){
      if (p.indexOf("-Q") >= 0) return p.slice(0,4) + " Q" + p.slice(6);
      var y = p.slice(0,4), m = parseInt(p.slice(5),10);
      var names=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
      return names[m-1] + " " + y.slice(2);
    }
    var every = Math.ceil(n / 20);
    ps.forEach(function(p, i){
      var t = pt[p] || {};
      var m = t.mt || 0, pp = t.pp || 0;
      var x = L + bw * i + (bw - barW) / 2;
      var hM = plotH * m / maxV, hP = plotH * pp / maxV;
      var yM = T + plotH - hM;
      var yP = yM - hP;
      var stroke = (p === state.a) ? "#15803d" : (p === state.b) ? "#111827" : null;
      svg += "<g class='pbar' data-p='" + esc(p) + "' style='cursor:pointer'>";
      svg += "<rect x='" + x.toFixed(1) + "' y='" + yM.toFixed(1) + "' width='" + barW.toFixed(1) + "' height='" + Math.max(hM, 0.5).toFixed(1) + "' fill='#2563eb' rx='2'/>";
      if (hP > 0.5) svg += "<rect x='" + x.toFixed(1) + "' y='" + yP.toFixed(1) + "' width='" + barW.toFixed(1) + "' height='" + hP.toFixed(1) + "' fill='#d97706' rx='2'/>";
      if (stroke) svg += "<rect x='" + (x - 2).toFixed(1) + "' y='" + (yP - 2).toFixed(1) + "' width='" + (barW + 4).toFixed(1) + "' height='" + (hM + hP + 4).toFixed(1) + "' fill='none' stroke='" + stroke + "' stroke-width='2.5' rx='3'/>";
      if (p === state.a) svg += "<text x='" + (x + barW / 2).toFixed(1) + "' y='" + (yP - 8).toFixed(1) + "' text-anchor='middle' font-size='12' font-weight='800' fill='#15803d'>A</text>";
      if (p === state.b) svg += "<text x='" + (x + barW / 2).toFixed(1) + "' y='" + (yP - 8).toFixed(1) + "' text-anchor='middle' font-size='12' font-weight='800' fill='#111827'>B</text>";
      if (i % every === 0) {
        svg += "<text class='axis' x='" + (x + barW / 2).toFixed(1) + "' y='" + (H - B + 16) + "' text-anchor='middle'>" + esc(shortLabel(p)) + "</text>";
      }
      svg += "</g>";
    });
    el.innerHTML = svg;
    Array.prototype.forEach.call(el.querySelectorAll("g.pbar"), function(g){
      g.addEventListener("click", function(){ periodBarClick(g.getAttribute("data-p")); });
    });
  }

  function periodBarClick(p){
    var ps = periods();
    var idx = ps.indexOf(p);
    if (idx < 0) return;
    // Toggle: if already selected, deselect
    if (p === state.a) { state.a = null; }
    else if (p === state.b) { state.b = null; }
    else {
      // Not selected — add it
      if (state.a && state.b) {
        // Have 2 — replace the one further from clicked
        var aI = ps.indexOf(state.a), bI = ps.indexOf(state.b);
        if (Math.abs(idx - aI) >= Math.abs(idx - bI)) state.a = p; else state.b = p;
      } else if (state.a) {
        // Have 1 (a) — add p, sort
        if (idx < ps.indexOf(state.a)) { state.b = state.a; state.a = p; }
        else { state.b = p; }
      } else if (state.b) {
        // Have 1 (b) — add p, sort
        if (idx < ps.indexOf(state.b)) { state.a = p; }
        else { state.a = state.b; state.b = p; }
      } else {
        state.a = p;
      }
      // Ensure A is before B
      if (state.a && state.b && ps.indexOf(state.a) > ps.indexOf(state.b)) {
        var tmp = state.a; state.a = state.b; state.b = tmp;
      }
    }
    // Sync dropdowns
    if (state.a) document.getElementById("selA").value = state.a;
    if (state.b) document.getElementById("selB").value = state.b;
    render();
  }

  function buildAIPrompt(res){
    var top = 10;
    var g = res.recs.slice(0, top);
    var l = res.recs.slice(-top).reverse();
    function fmtList(list){
      return list.map(function(r){
        return r.card + " (" + r.pa.toFixed(1) + "% to " + r.pb.toFixed(1) + "%, "
          + (r.d >= 0 ? "+" : "") + r.d.toFixed(1) + "pp)";
      }).join("; ");
    }
    var lines = [];
    lines.push("You are an expert Magic: The Gathering Pauper format analyst.");
    lines.push("Below are the biggest movers in field share (percent of total copies) between two periods.");
    lines.push("GAINERS (A to B): " + fmtList(g));
    lines.push("LOSERS (A to B): " + fmtList(l));
    lines.push("Period A: " + state.a + " (about " + Math.round(res.tA).toLocaleString("en-US") + " total copies).");
    lines.push("Period B: " + state.b + " (about " + Math.round(res.tB).toLocaleString("en-US") + " total copies).");
    lines.push("Settings: variant " + state.variant + ", source " + state.source
      + (state.source === "All" ? ", paper weight " + state.weight + "x" : "")
      + (state.pw > 0 ? ", placement weight " + Math.round(state.pw * 100) + "% (better finishes count more)" : "") + ".");
    lines.push("In 4-6 sentences, explain which archetypes or strategies are likely rising and falling, "
      + "and why (card synergies, recent set releases, bans/edicts, tech shifts). Be specific to the cards listed.");
    return lines.join("\n");
  }

  function aiPort(){
    var v = parseInt(document.getElementById("aiPort").value, 10);
    return (v > 0) ? v : 1234;
  }

  function aiHelpHtml(port){
    return "<br/><b>How to start the LM Studio local server:</b><br/>"
      + "1. Load a chat model (Models tab &rarr; pick a model &rarr; <b>Load</b>).<br/>"
      + "2. Open <b>Developer</b> &rarr; <b>Local Server</b> (left sidebar) and toggle it on. Default port is <b>1234</b>.<br/>"
      + "3. Check the <b>Server Logs</b> for the actual port (e.g. <span style='font-family:monospace'>listening on http://127.0.0.1:1234</span>). If it differs, type it in the port box above.<br/>"
      + "4. If LM Studio has an <b>API key</b> enabled (Developer &rarr; Server settings), paste it into the <b>api key</b> box &mdash; otherwise requests fail with <span style='font-family:monospace'>401 Invalid API Key</span>.<br/>"
      + "5. <b>Reasoning models</b> spend tokens on hidden thinking first. If the answer comes back empty, raise <b>max tokens</b> (e.g. 4000+) and retry.<br/>"
      + "6. Keep the server running. Quick check: <span style='font-family:monospace'>http://localhost:" + port + "/v1/models</span> should return JSON.";
  }

  function aiHeaders(){
    var h = { "Content-Type": "application/json" };
    var key = (document.getElementById("aiKey").value || "").trim();
    if (key) h["Authorization"] = "Bearer " + key;
    return h;
  }

  function aiAnalyze(){
    var out = document.getElementById("aiOut");
    var btn = document.getElementById("aiBtn");
    var port = aiPort();
    var base = "http://localhost:" + port;
    out.style.display = "";
    out.textContent = "Checking local server at " + base + " ...";
    btn.disabled = true;
    function done(){ btn.disabled = false; }
    function fail(html){ out.innerHTML = html; }
    var c1 = new AbortController();
    var t1 = setTimeout(function(){ c1.abort(); }, 5000);
    fetch(base + "/v1/models", { signal: c1.signal, headers: aiHeaders() })
      .then(function(r){
        clearTimeout(t1);
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function(j){
        var models = (j && j.data) ? j.data.map(function(m){ return m.id; }) : [];
        if (!models.length) throw { code: "no-models" };
        out.textContent = "Thinking... (local model: " + models[0] + ")";
        var res = computePair();
        var prompt = buildAIPrompt(res);
        var c2 = new AbortController();
        var t2 = setTimeout(function(){ c2.abort(); }, 180000);
        fetch(base + "/v1/chat/completions", {
          method: "POST",
          headers: aiHeaders(),
          body: JSON.stringify({
            model: models[0],
            messages: [{ role: "user", content: prompt }],
            temperature: 0.4,
            max_tokens: parseInt(document.getElementById("aiMax").value, 10) || 4000
          }),
          signal: c2.signal
        })
          .then(function(r){ if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function(j2){
            clearTimeout(t2);
            var msg = (j2 && j2.choices && j2.choices[0]) ? j2.choices[0].message : null;
            var txt = (msg && msg.content) ? String(msg.content).trim() : "";
            var note = "";
            if (!txt && msg && msg.reasoning_content) {
              txt = String(msg.reasoning_content).trim();
              note = "<br/><br/><span style='color:var(--muted)'>The model returned only hidden reasoning (no final answer). This is its thinking, shown as a fallback &mdash; raise max tokens and retry for a cleaner answer.</span>";
            }
            if (!txt) txt = "(no text returned &mdash; try a non-reasoning model or more max tokens)";
            out.innerHTML = esc(txt) + note;
          })
          .catch(function(e2){
            clearTimeout(t2);
            if (e2 && e2.name === "AbortError") {
              fail("The model took more than 3 minutes to answer. Try a smaller or faster model in LM Studio, then click the button again.");
            } else {
              fail("The server at " + esc(base) + " answered, but the chat request failed: " + esc(String((e2 && e2.message) || e2)) + ".<br/>Make sure a chat-capable model is loaded (LM Studio: Models tab &rarr; <b>Load</b>)." + aiHelpHtml(port));
            }
          })
          .then(done);
      })
      .catch(function(e){
        clearTimeout(t1);
        if (e && e.code === "no-models") {
          fail("The LM Studio server on port " + port + " is running, but no model is available.<br/>"
            + "1. In LM Studio, open the <b>Models</b> tab, pick a chat model, and press <b>Load</b>.<br/>"
            + "2. Click the button again.");
        } else if (e && e.name === "AbortError") {
          fail("Could not reach a local server at " + esc(base) + " (no response within 5 seconds)." + aiHelpHtml(port));
        } else {
          fail("Could not reach a local server at " + esc(base) + " (" + esc(String((e && e.message) || e)) + ")." + aiHelpHtml(port));
        }
        done();
      });
  }

  function evInPeriods(dateStr){
    var y = dateStr.slice(0,4), mm = parseInt(dateStr.slice(5,7), 10);
    var targets = [state.a, state.b];
    for (var i = 0; i < targets.length; i++) {
      var t = targets[i];
      if (!t) continue;
      if (t.indexOf("-Q") >= 0) {
        var q = parseInt(t.slice(6), 10);
        if (t.slice(0,4) === y && mm >= (q-1)*3+1 && mm <= q*3) return true;
      } else if (t.slice(0,7) === dateStr.slice(0,7)) {
        return true;
      }
    }
    return false;
  }

  function topCardsOf(period, n){
    var map = periodCards(period);
    var t = totalOf(map);
    var arr = [];
    for (var k in map) arr.push({ card: k, copies: map[k], pct: t ? 100 * map[k] / t : 0 });
    arr.sort(function(a, b){ return (b.copies - a.copies) || (a.card < b.card ? -1 : 1); });
    return arr.slice(0, n);
  }

  function renderTopCards(){
    var grid = document.getElementById("topCardsGrid");
    var cardEl = document.getElementById("topCardsCard");
    if (!grid || !cardEl) return;
    var sel = [state.a, state.b].filter(Boolean);
    if (!sel.length) { cardEl.style.display = "none"; return; }
    cardEl.style.display = "";
    function rowHtml(r, i){
      var cm = (DATA.cards && DATA.cards[r.card]) || null;
      var tcm = cm ? esc(cm.type || "?") + " &middot; " + (cm.cmc === undefined || cm.cmc === null ? "?" : cm.cmc) : "";
      return "<tr><td>" + (i + 1) + "</td><td>" + esc(r.card) + "</td>"
        + "<td style='color:var(--muted);white-space:nowrap;font-size:12px'>" + tcm + "</td>"
        + "<td class='num'>" + fmt(r.copies) + "</td><td class='num'>" + r.pct.toFixed(2) + "%</td></tr>";
    }
    function body(group, rows){
      var limit = expanded[group] ? rows.length : 5;
      var shown = rows.slice(0, limit);
      var tb = shown.map(function(r, i){ return rowHtml(r, i); }).join("");
      var btn = "";
      if (rows.length > 5) {
        var label = expanded[group] ? "Show less" : "Show all " + rows.length;
        btn = "<button class='expand' data-g='" + esc(group) + "'>" + label + "</button>";
      }
      return "<table><thead><tr><th>#</th><th>Card</th><th>Type &middot; CMC</th><th class='num'>Copies</th><th class='num'>Share</th></tr></thead><tbody>"
        + tb + "</tbody></table>" + btn;
    }
    function col(period, label){
      var rows = topCardsOf(period, 25);
      var covered = 0;
      for (var i = 0; i < rows.length; i++) covered += rows[i].pct;
      var group = "top:" + period;
      boxItems[group] = { render: function(){ return body(group, rows); } };
      return "<div><h3>" + label + " (" + esc(period) + ")</h3>"
        + "<div class='caveat' style='margin-bottom:8px'>Top 25 cover <b>" + covered.toFixed(1) + "%</b> of field.</div>"
        + "<div class='statbody'>" + body(group, rows) + "</div></div>";
    }
    grid.innerHTML = sel.map(function(p){
      return col(p, p === state.a ? "Period A" : "Period B");
    }).join("");
  }

  function renderEvents(){
    function filtered(src){
      var out = [];
      for (var i = 0; i < EVENTS.length; i++) {
        var e = EVENTS[i];
        if (e.source !== src) continue;
        if (!evInPeriods(e.date)) continue;
        out.push(e);
      }
      return out;
    }
    function col(src, evs){
      var html = "<div class='evcol'><h4>" + src + " — " + evs.length + " events</h4>";
      evs.forEach(function(e){
        html += "<div class='evrow' title='" + esc(e.name) + "'>"
          + "<span class='evd'>" + esc(e.date) + "</span>"
          + "<span class='evn'>" + esc(e.name) + "</span>"
          + "<span class='evs'>" + (e.players ? e.players + " pl · " : "") + e.decks + " decks</span></div>";
      });
      return html + "</div>";
    }
    var mEvs = filtered("MTGO"), pEvs = filtered("Paper");
    document.getElementById("evcount").textContent =
      "(" + mEvs.length + " MTGO + " + pEvs.length + " paper)";
    document.getElementById("evlist").innerHTML = col("MTGO", mEvs) + col("Paper", pEvs);
  }

  function render(){
    renderSrcCounts();
    renderEvents();
    renderPeriodChart();
    renderTopCards();
    if (!state.a || !state.b) {
      // 0 or 1 period selected — show top cards for the single period, or empty
      var tbG = document.querySelector("#gaintable tbody");
      var tbL = document.querySelector("#losstable tbody");
      if (state.a) {
        var map = periodCards(state.a);
        var t = totalOf(map);
        var cards = [];
        for (var k in map) { if (map[k] >= MINC) cards.push({card:k, copies:map[k], pct: t?100*map[k]/t:0}); }
        cards.sort(function(a,b){ return b.copies - a.copies; });
        var top = cards.slice(0, TOP);
        var html = "";
        top.forEach(function(r,i){
          var cm = (DATA.cards && DATA.cards[r.card]) || null;
          var tcm = cm ? esc(cm.type||"?") + " \u00b7 " + (cm.cmc==null?"?":cm.cmc) : "";
          html += "<tr class='cardrow' data-card='" + esc(r.card) + "'><td>" + (i+1) + "</td><td>" + esc(r.card) + "</td><td style='color:var(--muted);font-size:12px'>" + tcm + "</td><td class='num'>" + fmt(r.copies) + "</td><td class='num'>" + r.pct.toFixed(2) + "%</td><td></td><td></td></tr>";
        });
        tbG.innerHTML = html || "<tr><td colspan='7' class='empty'>No cards.</td></tr>";
        tbL.innerHTML = "<tr><td colspan='7' class='empty'>Select a second period for comparison.</td></tr>";
        document.querySelector("#gaintable").closest("div").querySelector("h3").innerHTML = "<span class='dot-hi'></span>Top cards (" + esc(state.a) + ")";
      } else {
        tbG.innerHTML = "<tr><td colspan='7' class='empty'>Select periods from the bar chart above.</td></tr>";
        tbL.innerHTML = "<tr><td colspan='7' class='empty'></td></tr>";
      }
      document.getElementById("scopeNote").textContent = state.a ? "Showing top cards for " + state.a + ". Select a second period to compare." : "";
      var sc0 = document.getElementById("statsCard"); if (sc0) sc0.style.display = "none";
      renderTrend();
      return;
    }
    // Both A and B selected — full comparison
    var res = computePair();
    renderTables(res);
    renderStats(res);
    renderTrend();
    document.querySelector("#gaintable").closest("div").querySelector("h3").innerHTML = "<span class='dot-hi'></span>Gainers (A \u2192 B)";
    var note = "A: " + fmt(res.tA) + " copies · B: " + fmt(res.tB) + " copies · " + res.recs.length + " cards in universe.";
    if (state.pw > 0) note += " · placement weight " + Math.round(state.pw * 100) + "% (1st place counts most)";
    document.getElementById("scopeNote").textContent = note;
  }

  function setSeg(id, attr, val, cb){
    var seg = document.getElementById(id);
    Array.prototype.forEach.call(seg.querySelectorAll("button"), function(b){
      b.classList.toggle("active", b.getAttribute(attr) === val);
    });
    cb();
  }

  document.getElementById("granSeg").addEventListener("click", function(e){
    var b = e.target.closest("button"); if (!b) return;
    state.gran = b.getAttribute("data-g");
    state.a = null; state.b = null; state.selCard = null;
    setSeg("granSeg", "data-g", state.gran, function(){});
    fillPeriodSelects(); render();
  });
  document.getElementById("varSeg").addEventListener("click", function(e){
    var b = e.target.closest("button"); if (!b) return;
    state.variant = b.getAttribute("data-v");
    setSeg("varSeg", "data-v", state.variant, function(){});
    render();
  });
  document.getElementById("srcSeg").addEventListener("click", function(e){
    var b = e.target.closest("button"); if (!b) return;
    state.source = b.getAttribute("data-s");
    setSeg("srcSeg", "data-s", state.source, function(){});
    render();
  });
  document.getElementById("wslider").addEventListener("input", function(e){
    state.weight = parseFloat(e.target.value);
    document.getElementById("wval").innerHTML = state.weight.toFixed(2) + "&times;";
    render();
  });
  document.getElementById("pslider").addEventListener("input", function(e){
    state.pw = parseFloat(e.target.value);
    document.getElementById("pval").textContent = Math.round(state.pw * 100) + "%";
    render();
  });
  function toggleExpand(btn){
    var g = btn.getAttribute("data-g");
    var rec = boxItems[g];
    if (!rec) return;
    expanded[g] = !expanded[g];
    var bodyEl = btn.closest(".statbody");
    if (bodyEl) bodyEl.innerHTML = rec.render();
  }
  ["statsGrid", "topCardsGrid"].forEach(function(id){
    var el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("click", function(e){
      var b = e.target.closest(".expand");
      if (b) toggleExpand(b);
    });
  });
  ["statsGrid"].forEach(function(id){
    var host = document.getElementById(id);
    if (!host) return;
    host.addEventListener("mouseover", function(e){
      var c = e.target.closest(".contrib");
      if (c) tipShow(c, e);
    });
    host.addEventListener("mousemove", function(e){
      if (e.target.closest(".contrib")) tipMove(e);
    });
    host.addEventListener("mouseout", function(e){
      if (e.target.closest(".contrib")) tipHide();
    });
  });
  document.getElementById("selA").addEventListener("change", function(e){
    state.a = e.target.value || null;
    if (state.a && state.b && periods().indexOf(state.a) > periods().indexOf(state.b)) { var t=state.a; state.a=state.b; state.b=t; }
    render();
  });
  document.getElementById("selB").addEventListener("change", function(e){
    state.b = e.target.value || null;
    if (state.a && state.b && periods().indexOf(state.a) > periods().indexOf(state.b)) { var t=state.a; state.a=state.b; state.b=t; }
    render();
  });
  document.getElementById("aiBtn").addEventListener("click", aiAnalyze);

  function tableClick(e){
    var tr = e.target.closest("tr.cardrow");
    if (!tr) return;
    state.selCard = tr.getAttribute("data-card");
    var all = document.querySelectorAll("tr.cardrow");
    Array.prototype.forEach.call(all, function(t){
      t.classList.toggle("selcard", t.getAttribute("data-card") === state.selCard);
    });
    renderTrend();
  }
  document.getElementById("gaintable").addEventListener("click", tableClick);
  document.getElementById("losstable").addEventListener("click", tableClick);

  function closeTrend(){
    state.selCard = null;
    Array.prototype.forEach.call(document.querySelectorAll("tr.cardrow"), function(t){ t.classList.remove("selcard"); });
    renderTrend();
  }
  document.getElementById("trendClose").addEventListener("click", closeTrend);
  document.getElementById("trendModal").addEventListener("click", function(e){ if (e.target === this) closeTrend(); });
  document.addEventListener("keydown", function(e){ if (e.key === "Escape") closeTrend(); });

  document.getElementById("subline").textContent =
    META.start + " to " + META.end + " · top 32/event · by copy · " + META.generated;
  document.getElementById("foot").innerHTML =
    "MTGO top 32/event + MTGTop8 50+ players top 32 · basic lands excluded · "
    + "CSVs: period_event_cards.csv · Methodology: meta_change_report.md";


  fillPeriodSelects();
  render();
})();
</script>
</body>
</html>
"""


_AI_CARD_RE = re.compile(
    r'\n  <div class="card">\n    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">\n'
    r'      <button id="aiBtn" class="aibtn">AI analysis \(local\)</button>.*?'
    r'<div id="aiOut" class="aiout" style="display:none"></div>\n  </div>',
    re.DOTALL,
)
_AI_LISTENER = '  document.getElementById("aiBtn").addEventListener("click", aiAnalyze);\n'


def strip_ai(html):
    """Remove the local-only AI analysis card and its load-time listener."""
    html, n = _AI_CARD_RE.subn("", html, count=1)
    if n != 1:
        sys.exit("strip_ai: AI card block not found; template changed?")
    if _AI_LISTENER not in html:
        sys.exit("strip_ai: AI listener line not found; template changed?")
    html = html.replace(_AI_LISTENER, "", 1)
    return html


def build(no_ai=False, out=None):
    start, end = "2024-01-01", "2026-12-31"
    payload = build_payload(start, end)
    js = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    # Validate the JSON round-trips before embedding (guards against truncation/escaping issues).
    json.loads(js)
    if "</script" in js.lower():
        sys.exit("Refusing to embed: JSON payload contains a script-closing tag.")
    html = HTML_TEMPLATE.replace("__DATA_JSON__", js)
    assert html.count("<script id=\"data\"") == 1
    if no_ai:
        html = strip_ai(html)
    out = out or OUT
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    n_months = len(payload["months"])
    n_cards = sum(len(c) for m in payload["data"].values()
                  for v in m.values() for c in v.values())
    print(f"Wrote {out}  (AI {'excluded' if no_ai else 'included'})")
    print(f"  months={n_months}  quarters={len(payload['quarters'])}  card-entries={n_cards}")
    print(f"  size={os.path.getsize(out) / 1024 / 1024:.2f} MB")


def main():
    ap = argparse.ArgumentParser(description="Build the Pauper meta-change dashboard.")
    ap.add_argument("--no-ai", action="store_true",
                    help="Exclude the local-only AI analysis section (for public/GitHub hosting).")
    ap.add_argument("--out", default=None, help="Output HTML path (default: dashboard_meta.html).")
    args = ap.parse_args()
    build(no_ai=args.no_ai, out=args.out)


if __name__ == "__main__":
    main()
