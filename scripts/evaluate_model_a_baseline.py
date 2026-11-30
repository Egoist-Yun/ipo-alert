"""Replay Model A's historical frequency and median baselines with explicit label timing."""

import hashlib
import json
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from statistics import mean, median
from urllib.parse import urlsplit

from audit_ipo_cohort import DOCS, read_csv
from audit_ipo_official_batch import unique_rows
from collect_ipo_cohort import KST

TARGETS = ("target_01", "target_02", "target_03")
MIN_HISTORY = 20
STAGES = ("initial", "validation", "holdout")


def kst_timestamp(text):
    stamp = datetime.fromisoformat(text)
    if stamp.utcoffset() != timedelta(hours=9):
        raise ValueError("Expected a KST timestamp")
    return stamp


def make_samples(batch, added_evidence):
    extra = unique_rows(added_evidence, "stock_code")
    candidates = unique_rows(batch["rows"], "stock_code")
    if not extra.keys() <= candidates.keys():
        raise ValueError("Publication evidence contains unknown stock codes")
    samples = []
    for code, row in candidates.items():
        disclosure, quote = row["public_evidence"], row["krx_quote"]
        if not disclosure or not quote:
            if code in extra:
                raise ValueError(f"Supplemental price evidence lacks a complete candidate: {code}")
            continue
        cutoff = kst_timestamp(row["cutoff_kst"])
        listing = date.fromisoformat(row["listing_date"])
        if not kst_timestamp(disclosure["public_by_kst"]) <= cutoff or cutoff.date() >= listing:
            raise ValueError(f"Invalid feature or listing timing: {code}")
        facts = row["matched_source_values"]
        if any(facts[field]["receipt_no"] != disclosure["receipt_no"]
               for field in ("offer_price", "institutional_competition")):
            raise ValueError(f"Input values and publication receipt differ: {code}")
        offer = Decimal(facts["offer_price"]["value"])
        competition = Decimal(facts["institutional_competition"]["value"])
        opening, closing = Decimal(quote["open_krw"]), Decimal(quote["close_krw"])
        if any(not value.is_finite() or value <= 0 for value in (offer, competition, opening, closing)):
            raise ValueError(f"Invalid input or price: {code}")
        original = row["historical_price_publication"]
        published = [None, None]
        sources = None
        if original or code in extra:
            evidence = extra.get(code) or original
            if (evidence["listing_date"], Decimal(evidence["open_krw"]), Decimal(evidence["close_krw"])) != (
                    row["listing_date"], opening, closing):
                raise ValueError(f"Price publication does not match KRX raw prices: {code}")
            sources = [evidence.get(f"{field}_source_url") or evidence["source_url"] for field in ("open", "close")]
            published = [kst_timestamp(evidence.get(f"{field}_public_by_kst") or evidence["available_by_kst"])
                         for field in ("open", "close")]
            if any(urlsplit(link).scheme != "https" for link in sources) or any(
                    timestamp.date() < listing for timestamp in published):
                raise ValueError(f"Invalid publication bounds: {code}")
        returns = (float(opening / offer - 1), float(closing / opening - 1), float(closing / offer - 1))
        samples.append({"code": code, "cutoff": cutoff, "listing": listing, "returns": returns,
                        "features": (float(offer), float(competition)),
                        "public": (published[0], max(published) if all(published) else None, published[1]),
                        "sources": sources})
    return sorted(samples, key=lambda row: (row["cutoff"], row["code"]))


def split_boundaries(samples):
    if len(samples) < MIN_HISTORY + 2:
        raise ValueError("Too few observations for the exploratory split")
    validation, holdout = (samples[len(samples) * pct // 100]["cutoff"] for pct in (70, 85))
    if not samples[0]["cutoff"] < validation < holdout:
        raise ValueError("The cutoff groups cannot form three chronological periods")
    return validation, holdout


def available(row, target, scenario):
    if scenario == "documented_publication":
        return row["public"][target]
    # Both official daily prices become available together under the feed assumption.
    delay = 3 if scenario == "feed_plus_3_calendar_days" else 0
    return datetime.combine(row["listing"] + timedelta(days=delay), time(18, 10), KST)


def eligible_history(samples, cutoff, target, scenario):
    return [row for row in samples
            if row["cutoff"] < cutoff and row["listing"] < cutoff.date()
            and (release := available(row, target, scenario)) is not None and release <= cutoff]


def baseline_prediction(returns):
    return {"median_return": median(returns), "loss_probability": (sum(value < 0 for value in returns) + 1) / (len(returns) + 2)}


def score(samples, scenario, boundaries):
    scenarios = {stage: {target: [] for target in TARGETS} for stage in STAGES}
    windows = []
    for row in samples:
        cutoff = row["cutoff"]
        stage = STAGES[sum(cutoff >= boundary for boundary in boundaries)]
        coverage = {}
        for index, target in enumerate(TARGETS):
            past = [previous["returns"][index] for previous in eligible_history(samples, cutoff, index, scenario)]
            actual = row["returns"][index]
            n = len(past)
            coverage[target] = n
            prediction = None
            if n >= MIN_HISTORY:
                prediction = baseline_prediction(past)
            scenarios[stage][target].append((n, actual, prediction))
        windows.append({"stock_code": row["code"], "cutoff_kst": cutoff.isoformat(), "stage": stage,
                        "eligible_history": coverage})
    summary = {}
    for stage, targets in scenarios.items():
        summary[stage] = {}
        for target, entries in targets.items():
            predictions = [(actual, pred) for _, actual, pred in entries if pred is not None]
            metrics = None
            if predictions:
                metrics = {
                    "mae": mean(abs(actual - pred["median_return"]) for actual, pred in predictions),
                    "brier": mean(((actual < 0) - pred["loss_probability"]) ** 2 for actual, pred in predictions),
                    "actual_losses": sum(actual < 0 for actual, _ in predictions),
                }
            summary[stage][target] = {
                "samples": len(entries), "scored": len(predictions),
                "prior_labels_min": min((n for n, _, _ in entries), default=0),
                "prior_labels_max": max((n for n, _, _ in entries), default=0),
                "metrics": metrics,
            }
    return {"summary": summary, "windows": windows}


def main():
    paths = [DOCS / name for name in ("ipo-step-04-official-batch-audit.json", "ipo-step-05-price-publications.csv")]
    samples = make_samples(json.loads(paths[0].read_bytes()), read_csv(paths[1]))
    boundaries = split_boundaries(samples)
    scenarios = ("documented_publication", "feed_schedule_18_10", "feed_plus_3_calendar_days")
    report = {
        "schema": "model_a_baseline_replay_v1",
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        "sample_count": len(samples), "min_history": MIN_HISTORY,
        "loss_counts": {target: sum(r["returns"][i] < 0 for r in samples) for i, target in enumerate(TARGETS)},
        "validation_start_kst": boundaries[0].isoformat(), "holdout_start_kst": boundaries[1].isoformat(),
        "documented_price_count": sum(all(row["public"]) for row in samples),
        "scenarios": {scenario: score(samples, scenario, boundaries) for scenario in scenarios},
    }
    sys.stdout.buffer.write((json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
