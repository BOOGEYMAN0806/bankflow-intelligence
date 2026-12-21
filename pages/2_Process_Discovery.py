import plotly.express as px
import streamlit as st

from src import config as C
from src import process_discovery as D
from src import ui
from src.performance import activity_frequency
from src.preprocessing import view
from src.visuals import petri_net_figure, process_map, short

ui.setup_page("Process Discovery", "The actual process, reconstructed from event data with PM4Py — no flows are invented")
path, f, d = ui.get_data()

c1, c2, c3, c4 = st.columns([1.4, 1, 1, 1])
with c1:
    level = ui.level_selector("pd_level")
with c2:
    act_pct = st.slider("Activities shown (%)", 10, 100, 100, 5, help="Most frequent activities first") / 100
with c3:
    path_pct = st.slider("Paths shown (%)", 5, 100, 40 if level != "application" else 100, 5,
                         help="Most frequent transitions; every activity keeps its strongest in/out path") / 100
with c4:
    metric = st.radio("Colour edges by", ["frequency", "median_h"],
                      format_func=lambda x: "Frequency" if x == "frequency" else "Median waiting time", horizontal=False)


@st.cache_data(show_spinner="Discovering directly-follows graph…", max_entries=6, ttl=ui.CACHE_TTL)
def get_dfg(path, f, level):
    return D.discover_dfg(view(ui.filtered(path, f)["events"], level))


dfg = get_dfg(path, f, level)
fd = D.filter_dfg(dfg, act_pct, path_pct)
tab1, tab2, tab3, tab4 = st.tabs(["Directly-Follows Graph", "Inductive Miner (process tree & Petri net)",
                                  "Activity & transition frequencies", "Main loops & alternative paths"])
with tab1:
    fig = process_map(fd.nodes, fd.edges, fd.start, fd.end, metric=metric,
                      title=f"Directly-Follows Graph — {C.VIEW_LEVELS[level]}", height=720 if level != "application" else 560)
    ui.show_fig(fig, f"dfg_{level}", key="dfg_fig")
    st.caption(f"Showing {len(fd.nodes)} of {len(dfg.nodes)} activities and {len(fd.edges)} of {len(dfg.edges)} transitions. "
               "Hover over edges for frequency and waiting-time statistics. Drag to pan; scroll to zoom.")
    st.download_button("⬇ Process map (Graphviz DOT)", D.dfg_to_dot(fd, f"DFG {level}").encode(), file_name=f"dfg_{level}.dot", on_click="ignore",
                       help="Open with Graphviz or any DOT viewer for a static, publication-quality image.")
    ui.download_csv(fd.edges, f"dfg_edges_{level}", "⬇ Transition table (CSV)")

with tab2:
    st.markdown("The **Inductive Miner** guarantees a sound, block-structured model. The *noise threshold* "
                "(Inductive Miner – infrequent) filters rare behaviour: 0 = every observed behaviour must fit.")
    lvl_im = st.selectbox("Level for Inductive Miner", ["application", "application_offer"],
                          format_func=lambda x: C.VIEW_LEVELS[x], key="im_level")
    noise = st.slider("Noise threshold", 0.0, 0.5, 0.2, 0.05)

    @st.cache_resource(show_spinner="Running Inductive Miner…", max_entries=3, ttl=ui.CACHE_TTL)
    def mine(path, f, lvl, noise):
        return D.discover_inductive(view(ui.filtered(path, f)["events"], lvl), noise)

    tree, net, im, fm = mine(path, f, lvl_im, noise)
    st.markdown("**Discovered process tree** (→ sequence, X exclusive choice, + parallel, * loop, τ silent step)")
    st.code(str(tree), language="text")
    pn, pe = D.petri_to_graph(net, im, fm)
    st.caption(f"Petri net: {len(net.places)} places, {len(net.transitions)} transitions "
               f"({sum(1 for t in net.transitions if t.label is None)} silent).")
    pfig = petri_net_figure(pn, pe, height=560 if lvl_im == "application" else 760,
                            title=f"Petri net (Inductive Miner, noise {noise:.2f})")
    ui.show_fig(pfig, f"petri_net_{lvl_im}", key="pn_fig")
    cc1, cc2 = st.columns(2)
    cc1.download_button("⬇ Petri net (PNML)", D.export_pnml(net, im, fm), file_name=f"im_{lvl_im}.pnml")
    cc2.download_button("⬇ Process tree (PTML)", D.export_ptml(tree), file_name=f"im_{lvl_im}.ptml")

with tab3:
    ev = view(d["events"], level)
    af = activity_frequency(ev)
    c1, c2 = st.columns([1.2, 1])
    with c1:
        fig = px.bar(af, y="activity", x="events", orientation="h", color="case_coverage",
                     color_continuous_scale=[[0, "#DCE6F2"], [1, C.COLORS["navy"]]],
                     title="Activity frequency (colour = share of applications containing it)",
                     hover_data=["cases", "events_per_case_when_present"])
        fig.update_layout(height=max(380, 24 * len(af)), yaxis=dict(autorange="reversed"), coloraxis_colorbar_title="coverage")
        ui.show_fig(fig, f"activity_frequency_{level}")
    with c2:
        ui.table(af.style.format({"case_coverage": "{:.1%}", "events_per_case_when_present": "{:.2f}"}),
                     hide_index=True, use_container_width=True, height=420)
        ui.download_csv(af, f"activity_frequency_{level}")
    tr = dfg.edges.head(30).copy()
    tr["transition"] = tr["source"].map(short) + " → " + tr["target"].map(short)
    fig = px.bar(tr, x="frequency", y="transition", orientation="h", title="Top 30 transitions by frequency",
                 hover_data=["cases", "median_h"], color_discrete_sequence=[C.COLORS["blue"]])
    fig.update_layout(height=700, yaxis=dict(autorange="reversed"))
    ui.show_fig(fig, f"top_transitions_{level}")

with tab4:
    from src.rework import loop_patterns
    from src.variants import variant_coverage

    lp = loop_patterns(view(d["events"], level), top=20)
    st.markdown("**Main process loops** (self-loops a→a and length-2 loops a→b→a in the milestone sequence)")
    ui.table(lp, hide_index=True, use_container_width=True)
    ui.download_csv(lp, f"loops_{level}")
    vt, _ = ui.a_variants(path, f, level, False)
    cov = variant_coverage(vt)
    st.markdown("**Alternative pathways — how concentrated is the process?**")
    ui.cards([("Distinct pathways", ui.fmt_num(cov["total_variants"]), "variants at this level"),
              ("Pathways covering 50%", ui.fmt_num(cov["variants_for_50pct"]), "of applications"),
              ("Pathways covering 80%", ui.fmt_num(cov["variants_for_80pct"]), "of applications"),
              ("Unique pathways", ui.fmt_num(cov["singleton_variants"]), "followed by a single application")])
    st.markdown("**Start and end activities**")
    cc1, cc2 = st.columns(2)
    cc1.dataframe(dfg.start.rename("Applications").rename_axis("Start activity").reset_index(), hide_index=True,
                  use_container_width=True)
    cc2.dataframe(dfg.end.rename("Applications").rename_axis("End activity").reset_index(), hide_index=True,
                  use_container_width=True)

ui.release_memory()
