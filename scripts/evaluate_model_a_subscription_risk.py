"""Replay the fixed Model A subscription rule from timestamped public evidence."""

import json
import sys
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from math import isclose, sqrt
from pathlib import Path
from statistics import mean
from urllib.parse import parse_qs, urlsplit

import numpy as np
from audit_ipo_official_batch import unique_rows
from collect_ipo_krx_daily import BASE, ENDPOINTS
from compare_model_a_inputs import fit_predict
from evaluate_ipo_holdout import TUNING, locked_inputs
from evaluate_model_a_baseline import DOCS, MIN_HISTORY, baseline_prediction, eligible_history, kst_timestamp, make_samples, read_csv
from export_ipo_forward_records import encode
from record_model_a_forward_prediction import DART_HOSTS, digest

THRESHOLD = 0.25
ALLOCATION_KRW = 1_000_000
TIMING = "documented_publication"
RULES = ("all_subscribe", "historical_frequency", "model_a")


def extra_samples(candidates, kind_rows, used, training):
    rows, exclusions = [], []
    kind = unique_rows(kind_rows, "kind_process_id")
    unique_rows(candidates, "kind_process_id")
    for row in candidates:
        source = kind[row["kind_process_id"]]
        code, terms, quote = row.get("stock_code"), row.get("terms"), row.get("krx_quote")
        reason = None
        cutoff = None
        if code in used:
            reason = "already_used_by_model_a"
        elif not quote or not terms or terms["status"] != "verified":
            reason = "no_verified_terms_or_krx_quote"
        else:
            if (source["status"] != "candidate" or not code.startswith(source["kind_issue_id"])
                    or (source["listing_date"], source["market"]) != (row["listing_date"], row["market"])):
                raise ValueError(f"KIND identity mismatch: {code}")
            cutoff = kst_timestamp(source["subscription_start"] + "T00:00:00+09:00")
            minute = kst_timestamp(terms["published_minute_kst"])
            public = kst_timestamp(terms["public_by_kst"])
            listing = row["listing_date"]
            expected_krx = f"{BASE}{ENDPOINTS[row['market']]}?basDd={listing.replace('-', '')}"
            filing = urlsplit(terms["filing_url"])
            timing = urlsplit(terms["source_url"])
            receipt = terms["receipt_no"]
            if (public != minute + timedelta(minutes=1) or minute.second or minute.microsecond
                    or receipt[:8] != minute.strftime("%Y%m%d") or quote["url"] != expected_krx
                    or filing.scheme != "https" or filing.netloc not in DART_HOSTS
                    or parse_qs(filing.query).get("rcpNo") != [receipt]
                    or timing.scheme != "https" or timing.netloc not in DART_HOSTS
                    or parse_qs(timing.query).get("selectDate") != [minute.strftime("%Y.%m.%d")]
                    or Decimal(terms["offer_price"]["value"]) != Decimal(source["kind_listing_offer_price_krw"])):
                raise ValueError(f"DART terms or KRX provenance mismatch: {code}")
            if public > cutoff:
                reason = "terms_after_subscription_cutoff"
            elif len(eligible_history(training, cutoff, 0, TIMING)) < MIN_HISTORY:
                reason = "insufficient_documented_training_labels"
        if reason:
            exclusions.append({"kind_process_id": row["kind_process_id"], "stock_code": code, "name": row["name"],
                               "reason": reason, "previous_audit_status": row["status"],
                               "cutoff_kst": cutoff.isoformat() if cutoff else None})
            continue
        rows.append({**row, "cutoff_kst": cutoff.isoformat(), "public_evidence": terms,
                     "matched_source_values": {key: terms[key] for key in ("offer_price", "institutional_competition")},
                     "historical_price_publication": None})
    return rows, exclusions


def replay(sample, source, training):
    cutoff = sample["cutoff"]
    past = eligible_history(training, cutoff, 0, TIMING)
    if len(past) < MIN_HISTORY:
        raise ValueError(f"Insufficient documented training results: {sample['code']}")
    returns = np.asarray([row["returns"][0] for row in past])
    baseline = baseline_prediction(returns.tolist())
    expected, probability, fallback = fit_predict(
        np.asarray([row["features"] for row in past]), returns, np.asarray(sample["features"]), baseline["loss_probability"],
    )
    offer = Decimal(source["matched_source_values"]["offer_price"]["value"])
    opening = source["krx_quote"]["open_krw"]
    if offer != int(offer) or type(opening) is not int or float(Decimal(opening) / offer - 1) != sample["returns"][0]:
        raise ValueError(f"Official prices disagree with label: {sample['code']}")
    public = source["public_evidence"]
    predictions = {
        "historical_frequency": {"return": baseline["median_return"], "loss_probability": baseline["loss_probability"]},
        "model_a": {"return": expected, "loss_probability": probability},
    }
    return {"stock_code": sample["code"], "name": source["name"], "listing_date": str(sample["listing"]),
            "cutoff_kst": cutoff.isoformat(), "offer_krw": int(offer), "open_krw": opening,
            "actual_return": sample["returns"][0], "actual_loss": opening < offer,
            "filing_receipt": public["receipt_no"], "features_public_by_kst": public["public_by_kst"],
            "training_labels": [{"stock_code": row["code"], "public_by_kst": row["public"][0].isoformat()} for row in past],
            "logistic_fallback": fallback, "predictions": predictions,
            "skip": {"all_subscribe": False, **{name: result["loss_probability"] >= THRESHOLD
                                                 for name, result in predictions.items()}}}


def wilson_interval(caught, total):
    if not total:
        return None
    z = 1.959963984540054
    ratio = caught / total
    denominator = 1 + z**2 / total
    center = (ratio + z**2 / (2 * total)) / denominator
    width = z * sqrt(ratio * (1 - ratio) / total + z**2 / (4 * total**2)) / denominator
    return [max(0.0, center - width), min(1.0, center + width)]


def summarize(rows):
    losses = sum(row["actual_loss"] for row in rows)
    gains = sum(row["actual_return"] > 0 for row in rows)
    results = {"count": len(rows), "losses": losses, "gains": gains, "flat": len(rows) - losses - gains, "rules": {}}
    allocations = [Decimal(ALLOCATION_KRW) * (row["open_krw"] - row["offer_krw"]) / row["offer_krw"] for row in rows]
    for rule in RULES:
        skipped = [value for row, value in zip(rows, allocations, strict=True) if row["skip"][rule]]
        avoided = sum(value < 0 for value in skipped)
        avoided_amount = -sum(value for value in skipped if value < 0)
        missed_amount = sum(value for value in skipped if value > 0)
        by_day = Counter()
        for row, value in zip(rows, allocations, strict=True):
            by_day[row["cutoff_kst"]] -= value if row["skip"][rule] else 0
        delta = avoided_amount - missed_amount
        leaves = [delta - impact for impact in by_day.values()] if len(by_day) > 1 else []
        results["rules"][rule] = {
            "skipped": len(skipped), "avoided_losses": avoided, "losses_taken": losses - avoided,
            "skipped_gains": sum(value > 0 for value in skipped), "skipped_flat": sum(value == 0 for value in skipped),
            "loss_recall_wilson_95": wilson_interval(avoided, losses),
            "loss_avoided_krw": float(avoided_amount), "profit_missed_krw": float(missed_amount),
            "total_profit_krw": float(sum(allocations) + delta), "delta_vs_all_krw": float(delta),
            "leave_one_cutoff_delta_bounds_krw": [float(min(leaves)), float(max(leaves))] if leaves else None,
            "brier": mean((row["predictions"][rule]["loss_probability"] - row["actual_loss"]) ** 2 for row in rows)
            if rows and rule != "all_subscribe" else None,
            "return_mae": mean(abs(row["predictions"][rule]["return"] - row["actual_return"]) for row in rows)
            if rows and rule != "all_subscribe" else None,
        }
    return results


def evaluate():
    holdout_file = DOCS / "ipo-step-07-holdout.json"
    candidates_file = DOCS / "ipo-step-07-model-b-unused-history.json"
    kind_file = DOCS / "ipo-step-04-kind-cohort.csv"
    pilots_file = DOCS / "ipo-step-04-model-b-pilots.json"
    protocol = DOCS / "ipo-step-07-model-a-subscription-protocol.md"
    tuning, batch, holdout, cohorts = locked_inputs()
    training = cohorts["model_a"][1]
    past_used = {row["code"] for row in training + holdout}
    past_used.update(row["stock_code"] for row in json.loads(pilots_file.read_bytes())["rows"])
    batch_index = unique_rows(batch["rows"], "stock_code")
    reference = json.loads(holdout_file.read_bytes())["targets"]["target_01"]["model_a"]
    historical = [replay(row, batch_index[row["code"]], training) for row in holdout]
    for row, previous in zip(historical, reference["rows"], strict=True):
        if ((row["stock_code"], row["cutoff_kst"], row["actual_return"], len(row["training_labels"])) !=
                (previous["stock_code"], previous["cutoff_kst"], previous["actual_return"], previous["training_ipos"])
                or any(not isclose(row["predictions"]["model_a"][key], previous[f"fixed_{key}"], rel_tol=1e-12, abs_tol=1e-12)
                       for key in ("return", "loss_probability"))):
            raise ValueError("The existing final cohort does not reproduce")

    candidates = json.loads(candidates_file.read_bytes())
    if candidates["schema"] != "model_b_unused_history_v1" or candidates["source_sha256"][kind_file.name] != digest(kind_file):
        raise ValueError("KIND and supplemental candidate snapshot differ")
    extra, exclusions = extra_samples(candidates["rows"], read_csv(kind_file), past_used, training)
    extra_index = unique_rows(extra, "stock_code")
    expanded = [replay(row, extra_index[row["code"]], training) for row in make_samples({"rows": extra}, [])]
    return {"schema": "model_a_subscription_risk_v1", "target": "target_01", "threshold": THRESHOLD,
            "allocation_krw": ALLOCATION_KRW, "label_timing": TIMING, "min_training_ipos": MIN_HISTORY,
            "source_sha256": {**tuning["source_sha256"], **{path.name: digest(path) for path in
                               (holdout_file, candidates_file, kind_file, pilots_file, protocol, TUNING, Path(__file__))}},
            "cohorts": {"reused_final_holdout": {"summary": summarize(historical), "rows": historical},
                        "additional_model_a_cases": {"summary": summarize(expanded), "rows": expanded}},
            "supplemental_exclusions": {"counts": Counter(row["reason"] for row in exclusions), "rows": exclusions}}


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(evaluate()))
