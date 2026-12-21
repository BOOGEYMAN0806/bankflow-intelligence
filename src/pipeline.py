"""End-to-end data pipeline: raw log -> validated events -> analytical tables.

Usage:
    python -m src.pipeline                      # full dataset
    python -m src.pipeline --sample 3000        # also write a documented random sample
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import pandas as pd

from src import config as C
from src.ingestion import file_md5, ingest
from src.preprocessing import build_cases, build_offers, build_workitems
from src.validation import validate

log = logging.getLogger("pipeline")

TABLES = ("events", "cases", "offers", "workitems", "segments")


def run(raw_path: Path, out_dir: Path, verify_checksum: bool = True) -> dict:
    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict = {"raw_file": raw_path.name}
    if verify_checksum and raw_path.name == C.RAW_LOG_FILENAME:
        md5 = file_md5(raw_path)
        meta["md5"] = md5
        meta["md5_matches_published"] = md5 == C.RAW_LOG_MD5
        if md5 != C.RAW_LOG_MD5:
            log.warning("MD5 %s differs from published checksum %s", md5, C.RAW_LOG_MD5)

    log.info("Ingesting %s", raw_path)
    res = ingest(raw_path)
    extraction_end = res.events[C.TS].max()
    events, dq = validate(res.events, source=raw_path.name, extraction_end=extraction_end)
    log.info("Building analytical tables")
    cases = build_cases(events)
    offers = build_offers(events)
    segments, workitems, wdiag = build_workitems(events)

    # Mutual exclusivity of outcomes — documented check
    multi = int((cases["n_outcome_events"].fillna(0) > 1).sum())
    dq.decisions.append(
        f"Outcome assignment: first outcome event per case. {multi} case(s) contain more than one outcome event "
        "(all of the same type) and were assigned that outcome once.")
    dq.decisions.append(
        "Decision cycle time = first event -> outcome event (A_Pending/A_Denied/A_Cancelled). Work-item clean-up events "
        "after the decision are excluded from cycle time but kept in the log (see post_decision_days).")
    dq.decisions.append(
        f"Work-item lifecycle pairing produced {wdiag['processing_segments']:,} processing, {wdiag['queue_segments']:,} "
        f"queue and {wdiag['suspended_segments']:,} suspended intervals. {wdiag['abort_of_suspended_items']:,} 'ate_abort' "
        "transitions close an item that was already suspended (expected; no processing time). "
        f"{wdiag['unpaired_end_transitions']:,} other end transitions had no preceding start/resume (e.g. suspend after "
        "suspend) and contribute no processing time.")

    events.to_parquet(out_dir / "events.parquet", index=False)
    cases.to_parquet(out_dir / "cases.parquet", index=False)
    offers.to_parquet(out_dir / "offers.parquet", index=False)
    workitems.to_parquet(out_dir / "workitems.parquet", index=False)
    segments.to_parquet(out_dir / "segments.parquet", index=False)
    meta.update({
        "column_mapping": res.column_mapping,
        "unmapped_columns": res.unmapped_columns,
        "extraction_end": str(extraction_end),
        "workitem_diagnostics": wdiag,
        "n_cases": int(len(cases)), "n_offers": int(len(offers)), "n_events": int(len(events)),
        "runtime_s": round(time.time() - t0, 1),
    })
    (out_dir / "data_quality.json").write_text(dq.to_json())
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
    log.info("Done in %.1fs: %s", time.time() - t0, {k: meta[k] for k in ("n_cases", "n_offers", "n_events")})
    return meta


def write_sample(src_dir: Path, out_dir: Path, n_cases: int, seed: int = 42) -> dict:
    """Write a simple random sample of whole applications (development use only)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = pd.read_parquet(src_dir / "cases.parquet")
    sample_ids = cases[C.CASE].sample(n=min(n_cases, len(cases)), random_state=seed)
    for t in TABLES:
        df = pd.read_parquet(src_dir / f"{t}.parquet")
        df[df[C.CASE].isin(sample_ids)].to_parquet(out_dir / f"{t}.parquet", index=False)
    for f in ("data_quality.json",):
        (out_dir / f).write_text((src_dir / f).read_text())
    meta = json.loads((src_dir / "metadata.json").read_text())
    meta.update({"is_sample": True, "sample_cases": int(len(sample_ids)), "sample_seed": seed,
                 "sample_method": "Simple random sample of whole applications (all events, offers and work items kept)."})
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
    return meta


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", default=str(C.RAW_DIR / C.RAW_LOG_FILENAME))
    ap.add_argument("--out", default=str(C.PROCESSED_DIR))
    ap.add_argument("--sample", type=int, default=0, help="Also write a random sample of N applications to data/sample")
    args = ap.parse_args()
    run(Path(args.raw), Path(args.out))
    if args.sample:
        write_sample(Path(args.out), C.SAMPLE_DIR, args.sample)


if __name__ == "__main__":
    main()
