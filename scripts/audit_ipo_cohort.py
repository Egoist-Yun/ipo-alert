"""Match KIND candidates to calendar records and verify documented price publication bounds."""

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
MARKETS = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def normalize(name):
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"\(주\)|주식회사", "", name)
    return "".join(char for char in name.casefold() if char.isalnum())


def calendar_matches(cohort, history, active):
    index = defaultdict(dict)
    for row in history + active:
        if row.get("withdrawn") or row.get("is_spac") or not row.get("listing_date"):
            continue
        key = (normalize(row["name"]), row["listing_date"], row.get("market"))
        index[key][row["no"]] = row
    for candidate in cohort:
        if candidate["status"] != "candidate":
            continue
        key = (normalize(candidate["name"]), candidate["listing_date"], MARKETS[candidate["market"]])
        matches = index[key]
        row = next(iter(matches.values())) if len(matches) == 1 else None
        price_matches = bool(row and row["final_price"] == int(candidate["kind_listing_offer_price_krw"]))
        schedule_matches = bool(row and row["sub_start"] == candidate["subscription_start"])
        coverage = bool(row and all(
            isinstance(row.get(key), (int, float)) and row[key] > 0
            for key in ("open_price", "first_close", "inst_competition")
        ))
        yield {
            "kind_process_id": candidate["kind_process_id"],
            "calendar_no": row["no"] if row else None,
            "match_count": len(matches),
            "offer_price_matches": price_matches,
            "subscription_start_matches": schedule_matches,
            "calendar_values_present": coverage,
            "priority_for_official_verification": price_matches and schedule_matches and coverage,
        }


def publication_windows(database, publications, dataset):
    codes = set()
    bounds = {}
    for row in publications:
        code = row["stock_code"]
        price = database.execute(
            """SELECT q.open, q.close FROM stock_daily q
               JOIN model_targets t ON t.stock_code = q.stock_code AND t.listing_date = q.trade_date
               WHERE q.stock_code = ? AND q.trade_date = ?""",
            (code, row["listing_date"]),
        ).fetchone()
        timestamp = datetime.fromisoformat(row["available_by_kst"])
        if (code in codes or price != (int(row["open_krw"]), int(row["close_krw"]))
                or timestamp.utcoffset() != timedelta(hours=9)
                or timestamp.date().isoformat() < row["listing_date"]
                or urlsplit(row["source_url"]).scheme != "https"):
            raise ValueError(f"Invalid publication evidence for {code}")
        codes.add(code)
        bounds[code] = timestamp
    for feature in sorted(dataset["features"], key=lambda row: (row["cutoff_kst"], row["stock_code"])):
        cutoff = datetime.fromisoformat(feature["cutoff_kst"])
        yield {
            "stock_code": feature["stock_code"], "cutoff_kst": feature["cutoff_kst"],
            "training_labels_public_by_cutoff": sorted(code for code, ts in bounds.items() if ts <= cutoff),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    cohort = DOCS / "ipo-step-04-kind-cohort.csv"
    snapshot = DOCS / "ipo-step-04-model-a-preliminary.json"
    publications = DOCS / "ipo-step-04-label-publications.csv"
    history, active = (ROOT / "data" / file for file in ("history.json", "ipos.json"))
    dataset = json.loads(snapshot.read_bytes())
    backup = args.database.read_bytes()
    if hashlib.sha256(backup).hexdigest() != dataset["source_sha256"]["sqlite"]:
        raise ValueError("SQLite backup differs from Model A preliminary source")
    with sqlite3.connect(":memory:") as db:
        db.deserialize(backup)
        db.execute("PRAGMA query_only = ON")
        windows = list(publication_windows(db, read_csv(publications), dataset))
    result = {
        "schema": "ipo_cohort_audit_v1",
        "source_sha256": {
            "sqlite": dataset["source_sha256"]["sqlite"],
            **{
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (cohort, snapshot, publications, history, active)
            },
        },
        "calendar_matches": list(calendar_matches(
            read_csv(cohort), json.loads(history.read_bytes()), json.loads(active.read_bytes())["ipos"],
        )),
        "evaluation_windows": windows,
    }
    sys.stdout.buffer.write((json.dumps(result, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
