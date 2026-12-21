# BankFlow Intelligence — Executive Findings Report

*Generated automatically by `python -m src.report` on 2026-12-21 12:32 from the **full** BPI Challenge 2017 event log
(31,509 applications, 1,202,267 events, 42,995 offers; applications filed in 2016,
events up to 2017-02-01 14:11 UTC). Every figure below is computed by the platform; nothing is entered by hand.
Simulated results are labelled **(simulated)** and are estimates, not guaranteed outcomes.*

## 1. Summary for management

1. **The process is slow because applications wait, not because staff are busy.** The median application takes
   **19.1 days** from creation to decision (P90 **35.0 days**), but the median
   recorded active work is only **25 min** per application, a touch-time ratio of
   **0.11%**. Across all completed applications, **99.9%** of the elapsed time is waiting.
2. **Customer-dependent waiting is the dominant bottleneck.** The two largest waiting points are
   *A_Complete → A_Cancelled* (median 30.7 d; 32.0% of all milestone waiting time) and
   *A_Complete → A_Validating* (median 7.1 d; 23.8%).
   85.8% of the time-out cancellations occur between 29 and 32 days after the offers were sent (maximum
   32.6 days), which is consistent with a fixed ~30-day offer validity.
3. **Almost half of the applications need rework.** 47.6% of applications have at least one incomplete file. Approved
   applications with rework take a median of **16.7 days** versus **11.1 days** without
   (an association within the same outcome, not a causal estimate).
4. **Adding capacity would not shorten the cycle** (simulated): +50% staff changes the median cycle by
   -0.2%. Reducing waiting time and rework is
   effective: the combined scenario lowers the simulated median cycle by
   -34%.
5. **Practice largely conforms to the documented process.** 80.4% of applications fit the documented
   reference model exactly (alignment fitness 0.984, precision 0.999).
   The main deviation is an undocumented but frequent practice (approval directly after an incomplete file is resolved) that should be reviewed by the
   process owner. It is **not** evidence of a regulatory breach.

## 2. Data and data quality

| Check | Value |
|---|---|
| Original / retained events | 1,202,267 / 1,202,267 |
| Applications | 31,509 |
| Unique activities / resources | 26 / 149 |
| Exact duplicates · invalid timestamps · out-of-order events | 0 · 0 · 0 |
| Applications without an outcome by extraction (retained, labelled open) | 98 |
| Excluded events | 0 |
| MD5 matches published checksum | True |

Decisions logged by the pipeline: (1) No exact duplicate events found on key (case_id, activity, lifecycle, timestamp, resource). (2) Events were already in chronological order within every case; stable sort applied for safety. (3) 98 cases have no outcome event (A_Pending/A_Denied/A_Cancelled) by the end of the extraction window. They are RETAINED and labelled 'Open'; they are excluded only from cycle-time statistics that require an end point. (4) Outcome assignment: first outcome event per case. 1 case(s) contain more than one outcome event (all of the same type) and were assigned that outcome once. (5) Decision cycle time = first event -> outcome event (A_Pending/A_Denied/A_Cancelled). Work-item clean-up events after the decision are excluded from cycle time but kept in the log (see post_decision_days). (6) Work-item lifecycle pairing produced 254,370 processing, 127,210 queue and 127,160 suspended intervals. 85,224 'ate_abort' transitions close an item that was already suspended (expected; no processing time). 2,894 other end transitions had no preceding start/resume (e.g. suspend after suspend) and contribute no processing time.

## 3. Overall performance

| KPI | Value |
|---|---|
| Applications / completed | 31,509 / 31,411 |
| Approved · cancelled · denied (share of completed) | 54.8% · 33.2% · 11.9% |
| Mean · median · P90 cycle time | 21.8 · 19.1 · 35.0 days |
| Offers per application | 1.36 |
| Events per application | 38.2 |

By application type:

| application_type | applications | median_days | p90_days |
|---|---|---|---|
| New credit | 28024 | 20.2 | 35.6 |
| Limit raise | 3387 | 13.9 | 31.9 |

## 4. Process discovery and variants

- Application-level behaviour is concentrated: **102** variants, of which
  **11** cover 80% of applications.
- With offers included, the process fragments into **2,630** variants
  (1,835 unique). Most of this diversity comes from the number and order of offers.

Top application-level variants:

| variant_rank | cases | pct_cases | median_cycle_days | share_Approved | variant |
|---|---|---|---|---|---|
| 1 | 6840 | 21.7% | 31.9 | 0% | Create Application → Submitted → Concept → Accepted → Complete → Cancelled |
| 2 | 2956 | 9.4% | 14.2 | 100% | Create Application → Submitted → Concept → Accepted → Complete → Validating → Incomplete … |
| 3 | 2467 | 7.8% | 30.8 | 0% | Create Application → Concept → Accepted → Complete → Cancelled |
| 4 | 2301 | 7.3% | 12.0 | 100% | Create Application → Submitted → Concept → Accepted → Complete → Validating → Pending |
| 5 | 2280 | 7.2% | 10.8 | 100% | Create Application → Concept → Accepted → Complete → Validating → Pending |

## 5. Bottlenecks

Ranking by total waiting impact (frequency × duration), not by average duration alone:

| rank | source | target | frequency | case_reach | median_h | total_days | share_of_waiting | severity |
|---|---|---|---|---|---|---|---|---|
| 1 | A_Complete | A_Cancelled | 8034 | 25.5% | 30.7 d | 219,694 | 32.0% | Critical |
| 2 | A_Complete | A_Validating | 18541 | 58.8% | 7.1 d | 163,404 | 23.8% | Critical |
| 3 | A_Concept | A_Accepted | 31509 | 100.0% | 20.7 h | 44,678 | 6.5% | Significant |
| 4 | A_Incomplete | A_Validating | 14333 | 33.3% | 23.2 h | 35,895 | 5.2% | Significant |
| 5 | A_Complete | O_Create Offer | 4135 | 13.1% | 4.1 d | 29,865 | 4.3% | Significant |
| 6 | O_Sent (mail and online) | A_Cancelled | 1038 | 3.3% | 30.7 d | 28,672 | 4.2% | Significant |
| 7 | O_Returned | A_Incomplete | 14054 | 43.7% | 25.9 h | 28,210 | 4.1% | Significant |
| 8 | A_Incomplete | O_Accepted | 4781 | 15.2% | 3.7 d | 28,126 | 4.1% | Significant |

Work-item time (hours): active processing is minutes per item; elapsed time is dominated by suspension (items parked, often awaiting the customer).

| activity | instances | processing_h_median | suspended_h_median | elapsed_h_median | sessions_per_instance |
|---|---|---|---|---|---|
| W_Call after offers | 34656 | 0.05 | 93.40 | 206.41 | 1.75 |
| W_Call incomplete files | 23055 | 0.09 | 3.31 | 26.26 | 2.70 |
| W_Validate application | 39012 | 0.07 | 0.00 | 20.40 | 1.87 |
| W_Complete application | 31532 | 0.13 | 0.00 | 21.90 | 1.66 |
| W_Assess potential fraud | 327 | 0.19 | 22.77 | 25.16 | 4.04 |
| W_Handle leads | 20446 | 0.00 | 0.00 | 0.02 | 0.24 |

Front-end delay: *A_Concept → A_Accepted* affects 100.0% of applications, with a median of 20.7 h.

## 6. Rework

| Measure | Value |
|---|---|
| Applications with genuine rework | 15,069 (47.8%) |
| Applications with ≥1 incomplete file | 15,003 (47.6%) |
| Genuine rework occurrences per affected application | 5.3 |
| Median measured time in the incomplete-file loop | 26.2 h |
| Share of recorded work-item processing spent on rework items | 29.1% |
| Applications with multiple offers (legitimate repetition, not rework) | 8,559 (27.2%) |

## 7. Conformance

| Model | Fitting applications | Alignment fitness | Precision (ETC) | Open, not assessable |
|---|---|---|---|---|
| v1.0 — documented reference | 80.4% | 0.984 | 0.999 | 98 |
| v1.1 — revised after data review (approval may follow resolution of an incomplete file) | 99.7% | 1.000 | 0.999 | 98 |

Alignment fitness is the primary (exact) measure. Token-replay fitness is shown in the dashboard but is heuristic for models with
silent transitions (it depends on which silent steps the replay fires), so it is not reported here.

Most frequent deviations against the documented model (v1.0):

| description | category | cases_affected | share_of_cases |
|---|---|---|---|
| Unexpected (log-only) A_Incomplete | Operational deviation | 6113 | 19.40% |
| Missing (model-only) A_Cancelled | Not assessable (open at extraction) | 53 | 0.17% |
| Missing (model-only) A_Pending | Not assessable (open at extraction) | 45 | 0.14% |
| Unexpected (log-only) A_Validating | Operational deviation | 6 | 0.02% |
| Unexpected (log-only) A_Denied | Operational deviation | 1 | 0.00% |
| Missing (model-only) A_Incomplete | Operational deviation | 1 | 0.00% |

Control checks (flags for review only):

| check_id | check | cases_flagged | share_of_applications |
|---|---|---|---|
| C1 | Approval without prior document validation | 0 | 0.00% |
| C2 | Approval without an accepted offer | 0 | 0.00% |
| C3 | Approval while file last marked incomplete | 4937 | 15.67% |
| C4 | Offer accepted without being returned | 0 | 0.00% |
| C5 | More than one accepted offer per application | 0 | 0.00% |
| C6 | More than one final decision event | 1 | 0.00% |

## 8. What-if simulation (simulated estimates)

Trace-driven arrivals of 7,246 real applications (2016-04-01 + 13 weeks), 10 paired replications per scenario.

**Baseline validation:** observed median 18.9 days vs simulated 19.5
[19.2, 19.8]; observed P90 36.6 vs simulated
35.2; observed approval rate 55.5% vs simulated 55.0%;
observed share with rework 47.3% vs simulated 41.5%
(under-estimated, because incomplete files that arise before validation are not modelled).

| Scenario | Median cycle (days) | Δ median 95% CI | P90 cycle (days) | Queue h/app | Rework loops |
|---|---|---|---|---|---|
| A. Reduce waiting time | 15.8 (-19%) | [-3.7, -3.6] | 32.7 (-7%) | 0.70 (-5%) | 5,335 (+0%) |
| B. Reduce rework | 16.4 (-16%) | [-3.3, -3.0] | 33.3 (-5%) | 0.55 (-24%) | 2,452 (-54%) |
| C. Increase capacity | 19.5 (-0%) | [-0.0, -0.0] | 35.1 (-0%) | 0.08 (-89%) | 5,335 (+0%) |
| D. Workflow automation | 18.4 (-6%) | [-1.1, -1.0] | 34.6 (-1%) | 0.14 (-81%) | 5,335 (+0%) |
| E. Combined | 12.8 (-34%) | [-6.9, -6.5] | 32.1 (-9%) | 0.11 (-85%) | 2,452 (-54%) |

Scenario levers: A = internal hold ×0.7 and customer turnaround ×0.85; B = P(incomplete) ×0.6; C = capacity ×1.5;
D = processing ×0.7 and 30% straight-through validation; E = combination (capacity ×1.2).

## 9. Predictive delay model (extension)

Target: cycle time > **31.6 days** (P75 of training data), predicted at *A_Complete*. Chronological split: 19,657 train /
9,409 test. Best model: **Gradient Boosting**, with ROC-AUC **0.768**, precision 0.42 and recall 0.72.
The offer attributes *Selected*, *Accepted* and *CreditScore* were excluded after the data showed that they encode the later outcome
(leakage). With them included, AUC would be inflated. Calibration is weak (Brier 0.182 vs naive
0.179), so scores should be used for ranking, not as probabilities.

| model | precision | recall | f1 | roc_auc | brier |
|---|---|---|---|---|---|
| Logistic Regression | 0.396 | 0.642 | 0.490 | 0.724 | 0.205 |
| Random Forest | 0.462 | 0.542 | 0.499 | 0.759 | 0.165 |
| Gradient Boosting | 0.419 | 0.723 | 0.531 | 0.768 | 0.182 |
| Naive baseline (train positive rate) |  | 0.000 | 0.000 | 0.500 | 0.179 |

## 10. Recommendations

| ID | Priority | Recommendation | KPI |
|---|---|---|---|
| R2 | High | Prevent incomplete files with document-intake automation and automated completeness checks | Incomplete-file rate; validation rounds per application; first-time-right rate. |
| R3 | High | Review the offer-expiry policy and intervene before applications time out | Share of applications cancelled for non-response; median days to cancellation; conversion after reminder. |
| R1 | Medium | Shorten customer offer turnaround with digital signing and proactive notifications | Median A_Complete → A_Validating hours; share of offers returned within 7 days. |
| R4 | Medium | Target flow and waiting time, not additional headcount | Touch-time ratio; queue time per work item; resource utilisation. |
| R6 | Medium | Pilot predictive delay alerts at the 'offers sent' checkpoint | Alert precision/recall in production; cycle time of flagged versus unflagged applications. |
| R8 | Medium | Automate the triage of new applications for same-day handling | Median hours from application to acceptance; same-day pick-up rate. |
| R7 | Medium | Have the process owner confirm the 'approval after incomplete-file resolution' practice | Share of approvals with a recorded final validation; C3 flag rate. |
| R5 | Low | Reduce hand-offs with case ownership and intelligent workflow routing | Hand-offs per application; sessions per work item; customer contacts per application. |

### R2 — Prevent incomplete files with document-intake automation and automated completeness checks  
*Priority: High · Complexity: Medium–High*

- **Observed problem:** Nearly half of the applications go through at least one 'incomplete file' loop that requires re-validation.
- **Evidence (measured from event log):** 47.6% of applications (15,003) had at least one incomplete file; Rework rate (genuine rework, any activity): 47.8%; 5.3 rework occurrences per affected application; Measured time in the incomplete-file loop (A_Incomplete → next step): median 26.2 h; Approved applications with rework: median cycle +5.6 days vs. without (association, not causal); Simulation B (P(incomplete) −40%): median cycle 19.5 → 16.4 days (-16%; 95% CI of Δ -3.3 to -3.0 days, simulated)
- **Root-cause hypothesis (to be validated):** Customers are not told precisely which documents are required, and completeness is checked only at validation (hypothesis).
- **Intervention:** Document intake automation (OCR/classification), automated completeness validation at upload, a personalised document checklist.
- **Expected benefit:** Fewer validation rounds and follow-up calls; shorter cycle time for approved loans.
- **KPI to monitor:** Incomplete-file rate; validation rounds per application; first-time-right rate.

### R3 — Review the offer-expiry policy and intervene before applications time out  
*Priority: High · Complexity: Low*

- **Observed problem:** Many applications end in cancellation after a long period without customer response.
- **Evidence (measured from event log):** A_Complete → A_Cancelled: 8,034 applications (25.5%), median 30.7 d; This single transition accounts for 32.0% of all milestone waiting time; 85.8% of these cancellations occur between 29 and 32 days after the offer was sent
- **Root-cause hypothesis (to be validated):** The concentration of cancellations just after ~30 days suggests a fixed offer-validity/expiry rule; dormant applications stay open until it triggers (hypothesis).
- **Intervention:** Queue management: segment non-responding customers, an escalated reminder at day 7–14, and earlier closure of dormant applications to free capacity.
- **Expected benefit:** Lower WIP; better conversion or earlier closure; more accurate pipeline reporting.
- **KPI to monitor:** Share of applications cancelled for non-response; median days to cancellation; conversion after reminder.

### R1 — Shorten customer offer turnaround with digital signing and proactive notifications  
*Priority: Medium · Complexity: Medium*

- **Observed problem:** Applications wait a long time for the customer to return the signed offer and documents.
- **Evidence (measured from event log):** A_Complete → A_Validating: median 7.1 d, P90 15.6 d; Reached by 58.8% of applications; 23.8% of all milestone waiting time; Simulation A (customer delay −15%, internal hold −30%): median cycle 19.5 → 15.8 days (-19%; 95% CI of Δ -3.7 to -3.6 days, simulated)
- **Root-cause hypothesis (to be validated):** Paper/mail-based return of offers and documents and the absence of timely reminders slow the customer response (hypothesis).
- **Intervention:** Customer notifications (SMS/e-mail/app reminders at day 2/5/10), e-signature of offers, mobile document upload.
- **Expected benefit:** Lower median and P90 cycle time for approved applications; fewer time-out cancellations.
- **KPI to monitor:** Median A_Complete → A_Validating hours; share of offers returned within 7 days.

### R4 — Target flow and waiting time, not additional headcount  
*Priority: Medium · Complexity: Low*

- **Observed problem:** Almost all of the cycle time is waiting, not work.
- **Evidence (measured from event log):** Median active processing per closed application: 25 min versus a median elapsed time of 19.1 days; Median touch-time ratio (processing ÷ elapsed): 0.11%; Simulation C (+50% capacity): median cycle 19.5 → 19.5 days (-0%; 95% CI of Δ -0.0 to -0.0 days, simulated)
- **Root-cause hypothesis (to be validated):** Delays come from customer dependencies, hand-offs and parked work items rather than from a shortage of staff (hypothesis supported by the simulation).
- **Intervention:** Workload balancing and queue management (work-in-progress limits, same-day pick-up rules) rather than hiring; redeploy saved effort to customer contact.
- **Expected benefit:** Avoids investment that would not shorten the cycle; frees effort for higher-value work.
- **KPI to monitor:** Touch-time ratio; queue time per work item; resource utilisation.

### R6 — Pilot predictive delay alerts at the 'offers sent' checkpoint  
*Priority: Medium · Complexity: Medium–High*

- **Observed problem:** About 23.3% of applications exceed 31.6 days; they can be flagged when the offer is sent.
- **Evidence (model evaluated on a chronological hold-out set):** Gradient Boosting: ROC-AUC 0.77, precision 0.42, recall 0.72 on a chronological hold-out; Strongest predictor: elapsed_to_pred_h; Calibration is imperfect: scores rank risk well but are not reliable probabilities
- **Root-cause hypothesis (to be validated):** Early signals (slow intake, loan characteristics) indicate later delays (statistical association).
- **Intervention:** Risk scores in the work queue; proactive contact for high-risk applications; monthly monitoring for model drift.
- **Expected benefit:** Earlier intervention on likely-late applications (benefit to be tested in an A/B pilot).
- **KPI to monitor:** Alert precision/recall in production; cycle time of flagged versus unflagged applications.

### R8 — Automate the triage of new applications for same-day handling  
*Priority: Medium · Complexity: Medium*

- **Observed problem:** Every application waits before its first acceptance step.
- **Evidence (measured from event log):** A_Concept → A_Accepted: median 20.7 h, P90 3.1 d, reached by 100.0%; 6.5% of all milestone waiting time
- **Root-cause hypothesis (to be validated):** New applications sit in a shared queue until an employee picks them up (hypothesis).
- **Intervention:** Automated validation of application data and rule-based routing to available staff; straight-through processing for simple cases.
- **Expected benefit:** A shorter front-end delay for every application; a faster first offer.
- **KPI to monitor:** Median hours from application to acceptance; same-day pick-up rate.

### R7 — Have the process owner confirm the 'approval after incomplete-file resolution' practice  
*Priority: Medium · Complexity: Low*

- **Observed problem:** Some approvals follow an incomplete-file state without a recorded re-validation.
- **Evidence (measured; interpretation requires process-owner review):** 4,937 applications (15.7%) flagged by control check C3; Not covered by the documented reference model (v1.0); conforms to the reviewed model (v1.1)
- **Root-cause hypothesis (to be validated):** Documents may be checked inside the 'call incomplete files' work item, so no new validation state is recorded (hypothesis — this is not evidence of a breach).
- **Intervention:** Process-owner review of a sample; either document the practice (adopt v1.1) or require a recorded re-validation step.
- **Expected benefit:** Clearer control evidence; a more accurate reference model.
- **KPI to monitor:** Share of approvals with a recorded final validation; C3 flag rate.

### R5 — Reduce hand-offs with case ownership and intelligent workflow routing  
*Priority: Low · Complexity: Medium*

- **Observed problem:** Applications pass through many hands and work items are repeatedly suspended and resumed.
- **Evidence (measured from event log):** Median 5 human hand-offs per application; median 6 distinct employees; 'W_Call incomplete files': 2.7 work sessions per work item, median suspended time 3.3 h
- **Root-cause hypothesis (to be validated):** Work items are taken from shared queues by whoever is available, so context is rebuilt at every pick-up (hypothesis).
- **Intervention:** Intelligent routing (assign follow-ups to the employee who prepared the offer), case-ownership teams, reduced unnecessary hand-offs.
- **Expected benefit:** Less re-reading and re-contacting; more consistent customer experience.
- **KPI to monitor:** Hand-offs per application; sessions per work item; customer contacts per application.


## 11. Limitations

- Processing time exists only for W_ work items and reflects system-recorded active time; off-system work is invisible.
- The log contains no cost data, staffing schedules or document contents; impact is expressed in time and volume, not money.
- Conformance is measured against a reference model written from the published process description; it is not the bank's internal policy.
- Rework/cycle-time comparisons are observational associations.
- The simulation assumes continuously available staff and does not model incomplete files that arise before validation.
- Applications filed late in 2016 have less time to finish before extraction (right-censoring); 98 remain open.

*Tables behind this report: `reports/tables/`. Machine-readable summary: `reports/findings.json`.*
