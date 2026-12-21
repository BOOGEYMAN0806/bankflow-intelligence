import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src import config as C
from src import ui
from src.variants import significant_variants, short_label, variant_coverage
from src.visuals import RAG_SCALE, fmt_num, fmt_pct

ui.setup_page("Process Variant Analysis", "Distinct activity sequences, how often they occur and how they perform")
path, f, d = ui.get_data()
c1, c2, c3 = st.columns([1.5, 1, 1])
with c1:
    level = ui.level_selector("var_level", "application")
with c2:
    collapse = st.checkbox("Collapse immediate repetitions", False, help="A, A, B → A, B")
with c3:
    top_n = st.slider("Variants shown", 5, 50, 15)
vt, cv = ui.a_variants(path, f, level, collapse)
k = ui.a_kpis(path, f)
sv = significant_variants(vt, k["median_cycle_days"])
cov = variant_coverage(vt)
ui.cards([("Variants", fmt_num(cov["total_variants"]), C.VIEW_LEVELS[level]),
          ("Top variant share", fmt_pct(vt["pct_cases"].iloc[0]), f"{fmt_num(vt['cases'].iloc[0])} applications"),
          ("Variants for 80% of cases", fmt_num(cov["variants_for_80pct"]), ""),
          ("Singleton variants", fmt_num(cov["singleton_variants"]), "long tail of unique paths", "warn")])

top = sv.head(top_n).copy()
top["label"] = "V" + top["variant_rank"].astype(str)
tab1, tab2, tab3, tab4 = st.tabs(["Frequency", "Cycle time & complexity", "Outcomes", "Variant explorer"])
with tab1:
    fig = go.Figure()
    fig.add_bar(x=top["label"], y=top["cases"], name="Applications", marker_color=C.COLORS["navy"],
                hovertext=top["variant"].map(short_label))
    fig.add_scatter(x=top["label"], y=top["cum_pct_cases"] * 100, name="Cumulative % of applications", yaxis="y2", mode="lines+markers",
                    line=dict(color=C.COLORS["amber"]))
    fig.update_layout(title="Variant frequency (Pareto)", height=440, yaxis_title="Applications",
                      yaxis2=dict(overlaying="y", side="right", range=[0, 100], title="Cumulative %"),
                      legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0), margin=dict(b=70))
    ui.show_fig(fig, f"variant_pareto_{level}")
with tab2:
    fig = px.scatter(top, x="activities", y="median_cycle_days", size="cases", color="significance", text="label",
                     hover_data={"variant": True, "p90_cycle_days": ":.1f"},
                     color_discrete_map={"High volume & slow": C.COLORS["red"], "High volume": C.COLORS["navy"],
                                         "Low volume & slow": C.COLORS["amber"], "Long tail": C.COLORS["grey"]},
                     title="Complexity (number of steps) vs median cycle time — bubble = applications")
    fig.add_hline(y=k["median_cycle_days"], line_dash="dot", annotation_text="overall median")
    fig.update_traces(textposition="top center")
    fig.update_layout(height=460, xaxis_title="steps in variant", yaxis_title="median cycle (days)")
    ui.show_fig(fig, f"variant_complexity_{level}")
    fig = px.box(cv[cv["variant_rank"] <= min(top_n, 12)], x="variant_rank", y="cycle_time_days", points=False,
                 title="Cycle-time distribution of the most frequent variants", color_discrete_sequence=[C.COLORS["blue"]])
    fig.update_layout(height=380, xaxis_title="variant rank")
    ui.show_fig(fig, f"variant_cycle_box_{level}")
with tab3:
    share_cols = [c for c in top.columns if c.startswith("share_")]
    m = top.melt(id_vars="label", value_vars=share_cols, var_name="outcome", value_name="share")
    m["outcome"] = m["outcome"].str.replace("share_", "")
    fig = px.bar(m, x="label", y="share", color="outcome", color_discrete_map=C.OUTCOME_COLORS,
                 title="Outcome mix per variant")
    fig.update_layout(height=400, yaxis_tickformat=".0%")
    ui.show_fig(fig, f"variant_outcomes_{level}")
with tab4:
    cols = ["variant_rank", "cases", "pct_cases", "cum_pct_cases", "activities", "repetitions", "mean_cycle_days",
            "median_cycle_days", "p90_cycle_days", "significance"] + share_cols + ["variant"]
    ui.table(sv[cols].head(500).style.format({"pct_cases": "{:.2%}", "cum_pct_cases": "{:.1%}", "mean_cycle_days": "{:.1f}",
                                                  "median_cycle_days": "{:.1f}", "p90_cycle_days": "{:.1f}"} |
                                                 {c: "{:.0%}" for c in share_cols}),
                 hide_index=True, use_container_width=True, height=420)
    ui.download_csv(sv[cols], f"variants_{level}")
    r = st.number_input("Show variant #", 1, len(vt), 1)
    seq = vt.loc[vt["variant_rank"] == r, "variant"].iloc[0].split(" → ")
    st.markdown(" → ".join(f"`{s}`" for s in seq))
st.markdown("#### Which variants are operationally significant?")
hv = sv[sv["significance"] == "High volume & slow"]
st.markdown(
    f"- **High volume & slow** (≥1% of applications and median > 1.25× overall median of {k['median_cycle_days']:.1f} days): "
    f"{len(hv)} variants covering {fmt_pct(hv['pct_cases'].sum())} of applications — the priority for redesign.\n"
    f"- **High volume** variants that are fast represent the de-facto 'happy paths' worth standardising.\n"
    f"- The **long tail** ({fmt_num(cov['singleton_variants'])} unique paths) indicates exception handling rather than design.")

ui.release_memory()
