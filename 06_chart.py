#!/usr/bin/env py
"""06_chart.py — Render the Pauper meta diversity metrics over time as an SVG.

Pure standard library (no matplotlib/numpy). Reads the per-week metrics CSV and
emits a 3-panel SVG:
  Panel A  Top-heaviness  : top5% , top10% , top25%          (unit: % of copies)
  Panel B  Breadth        : unique_cards , eff_species        (unit: cards)
  Panel C  Depth          : cards_for_50pct , cards_for_90pct (unit: cards)

Usage:
  py 06_chart.py --variant main --out chart_main.svg
  py 06_chart.py --variant main+side --out chart_mainside.svg
"""
import csv
import argparse
import html

# Consistent, reasonably colorblind-distinct palette keyed by series label.
COLORS = {
    "top5%": "#d62728",
    "top10%": "#ff7f0e",
    "top25%": "#9467bd",
    "unique cards": "#1f77b4",
    "effective species": "#2ca02c",
    "to reach 50%": "#17becf",
    "to reach 90%": "#8c564b",
}

PANELS = [
    (
        "A. Top-heaviness — share of all card copies",
        [("top5_pct", "top5%"), ("top10_pct", "top10%"), ("top25_pct", "top25%")],
        "% of copies",
    ),
    (
        "B. Breadth — how many distinct cards are in play",
        [("unique_cards", "unique cards"), ("eff_species", "effective species")],
        "cards",
    ),
    (
        "C. Depth — cards needed to reach X% of all copies",
        [("cards_for_50pct", "to reach 50%"), ("cards_for_90pct", "to reach 90%")],
        "cards",
    ),
]


def load_rows(path, variant):
    rows = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["variant"] == variant:
                rows.append(row)
    rows.sort(key=lambda r: r["week"])
    return rows


def to_float(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def esc(s):
    return html.escape(str(s))


def build_panel(title, series_defs, unit, rows, ox, oy, pw, ph):
    """Return SVG string for one panel positioned at (ox,oy) with size pw x ph."""
    n = len(rows)
    plot_left = 58
    plot_right = pw - 16
    plot_top = 46
    plot_bottom = ph - 46

    # Gather series values.
    series = []
    for key, label in series_defs:
        vals = [to_float(r[key]) for r in rows]
        series.append((label, vals))

    all_vals = [v for _, vals in series for v in vals if v is not None]
    if not all_vals:
        return ""
    vmin, vmax = min(all_vals), max(all_vals)
    if vmax - vmin < 1e-9:
        vmax = vmin + 1.0
    pad = (vmax - vmin) * 0.08
    ymin, ymax = vmin - pad, vmax + pad

    def x(i):
        return plot_left + (i / max(n - 1, 1)) * (plot_right - plot_left)

    def y(v):
        return plot_top + (1 - (v - ymin) / (ymax - ymin)) * (plot_bottom - plot_top)

    out = []
    out.append(f'<text x="{ox}" y="{oy - 26}" font-size="17" font-weight="700" fill="#1a1a1a">{esc(title)}</text>')
    # plot frame
    out.append(f'<rect x="{ox + plot_left}" y="{oy + plot_top}" width="{plot_right - plot_left}" height="{plot_bottom - plot_top}" fill="#fbfbfb" stroke="#e2e2e2"/>')
    # horizontal gridlines + y ticks (5)
    for k in range(5):
        val = ymin + (k / 4) * (ymax - ymin)
        yy = y(val)
        out.append(f'<line x1="{ox + plot_left}" y1="{oy + yy}" x2="{ox + plot_right}" y2="{oy + yy}" stroke="#e6e6e6"/>')
        out.append(f'<text x="{ox + plot_left - 8}" y="{oy + yy + 4}" font-size="11" fill="#666" text-anchor="end">{val:,.0f}</text>')
    # x ticks (~8)
    ticks = 8
    for k in range(ticks):
        idx = round(k * (n - 1) / (ticks - 1))
        xx = x(idx)
        out.append(f'<line x1="{ox + xx}" y1="{oy + plot_bottom}" x2="{ox + xx}" y2="{oy + plot_bottom + 5}" stroke="#bbbbbb"/>')
        out.append(f'<text x="{ox + xx}" y="{oy + plot_bottom + 18}" font-size="10.5" fill="#666" text-anchor="middle">{esc(rows[idx]["week"][:7])}</text>')
    # y-axis unit label
    out.append(f'<text x="{ox + 14}" y="{oy + plot_top - 12}" font-size="11" fill="#888">{esc(unit)}</text>')
    # lines
    for label, vals in series:
        pts = []
        for i, v in enumerate(vals):
            if v is None:
                continue
            pts.append(f"{x(i):.1f},{oy + y(v):.1f}")
        if len(pts) >= 2:
            col = COLORS.get(label, "#333")
            out.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    # legend
    ly = oy + plot_bottom + 34
    lx = ox + plot_left
    for label, _ in series:
        col = COLORS.get(label, "#333")
        out.append(f'<rect x="{lx}" y="{ly - 9}" width="16" height="4" fill="{col}"/>')
        out.append(f'<text x="{lx + 22}" y="{ly - 4}" font-size="11.5" fill="#333">{esc(label)}</text>')
        lx += 26 + 8 * len(label)
    return "\n".join(out)


def build_svg(rows, variant, title):
    W = 1520
    H = 680
    pw = 470
    gap = 22
    x0 = 26
    y0 = 78
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Segoe UI, Arial, sans-serif">',
        f'<rect width="{W}" height="{H}" fill="white"/>',
        f'<text x="{x0}" y="34" font-size="23" font-weight="700" fill="#111">{esc(title)}</text>',
        f'<text x="{x0}" y="56" font-size="13" fill="#666">Rolling 4-week window, top-8 finishes, {esc(variant)} variant &#183; {esc(rows[0]["week"])} &#8594; {esc(rows[-1]["week"])}</text>',
    ]
    for i, (ptitle, sdefs, unit) in enumerate(PANELS):
        ox = x0 + i * (pw + gap)
        parts.append(build_panel(ptitle, sdefs, unit, rows, ox, y0, pw, 520))
    parts.append("</svg>")
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="main", choices=["main", "main+side"])
    ap.add_argument("--csv", default="analysis_top8.csv")
    ap.add_argument("--out", default="chart.svg")
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    rows = load_rows(args.csv, args.variant)
    if not rows:
        raise SystemExit(f"No rows found for variant {args.variant!r} in {args.csv}")
    title = args.title or f"Pauper meta diversity — {args.variant}"
    svg = build_svg(rows, args.variant, title)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {args.out} ({len(rows)} weeks, variant={args.variant})")


if __name__ == "__main__":
    main()
