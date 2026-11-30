"""Audit timestamped KIS opening observations without creating model scores."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import time, timedelta
from pathlib import Path

from capture_ipo_kis_open import OFFSETS, STOP
from evaluate_model_a_baseline import kst_timestamp
from export_ipo_forward_records import encode

BAR_VALUES = ("stck_oprc", "stck_hgpr", "stck_lwpr", "stck_prpr", "cntg_vol")
COMPLETED = "observation_completed"


def bar_values(bar):
    raw = [bar[key] for key in BAR_VALUES]
    if any(type(value) not in (int, str) or not re.fullmatch(r"[0-9]+", str(value)) for value in raw):
        return None
    opening, high, low, close, volume = map(int, raw)
    if not (0 < low <= min(opening, close) <= max(opening, close) <= high and volume > 0):
        return None
    return {"open_krw": opening, "high_krw": high, "low_krw": low, "close_krw": close, "volume": volume}


def digest_evidence(entries, opening, labels):
    expected = [opening + timedelta(seconds=offset) for offset in OFFSETS]
    seen = []
    statuses = Counter()
    observations = {label: [] for label in labels}
    invalid_bars = Counter()
    other_labels = set()
    last_receipt = opening - timedelta(minutes=2)
    terminal = None
    for event in entries:
        status = event["status"]
        if "scheduled_at" not in event:
            if status == "started" or terminal is not None:
                raise ValueError("Unexpected capture event order")
            if "observed_at" in event and kst_timestamp(event["observed_at"]) < last_receipt:
                raise ValueError("Capture ended before its last response")
            terminal = status
            continue
        if terminal is not None or status in {"started", COMPLETED}:
            raise ValueError("Unexpected capture event after session end")
        scheduled = kst_timestamp(event["scheduled_at"])
        seen.append(scheduled)
        statuses[status] += 1
        if status == "missed_slot":
            continue
        requested = kst_timestamp(event["requested_at"])
        received = kst_timestamp(event["received_at"])
        request_ms = requested.replace(microsecond=requested.microsecond // 1000 * 1000)
        if requested < scheduled or request_ms < last_receipt or received < request_ms:
            raise ValueError("Capture request and receipt timestamps are inconsistent")
        last_receipt = received
        if status in STOP:
            terminal = status
        if status != "ok":
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", event["response_sha256"]):
            raise ValueError("Missing KIS response hash")
        seen_labels = set()
        for bar in event["bars"]:
            label = bar["stck_cntg_hour"]
            if (label in seen_labels or bar["stck_bsop_date"] != opening.strftime("%Y%m%d")
                    or not re.fullmatch(r"090[0-7][0-5][0-9]", label) or label > "090700"):
                raise ValueError("Duplicated or invalid KIS bar label or trading date")
            seen_labels.add(label)
            if label not in observations:
                other_labels.add(label)
                continue
            values = bar_values(bar)
            if values is None:
                invalid_bars[label] += 1
            elif received >= opening:
                observations[label].append({"requested_at_kst": requested.isoformat(), "received_at_kst": received.isoformat(),
                                            "response_sha256": event["response_sha256"], "bar": values})
    if seen != expected[:len(seen)] or (terminal == COMPLETED and seen != expected):
        raise ValueError("Capture slots do not match the configured schedule")
    return observations, invalid_bars, sorted(other_labels), statuses, terminal


def availability(observations, cutoff):
    before = [entry for entry in observations if kst_timestamp(entry["received_at_kst"]) < cutoff]
    after = observations[len(before):]
    prior = before[-1] if before else None
    revision = next((entry for entry in after if prior and entry["bar"] != prior["bar"]), None)
    return {"first_received": observations[0] if observations else None, "last_before_0905": prior,
            "first_at_or_after_0905": after[0] if after else None, "first_revision_after_0905": revision}


def krx_open_reference(snapshot, stock, day):
    if snapshot["schema"] != "ipo_forward_records_v1":
        raise ValueError("Unsupported forward record schema")
    matches = [row for row in snapshot["records"] if row["stock_code"] == stock and row["model"] == "model_b"
               and row["scheduled_listing_date"] == day and row["status"] == "scored"]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("Multiple KRX opening references match the observation")
    row = matches[0]
    opening = row["outcome"]["open_krw"]
    if type(opening) is not int or opening <= 0:
        raise ValueError("Invalid KRX opening price")
    return {"open_krw": opening, "score_source": row["sources"]["score"],
            "krx_evidence": row["outcome"]["krx_evidence"]}


def audit(raw, snapshot=None):
    first, *entries = [json.loads(line) for line in raw.splitlines()]
    opening = kst_timestamp(first["session_open"])
    stock = first["stock_code"]
    if (first["status"] != "started" or opening.time() != time(9)
            or not re.fullmatch(r"[0-9][0-9A-Z]{5}", stock)):
        raise ValueError("Invalid capture header")
    started = kst_timestamp(first["observed_at"])
    if not opening - timedelta(minutes=2) <= started <= opening + timedelta(seconds=10):
        raise ValueError("Capture started outside its allowed window")
    cutoff = opening + timedelta(minutes=5)
    labels = [(opening + timedelta(minutes=index)).strftime("%H%M%S") for index in range(5)]
    observations, invalid, other, statuses, terminal = digest_evidence(entries, opening, labels)
    day = opening.date().isoformat()
    reference = krx_open_reference(snapshot, stock, day) if snapshot is not None else None
    first_open = observations[labels[0]][0] if observations[labels[0]] else None
    matches = None if first_open is None or reference is None else first_open["bar"]["open_krw"] == reference["open_krw"]
    return {
        "schema": "ipo_kis_open_audit_v1", "stock_code": stock, "listing_date": day,
        "capture_sha256": hashlib.sha256(raw).hexdigest(), "capture_complete": terminal == COMPLETED,
        "terminal_status": terminal, "expected_slots": len(OFFSETS), "slot_statuses": dict(statuses),
        "other_bar_labels": other,
        "model_c": {"first_0900_bar": first_open, "krx_open_reference": reference, "open_matches_krx": matches},
        "model_d": {"cutoff_kst": cutoff.isoformat(), "bar_completion_verified": False, "by_label": {
            label: {**availability(observations[label], cutoff), "invalid_bar_count": invalid[label]}
            for label in labels
        }},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--forward-records", type=Path, help="Optional shared snapshot with a Model B KRX opening score")
    args = parser.parse_args()
    try:
        snapshot = json.loads(args.forward_records.read_bytes()) if args.forward_records is not None else None
        report = encode(audit(args.capture.read_bytes(), snapshot))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Cannot audit KIS opening data: {error}\n")
    sys.stdout.buffer.write(report)


if __name__ == "__main__":
    main()
