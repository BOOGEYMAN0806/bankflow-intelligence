import pandas as pd
import plotly.express as px
import streamlit as st

from src import config as C
from src import conformance as K
from src import process_discovery as D
from src import ui
from src.preprocessing import view
from src.visuals import fmt_num, fmt_pct, petri_net_figure

ui.setup_page("Conformance Checking", "Does practice follow the documented reference process? — permitted variation vs. operational deviation vs. control concern")
path, f, d = ui.get_data()
ref = K.load_reference()
opts = K.model_options(ref)

with st.expander("📘 Reference model — documentation and review", expanded=False):
    st.markdown(f"**{ref['name']}**\n\n{ref['source']}")
    st.markdown("**Permitted variations (designed flexibility, not deviations):**")
    for p in ref["permitted_variations"]:
        st.markdown(f"- *{p['name']}* — {p['rationale']}")
    for alt in ref.get("alternative_models", []):
        st.markdown(f"**Reviewed alternative — {alt['name']}:** {alt['change_rationale']}")
    st.markdown("**Deviation classification rules** (first matching rule applies):")
    ui.table(pd.DataFrame(ref["deviation_rules"]), hide_index=True, use_container_width=True)

choice = st.selectbox("Reference model", list(opts) + ["Custom (edit below)"])
tree_str = st.text_area("Process tree (PM4Py notation: ->( ) sequence, X( ) choice, +( ) parallel, *( ) loop, tau silent)",
                        value=opts.get(choice, list(opts.values())[0]), height=110, disabled=choice != "Custom (edit below)")
try:
    K.build_model(tree_str)
except Exception as e:  # noqa: BLE001 — show parsing problems to the analyst
    st.error(f"The process tree could not be parsed: {e}")
    st.stop()


@st.cache_data(show_spinner="Running token replay and alignments…", max_entries=4, ttl=ui.CACHE_TTL)
def run_check(path, f, tree_str):
    r = K.check(view(ui.filtered(path, f)["events"], "application"), tree_str)
    pn, pe = D.petri_to_graph(r["net"], r["im"], r["fm"])
    return {k: v for k, v in r.items() if k not in ("tree", "net", "im", "fm")} | {"pn": pn, "pe": pe}


r = run_check(path, f, tree_str)
s = r["summary"]
st.session_state["conformance_summary"] = s | {"model": choice, "filter": f.describe()}
ui.cards([
    ("Fitting applications", fmt_pct(s["fitting_case_share"]), f"{fmt_num(s['fitting_cases'])} of {fmt_num(s['cases'])} — no deviation in optimal alignment",
     "good" if s["fitting_case_share"] >= 0.9 else "warn"),
    ("Fitness (alignments)", f"{s['log_fitness_alignments']:.3f}", "1 = all behaviour explained"),
    ("Fitness (token replay)", f"{s['log_fitness_token_replay']:.3f}", "heuristic with silent steps — alignments are the reference"),
    ("Precision (ETC token replay)", f"{s['precision_token_replay']:.3f}", "1 = model allows no unobserved behaviour"),
])
cat = K.category_summary(r["per_variant"], r["deviations"])
dev = K.deviation_summary(r["deviations"], s["cases"])
c1, c2 = st.columns([1, 1.4])
with c1:
    fig = px.pie(cat, names="category", values="cases", hole=0.55, title="Applications by conformance category",
                 color="category", color_discrete_map={"Conforming (incl. permitted variations)": C.COLORS["green"],
                                                       "Operational deviation": C.COLORS["amber"],
                                                       "Potential control concern": C.COLORS["red"],
                                                       K.OPEN_CATEGORY: C.COLORS["grey"]})
    fig.update_layout(height=420, legend=dict(orientation="h", yanchor="top", y=-0.15, xanchor="left", x=0, title_text=""), margin=dict(b=90))
    ui.show_fig(fig, "conformance_categories")
with c2:
    if dev.empty:
        st.success("No deviations: every application fits the reference model.")
    else:
        fig = px.bar(dev.head(12), x="cases_affected", y="description", color="category", orientation="h",
                     color_discrete_map={"Operational deviation": C.COLORS["amber"], "Potential control concern": C.COLORS["red"],
                                         K.OPEN_CATEGORY: C.COLORS["grey"]},
                     title="Most frequent deviations (applications affected)")
        fig.update_layout(height=420, yaxis=dict(autorange="reversed", title_text=""), xaxis=dict(tickformat=",", tickangle=0),
                          legend=dict(orientation="h", yanchor="top", y=-0.2, xanchor="left", x=0, title_text=""), margin=dict(b=90))
        ui.show_fig(fig, "frequent_deviations")
tab1, tab2, tab3, tab4 = st.tabs(["Deviations", "Permitted variations", "Control checks", "Model & deviating traces"])
with tab1:
    st.markdown("**Missing activities** = model moves (the model expects a step the log does not contain). "
                "**Unexpected transitions** = log moves (the log contains a step the model does not allow at that point).")
    ui.table(dev.style.format({"share_of_cases": "{:.2%}"}), hide_index=True, use_container_width=True)
    ui.download_csv(dev, "deviations")
with tab2:
    pv = K.permitted_variation_usage(d["cases"], d["events"])
    ui.table(pv.style.format({"share": "{:.1%}"}), hide_index=True, use_container_width=True)
    st.caption("These behaviours are allowed by the documented model and are NOT counted as deviations.")
with tab3:
    cc = K.control_checks(d["cases"], d["events"], d["offers"])
    ui.table(cc.style.format({"share_of_applications": "{:.2%}"}), hide_index=True, use_container_width=True)
    ui.download_csv(cc, "control_checks")
    ui.note("Control checks identify applications that <b>warrant review</b>. They are not evidence of a regulatory "
            "violation: the event log does not record the bank's policies, the content of the documents, or decisions taken outside the system.")
with tab4:
    fig = petri_net_figure(r["pn"], r["pe"], height=520, title="Reference model as a Petri net")
    ui.show_fig(fig, "reference_petri_net")
    pvv = r["per_variant"][["variant", "cases", "trace_fit", "align_fitness", "token_fitness", "align_cost"]]
    st.markdown("**Per-variant conformance** (deviating variants first)")
    ui.table(pvv.sort_values(["trace_fit", "cases"], ascending=[True, False]), hide_index=True, use_container_width=True, height=360)
    ui.download_csv(pvv, "conformance_per_variant")

ui.release_memory()
