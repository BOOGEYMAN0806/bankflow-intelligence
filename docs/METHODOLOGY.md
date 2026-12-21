# Methodology, assumptions and limitations

This document explains how BankFlow Intelligence turns the BPI Challenge 2017 event log into the figures shown in the
dashboard and in `reports/EXECUTIVE_FINDINGS.md`. Each section names the module that implements it.

## 1. Data source and inspection

* **Dataset.** van Dongen, B.F. (2017). *BPI Challenge 2017*. 4TU.ResearchData.
  doi:10.4121/uuid:5f3067df-f10b-45da-b98b-86ae4c7a310b. Licence: 4TU General Terms of Use. File `BPI Challenge 2017.xes.gz`
  (29.7 MB; MD5 `10b37a2f78e870d78406198403ff13d2`, which the pipeline checks).
* **Content.** Loan applications filed through an online system of a Dutch financial institute in 2016, with all events up to
  1 February 2017. The structure was inspected before any preprocessing logic was written:
  * Trace (case) = one **application** (`concept:name` = `Application_…`), with attributes `LoanGoal`, `ApplicationType` and `RequestedAmount`.
  * Event attributes: `concept:name` (activity), `lifecycle:transition`, `time:timestamp`, `org:resource`, `EventOrigin`
    (Application / Offer / Workflow), `EventID` and `Action`.
  * Three event families: **A_** application state changes and **O_** offer state changes (all instantaneous `complete`
    events), plus **W_** workflow work items with a full lifecycle (`schedule`, `start`, `suspend`, `resume`, `complete`,
    `ate_abort`, `withdraw`).
  * **Offers** are entities in their own right. `O_Create Offer` carries the offer id in `EventID` and the offer attributes
    (`OfferedAmount`, `MonthlyCost`, `NumberOfTerms`, `FirstWithdrawalAmount`, `CreditScore`, `Selected`, `Accepted`). Later offer
    events reference it through `OfferID`. An application can have several offers (between 1 and 10 in the data).

## 2. Ingestion, validation and preprocessing (`ingestion.py`, `validation.py`, `preprocessing.py`, `pipeline.py`)

* **Standard schema.** Source columns are mapped to `case_id`, `activity`, `timestamp` (UTC), `lifecycle`, `resource`, `origin`,
  `event_id`, `offer_id` and the attributes. The mapping is detected automatically (XES, compressed XES, CSV) and recorded in `metadata.json`.
* **Validation.** The pipeline checks for missing core fields, unparseable timestamps, future timestamps, exact duplicates
  (case, activity, lifecycle, timestamp, resource), event order within cases, cases without the start activity, and
  cases without an outcome. Only events lacking a case, activity or valid timestamp, and exact duplicates, may be excluded. Every
  exclusion is counted and logged. On the real data no events were excluded.
* **Entity tables (no double counting).**
  * `cases`: one row per application. Outcome = the first outcome event: `A_Pending` → *Approved*, `A_Denied` → *Denied*,
    `A_Cancelled` → *Cancelled*. Otherwise the case is *Open*. The outcomes were verified to be mutually exclusive.
  * `offers`: one row per offer, holding its creation, sending channel, return and final status (`O_Accepted` / `O_Refused` / `O_Cancelled`).
  * `workitems` and `segments`: lifecycle pairing of W_ events (section 4).
* **Sample.** `--sample N` writes a simple random sample of whole applications to `data/sample` (seed 42) for
  development. The dashboard labels it clearly, and the report generator refuses to treat it as final.

## 3. KPI definitions (`kpis.py`)

| KPI | Definition |
|---|---|
| Applications | Distinct case ids in the selection |
| Completed applications | Applications with an outcome event |
| Decision cycle time | First event → outcome event (days). Defined only for completed applications; never imputed |
| Mean / median / P90 cycle time | Over completed applications |
| Approval / cancellation / denial rate | Outcome count ÷ completed applications |
| Throughput | Arrivals (new applications) and decisions per week |
| Rework rate | Applications with ≥1 genuine-rework occurrence ÷ applications (section 5) |
| Process variants | Distinct activity sequences at the chosen abstraction level (section 6) |
| Touch-time ratio | Active work-item processing before the decision ÷ elapsed cycle time |

All KPIs are recalculated from the filtered selection. Divisions by zero return *n/a*, never 0.

## 4. Process discovery and performance (`process_discovery.py`, `performance.py`)

* **Abstraction levels.** *Application* (A_), *Application + offer* (A_ and O_), and *Full* (A_, O_ and the creation of each W_
  work item). Lower levels make the process readable; the full level shows all work.
* **Directly-Follows Graph** with frequency and waiting-time statistics per edge. Filters keep the most frequent activities and
  paths, but always keep each activity's strongest incoming and outgoing path. Exports: DOT and CSV.
* **Inductive Miner** (PM4Py; the infrequent variant when the noise threshold is > 0) produces a sound process tree and Petri net. Exports: PNML and PTML.
  Because Graphviz is not required, maps are drawn with Plotly using a layered layout.
* **Time concepts.**
  * *Processing time*: W_ work items, from `start`/`resume` → `suspend`/`complete`/`ate_abort`/`withdraw`, paired chronologically
    within (case, activity).
  * *Queue time*: `schedule` → first `start`.
  * *Suspended time*: `suspend` → `resume`, when the work item is parked (often waiting for the customer).
  * *Waiting between milestones*: elapsed time between consecutive A_/O_ events in a case.
  * *Elapsed (cycle) time*: case start → decision.
  * **Limitation:** A_ and O_ events are instantaneous, so no processing time can be derived for them. Processing time covers
    only system-recorded active time on work items. 85,224 `ate_abort` events close an already-suspended item and
    correctly add no processing time.
* **Bottleneck ranking.** Transitions are ranked by **total waiting impact = frequency × mean duration** (in days), not by
  average duration. The table also shows reach (share of applications affected), median, P90 and share of all waiting time.
  Severity: *Critical* if ≥10% of all waiting time, or if the transition reaches ≥25% of applications with a median in the top quartile.
  *Significant* if ≥3%.

## 5. Rework (`rework.py`, `config.REPETITION_CLASSES`)

* Occurrences are counted per case. A_/O_ activities are counted as events. W_ activities are counted as **work-item instances**
  (`schedule` events), so suspend/resume cycles are not mistaken for repetitions.
* Every activity is classified in a reviewable table as *genuine rework* (re-validation, incomplete file, chasing missing
  documents, re-opened completion, repeated fraud assessment), *business interaction* (multiple offers, sends, returns),
  *follow-up* (repeated calls after offers) or *administrative*.
* Rework occurrences are the occurrences beyond the first for genuine-rework activities. For `A_Incomplete` and
  `W_Call incomplete files` every occurrence counts, because these steps exist only when a file is incomplete.
* **Time impact.** Two measures are reported: (1) the time *measured* inside the incomplete-file loop (`A_Incomplete` → next step), and
  (2) the cycle time of cases with and without rework, compared *within the same outcome*. The second is an association, not a causal effect.

## 6. Variants (`variants.py`)

A variant is the ordered activity sequence of a case at the chosen level. Immediate repetitions can optionally be collapsed. For each
variant the platform reports: cases, share, cumulative share, mean, median and P90 cycle time, length, repetitions and outcome mix.
*Operationally significant* = at least 1% of cases and a median above 1.25 × the overall median (“high volume & slow”).

## 7. Conformance (`conformance.py`, `assets/reference_model.json`)

* **Reference model.** A process tree written from the published description of the application lifecycle. It was **not mined
  from the data**. Optional online submission, early denial or cancellation, cancellation without validation, and the re-validation
  loop are documented as *permitted variations*.
* **Review.** The data showed a frequent pathway, *validating → incomplete → decision*, in which a case is decided after an
  incomplete file is resolved without a new `A_Validating` state. Rather than declaring it non-compliant, the platform keeps the
  documented model (v1.0), adds a reviewed model (v1.1) and flags these cases for process-owner review (control check C3).
  Users can also edit the model in the dashboard.
* **Measures.** Fitness and deviations come from **optimal alignments**, computed once per variant and weighted by the number of
  cases. A case "fits" when its alignment contains no log moves or model moves on visible activities. Precision uses ETC
  token-based replay. Token-replay fitness is shown in the dashboard for reference only: it is heuristic for models with silent
  transitions and was observed to vary slightly between runs.
* **Classification.** Log moves are *unexpected transitions*; model moves are *missing activities*. Reviewable rules
  classify each as *operational deviation* or *potential control concern*. Applications still open at extraction are *not
  assessable* on their missing ending. Rule-based control checks (C1–C6) flag cases **for review**. No regulatory violation is
  claimed: the log contains neither policies nor document contents.

## 8. What-if simulation (`simulation.py`)

* **Structure.** S1 application completion (internal) → C1 customer offer turnaround (external; no return → cancellation) →
  S2 validation (internal, may repeat) ⇄ C2 customer document turnaround (external) → decision. Follow-up call work items consume
  capacity in parallel without blocking the case.
* **Calibration.** Arrivals are trace-driven: the real timestamps of the chosen window are replayed in every scenario. Durations are
  bootstrapped from empirical distributions: milestone elapsed times, work-item processing times, and holds (elapsed − processing).
  Branching probabilities are observed frequencies. Three resource pools are used. Servers = ceil(average busy servers ÷ target
  utilisation), with a default target of 65%.
* **Comparisons.** Each application has its own random stream seeded by (replication, index). These **common random numbers**
  make scenario differences reflect the levers rather than noise. Results are reported as a mean across replications with a
  t-based 95% CI, plus a paired 95% CI of the difference.
* **Levers.** A: internal hold and customer turnaround factors. B: probability of an incomplete file. C: capacity. D: processing time and
  share of straight-through validation. E: a combination of these.
* **Validation.** The simulated baseline is compared with what actually happened to applications arriving in the same window.
  The rework share is under-estimated because incomplete files that arise before validation are not modelled.
* **Assumptions.** Staff are available continuously (no shift calendar). Validation rounds are capped at 10. The ~30-day
  no-response cancellation delay is not changed by any lever. **Simulated values are estimates, not guaranteed outcomes.**

## 9. Predictive analytics (`predictive.py`)

* **Prediction point.** The first `A_Complete`, when offers have been sent. **Target:** cycle time > T, where T = P75 of *training* cycle time.
* **Features.** Prefix only (events with timestamp ≤ the prediction point): counts, sessions, distinct resources, elapsed time, case
  attributes, first-offer amounts and terms, start weekday and hour, and workload (open applications at that moment).
* **Leakage controls.** Chronological 70/30 split. Training cases whose outcome was not yet known at the split time are dropped.
  Right-censored open cases are labelled only if already beyond T. The offer attributes `Selected`, `Accepted` and `CreditScore` are
  **excluded**: on this data a non-zero CreditScore occurs on 15,256 accepted offers and only 4 others, and every accepted offer has
  `Selected = True`, so these attributes encode the later outcome.
* **Models and metrics.** Logistic regression, random forest and gradient boosting (all with balanced class weights), plus a naive
  baseline. Metrics: precision, recall and F1 at a 0.5 threshold, ROC-AUC, Brier score, calibration curves, and permutation importance.

## 10. Recommendations (`recommendations.py`)

Each rule fires only when its measured condition holds for the current selection, and its evidence text is filled in from
computed values. Every recommendation separates **measured evidence**, a **management hypothesis** (to be validated) and
**expected benefit** (directional, linked to the simulation where available). Priority comes from an impact score that combines reach and delay.

## 11. Limitations

1. There is no cost, staffing-roster or document-content data, so impacts are stated in time and volume.
2. Processing time is system-recorded active time on W_ items only.
3. Applications filed late in 2016 are right-censored (98 remain open).
4. The reference model is derived from the public description, not from the bank's internal policy.
5. Rework and outcome comparisons are observational.
6. The simulation is a stylised model. Its baseline reproduces observed cycle times but under-estimates the rework share.
7. The predictive model ranks risk reasonably well (ROC-AUC ≈ 0.77) but is poorly calibrated, and it would need prospective validation.

## 12. Reproducibility

```bash
python -m src.pipeline           # validated tables + data-quality report (~1 min)
python -m src.report             # executive findings report from computed results (~1 min)
pytest                           # unit tests on a synthetic log + integration checks on processed data
streamlit run Home.py             # dashboard
```
