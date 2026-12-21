"""Plotly visual components: consistent theme, KPI formatting and process-graph rendering.

Process maps are drawn with Plotly (no Graphviz binary needed) using a layered layout:
nodes are ranked by their shortest distance from the start, ordered inside each layer
by the barycentre of their predecessors to reduce crossings.
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from src import config as C

COL = C.COLORS

pio.templates["bankflow"] = go.layout.Template(
    layout=go.Layout(
        font=dict(family="Inter, Helvetica Neue, Arial, sans-serif", size=13, color=COL["navy"]),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor=COL["white"],
        colorway=[COL["navy"], COL["blue"], COL["blue_light"], COL["green"], COL["amber"], COL["red"], COL["grey"]],
        xaxis=dict(gridcolor=COL["grey_light"], zerolinecolor=COL["grey_light"]),
        yaxis=dict(gridcolor=COL["grey_light"], zerolinecolor=COL["grey_light"]),
        margin=dict(l=10, r=10, t=40, b=10),
        title=dict(font=dict(size=15)),
        hoverlabel=dict(font_size=12),
    )
)
pio.templates.default = "plotly_white+bankflow"

SEQ_SCALE = [[0, "#EAF1F8"], [0.5, COL["blue"]], [1, COL["navy"]]]
RAG_SCALE = [[0, COL["green"]], [0.5, COL["amber"]], [1, COL["red"]]]


def fmt_num(x, dec=0) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x:,.{dec}f}"


def fmt_pct(x, dec=1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x * 100:.{dec}f}%"


def fmt_hours(h) -> str:
    if h is None or (isinstance(h, float) and math.isnan(h)):
        return "n/a"
    if h < 1:
        return f"{h * 60:.0f} min"
    if h < 48:
        return f"{h:.1f} h"
    return f"{h / 24:.1f} d"


def short(a: str) -> str:
    """Compact label that keeps application vs offer vs work-item activities distinguishable."""
    a = str(a)
    if a.startswith("A_"):
        return a[2:]
    if a.startswith("O_"):
        rest = a[2:]
        return rest if "Offer" in rest else f"Offer {rest}"
    if a.startswith("W_"):
        return f"Task: {a[2:]}"
    return a


# ---------------------------------------------------------------------------
# Layered layout
# ---------------------------------------------------------------------------
def layered_layout(nodes: list[str], edges: list[tuple[str, str, float]], sources: list[str]) -> dict[str, tuple[float, float]]:
    succ = defaultdict(list)
    pred = defaultdict(list)
    for s, t, w in edges:
        if s != t:
            succ[s].append((t, w))
            pred[t].append((s, w))
    rank = {}
    dq = deque()
    for s in sources:
        if s in nodes and s not in rank:
            rank[s] = 0
            dq.append(s)
    if not dq and nodes:
        rank[nodes[0]] = 0
        dq.append(nodes[0])
    while dq:
        u = dq.popleft()
        for v, _ in sorted(succ[u], key=lambda x: -x[1]):
            if v not in rank:
                rank[v] = rank[u] + 1
                dq.append(v)
    maxr = max(rank.values()) if rank else 0
    for n in nodes:
        rank.setdefault(n, maxr + 1)
    layers = defaultdict(list)
    for n in nodes:
        layers[rank[n]].append(n)
    pos_y = {}
    for r in sorted(layers):
        layer = layers[r]
        def bary(n):
            ps = [(pos_y[p], w) for p, w in pred[n] if p in pos_y]
            if not ps:
                return 0.0
            tw = sum(w for _, w in ps)
            return sum(y * w for y, w in ps) / tw if tw else 0.0
        layer.sort(key=bary)
        k = len(layer)
        for i, n in enumerate(layer):
            pos_y[n] = (i - (k - 1) / 2) * 1.0
    return {n: (float(rank[n]), -pos_y[n]) for n in nodes}


def _edge_path(x0, y0, x1, y1, bend=0.0, n=20):
    """Quadratic Bezier curve between two points with perpendicular bend."""
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1.0
    cx, cy = mx - dy / L * bend, my + dx / L * bend
    t = np.linspace(0, 1, n)
    xs = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t ** 2 * x1
    ys = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t ** 2 * y1
    return xs, ys


def process_map(nodes: pd.DataFrame, edges: pd.DataFrame, start: pd.Series, end: pd.Series,
                metric: str = "frequency", title: str = "", height: int = 650) -> go.Figure:
    """Render a DFG. metric = 'frequency' (edge width/colour by count) or 'median_h' (colour by median wait)."""
    acts = nodes[C.ACT].tolist()
    freq = dict(zip(nodes[C.ACT], nodes["frequency"]))
    e = edges.copy()
    el = list(zip(e["source"], e["target"], e["frequency"]))
    starts = [a for a in start.sort_values(ascending=False).index if a in acts]
    pos = layered_layout(acts, el, starts)
    # scale
    xs_all = [p[0] for p in pos.values()]
    sx = 2.6
    pos = {k: (v[0] * sx, v[1] * 1.15) for k, v in pos.items()}
    min_x = min(p[0] for p in pos.values()) if pos else 0
    max_x = max(p[0] for p in pos.values()) if pos else 0
    pos["__start"] = (min_x - sx * 0.8, 0.0)
    pos["__end"] = (max_x + sx * 0.8, 0.0)

    fig = go.Figure()
    maxf = max(e["frequency"].max() if len(e) else 1, 1)
    vals = e["median_h"] if metric == "median_h" else e["frequency"]
    vmax = np.nanquantile(vals, 0.95) if len(vals) else 1
    vmax = vmax if vmax and not np.isnan(vmax) else 1

    def color_for(v):
        if metric == "median_h":
            z = min(max(v / vmax, 0), 1) if not np.isnan(v) else 0
            # green -> amber -> red
            if z < 0.5:
                return _blend(COL["green"], COL["amber"], z * 2)
            return _blend(COL["amber"], COL["red"], (z - 0.5) * 2)
        z = min(math.log1p(v) / math.log1p(maxf), 1)
        return _blend(COL["blue_light"], COL["navy"], z)

    mid_x, mid_y, mid_text = [], [], []
    pair_set = set(zip(e["source"], e["target"]))
    for _, r in e.iterrows():
        s, t = r["source"], r["target"]
        if s not in pos or t not in pos:
            continue
        x0, y0 = pos[s]
        x1, y1 = pos[t]
        width = 0.8 + 6 * math.log1p(r["frequency"]) / math.log1p(maxf)
        c = color_for(r["median_h"] if metric == "median_h" else r["frequency"])
        if s == t:
            th = np.linspace(0, 2 * math.pi, 30)
            xs, ys = x0 + 0.35 * np.cos(th), y0 + 0.45 + 0.25 * np.sin(th)
        else:
            bend = 0.35 if (t, s) in pair_set else (0.25 if x1 <= x0 else 0.0)
            if abs(x1 - x0) > sx * 1.5 or x1 <= x0:
                bend += 0.35 * (1 if y1 >= y0 else -1)
            xs, ys = _edge_path(x0, y0, x1, y1, bend)
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=width, color=c), opacity=0.75,
                                 hoverinfo="skip", showlegend=False))
        if s != t:
            k = int(len(xs) * 0.82)
            fig.add_annotation(x=xs[k], y=ys[k], ax=xs[k - 2], ay=ys[k - 2], xref="x", yref="y", axref="x", ayref="y",
                               showarrow=True, arrowhead=2, arrowsize=1.1, arrowwidth=max(1.2, width * 0.5),
                               arrowcolor=c, text="")
        j = len(xs) // 2
        mid_x.append(xs[j]); mid_y.append(ys[j])
        mid_text.append(f"<b>{short(s)} → {short(t)}</b><br>Frequency: {int(r['frequency']):,}<br>Cases: {int(r['cases']):,}"
                        f"<br>Median wait: {fmt_hours(r['median_h'])}<br>Mean wait: {fmt_hours(r['mean_h'])}"
                        f"<br>P90 wait: {fmt_hours(r['p90_h'])}")
    for a, n in start.items():
        if a in pos:
            xs, ys = _edge_path(*pos["__start"], *pos[a], 0)
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=1, color=COL["green"], dash="dot"),
                                     hoverinfo="skip", showlegend=False))
    for a, n in end.items():
        if a in pos and n >= max(1, 0.005 * end.sum()):
            xs, ys = _edge_path(*pos[a], *pos["__end"], 0)
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=1, color=COL["red"], dash="dot"),
                                     hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=mid_x, y=mid_y, mode="markers", marker=dict(size=9, color="rgba(0,0,0,0)"),
                             hovertext=mid_text, hoverinfo="text", showlegend=False))
    # nodes
    nx_, ny_, nt, nh, ns, nc = [], [], [], [], [], []
    fmax = max(freq.values()) if freq else 1
    for a in acts:
        x, y = pos[a]
        nx_.append(x); ny_.append(y)
        nt.append(f"<b>{short(a)}</b><br>{int(freq[a]):,}")
        nh.append(f"<b>{a}</b><br>Events: {int(freq[a]):,}<br>Starts here: {int(start.get(a, 0)):,}<br>Ends here: {int(end.get(a, 0)):,}")
        nc.append(_blend("#DCE6F2", COL["blue"], math.log1p(freq[a]) / math.log1p(fmax)))
    fig.add_trace(go.Scatter(x=nx_, y=ny_, mode="markers+text", text=nt, textposition="middle center",
                             textfont=dict(size=10, color=COL["navy"]),
                             marker=dict(symbol="square", size=[60] * len(acts), color=nc,
                                         line=dict(width=1.5, color=COL["navy"])),
                             hovertext=nh, hoverinfo="text", showlegend=False))
    fig.add_trace(go.Scatter(x=[pos["__start"][0], pos["__end"][0]], y=[0, 0], mode="markers+text",
                             text=["START", "END"], textposition="bottom center",
                             marker=dict(size=18, color=[COL["green"], COL["red"]]), hoverinfo="skip", showlegend=False))
    fig.update_layout(title=title, height=height, xaxis=dict(visible=False), yaxis=dict(visible=False, scaleanchor=None),
                      plot_bgcolor=COL["white"], dragmode="pan", margin=dict(l=5, r=5, t=40, b=5))
    return fig


def petri_net_figure(pnodes: pd.DataFrame, pedges: pd.DataFrame, height: int = 600, title: str = "") -> go.Figure:
    ids = pnodes["id"].tolist()
    el = [(s, t, 1.0) for s, t in zip(pedges["source"], pedges["target"])]
    src = pnodes[pnodes["kind"] == "initial"]["id"].tolist()
    pos = layered_layout(ids, el, src)
    pos = {k: (v[0] * 1.6, v[1] * 1.2) for k, v in pos.items()}
    fig = go.Figure()
    for s, t, _ in el:
        x0, y0 = pos[s]; x1, y1 = pos[t]
        bend = 0.4 if x1 <= x0 else 0.0
        xs, ys = _edge_path(x0, y0, x1, y1, bend)
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=1.2, color=COL["grey"]), hoverinfo="skip",
                                 showlegend=False))
        k = int(len(xs) * 0.85)
        fig.add_annotation(x=xs[k], y=ys[k], ax=xs[k - 2], ay=ys[k - 2], xref="x", yref="y", axref="x", ayref="y",
                           showarrow=True, arrowhead=2, arrowwidth=1.2, arrowcolor=COL["grey"], text="")
    style = {
        "place": dict(symbol="circle", size=16, color=COL["white"]),
        "initial": dict(symbol="circle", size=20, color=COL["green"]),
        "final": dict(symbol="circle", size=20, color=COL["red"]),
        "transition": dict(symbol="square", size=44, color="#DCE6F2"),
        "silent": dict(symbol="square", size=14, color=COL["navy"]),
    }
    for kind, st in style.items():
        sub = pnodes[pnodes["kind"] == kind]
        if sub.empty:
            continue
        fig.add_trace(go.Scatter(
            x=[pos[i][0] for i in sub["id"]], y=[pos[i][1] for i in sub["id"]],
            mode="markers+text" if kind == "transition" else "markers",
            text=[short(l) for l in sub["label"]], textposition="middle center", textfont=dict(size=9),
            marker=dict(symbol=st["symbol"], size=st["size"], color=st["color"], line=dict(width=1.2, color=COL["navy"])),
            hovertext=sub["label"], hoverinfo="text", name=kind, showlegend=True))
    fig.update_layout(title=title, height=height, xaxis=dict(visible=False), yaxis=dict(visible=False),
                      legend=dict(orientation="h", y=-0.05), dragmode="pan")
    return fig


def _blend(c1: str, c2: str, t: float) -> str:
    t = min(max(float(t), 0.0), 1.0)
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(round(x + (y - x) * t)):02x}" for x, y in zip(a, b))
