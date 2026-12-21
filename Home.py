"""BankFlow Intelligence — landing page: purpose, data quality report and methodology.

Run with:  streamlit run Home.py
"""
import pandas as pd
import streamlit as st

from src import config as C
from src import ui
from src.validation import DataQualityReport, missing_value_table

ui.setup_page("BankFlow Intelligence",
              "Banking Process Mining & Operational Intelligence Platform — loan application process (BPI Challenge 2017)")
path, f, d = ui.get_data()
t = ui.load_tables(path)
dq, meta = t["dq"], t["meta"]

tab1, tab2, tab3 = st.tabs(["Overview", "Data quality report", "Methodology & assumptions"])

with tab1:
    st.markdown("""
**Business problem.** A Dutch financial institution handles consumer-loan applications through intake, offer
preparation, customer interaction, document validation and a final decision. Management wants to know where
applications are delayed, which activities create bottlenecks, how much work is repeated, why applications follow
different pathways, whether practice conforms to the documented process, and which digital interventions would help.

**Approach.** The actual process is reconstructed from **event data** rather than interviews. Every figure in this
application is calculated from the selected data and filters; nothing is hard-coded.
""")
    ui.cards([
        ("Applications (dataset)", ui.fmt_num(meta["n_cases"]), "unique case ids"),
        ("Events", ui.fmt_num(meta["n_events"]), "after validation"),
        ("Offers", ui.fmt_num(meta["n_offers"]), "separate offer-level table"),
        ("Extraction end", str(meta["extraction_end"])[:16], "events up to this time"),
    ])
    st.markdown("#### How to navigate")
    st.markdown("""
| Page | Question answered |
|---|---|
| 1 Executive Overview | How is the process performing overall? |
| 2 Process Discovery | What does the process actually look like? |
| 3 Bottleneck Analysis | Where and why do applications wait? |
| 4 Rework Analysis | How much work is repeated, and is it genuine rework? |
| 5 Variant Analysis | Which pathways do applications follow, and how do they perform? |
| 6 Conformance Checking | Does practice follow the documented reference process? |
| 7 What-if Simulation | What could interventions achieve? (simulated estimates) |
| 8 Managerial Recommendations | What should management do, based on the evidence? |
""")
    st.markdown("#### Dataset")
    st.markdown(f"- **Citation:** {C.DATASET_CITATION}\n- **Source:** {C.DATASET_URL}\n- **Licence:** {C.DATASET_LICENCE}")
    if meta.get("md5_matches_published") is not None:
        st.markdown(f"- **Integrity:** MD5 `{meta.get('md5')}` — "
                    f"{'matches' if meta['md5_matches_published'] else 'DOES NOT match'} the checksum published on 4TU.ResearchData")
    if meta.get("is_sample"):
        ui.note(f"⚠ You are viewing a development sample ({meta['sample_cases']:,} applications, seed {meta['sample_seed']}). "
                "Do not report these results as final findings.", "sim")

with tab2:
    st.markdown("#### Data quality report")
    rep = DataQualityReport(**{k: v for k, v in dq.items()})
    summ = rep.summary_table()
    c1, c2 = st.columns([1, 1])
    with c1:
        ui.table(summ, hide_index=True, use_container_width=True)
        ui.download_csv(summ, "data_quality_summary")
    with c2:
        st.markdown("**Preprocessing decisions (logged automatically)**")
        for dec in rep.decisions:
            st.markdown(f"- {dec}")
        st.markdown("**Data exclusions**")
        st.markdown("None — no events were removed." if not rep.excluded_events else
                    "\n".join(f"- {k}: {v:,}" for k, v in rep.excluded_events.items()))
    st.markdown("**Missing values by column** (structural gaps are explained)")
    mv = missing_value_table(rep)
    ui.table(mv, hide_index=True, use_container_width=True)
    ui.download_csv(mv, "missing_values")
    st.markdown("**Column mapping used by ingestion**")
    st.json(meta.get("column_mapping", {}), expanded=False)
    st.markdown("**Work-item lifecycle diagnostics**")
    st.json(meta.get("workitem_diagnostics", {}), expanded=False)

with tab3:
    st.markdown(open(C.ROOT / "docs" / "METHODOLOGY.md", encoding="utf-8").read()
                if (C.ROOT / "docs" / "METHODOLOGY.md").exists() else "Methodology document not found.")

ui.release_memory()
