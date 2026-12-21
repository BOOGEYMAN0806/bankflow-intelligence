import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src import config as C
from src import kpis as K
from src import ui
from src.visuals import fmt_num, fmt_pct

ui.setup_page("Executive Overview", "Headline performance of the loan application process — all figures follow the sidebar filters")
path, f, d = ui.get_data()
cases, events = d["cases"], d["events"]
k = ui.a_kpis(path, f)
rw = ui.a_rework(path, f)["kpis"]
vt, _ = ui.a_variants(path, f, C.DEFAULT_VIEW, False)

conf = st.session_state.get("conformance_summary")
ui.cards([
    ("Applications", fmt_num(k["applications"]), f"{fmt_num(k['offers'])} offers · {k['offers_per_case']:.2f} per application"),
    ("Events", fmt_num(k["events"]), f"{k['events_per_case']:.1f} per application"),
    ("Completed applications", fmt_num(k["closed_applications"]), f"{fmt_num(k['open_applications'])} still open at extraction"),
    ("Approval rate", fmt_pct(k["approval_rate"]), f"of completed · cancelled {fmt_pct(k['cancellation_rate'])} · denied {fmt_pct(k['denial_rate'])}",
     "good" if k["approval_rate"] >= 0.5 else "warn"),
    ("Median cycle time", f"{k['median_cycle_days']:.1f} days", "application start → decision (completed only)",
     "warn" if k["median_cycle_days"] > 14 else "good"),
    ("90th percentile cycle time", f"{k['p90_cycle_days']:.1f} days", f"mean {k['mean_cycle_days']:.1f} days",
     "bad" if k["p90_cycle_days"] > 30 else "warn"),
    ("Rework rate", fmt_pct(rw["rework_rate"]), "applications with genuine rework (see Rework page)",
     "bad" if rw["rework_rate"] > 0.3 else "warn"),
    ("Process variants", fmt_num(len(vt)), "application + offer milestone level"),
])
if conf:
    ui.cards([
        ("Conformance — fitting cases", fmt_pct(conf["fitting_case_share"]), f"model: {conf.get('model', '')[:40]}",
         "good" if conf["fitting_case_share"] > 0.9 else "warn"),
        ("Alignment fitness", f"{conf['log_fitness_alignments']:.3f}", "1.0 = all behaviour fits"),
        ("Precision", f"{conf['precision_token_replay']:.3f}", "1.0 = model allows no extra behaviour"),
        ("Conformance scope", "Current selection" if conf.get("filter") == f.describe() else "Other selection",
         "re-run on Conformance page after changing filters"),
    ])
else:
    ui.note("Conformance metrics appear here after running the check on the <b>Conformance Checking</b> page.")

st.write("")
c1, c2 = st.columns([1.3, 1])
with c1:
    tp = K.throughput(cases, "W")
    fig = go.Figure()
    fig.add_bar(x=tp["period"], y=tp["arrivals"], name="New applications", marker_color=C.COLORS["blue_light"])
    fig.add_scatter(x=tp["period"], y=tp["decisions"], name="Decisions", mode="lines", line=dict(color=C.COLORS["navy"], width=2.5))
    fig.update_layout(title="Weekly throughput: arrivals vs decisions", height=360, legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0), margin=dict(b=70))
    ui.show_fig(fig, "weekly_throughput")
with c2:
    od = K.outcome_distribution(cases)
    fig = px.pie(od, names="outcome", values="applications", hole=0.55, color="outcome", color_discrete_map=C.OUTCOME_COLORS,
                 title="Application outcomes")
    fig.update_layout(height=360)
    ui.show_fig(fig, "outcomes")

c1, c2 = st.columns(2)
with c1:
    closed = cases[cases["is_closed"]]
    fig = px.histogram(closed, x="cycle_time_days", color="outcome", nbins=80, color_discrete_map=C.OUTCOME_COLORS,
                       title="Cycle-time distribution by outcome (completed applications)", barmode="overlay", opacity=0.7)
    for q, lab, pos in ((0.5, "median", "top left"), (0.9, "P90", "top right")):
        v = closed["cycle_time_days"].quantile(q)
        fig.add_vline(x=v, line_dash="dash", line_color=C.COLORS["navy"], annotation_text=f"{lab} {v:.1f}d",
                      annotation_position=pos, annotation_font_size=11)
    x99 = float(closed["cycle_time_days"].quantile(0.99)) if len(closed) else 1.0
    fig.update_layout(height=380, xaxis_title="days (view up to P99; double-click to show all)",
                      xaxis_range=[0, max(x99 * 1.05, 1.0)])
    ui.show_fig(fig, "cycle_time_distribution")
with c2:
    m = K.monthly_kpis(cases)
    fig = go.Figure()
    fig.add_scatter(x=m["start_month"], y=m["median_cycle_days"], name="Median cycle (days)", line=dict(color=C.COLORS["navy"], width=2.5))
    fig.add_scatter(x=m["start_month"], y=m["p90_cycle_days"], name="P90 cycle (days)", line=dict(color=C.COLORS["red"], dash="dot"))
    fig.add_bar(x=m["start_month"], y=m["approval_rate"] * 100, name="Approval rate (%)", yaxis="y2",
                marker_color=C.COLORS["green"], opacity=0.3)
    fig.update_layout(title="Monthly trend by application start month", height=380,
                      yaxis2=dict(overlaying="y", side="right", range=[0, 100], title="%"), legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0), margin=dict(b=70))
    ui.show_fig(fig, "monthly_trend")
    ui.note("Applications started in the final weeks have less time to finish before extraction (right-censoring); "
            "recent months therefore show more open cases and shorter observed cycle times.")

st.markdown("#### Segment comparison")
seg = st.radio("Compare by", ["application_type", "loan_goal"], horizontal=True,
               format_func=lambda x: x.replace("_", " ").title())
t = K.cycle_time_by(cases, seg)
t2 = cases.groupby(seg)["outcome"].value_counts(normalize=True).unstack().fillna(0)
t = t.merge(t2.add_prefix("share_"), left_on=seg, right_index=True, how="left")
ui.table(t.style.format({c: "{:.1f}" for c in ["mean_days", "median_days", "p90_days"]} |
                            {c: "{:.1%}" for c in t.columns if c.startswith("share_")}), hide_index=True, use_container_width=True)
ui.download_csv(t, f"kpis_by_{seg}")
kt = __import__("pandas").DataFrame([{"metric": a, "value": b} for a, b in k.items()] +
                                    [{"metric": f"rework_{a}", "value": b} for a, b in rw.items()])
ui.download_csv(kt, "kpi_table", "⬇ Download KPI table (CSV)")

ui.release_memory()
