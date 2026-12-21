"""Shared Streamlit UI layer: theme, data loading, global filters, cached analyses, exports."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from src import config as C
from src import kpis as K
from src import performance as P
from src import rework as R
from src import variants as V
from src.filters import CaseFilter, filter_cases, restrict
from src.preprocessing import view
from src.visuals import fmt_num, fmt_pct

# Cached results expire after an hour and the number kept per analysis is small, so a long-running public
# server holds a bounded amount of memory however many filter combinations visitors try.
CACHE_TTL = 3600


def release_memory() -> None:
    """Return freed memory to the operating system after a heavy computation (Linux/glibc only)."""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass

TABLES = ("events", "cases", "offers", "workitems", "segments")

CSS = f"""
<style>
  .stApp {{ background-color: {C.COLORS['bg']}; }}
  section[data-testid="stSidebar"] {{ background-color: {C.COLORS['navy']}; }}
  section[data-testid="stSidebar"] * {{ color: #E8EEF5 !important; }}
  section[data-testid="stSidebar"] [data-baseweb="select"] * {{ color: {C.COLORS['navy']} !important; }}
  section[data-testid="stSidebar"] [data-baseweb="tag"] {{ background-color: {C.COLORS['blue_light']} !important; }}
  section[data-testid="stSidebar"] [data-baseweb="tag"] * {{ color: {C.COLORS['navy']} !important; }}
  section[data-testid="stSidebar"] input {{ color: {C.COLORS['navy']} !important; }}
  h1, h2, h3 {{ color: {C.COLORS['navy']}; font-family: Inter, 'Helvetica Neue', Arial, sans-serif; }}
  .bf-header {{ background: linear-gradient(90deg, {C.COLORS['navy']} 0%, {C.COLORS['navy_mid']} 100%);
               padding: 18px 24px; border-radius: 10px; margin-bottom: 18px; }}
  .bf-header h1 {{ color: white; margin: 0; font-size: 1.6rem; }}
  .bf-header p {{ color: #C9D6E8; margin: 4px 0 0 0; font-size: 0.92rem; }}
  .bf-card {{ background: white; border-radius: 10px; padding: 14px 16px; border-left: 5px solid {C.COLORS['navy']};
             box-shadow: 0 1px 3px rgba(11,37,69,0.08); height: 100%; }}
  .bf-card .lbl {{ color: {C.COLORS['grey']}; font-size: 0.78rem; text-transform: uppercase; letter-spacing: .04em; }}
  .bf-card .val {{ color: {C.COLORS['navy']}; font-size: 1.55rem; font-weight: 700; margin-top: 2px; }}
  .bf-card .sub {{ color: {C.COLORS['grey']}; font-size: 0.78rem; margin-top: 2px; }}
  .bf-good {{ border-left-color: {C.COLORS['green']}; }}
  .bf-warn {{ border-left-color: {C.COLORS['amber']}; }}
  .bf-bad  {{ border-left-color: {C.COLORS['red']}; }}
  .bf-note {{ background: #EAF1F8; border-radius: 8px; padding: 10px 14px; color: {C.COLORS['navy']}; font-size: 0.88rem; }}
  .bf-sim  {{ background: #FFF4E0; border: 1px solid {C.COLORS['amber']}; border-radius: 8px; padding: 10px 14px;
             color: #6E4A06; font-size: 0.88rem; }}
  .bf-badge {{ display:inline-block; padding: 2px 8px; border-radius: 10px; font-size: 0.75rem; font-weight: 600; color: white; }}
  div[data-testid="stMetricValue"] {{ color: {C.COLORS['navy']}; }}
</style>
"""


def setup_page(title: str, subtitle: str = "") -> None:
    st.set_page_config(page_title=f"BankFlow Intelligence — {title}", page_icon="🏦", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f'<div class="bf-header"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)


def card(label: str, value: str, sub: str = "", status: str = "") -> str:
    cls = {"good": "bf-good", "warn": "bf-warn", "bad": "bf-bad"}.get(status, "")
    return f'<div class="bf-card {cls}"><div class="lbl">{label}</div><div class="val">{value}</div><div class="sub">{sub}</div></div>'


def cards(items: list[tuple], per_row: int = 4) -> None:
    for i in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, it in zip(cols, items[i:i + per_row]):
            col.markdown(card(*it), unsafe_allow_html=True)
        st.write("")


def note(text: str, kind: str = "note") -> None:
    st.markdown(f'<div class="bf-{kind}">{text}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def available_sources() -> dict[str, Path]:
    out = {}
    if (C.PROCESSED_DIR / "cases.parquet").exists():
        out["Full dataset (BPI Challenge 2017)"] = C.PROCESSED_DIR
    if (C.SAMPLE_DIR / "cases.parquet").exists():
        out["Development sample"] = C.SAMPLE_DIR
    return out


@st.cache_resource(show_spinner="Loading processed event data…")
def load_tables(path: str) -> dict:
    p = Path(path)
    t = {name: pd.read_parquet(p / f"{name}.parquet") for name in TABLES}
    for name in ("events", "workitems", "segments", "offers"):
        if C.CASE in t[name]:
            t[name][C.CASE] = t[name][C.CASE].astype(str)
    t["cases"][C.CASE] = t["cases"][C.CASE].astype(str)
    if C.ACT in t["events"]:
        t["events"][C.ACT] = t["events"][C.ACT].astype(str)
    for name in TABLES:  # Arrow-backed strings: same values and semantics, about a third of the memory
        df = t[name]
        for col in df.columns:
            if isinstance(df[col].dtype, pd.StringDtype) or df[col].dtype == object and df[col].map(
                    lambda v: v is None or isinstance(v, str)).all():
                df[col] = df[col].astype("string[pyarrow]")
    t["dq"] = json.loads((p / "data_quality.json").read_text())
    t["meta"] = json.loads((p / "metadata.json").read_text())
    return t


def source_path() -> str:
    srcs = available_sources()
    if not srcs:
        st.error("No processed data found. Run `python -m src.pipeline` first (see README).")
        st.stop()
    key = st.session_state.get("source_name")
    if key not in srcs:
        key = next(iter(srcs))
        st.session_state["source_name"] = key
    return str(srcs[key])


def sidebar_filters() -> CaseFilter:
    """Global filters (persist across pages via session_state)."""
    srcs = available_sources()
    if not srcs:
        st.error("No processed data found. Run `python -m src.pipeline` first (see README).")
        st.stop()
    # Re-assign widget keys so selections persist when switching pages (Streamlit multipage behaviour).
    for k in ("f_dates", "f_types", "f_goals", "f_outcomes", "f_amt"):
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]
    with st.sidebar:
        st.markdown("### 🏦 BankFlow Intelligence")
        names = list(srcs)
        cur = st.session_state.get("source_name", names[0])
        st.session_state["source_name"] = st.selectbox("Dataset", names, index=names.index(cur) if cur in names else 0,
                                                       key="f_source_widget", help="The development sample is for testing only — do not report its results as findings.")
        t = load_tables(str(srcs[st.session_state["source_name"]]))
        cases = t["cases"]
        st.markdown("#### Filters")
        dmin, dmax = cases["start_date"].min().date(), cases["start_date"].max().date()
        kw = {} if "f_dates" in st.session_state else {"value": (dmin, dmax)}
        rng = st.date_input("Application start date", min_value=dmin, max_value=dmax, key="f_dates", **kw)
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            d0, d1 = pd.Timestamp(rng[0]), pd.Timestamp(rng[1])
        else:
            d0, d1 = pd.Timestamp(dmin), pd.Timestamp(dmax)
        types = st.multiselect("Application type", sorted(cases["application_type"].dropna().unique()), key="f_types")
        goals = st.multiselect("Loan goal", sorted(cases["loan_goal"].dropna().unique()), key="f_goals")
        outs = st.multiselect("Outcome", sorted(cases["outcome"].unique()), key="f_outcomes")
        amax = float(cases["requested_amount"].max())
        kw = {} if "f_amt" in st.session_state else {"value": (0.0, amax)}
        amt = st.slider("Requested amount (€)", 0.0, amax, step=1000.0, format="€%.0f", key="f_amt", **kw)
        f = CaseFilter(
            start_date_from=d0 if d0.date() != dmin else None, start_date_to=d1 if d1.date() != dmax else None,
            application_types=tuple(types), loan_goals=tuple(goals), outcomes=tuple(outs),
            amount_min=amt[0] if amt[0] > 0 else None, amount_max=amt[1] if amt[1] < amax else None)
        if f.start_date_from is not None and f.start_date_to is None:
            f = CaseFilter(**{**f.__dict__, "start_date_to": pd.Timestamp(dmax)})
        if f.start_date_to is not None and f.start_date_from is None:
            f = CaseFilter(**{**f.__dict__, "start_date_from": pd.Timestamp(dmin)})
        st.caption(f"Selection: {f.describe()}")
        if "Development sample" == st.session_state["source_name"]:
            st.warning("Development sample — results are NOT final findings.")
        st.markdown("---")
        st.caption("Data: BPI Challenge 2017 (van Dongen, 2017), 4TU.ResearchData.")
    return f


@st.cache_resource(show_spinner="Applying filters…", max_entries=3, ttl=CACHE_TTL)
def filtered(path: str, f: CaseFilter) -> dict:
    t = load_tables(path)
    cases = filter_cases(t["cases"], f)
    ids = set(cases[C.CASE])
    if f.is_empty():
        return {"cases": cases, "events": t["events"], "offers": t["offers"], "workitems": t["workitems"],
                "segments": t["segments"]}
    return {"cases": cases, "events": restrict(t["events"], ids), "offers": restrict(t["offers"], ids),
            "workitems": restrict(t["workitems"], ids), "segments": restrict(t["segments"], ids)}


def get_data() -> tuple[str, CaseFilter, dict]:
    f = sidebar_filters()
    path = source_path()
    d = filtered(path, f)
    if d["cases"].empty:
        st.warning("No applications match the selected filters.")
        st.stop()
    return path, f, d


# ---------------------------------------------------------------------------
# Cached analyses (keyed by data source + filter + parameters)
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner="Computing KPIs…", max_entries=6, ttl=CACHE_TTL)
def a_kpis(path, f):
    d = filtered(path, f)
    return K.headline_kpis(d["cases"], d["events"], d["offers"])


@st.cache_data(show_spinner="Computing transitions…", max_entries=6, ttl=CACHE_TTL)
def a_transitions(path, f, level):
    d = filtered(path, f)
    return P.transitions(view(d["events"], level))


@st.cache_data(show_spinner="Ranking bottlenecks…", max_entries=6, ttl=CACHE_TTL)
def a_bottlenecks(path, f, level, min_freq):
    d = filtered(path, f)
    return P.rank_bottlenecks(a_transitions(path, f, level), len(d["cases"]), min_freq)


@st.cache_data(show_spinner="Analysing work items…", max_entries=6, ttl=CACHE_TTL)
def a_workitem_perf(path, f):
    d = filtered(path, f)
    return P.workitem_performance(d["workitems"], len(d["cases"]))


@st.cache_data(show_spinner="Analysing time composition…", max_entries=6, ttl=CACHE_TTL)
def a_composition(path, f):
    d = filtered(path, f)
    return P.case_time_composition(d["cases"], d["workitems"])


@st.cache_data(show_spinner="Detecting repetitions…", max_entries=6, ttl=CACHE_TTL)
def a_rework(path, f):
    d = filtered(path, f)
    counts = R.occurrence_counts(d["events"], d["workitems"])
    crw = R.case_rework(d["cases"], counts)
    return {"counts": counts, "case": crw, "kpis": R.rework_kpis(crw),
            "summary": R.repetition_summary(counts, len(d["cases"])), "impact": R.rework_time_impact(crw)}


@st.cache_data(show_spinner="Discovering variants…", max_entries=6, ttl=CACHE_TTL)
def a_variants(path, f, level, collapse):
    d = filtered(path, f)
    return V.variant_table(view(d["events"], level), d["cases"], collapse)


@st.cache_data(show_spinner="Counting hand-offs…", max_entries=6, ttl=CACHE_TTL)
def a_handoffs(path, f):
    d = filtered(path, f)
    return P.handoffs(d["events"])


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------
def download_csv(df: pd.DataFrame, name: str, label: str | None = None, key: str | None = None) -> None:
    st.download_button(label or f"⬇ Download {name} (CSV)", df.to_csv(index=False).encode("utf-8"),
                       file_name=f"{name}.csv", mime="text/csv", key=key or f"dl_{name}", on_click="ignore")


def download_fig(fig, name: str, key: str | None = None) -> None:
    html = fig.to_html(include_plotlyjs="cdn", full_html=True)
    st.download_button("⬇ Interactive chart (HTML)", html.encode("utf-8"), file_name=f"{name}.html",
                       mime="text/html", key=key or f"dlf_{name}", on_click="ignore",
                       help="PNG export: use the camera icon in the chart toolbar.")


def _tidy_titles(fig) -> None:
    """Replace raw column names used as axis/legend titles (e.g. 'extra_occurrences') with readable labels."""
    def fix(t):
        if not isinstance(t, str) or not t:
            return t
        if " " not in t and ("_" in t or t.islower()):
            return pretty_label(t)
        # hand-written lowercase titles ("median cycle (days)") -> sentence case; leave codes such as "A_Complete" alone
        return t[0].upper() + t[1:] if t[0].islower() else t
    fig.for_each_xaxis(lambda a: a.update(title_text=fix(a.title.text)))
    fig.for_each_yaxis(lambda a: a.update(title_text=fix(a.title.text)))
    if fig.layout.legend and fig.layout.legend.title and fig.layout.legend.title.text:
        fig.update_layout(legend_title_text=fix(fig.layout.legend.title.text))
    # facet titles "activity=A_Incomplete" -> "A_Incomplete"
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=", 1)[1]) if a.text and "=" in a.text
                            and a.text.split("=", 1)[0].replace("_", "").isalpha() else ())
    # legend entries that are snake_case codes ("genuine_rework") -> "Genuine rework"; activity names are left as they are
    for tr in fig.data:
        nm = getattr(tr, "name", None)
        if isinstance(nm, str) and "_" in nm and nm.islower() and " " not in nm:
            tr.update(name=pretty_label(nm))
    if fig.layout.coloraxis and fig.layout.coloraxis.colorbar and fig.layout.coloraxis.colorbar.title:
        t = fig.layout.coloraxis.colorbar.title.text
        if t:
            fig.update_layout(coloraxis_colorbar_title_text=fix(t))


def show_fig(fig, name: str, key: str | None = None) -> None:
    _tidy_titles(fig)
    st.plotly_chart(fig, use_container_width=True, config={"toImageButtonOptions": {"format": "png", "filename": name,
                                                                                     "scale": 2},
                                                           "displaylogo": False})
    download_fig(fig, name, key)


def level_selector(key: str, default: str = C.DEFAULT_VIEW) -> str:
    opts = list(C.VIEW_LEVELS)
    return st.selectbox("Abstraction level", opts, index=opts.index(default), format_func=lambda x: C.VIEW_LEVELS[x],
                        key=key)


# ---------------------------------------------------------------------------
# Tables with readable column headers (display only: data and CSV exports keep the real names)
# ---------------------------------------------------------------------------
_TOKENS = {"p50": "P50", "p75": "P75", "p90": "P90", "p95": "P95", "p99": "P99", "roc": "ROC", "auc": "AUC",
           "f1": "F1", "ci": "CI", "id": "ID", "kpi": "KPI", "pct": "%", "n": "n", "h": "(h)", "days": "(days)",
           "min": "(min)", "dfg": "DFG", "pred": "prediction point", "offer1": "first offer:", "fpr": "false positive rate",
           "tpr": "true positive rate"}


def pretty_label(col) -> str:
    """'median_cycle_days' -> 'Median cycle (days)'; labels already written for people are kept."""
    s = str(col)
    if "_" not in s and (" " in s or not s.islower()):
        return s
    words = [w for w in s.split("_") if w]
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if lw == "roc" and i + 1 < len(words) and words[i + 1].lower() == "auc":
            out.append("ROC-AUC")
            continue
        if lw == "auc" and out and out[-1] == "ROC-AUC":
            continue
        if lw == "n" and i == 0 and len(words) > 1:
            out.append("number of")
            continue
        if lw in ("h", "days", "min") and i == 0:
            out.append(w)  # a leading unit is the subject ("days_per_app" -> "Days per app")
            continue
        out.append(_TOKENS.get(lw, w))
    text = " ".join(out).replace("( ", "(")
    return text[:1].upper() + text[1:] if text else s


def table(data, **kw):
    """st.dataframe with readable headers. Accepts a DataFrame or a pandas Styler."""
    df = data.data if hasattr(data, "data") and hasattr(data, "format") else data
    cfg = {c: st.column_config.Column(pretty_label(c)) for c in df.columns if pretty_label(c) != str(c)}
    cfg.update(kw.pop("column_config", None) or {})
    kw.setdefault("hide_index", True)
    kw.setdefault("use_container_width", True)
    return st.dataframe(data, column_config=cfg, **kw)
