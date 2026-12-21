# BankFlow Intelligence — Banking Process Mining & Operational Intelligence Platform

MBA project for *Digital Transformation & Emerging Technologies*. The platform reconstructs the real loan-application process of a Dutch bank from the **BPI Challenge 2017** event log and turns it into evidence-based management recommendations.

**Contents:** data pipeline · 9-page Streamlit dashboard · findings report generated from computed results (`reports/EXECUTIVE_FINDINGS.md`) · methodology (`docs/METHODOLOGY.md`) · pytest suite.

## Business problem
Management needs to know where loan applications are delayed, which activities are bottlenecks, how much work is repeated, why
applications follow different paths, whether practice conforms to the documented process, and which digital interventions would help.
The platform answers these questions from event data and separates measured evidence from management hypotheses.

## Dataset
van Dongen, B.F. (2017). *BPI Challenge 2017*. 4TU.ResearchData. https://doi.org/10.4121/uuid:5f3067df-f10b-45da-b98b-86ae4c7a310b — licence: 4TU General Terms of Use. The raw data is not committed to the repository.

## Deployment
The project includes a processed 3,000-application sample, so the dashboard runs right after unzipping:
`python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/streamlit run Home.py`.
For a public link (Streamlit Community Cloud) or a server with the full dataset (Docker), see **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

## Setup and running (Python 3.11)
```bash
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
# download "BPI Challenge 2017.xes.gz" from https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884
# and save it as data/raw/BPI_Challenge_2017.xes.gz  (MD5 10b37a2f78e870d78406198403ff13d2)
.venv/bin/python -m src.pipeline --sample 3000   # ~1 min: validated parquet tables + data-quality report
.venv/bin/streamlit run Home.py
```

Generate the final deliverables (findings report, figures, PDF, slide deck) and run the tests:
```bash
.venv/bin/python -m src.deliverables   # ~1 min, full data: everything below, computed in one pass
.venv/bin/python -m src.report         # markdown report and tables only
.venv/bin/python -m pytest        # unit tests on a synthetic log, integration checks, and every page rendered headless
.venv/bin/python -m tests.ui_harness --dataset sample   # every page x filter scenario x control (add --dataset full)
```

## Dashboard pages
Home (overview, data-quality report, methodology) · 1 Executive Overview · 2 Process Discovery · 3 Bottleneck Analysis ·
4 Rework Analysis · 5 Variant Analysis · 6 Conformance Checking · 7 What-if Simulation · 8 Managerial Recommendations ·
9 Predictive Analytics (optional extension). Sidebar filters (start date, application type, loan goal, outcome, amount) apply to every page.
Exports: CSV for every table; interactive HTML for every chart; PNG via the chart camera button; process models as DOT/PNML/PTML.
PDF: print the HTML report or use the chart PNGs (a headless image exporter was left out because it breaks on paths containing spaces).

## Technology stack
Python 3.11 · PM4Py 2.7 · pandas / NumPy · Plotly · Streamlit · SimPy · scikit-learn · pytest (pinned in `requirements.txt`).

## Architecture
`src/ingestion.py` (XES/CSV → standard schema) · `validation.py` (data-quality report; nothing is deleted silently) · `preprocessing.py` (separate application, offer and work-item tables) · `process_discovery.py` (DFG, Inductive Miner, Petri net; DOT/PNML/PTML export) · `performance.py` · `rework.py` · `variants.py` · `conformance.py` (alignments with an editable reference model in `assets/reference_model.json`) · `simulation.py` (SimPy) · `predictive.py` · `recommendations.py` · `kpis.py` · `filters.py` · `report.py` · `ui.py` / `visuals.py` · `config.py` (paths, vocabulary and reviewable classifications). Dashboard pages are in `pages/`.

## Key methodological decisions
- Cycle time runs from application creation to the outcome event (A_Pending = approved, A_Denied, A_Cancelled). 98 open applications are kept, but they are excluded from cycle-time statistics.
- Processing time is measured only for W_ work items (start/resume → suspend/complete). A_ and O_ events are instantaneous.
- Rework uses a reviewable classification in `src/config.py`. Multiple offers count as legitimate and are not treated as rework.
- Conformance uses the documented model v1.0 and a reviewed model v1.1. Control checks are flags for review, not violations.
- Prediction excludes the offer attributes `Selected`, `Accepted` and `CreditScore`, because they were verified to leak the outcome.
- Simulation uses trace-driven arrivals and common random numbers, and the baseline is validated against observed data.

## KPI definitions (summary)
Cycle time = first event → outcome event (completed applications only) · approval/cancellation/denial rate over completed applications ·
rework rate = applications with ≥1 genuine-rework occurrence · touch-time ratio = active processing ÷ elapsed time ·
bottleneck impact = frequency × mean waiting time. Full definitions: `docs/METHODOLOGY.md` §3.

## Data limitations and simulation assumptions
No cost or roster data. Processing time comes only from W_ work items. 98 applications are right-censored. The reference model is derived from the public
process description. The simulation assumes continuous staff availability and replays the same real arrivals in every scenario, with paired
replications and 95% CIs; its results are estimates. See `docs/METHODOLOGY.md` §8 and §11.

## Testing
`pytest` covers ingestion (XES/CSV mapping, unsupported formats), timestamp handling and re-sorting, duplicate handling, case and offer
identification (no double counting), work-item time pairing, KPIs (including divide-by-zero and empty selections), filters, rework
classification, variants, discovery and exports (DOT/PNML/PTML), conformance (including open cases), simulation (reproducibility,
common random numbers, CIs) and prediction-point feature leakage. `tests/test_ui_pages.py` renders all nine pages headless for
the full selection, a narrow selection and an empty selection. `tests/ui_harness.py` goes further: it runs every page under nine filter
scenarios (single day, single week, a handful of applications, open cases only, no matches, …), operates every control on every page
(level selectors, sliders, custom process trees, each simulation lever, model training) and fails on any exception or error message.

## Final deliverables (`reports/`)
| File | Content |
|---|---|
| `BankFlow_Executive_Report.pdf` | 11-page executive findings report with charts, tables, recommendations and limitations |
| `BankFlow_Presentation.pptx` | 13-slide deck with native, editable PowerPoint charts and speaker notes |
| `BankFlow_Presentation.pdf` | The deck exported from Microsoft PowerPoint (for sharing and printing) |
| `EXECUTIVE_FINDINGS.md` | The same findings as Markdown |
| `figures/*.png` | 8 static charts (200 dpi) used in the PDF |
| `tables/*.csv`, `findings.json` | Every table behind the report |

All of these except the slide PDF are regenerated from the processed data by `python -m src.deliverables`; no figure is typed in by hand.
To refresh the slide PDF after a rebuild, open the `.pptx` in PowerPoint and use File → Export → PDF.
