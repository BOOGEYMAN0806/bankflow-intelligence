"""Module 2 — process discovery (Directly-Follows Graph, Inductive Miner, process tree, Petri net).

Everything shown is discovered from the event data; no sequences are invented.
"""
from __future__ import annotations

import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src import config as C
from src.performance import transitions


@dataclass
class DFG:
    nodes: pd.DataFrame      # activity, frequency, cases
    edges: pd.DataFrame      # source, target, frequency, cases, mean_h, median_h, p90_h, total_days
    start: pd.Series         # activity -> number of cases starting with it
    end: pd.Series           # activity -> number of cases ending with it


def discover_dfg(view_events: pd.DataFrame) -> DFG:
    g = view_events.groupby(C.ACT)
    nodes = pd.DataFrame({"frequency": g.size(), "cases": g[C.CASE].nunique()}).reset_index()
    edges = transitions(view_events)
    first = view_events.groupby(C.CASE, sort=False)[C.ACT].first().value_counts()
    last = view_events.groupby(C.CASE, sort=False)[C.ACT].last().value_counts()
    return DFG(nodes=nodes, edges=edges, start=first, end=last)


def filter_dfg(dfg: DFG, activity_pct: float = 1.0, path_pct: float = 1.0) -> DFG:
    """Keep the most frequent activities (covering activity_pct of the activity ranking) and the most
    frequent edges (top path_pct share of edges by frequency, always keeping at least one in/out edge per node).
    1.0 = keep everything."""
    nodes = dfg.nodes.sort_values("frequency", ascending=False)
    k = max(1, int(round(len(nodes) * activity_pct)))
    keep_nodes = set(nodes.head(k)[C.ACT])
    e = dfg.edges[dfg.edges["source"].isin(keep_nodes) & dfg.edges["target"].isin(keep_nodes)].sort_values(
        "frequency", ascending=False)
    if path_pct < 1.0 and len(e):
        n_keep = max(1, int(round(len(e) * path_pct)))
        top = e.head(n_keep)
        # keep strongest outgoing/incoming edge of each node so the graph stays connected
        best_out = e.groupby("source").head(1)
        best_in = e.groupby("target").head(1)
        e = pd.concat([top, best_out, best_in]).drop_duplicates(["source", "target"])
    return DFG(nodes=nodes[nodes[C.ACT].isin(keep_nodes)], edges=e.reset_index(drop=True),
               start=dfg.start[dfg.start.index.isin(keep_nodes)], end=dfg.end[dfg.end.index.isin(keep_nodes)])


def dfg_to_dot(dfg: DFG, title: str = "DFG") -> str:
    lines = [f'digraph "{title}" {{', "  rankdir=LR;", '  node [shape=box, style="rounded,filled", fillcolor="#E8EEF5", fontname="Helvetica"];']
    for _, r in dfg.nodes.iterrows():
        lines.append(f'  "{r[C.ACT]}" [label="{r[C.ACT]}\\n{int(r["frequency"]):,}"];')
    lines.append('  "__start" [shape=circle, label="", fillcolor="#1E8449", width=0.3];')
    lines.append('  "__end" [shape=doublecircle, label="", fillcolor="#B03A2E", width=0.3];')
    for a, n in dfg.start.items():
        lines.append(f'  "__start" -> "{a}" [label="{int(n):,}"];')
    for a, n in dfg.end.items():
        lines.append(f'  "{a}" -> "__end" [label="{int(n):,}"];')
    for _, r in dfg.edges.iterrows():
        lines.append(f'  "{r["source"]}" -> "{r["target"]}" [label="{int(r["frequency"]):,} | med {r["median_h"]:.1f}h"];')
    lines.append("}")
    return "\n".join(lines)


def _pm4py_df(view_events: pd.DataFrame) -> pd.DataFrame:
    return view_events[[C.CASE, C.ACT, C.TS]].rename(columns={C.CASE: "case:concept:name", C.ACT: "concept:name",
                                                              C.TS: "time:timestamp"})


def discover_inductive(view_events: pd.DataFrame, noise_threshold: float = 0.2):
    """Inductive Miner (infrequent variant when noise_threshold > 0). Returns (tree, net, im, fm)."""
    from src.pm4py_setup import convert_tree, ensure
    pm4py = ensure()

    df = _pm4py_df(view_events)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = pm4py.discover_process_tree_inductive(df, noise_threshold=noise_threshold)
        net, im, fm = convert_tree(tree)
    return tree, net, im, fm


def petri_to_graph(net, im, fm) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Flatten a PM4Py Petri net into node/edge tables for rendering."""
    nodes, edges = [], []
    for p in net.places:
        kind = "initial" if p in im else ("final" if p in fm else "place")
        nodes.append({"id": f"p::{p.name}", "label": "", "kind": kind})
    for t in net.transitions:
        nodes.append({"id": f"t::{t.name}", "label": t.label or "τ", "kind": "transition" if t.label else "silent"})
    for a in net.arcs:
        s = f"p::{a.source.name}" if a.source in net.places else f"t::{a.source.name}"
        d = f"p::{a.target.name}" if a.target in net.places else f"t::{a.target.name}"
        edges.append({"source": s, "target": d})
    return pd.DataFrame(nodes), pd.DataFrame(edges)


def export_pnml(net, im, fm) -> bytes:
    from src.pm4py_setup import convert_tree, ensure
    pm4py = ensure()

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "model.pnml"
        pm4py.write_pnml(net, im, fm, str(p))
        return p.read_bytes()


def export_ptml(tree) -> bytes:
    from src.pm4py_setup import convert_tree, ensure
    pm4py = ensure()

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "model.ptml"
        pm4py.write_ptml(tree, str(p))
        return p.read_bytes()
