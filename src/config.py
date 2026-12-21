"""Central configuration: paths, domain vocabulary and analyst-reviewable classifications.

Everything that encodes a *judgement* (e.g. which repetitions count as rework) lives here
so that it is documented in one place and can be reviewed or changed without touching
analytical code.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
SAMPLE_DIR = DATA_DIR / "sample"
REPORTS_DIR = ROOT / "reports"
ASSETS_DIR = ROOT / "assets"

RAW_LOG_FILENAME = "BPI_Challenge_2017.xes.gz"
DATASET_CITATION = (
    "van Dongen, B.F. (2017). BPI Challenge 2017 [Dataset]. Eindhoven University of Technology. "
    "4TU.ResearchData. https://doi.org/10.4121/uuid:5f3067df-f10b-45da-b98b-86ae4c7a310b"
)
DATASET_URL = "https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884"
DATASET_LICENCE = "4TU General Terms of Use (https://doi.org/10.4121/resource:terms_of_use)"
# Published MD5 of the XES archive on 4TU.ResearchData — used to verify the download.
RAW_LOG_MD5 = "10b37a2f78e870d78406198403ff13d2"

# ---------------------------------------------------------------------------
# Standardised internal schema
# ---------------------------------------------------------------------------
CASE = "case_id"
ACT = "activity"
TS = "timestamp"
LIFE = "lifecycle"
RES = "resource"
ORIGIN = "origin"
EVENT_ID = "event_id"
OFFER = "offer_id"

# Candidate source column names, tried in order when standardising a log.
COLUMN_CANDIDATES: dict[str, list[str]] = {
    CASE: ["case:concept:name", "case_id", "CaseID", "Case ID", "case"],
    ACT: ["concept:name", "activity", "Activity", "event"],
    TS: ["time:timestamp", "timestamp", "Timestamp", "time", "Complete Timestamp"],
    LIFE: ["lifecycle:transition", "lifecycle", "Lifecycle", "transition"],
    RES: ["org:resource", "resource", "Resource", "user"],
    ORIGIN: ["EventOrigin", "origin"],
    EVENT_ID: ["EventID", "event_id", "EventId"],
    "action": ["Action", "action"],
    "offer_ref": ["OfferID", "offer_id"],
    "loan_goal": ["case:LoanGoal", "LoanGoal"],
    "application_type": ["case:ApplicationType", "ApplicationType"],
    "requested_amount": ["case:RequestedAmount", "RequestedAmount"],
    "first_withdrawal_amount": ["FirstWithdrawalAmount"],
    "number_of_terms": ["NumberOfTerms"],
    "offer_accepted_flag": ["Accepted"],
    "monthly_cost": ["MonthlyCost"],
    "offer_selected_flag": ["Selected"],
    "credit_score": ["CreditScore"],
    "offered_amount": ["OfferedAmount"],
}
REQUIRED_COLUMNS = [CASE, ACT, TS]

# ---------------------------------------------------------------------------
# BPI 2017 domain vocabulary (verified against the data, see docs/METHODOLOGY.md)
# ---------------------------------------------------------------------------
START_ACTIVITY = "A_Create Application"
OUTCOME_ACTIVITIES = {
    "A_Pending": "Approved",      # all offers accepted and documents validated -> loan approved
    "A_Denied": "Denied",         # bank declined the application
    "A_Cancelled": "Cancelled",   # application withdrawn / cancelled (incl. customer non-response)
}
OPEN_OUTCOME = "Open (no outcome by extraction)"
OFFER_CREATE_ACTIVITY = "O_Create Offer"
OFFER_FINAL_ACTIVITIES = {"O_Accepted": "Accepted", "O_Refused": "Refused", "O_Cancelled": "Cancelled"}

# Work-item lifecycle semantics (W_ events)
LC_SCHEDULE = "schedule"
LC_ACTIVE_START = {"start", "resume"}
LC_ACTIVE_END = {"suspend", "complete", "ate_abort", "withdraw"}
LC_INSTANCE_END = {"complete", "ate_abort", "withdraw"}

# Abstraction levels used for discovery / variants / conformance
VIEW_LEVELS = {
    "application": "Application milestones (A_ events)",
    "application_offer": "Application + offer milestones (A_ and O_ events)",
    "full": "Full process (A_, O_ and W_ work-item creation)",
}
DEFAULT_VIEW = "application_offer"

# ---------------------------------------------------------------------------
# Repetition classification (Module 4).  Analyst-reviewable: a repetition is NOT
# automatically an error.  Categories:
#   genuine_rework        -> work is redone because something was incomplete/wrong
#   business_interaction  -> repetition is part of normal customer interaction
#   follow_up             -> repeated customer contact attempts (efficiency concern, not an error)
#   administrative        -> system / housekeeping events
# ---------------------------------------------------------------------------
REPETITION_CLASSES: dict[str, dict[str, str]] = {
    "A_Validating": {"class": "genuine_rework",
                     "rationale": "Re-validation is triggered when a validated file is found incomplete and re-submitted."},
    "A_Incomplete": {"class": "genuine_rework",
                     "rationale": "Each occurrence marks a file returned to the customer for missing/incorrect documents."},
    "W_Validate application": {"class": "genuine_rework",
                               "rationale": "A new validation work item means the file must be checked again."},
    "W_Call incomplete files": {"class": "genuine_rework",
                                "rationale": "Chasing missing documents exists only because the file was incomplete."},
    "W_Complete application": {"class": "genuine_rework",
                               "rationale": "Re-opening application completion indicates the first pass did not finish the file."},
    "O_Create Offer": {"class": "business_interaction",
                       "rationale": "Multiple offers per application are a designed feature of the 2017 system (alternative loan terms)."},
    "O_Created": {"class": "business_interaction", "rationale": "Paired with O_Create Offer."},
    "O_Sent (mail and online)": {"class": "business_interaction", "rationale": "One send per offer."},
    "O_Sent (online only)": {"class": "business_interaction", "rationale": "One send per offer."},
    "O_Returned": {"class": "business_interaction", "rationale": "Customer returns a signed offer; one per offer."},
    "O_Cancelled": {"class": "business_interaction", "rationale": "Superseded offers are cancelled when a new offer is made."},
    "W_Call after offers": {"class": "follow_up",
                            "rationale": "Repeated calls to customers after an offer; contact effort, not an error."},
    "W_Handle leads": {"class": "administrative", "rationale": "Lead-handling items are typically withdrawn automatically."},
    "W_Assess potential fraud": {"class": "genuine_rework",
                                 "rationale": "Repeated fraud assessment means the case was re-examined."},
}
DEFAULT_REPETITION_CLASS = "unclassified"

# ---------------------------------------------------------------------------
# Visual identity
# ---------------------------------------------------------------------------
COLORS = {
    "navy": "#0B2545",
    "navy_mid": "#13315C",
    "blue": "#1F5FA8",
    "blue_light": "#8DA9C4",
    "bg": "#F3F5F8",
    "white": "#FFFFFF",
    "grey": "#6B7785",
    "grey_light": "#D9DEE5",
    "green": "#1E8449",
    "amber": "#D68910",
    "red": "#B03A2E",
}
OUTCOME_COLORS = {
    "Approved": COLORS["green"],
    "Denied": COLORS["red"],
    "Cancelled": COLORS["amber"],
    OPEN_OUTCOME: COLORS["grey"],
}

# Activities whose *every* occurrence indicates rework (they exist only because a file was
# incomplete).  For other 'genuine_rework' activities only occurrences beyond the first count.
REWORK_INDICATOR_ACTIVITIES = {"A_Incomplete", "W_Call incomplete files"}
