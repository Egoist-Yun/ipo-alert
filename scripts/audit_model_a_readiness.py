"""Audit additional Model A disclosure candidates and historical label availability."""

import argparse
import csv
import hashlib
import io
import json
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from build_model_a_preliminary import (
    DEFAULT_EVIDENCE, DOCS, KST_OFFSET, build_dataset, public_time,
)

EXTRA_TIMING = DOCS / "ipo-step-04-model-a-extra-timing.csv"
KST = timezone(KST_OFFSET)


def additional_facts(db, dataset, extra_timing):
    inputs = {row["stock_code"]: row for row in dataset["features"]}
    listing_dates = {row["stock_code"]: row["listing_date"] for row in dataset["labels"]}
    timing = {}
    unmatched_extra = set()
    source_fields = ("receipt_no", "published_minute_kst", "dart_time_url", "filing_url")
    for code, feature in inputs.items():
        receipt = feature["evidence"]["receipt_no"]
        timing[code, receipt] = {key: feature["evidence"][key] for key in source_fields}
    for row in csv.DictReader(io.StringIO(extra_timing.decode("utf-8-sig"), newline="")):
        code, receipt = row["stock_code"], row["receipt_no"]
        if code not in inputs or (code, receipt) in timing:
            raise ValueError(f"Unexpected additional timing row: {code} {receipt}")
        timing[code, receipt] = {
            **row, "filing_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
        }
        unmatched_extra.add((code, receipt))
    rows = db.execute(
        """SELECT stock_code, receipt_no, field, value, unit, basis,
                  member, table_no, row_no, column_no, evidence
           FROM disclosure_fact
           WHERE status = 'verified' AND field IN ('requested_lockup', 'listing_float')
           ORDER BY stock_code, field, receipt_no, member, table_no, row_no, column_no"""
    )
    for fact in rows:
        code, receipt, field = (fact[key] for key in ("stock_code", "receipt_no", "field"))
        if code not in inputs:
            continue
        unmatched_extra.discard((code, receipt))
        feature = inputs[code]
        source = timing.get((code, receipt))
        public_by = None
        if source:
            cutoff = feature["cutoff_kst"]
            _, public_by = public_time({
                **source, "subscription_start": cutoff[:10], "cutoff_kst": cutoff,
                "listing_date": listing_dates[code],
                "kind_schedule_url": feature["evidence"]["schedule_url"],
            }, listing_dates[code])
        metadata = json.loads(fact["evidence"])
        yield {
            "stock_code": code, "field": field, "value": fact["value"], "unit": fact["unit"],
            "denominator": metadata.get("denominator"), "basis": fact["basis"], "receipt_no": receipt,
            "location": [fact[key] for key in ("member", "table_no", "row_no", "column_no")],
            "public_by_kst": public_by, "dart_time_url": source["dart_time_url"] if source else None,
            "calculation": metadata.get("calculation"),
        }
    if unmatched_extra:
        raise ValueError(f"Timing has no matching verified fact: {sorted(unmatched_extra)}")


def usable_lockups(facts):
    by_code = {}
    for fact in facts:
        if fact["field"] != "requested_lockup" or not fact["public_by_kst"]:
            continue
        value = Decimal(fact["value"])
        if fact["unit"] != "percent" or fact["denominator"] != "institutional_applied_shares":
            raise ValueError(f"Inconsistent requested lockup definition: {fact['stock_code']}")
        if not value.is_finite() or not 0 <= value <= 100:
            raise ValueError(f"Invalid requested lockup percent: {fact['stock_code']}")
        calculation = fact["calculation"] or {}
        total = calculation.get("total_institutional_shares", 0)
        unlocked = calculation.get("unlocked_shares", -1)
        if total <= 0 or not 0 <= unlocked <= total:
            raise ValueError(f"Invalid lockup share counts: {fact['stock_code']}")
        recalculated = (Decimal(100) * (total - unlocked) / total).quantize(Decimal("0.01"))
        if value != recalculated:
            raise ValueError(f"Requested lockup disagrees with share counts: {fact['stock_code']}")
        by_code.setdefault(fact["stock_code"], set()).add(value)
    return sorted(code for code, values in by_code.items() if len(values) == 1)


def evaluation_windows(dataset):
    dates = {row["stock_code"]: date.fromisoformat(row["listing_date"]) for row in dataset["labels"]}
    observed = {row["stock_code"]: datetime.fromisoformat(row["observed_at"]) for row in dataset["labels"]}
    for code, timestamp in observed.items():
        if timestamp.utcoffset() is None or timestamp.astimezone(KST).date() < dates[code]:
            raise ValueError(f"Invalid label observation timestamp: {code}")
    cutoffs = {}
    for row in dataset["features"]:
        cutoffs.setdefault(row["cutoff_kst"], []).append(row["stock_code"])

    windows = []
    for cutoff_text, test_codes in sorted(cutoffs.items()):
        cutoff = datetime.fromisoformat(cutoff_text)
        earlier = {code for code, listed in dates.items() if listed < cutoff.date()}
        windows.append({
            "cutoff_kst": cutoff_text,
            "test_stock_codes": sorted(test_codes),
            "observed_training_stock_codes": sorted(code for code in earlier if observed[code] <= cutoff),
            "date_proxy_training_stock_codes": sorted(
                code for code in earlier
                if datetime.combine(dates[code] + timedelta(days=1), time.min, KST) <= cutoff
            ),
        })
    return windows


def audit(database):
    dataset = build_dataset(database, [DOCS / name for name in DEFAULT_EVIDENCE])
    extra_timing = EXTRA_TIMING.read_bytes()
    backup = database.read_bytes()
    if hashlib.sha256(backup).hexdigest() != dataset["source_sha256"]["sqlite"]:
        raise ValueError("SQLite backup changed during audit")
    with sqlite3.connect(":memory:", autocommit=True) as db:
        db.deserialize(backup)
        db.execute("PRAGMA query_only = ON")
        db.row_factory = sqlite3.Row
        facts = list(additional_facts(db, dataset, extra_timing))
        market_rows, market_rows_with_availability = db.execute(
            "SELECT COUNT(*), COUNT(available_at) FROM market_daily"
        ).fetchone()
    return {
        "schema": "model_a_readiness_v1",
        "source_sha256": {
            **dataset["source_sha256"],
            "extra_timing_csv": hashlib.sha256(extra_timing).hexdigest(),
        },
        "requested_lockup_public_evidence_stock_codes": usable_lockups(facts),
        "additional_verified_disclosure_rows": facts,
        "market_rows": market_rows,
        "market_rows_with_availability": market_rows_with_availability,
        "evaluation_windows": evaluation_windows(dataset),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Frozen SQLite backup with model_targets")
    args = parser.parse_args()
    try:
        report = audit(args.database)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    sys.stdout.buffer.write((json.dumps(report, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
