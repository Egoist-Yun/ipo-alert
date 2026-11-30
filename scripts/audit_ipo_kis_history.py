"""Compare archived KIS opening bars with stored KRX listing-day prices."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

from audit_ipo_cohort import normalize
from audit_ipo_kis_open import bar_values
from evaluate_model_a_baseline import DOCS
from export_ipo_forward_records import encode

DEFAULT_KRX = DOCS / "ipo-step-04-official-batch-audit.json"
LABELS = ("090000", "090100", "090200", "090300", "090400", "090500")
FIELDS = {"open_krw": "open", "high_krw": "high", "low_krw": "low", "close_krw": "close", "volume": "volume_shares"}


def opening_bars(raw, entry, listing):
    bars = json.loads(raw)
    if len(bars) != entry["provider_row_count"]:
        raise ValueError("Archived KIS row count differs from the collection report")
    selected = {}
    report = entry["bars_by_provider_label_kst"]
    day = listing.strftime("%Y%m%d")
    for row in bars:
        label = row["stck_cntg_hour"]
        if row["stck_bsop_date"] != day or label not in LABELS:
            continue
        if label in selected:
            raise ValueError("Duplicate archived KIS label")
        values = bar_values(row)
        evidence = report[day + label]
        if values is None or any(values[key] != evidence[field] for key, field in FIELDS.items()):
            raise ValueError("Archived KIS values differ from the normalized opening bars")
        selected[label] = values
    return selected


def reference(db, official, code, listing, name):
    quotes = {}
    frozen = db.execute(
        """SELECT m.name, q.open, q.close FROM ipo_master m
           JOIN stock_daily q ON q.stock_code = m.stock_code AND q.trade_date = m.listing_date
           WHERE m.stock_code = ? AND m.listing_date = ? AND m.identity_status = 'pass' AND q.source = 'KRX'""",
        (code, listing),
    ).fetchone()
    if frozen:
        issuer, opening, closing = frozen
        if normalize(issuer) != normalize(name):
            raise ValueError("KIS and SQLite issuer names differ")
        quotes["frozen_sqlite"] = (opening, closing)
    matched = [row for row in official if row["stock_code"] == code and row["listing_date"] == listing and row["krx_quote"]]
    if len(matched) > 1:
        raise ValueError("Multiple KRX batch references")
    if matched:
        quote = matched[0]["krx_quote"]
        if normalize(quote["name_at_krx"]) != normalize(name):
            raise ValueError("KIS and KRX batch issuer names differ")
        quotes["official_batch"] = (quote["open_krw"], quote["close_krw"])
    if len(set(quotes.values())) > 1:
        raise ValueError("KRX daily references disagree")
    if not quotes:
        return None
    opening, closing = next(iter(quotes.values()))
    return {"open_krw": opening, "close_krw": closing, "sources": list(quotes)}


def audit(report_path, database, krx_batch):
    report_raw = report_path.read_bytes()
    batch_raw = krx_batch.read_bytes()
    official = json.loads(batch_raw)["rows"]
    rows = []
    codes = set()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for entry in json.loads(report_raw)["results"]:
            if entry["status"] != "collected":
                continue
            code, name = entry["stock_code"], entry["name"]
            listing = date.fromisoformat(entry["listing_date"])
            if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code) or code in codes:
                raise ValueError("Invalid or duplicate archived KIS stock code")
            codes.add(code)
            raw = (report_path.parent / code / "kis-bars.json").read_bytes()
            bars = opening_bars(raw, entry, listing)
            quote = reference(db, official, code, listing.isoformat(), name)
            open_0900, open_0901 = (bars.get(label, {}).get("open_krw") for label in LABELS[:2])
            close_0904 = bars.get("090400", {}).get("close_krw")
            open_0905 = bars.get("090500", {}).get("open_krw")
            rows.append({
                "stock_code": code, "name": name, "listing_date": listing.isoformat(),
                "kis_sha256": hashlib.sha256(raw).hexdigest(), "krx_reference": quote,
                "valid_first_five_labels": sum(label in bars for label in LABELS[:5]),
                "opening_label_prices": {"090000": open_0900, "090100": open_0901},
                "krx_open_matches": {label: None if price is None or quote is None else price == quote["open_krw"]
                                     for label, price in zip(LABELS[:2], (open_0900, open_0901))},
                "boundary_price_candidates": {"090400_close": close_0904, "090500_open": open_0905},
                "boundary_prices_equal": None if None in (close_0904, open_0905) else close_0904 == open_0905,
            })
    return {
        "schema": "ipo_kis_historical_open_audit_v1",
        "source_sha256": {"kis_report": hashlib.sha256(report_raw).hexdigest(),
                          "frozen_sqlite": hashlib.sha256(database.read_bytes()).hexdigest(),
                          "official_krx_batch": hashlib.sha256(batch_raw).hexdigest()},
        "rows": sorted(rows, key=lambda row: (row["listing_date"], row["stock_code"])),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kis_report", type=Path)
    parser.add_argument("database", type=Path)
    parser.add_argument("--krx-batch", type=Path, default=DEFAULT_KRX)
    args = parser.parse_args()
    try:
        result = encode(audit(args.kis_report, args.database, args.krx_batch))
    except (KeyError, OSError, sqlite3.Error, TypeError, ValueError) as error:
        parser.exit(1, f"Cannot audit historical opening bars: {error}\n")
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main()
