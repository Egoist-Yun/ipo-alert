"""Build a Model A preliminary dataset from a frozen SQLite backup and timing CSVs."""

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DOCS = Path(__file__).resolve().parents[1] / "docs"
DEFAULT_EVIDENCE = ("ipo-step-04-model-a-pilots.csv", "ipo-step-04-model-a-timing.csv")
FEATURES = (
    ("offer_price", "offer_price_krw", "KRW", "offer_location"),
    ("institutional_competition", "institutional_competition", "ratio", "competition_location"),
)
TARGETS = ("target_01", "target_02", "target_03")
ONE_MINUTE = timedelta(minutes=1)
KST_OFFSET = timedelta(hours=9)
SOURCE_FIELDS = ("filing_url", "dart_time_url", "kind_schedule_url")


def read_evidence(paths):
    rows, sources = {}, {}
    for path in paths:
        data = path.read_bytes()
        if path.name in sources:
            raise ValueError(f"Duplicate evidence filename: {path.name}")
        sources[path.name] = hashlib.sha256(data).hexdigest()
        for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")):
            code = row["stock_code"]
            if code in rows:
                raise ValueError(f"Duplicate evidence for {code}")
            rows[code] = row
    if not rows:
        raise ValueError("No publication evidence")
    return rows, sources


def public_time(row, listing_date):
    receipt = row["receipt_no"]
    minute = datetime.fromisoformat(row["published_minute_kst"])
    cutoff = datetime.fromisoformat(row["cutoff_kst"])
    upper_bound = minute + ONE_MINUTE
    if (
        not re.fullmatch(r"[0-9]{14}", receipt)
        or minute.strftime("%Y%m%d") != receipt[:8]
        or minute.utcoffset() != KST_OFFSET
        or minute.second != 0
        or minute.microsecond != 0
        or cutoff.isoformat() != f"{row['subscription_start']}T00:00:00+09:00"
        or upper_bound > cutoff
        or cutoff.date() >= date.fromisoformat(listing_date)
        or row["listing_date"] != listing_date
    ):
        raise ValueError("Invalid or late publication evidence")
    filing, time_source, schedule = [urlsplit(row[key]) for key in SOURCE_FIELDS]
    if (
        any(url.scheme != "https" for url in (filing, time_source, schedule))
        or filing.netloc != "dart.fss.or.kr"
        or parse_qs(filing.query).get("rcpNo") != [receipt]
        or time_source.netloc != "dart.fss.or.kr"
        or parse_qs(time_source.query).get("selectDate") != [minute.strftime("%Y.%m.%d")]
        or schedule.netloc not in {"kind.krx.co.kr", "dart.fss.or.kr"}
    ):
        raise ValueError("Publication source does not match the receipt or date")
    return cutoff.isoformat(), upper_bound.isoformat()


def verified_features(db, code, row):
    receipt = row["receipt_no"]
    features = {}
    for field, column, unit, location_column in FEATURES:
        member, *position = row[location_column].rsplit(":", 3)
        if member != f"{receipt}.xml" or len(position) != 3:
            raise ValueError(f"Invalid {field} document location")
        fact = db.execute(
            """SELECT value FROM disclosure_fact
               WHERE stock_code = ? AND receipt_no = ? AND field = ? AND member = ?
                 AND table_no = ? AND row_no = ? AND column_no = ?
                 AND unit = ? AND status = 'verified'""",
            (code, receipt, field, member, *map(int, position), unit),
        ).fetchone()
        value = Decimal(row[column])
        if not value.is_finite() or value <= 0 or fact is None or Decimal(fact[0]) != value:
            raise ValueError(f"Missing or mismatched verified {field}")
        if field == "offer_price" and value != value.to_integral_value():
            raise ValueError("Offer price must be a whole KRW amount")
        features[column] = format(value, "f")
    return features


def build_dataset(database, evidence_paths):
    evidence, sources = read_evidence(evidence_paths)
    for suffix in ("-wal", "-journal"):
        sidecar = database.with_name(database.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("Use a frozen SQLite backup without pending journal data")
    backup = database.read_bytes()
    with sqlite3.connect(":memory:", autocommit=True) as db:
        db.deserialize(backup)
        db.execute("PRAGMA query_only = ON")
        db.row_factory = sqlite3.Row
        result = {
            "schema": "model_a_preliminary_v1",
            "source_sha256": {"sqlite": hashlib.sha256(backup).hexdigest(), "timing_csv": sources},
            "feature_columns": [column for _, column, _, _ in FEATURES],
            "features": [], "labels": [], "excluded": [],
        }
        candidates = db.execute(
            """SELECT i.stock_code, i.listing_date, i.identity_status,
                      t.stock_code AS target_stock_code, t.observed_at,
                      t.target_01, t.target_02, t.target_03
               FROM ipo_master i LEFT JOIN model_targets t USING (stock_code, listing_date)
               ORDER BY i.listing_date, i.stock_code"""
        )
        for item in candidates:
            code = item["stock_code"]
            row = evidence.pop(code, None)
            if item["target_stock_code"] is None or row is None:
                if item["identity_status"] != "pass":
                    reason = "identity_unverified"
                else:
                    reason = "target_missing" if item["target_stock_code"] is None else "timing_missing"
                result["excluded"].append({"stock_code": code, "reason": reason})
                continue
            try:
                cutoff, public_by = public_time(row, item["listing_date"])
                inputs = verified_features(db, code, row)
            except (InvalidOperation, ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{code}: {exc}") from exc
            labels = {key: item[key] for key in TARGETS}
            if any(value is None or not math.isfinite(value) for value in labels.values()):
                raise ValueError(f"{code}: invalid target value")
            result["features"].append({
                "stock_code": code, "cutoff_kst": cutoff, "public_by_kst": public_by,
                "values": inputs,
                "evidence": {
                    "receipt_no": row["receipt_no"],
                    "published_minute_kst": row["published_minute_kst"],
                    "offer_location": row["offer_location"],
                    "competition_location": row["competition_location"],
                    "filing_url": row["filing_url"],
                    "dart_time_url": row["dart_time_url"],
                    "schedule_url": row["kind_schedule_url"],
                },
            })
            result["labels"].append({
                "stock_code": code, "listing_date": item["listing_date"],
                "observed_at": item["observed_at"], "returns": labels,
            })
        if evidence:
            raise ValueError(f"Evidence for unknown stock codes: {', '.join(sorted(evidence))}")
        if not result["features"]:
            raise ValueError("No IPO has both verified features and labels")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Frozen SQLite backup with model_targets")
    parser.add_argument("--evidence", action="append", type=Path, help="Override timing CSVs")
    args = parser.parse_args()
    paths = args.evidence or [DOCS / name for name in DEFAULT_EVIDENCE]
    try:
        result = build_dataset(args.database, paths)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    sys.stdout.buffer.write((json.dumps(result, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
