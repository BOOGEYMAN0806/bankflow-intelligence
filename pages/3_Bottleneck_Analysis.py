import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src import config as C
from src import performance as P
from src import ui
from src.preprocessing import view
from src.visuals import RAG_SCALE, fmt_hours, fmt_pct, short

ui.setup_page("Bottleneck Analysis", "Where applications wait — ranked by operational impact (frequency × duration), not by average duration alone")
path, f, d = ui.get_data()
cases = d["cases"]

ui.note("<b>Time definitions.</b> <b>Processing</b> = active work on a work item (start/resume → suspend/complete). "
        "<b>Queue</b> = work item created → first start. <b>Suspended</b> = work item parked (often awaiting the customer). "
        "<b>Waiting between milestones</b> = elapsed time between consecutive application/offer events. "
        "<b>Limitation:</b> A_ and O_ events are instantaneous state changes, so they have no processing duration of their own; "
        "processing time is measurable only for W_ work items.")
st.write("")
c1, c2 = st.columns([1.5, 1])
with c1:
    level = ui.level_selector("bn_level")
with c2:
    min_freq = st.number_input("Minimum transition frequency", 1, 10000, 50, 10)
bn = ui.a_bottlenecks(path, f, level, int(min_freq))
comp = ui.a_composition(path, f)
wp = ui.a_workitem_perf(path, f)

tab1, tab2, tab3, tab4, tab5 = st.tabs(["Bottleneck ranking", "Processing vs waiting", "Work-item performance",
                                        "Heatmaps", "Performance by variant"])
with tab1:
    if bn.empty:
        st.info("No transitions above the minimum frequency.")
    else:
        top = bn.head(15).copy()
        top["transition"] = top["source"].map(short) + " → " + top["target"].map(short)
        sev_col = {"Critical": C.COLORS["red"], "Significant": C.COLORS["amber"], "Minor": C.COLORS["green"]}
        fig = px.bar(top, x="total_days", y="transition", orientation="h", color="severity", color_discrete_map=sev_col,
                     hover_data={"frequency": ":,", "median_h": ":.1f", "p90_h": ":.1f", "case_reach": ":.1%"},
                     title="Top 15 waiting points by total impact (sum of waiting days across applications)")
        fig.update_layout(height=520, yaxis=dict(autorange="reversed"), xaxis_title="total waiting (days)")
        ui.show_fig(fig, f"bottleneck_ranking_{level}")
        MIN_H = 1 / 60  # plot sub-minute medians at 1 minute so the log axis stays readable; hover shows the real value
        sc = bn.assign(plot_h=bn["median_h"].clip(lower=MIN_H))
        fig2 = px.scatter(sc, x="frequency", y="plot_h", size="total_days", color="severity", color_discrete_map=sev_col,
                          hover_name=sc["source"].map(short) + " → " + sc["target"].map(short), log_x=True, log_y=True,
                          hover_data={"plot_h": False, "median_h": ":.2f", "total_days": ":,.0f", "frequency": ":,"},
                          title="Frequency vs median waiting time (bubble = total impact)")
        fig2.update_layout(height=460, xaxis_title="frequency (log scale)", yaxis_title="median waiting time (log scale)",
                           yaxis=dict(tickvals=[MIN_H, 0.1, 1, 8, 24, 24 * 7, 24 * 30],
                                      ticktext=["≤1 min", "6 min", "1 h", "8 h", "1 day", "1 week", "1 month"]))
        ui.show_fig(fig2, f"bottleneck_matrix_{level}")
        show = bn[["rank", "source", "target", "frequency", "cases", "case_reach", "median_h", "mean_h", "p90_h",
                   "total_days", "days_per_app", "share_of_waiting", "severity"]]
        ui.table(show.style.format({"case_reach": "{:.1%}", "share_of_waiting": "{:.1%}", "median_h": "{:.1f}",
                                        "mean_h": "{:.1f}", "p90_h": "{:.1f}", "total_days": "{:,.0f}",
                                        "days_per_app": "{:.2f}"}), hide_index=True, use_container_width=True)
        ui.download_csv(show, f"bottlenecks_{level}")
        st.caption("Severity: Critical = ≥10% of all waiting time, or reaches ≥25% of applications with a median in the top quartile; "
                   "Significant = ≥3% of all waiting time; otherwise Minor.")

with tab2:
    ui.cards([
        ("Median active processing", fmt_hours(comp["processing_h"].median()), "per completed application (work items)"),
        ("Median elapsed time", f"{comp['elapsed_h'].median() / 24:.1f} days", "start → decision"),
        ("Median touch-time ratio", fmt_pct(comp["touch_ratio"].median(), 2), "processing ÷ elapsed", "bad"),
        ("Waiting share of elapsed time", fmt_pct(1 - comp["processing_h"].sum() / comp["elapsed_h"].sum(), 2),
         "all completed applications", "bad"),
    ])
    c1, c2 = st.columns(2)
    with c1:
        fig = px.histogram(comp, x="processing_h", nbins=80, range_x=[0, comp["processing_h"].quantile(0.99)],
                           title="Processing time per application (hours of active work)",
                           color_discrete_sequence=[C.COLORS["blue"]])
        fig.update_layout(height=360)
        ui.show_fig(fig, "processing_time_distribution")
    with c2:
        g = (comp.groupby("outcome")[["processing_h", "waiting_h"]].median().reset_index()
             .rename(columns={"processing_h": "Active processing", "waiting_h": "Waiting"})
             .melt("outcome", var_name="Time", value_name="hours"))
        fig = px.bar(g, x="outcome", y="hours", color="Time", barmode="group",
                     color_discrete_map={"Active processing": C.COLORS["green"], "Waiting": C.COLORS["red"]},
                     title="Median processing vs waiting hours by outcome", log_y=True)
        fig.update_layout(height=360, yaxis_title="Hours (log scale)", xaxis_title="Outcome", legend_title_text="")
        ui.show_fig(fig, "processing_vs_waiting")
    ui.download_csv(comp.drop(columns=["start_ts", "outcome_ts"]), "case_time_composition")

with tab3:
    if wp.empty:
        st.info("No work-item lifecycle data in this selection.")
    else:
        m = wp.melt(id_vars="activity", value_vars=["processing_h_mean", "queue_h_mean", "suspended_h_mean"],
                    var_name="Time", value_name="hours")
        m["Time"] = m["Time"].map({"processing_h_mean": "Processing", "queue_h_mean": "Queue",
                                   "suspended_h_mean": "Suspended"})
        fig = px.bar(m, y="activity", x="hours", color="Time", orientation="h", barmode="stack",
                     color_discrete_map={"Processing": C.COLORS["green"], "Queue": C.COLORS["amber"], "Suspended": C.COLORS["red"]},
                     title="Mean hours per work item: processing vs queue vs suspended")
        fig.update_layout(height=420, yaxis=dict(autorange="reversed"), xaxis_title="hours")
        ui.show_fig(fig, "workitem_time_breakdown")
        ui.table(wp.style.format({c: "{:,.2f}" for c in wp.columns if c.endswith("_h") or "_h_" in c} |
                                     {"case_reach": "{:.1%}", "touch_ratio": "{:.2%}", "sessions_per_instance": "{:.2f}"}),
                     hide_index=True, use_container_width=True)
        ui.download_csv(wp, "workitem_performance")
        seg = d["segments"]
        p = seg[(seg["kind"] == "processing") & (seg["duration_h"] < seg["duration_h"].quantile(0.99))]
        fig = px.box(p, x=C.ACT, y="duration_h", points=False, title="Processing-session duration by work item (≤P99)",
                     color_discrete_sequence=[C.COLORS["navy"]])
        fig.update_layout(height=380, yaxis_title="hours")
        ui.show_fig(fig, "processing_session_box")

with tab4:
    hm = P.activity_month_heatmap(view(d["events"], level))
    fig = px.imshow(hm, aspect="auto", color_continuous_scale=RAG_SCALE,
                    title="Median waiting time after each activity (hours) by month", labels=dict(color="hours"))
    fig.update_layout(height=max(380, 26 * len(hm)))
    ui.show_fig(fig, f"waiting_heatmap_{level}")
    wh = P.weekday_hour_load(d["events"])
    fig = px.imshow(wh, aspect="auto", color_continuous_scale=[[0, "#EAF1F8"], [1, C.COLORS["navy"]]],
                    title="Workload: events by weekday and hour (Europe/Amsterdam)", labels=dict(x="Hour of day", y="", color="Events"))
    fig.update_layout(height=340)
    ui.show_fig(fig, "weekday_hour_heatmap")

with tab5:
    vt, cv = ui.a_variants(path, f, "application", False)
    top = vt.head(12).copy()
    top["label"] = "V" + top["variant_rank"].astype(str)
    fig = px.bar(top, x="label", y="median_cycle_days", color="p90_cycle_days", color_continuous_scale=RAG_SCALE,
                 hover_data={"cases": ":,", "variant": True}, title="Median cycle time of the 12 most frequent application-level variants")
    fig.update_layout(height=380, xaxis_title="Variant (by frequency rank)")
    ui.show_fig(fig, "performance_by_variant")
    ui.table(top[["label", "cases", "pct_cases", "median_cycle_days", "p90_cycle_days", "variant"]]
                 .style.format({"pct_cases": "{:.1%}", "median_cycle_days": "{:.1f}", "p90_cycle_days": "{:.1f}"}),
                 hide_index=True, use_container_width=True)

ui.release_memory()
