import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
import streamlit as st

from src import config as C
from src import predictive as PR
from src import ui

ui.setup_page("Predictive Analytics (extension)", "Will this application exceed the delay threshold? — predicted when the offers are sent (A_Complete)")
path, f, d = ui.get_data()
st.markdown("""
**Target.** Whether the decision cycle time exceeds *T*, where *T* is the 75th percentile of cycle time among **training**
applications. **Prediction point.** The first `A_Complete` event, when the offers have been sent and the bank waits for the customer.
**Features.** Only information available at that moment: events and work sessions so far, elapsed time, application
attributes, attributes of the first offer, and system workload. **Split.** Chronological, with the first 70% of applications for training.
**Leakage controls.** Training outcomes must be known before the split time. The offer attributes `Selected`, `Accepted` and `CreditScore` are excluded because the data show that they encode the later offer outcome.
""")
c1, c2 = st.columns(2)
train_share = c1.slider("Training share (chronological)", 0.5, 0.85, 0.7, 0.05)
q = c2.slider("Delay threshold quantile", 0.5, 0.9, 0.75, 0.05)


@st.cache_resource(show_spinner="Building features and training three models…", max_entries=2, ttl=ui.CACHE_TTL)
def fit(path, f, train_share, q):
    dd = ui.filtered(path, f)
    X = PR.build_dataset(dd["events"], dd["cases"], dd["offers"], dd["events"][C.TS].max())
    if len(X) < 1000:
        return None
    return PR.train_and_evaluate(X, train_share, q)


if not st.button("Train / evaluate models", type="primary") and "pred_ran" not in st.session_state:
    st.info("Click the button to train the models (≈20–40 s on the full dataset).")
    st.stop()
st.session_state["pred_ran"] = True
res = fit(path, f, train_share, q)
if res is None:
    st.warning("Too few applications in the selection for a defensible model (need ≥ 1,000).")
    st.stop()
for n in res.notes:
    st.markdown(f"- {n}")
ui.cards([("Threshold T", f"{res.threshold_days:.1f} days", f"P{int(q * 100)} of training cycle time"),
          ("Train / test", f"{res.n_train:,} / {res.n_test:,}", f"split at {res.split_time[:10]}"),
          ("Positive rate (test)", f"{res.positive_rate_test:.1%}", f"train {res.positive_rate_train:.1%}"),
          ("Best ROC-AUC", f"{res.metrics['roc_auc'].iloc[:-1].max():.3f}", "chronological hold-out")])
_metric_cols = ["precision", "recall", "f1", "roc_auc", "brier"]
ui.table(res.metrics.assign(**{c: res.metrics[c].map(lambda v: "n/a" if pd.isna(v) else f"{v:.3f}") for c in _metric_cols}),
             hide_index=True, use_container_width=True)
ui.download_csv(res.metrics, "prediction_metrics")
st.caption("Precision, recall and F1 use a 0.5 cut-off. Brier score: lower is better; compare it with the naive baseline. "
           "Models use balanced class weights, which favours recall and inflates predicted probabilities (see calibration).")
c1, c2 = st.columns(2)
with c1:
    fig = px.line(res.roc, x="fpr", y="tpr", color="model", title="ROC curves (test set)")
    fig.add_shape(type="line", x0=0, y0=0, x1=1, y1=1, line=dict(dash="dot", color=C.COLORS["grey"]))
    fig.update_layout(height=430, xaxis_title="False positive rate", yaxis_title="True positive rate", legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="left", x=0, title_text=""),
                      margin=dict(b=90))
    ui.show_fig(fig, "roc_curves")
with c2:
    fig = px.line(res.calibration, x="mean_predicted", y="observed_rate", color="model", markers=True,
                  title="Calibration (observed rate vs mean predicted probability)")
    fig.add_shape(type="line", x0=0, y0=0, x1=1, y1=1, line=dict(dash="dot", color=C.COLORS["grey"]))
    fig.update_layout(height=430, xaxis_title="Mean predicted probability", yaxis_title="Observed rate of late applications",
                      legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="left", x=0, title_text=""), margin=dict(b=90))
    ui.show_fig(fig, "calibration")
imp = res.importance.head(15).assign(feature=lambda d: d["feature"].map(ui.pretty_label))
fig = px.bar(imp, x="importance", y="feature", orientation="h", error_x="std",
             title=f"Permutation importance (ROC-AUC drop) — {imp['model'].iloc[0]}", color_discrete_sequence=[C.COLORS["navy"]])
fig.update_layout(height=460, yaxis=dict(autorange="reversed", title_text=""), xaxis_title="Drop in ROC-AUC when the feature is shuffled")
ui.show_fig(fig, "feature_importance")
ui.note("Interpretation: importance shows statistical association within this dataset, not causation. "
        "This module is an <b>optional extension</b>; operational use would require prospective validation and drift monitoring.")

ui.release_memory()
