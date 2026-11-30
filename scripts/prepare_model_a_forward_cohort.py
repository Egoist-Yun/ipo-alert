"""Snapshot the official schedule for a forward Model A evaluation."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path

from audit_ipo_cohort import DOCS, ROOT
from collect_ipo_cohort import KST, SPAC, amount, pages
from export_ipo_forward_records import encode, write_immutable_json

PERIOD = re.compile(r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})")
LAST_PREVIOUS_CUTOFF = date(2026, 11, 6)
FORWARD_START = date(2026, 11, 28)


def schedule(offerings, captured, end, prior_processes):
    seen = set()
    for (process,), cells, source in offerings:
        if process in seen or len(cells) != 9:
            raise ValueError(f"Unexpected KIND offering row: {process}")
        seen.add(process)
        name, _, demand, subscription, _, offer_price, _, listed, broker = cells
        period = PERIOD.fullmatch(subscription)
        if period is None or not LAST_PREVIOUS_CUTOFF < date.fromisoformat(period[1]) <= end:
            continue
        start, finish = (date.fromisoformat(day) for day in period.groups())
        listing = date.fromisoformat(listed) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", listed) else None
        cutoff = datetime.combine(start, time.min, KST)
        if finish < start or (listing and listing <= finish):
            status = "schedule_review"
        elif SPAC.search(name):
            status = "excluded_spac"
        elif process in prior_processes:
            status = "previous_comparison"
        elif start < FORWARD_START:
            status = "retrospective_only"
        elif cutoff <= captured:
            status = "cutoff_elapsed"
        else:
            status = "awaiting_verified_inputs"
        yield {
            "kind_process_id": process, "name": name, "status": status,
            "demand_forecast_schedule": demand, "subscription_start": start.isoformat(),
            "subscription_end": finish.isoformat(), "cutoff_kst": cutoff.isoformat(),
            "kind_scheduled_listing_date": listing.isoformat() if listing else None,
            "kind_offer_price_krw": amount(offer_price), "broker": broker,
            "kind_url": source[0], "kind_page_sha256": source[1], "kind_retrieved_at_kst": source[2],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("end", type=date.fromisoformat, help="Inclusive subscription schedule horizon")
    parser.add_argument("--output", type=Path, help="Write a new registry snapshot after collection")
    args = parser.parse_args()
    sources = [
        DOCS / "ipo-step-04-official-batch-audit.json",
        DOCS / "ipo-step-05-price-publications.csv",
        DOCS / "ipo-step-05-model-a-comparison.json",
        ROOT / "scripts/evaluate_model_a_baseline.py",
        ROOT / "scripts/compare_model_a_inputs.py",
        ROOT / "scripts/record_model_a_forward_prediction.py",
        ROOT / "ipo/config.py",
    ]
    batch = json.loads(sources[0].read_bytes())
    previous = [row for row in batch["rows"] if row["krx_quote"] and row["public_evidence"]]
    if max(row["cutoff_kst"][:10] for row in previous) != LAST_PREVIOUS_CUTOFF.isoformat():
        raise ValueError("Previous evaluation boundary has changed")
    filings = []
    for year in range(LAST_PREVIOUS_CUTOFF.year, args.end.year + 1):
        params = {"method": "searchPubofrProgComSub", "forward": "pubofrprogcom_sub",
                  "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31"}
        filings.extend(pages("pubofrprogcom.do", params, 1))
    captured = datetime.now(KST)
    prior = {row["kind_process_id"] for row in previous}
    rows = sorted(schedule(filings, captured, args.end, prior),
                  key=lambda row: (row["cutoff_kst"], row["kind_process_id"]))
    result = {
        "schema": "model_a_forward_intake_v1",
        "captured_at_kst": captured.isoformat(timespec="seconds"),
        "prior_sample_max_subscription_date": LAST_PREVIOUS_CUTOFF.isoformat(),
        "forward_start_date": FORWARD_START.isoformat(), "schedule_horizon": args.end.isoformat(),
        "frozen_source_sha256": {str(path.relative_to(ROOT)).replace("\\", "/"):
                                 hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
        "counts": dict(Counter(row["status"] for row in rows)),
        "rows": rows,
    }
    if args.output is None:
        sys.stdout.buffer.write(encode(result))
    else:
        write_immutable_json(args.output, result)


if __name__ == "__main__":
    main()
