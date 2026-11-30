"""Record training-range diagnostics and a prospective exit-rule comparison."""

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
from audit_model_b_inputs import make_b_cohort
from collect_ipo_cohort import KST
from compare_model_a_inputs import fit_predict
from evaluate_model_a_baseline import (
    DOCS,
    MIN_HISTORY,
    TARGETS,
    baseline_prediction,
    eligible_history,
    kst_timestamp,
    make_samples,
    read_csv,
)
from explain_ipo_exit_forecasts import INPUTS
from record_model_b_forward_prediction import (
    REGISTRY,
    ROOT,
    SOURCES,
    digest,
    verified_features,
)
from score_model_b_forward_prediction import verify_prediction

ADDITIONAL_PRICES = DOCS / "ipo-step-05-model-a-2025-price-publications.csv"
TARGET = "target_02"


def range_diagnostics(values, training):
    diagnostics = {}
    for column, label in enumerate(INPUTS):
        adjustment = int(column == 3)
        value = float(values[column]) - adjustment
        lower = float(training[:, column].min()) - adjustment
        upper = float(training[:, column].max()) - adjustment
        status = "below" if value < lower else "above" if value > upper else "within"
        precision = 0 if column == 0 else 2
        diagnostics[label] = {
            "value": round(value, precision), "training_min": round(lower, precision),
            "training_max": round(upper, precision), "status": status,
        }
    return diagnostics


def exit_decisions(expected_return, diagnostics):
    unguarded = "close" if expected_return > 0 else "open"
    flagged = [feature for feature, item in diagnostics.items() if item["status"] != "within"]
    suppress = unguarded == "close" and bool(flagged)
    return {"unguarded": unguarded, "range_guarded": "open" if suppress else unguarded,
            "close_signal_suppressed": suppress, "outside_training_range": flagged}


def record(registry, prediction, evidence, issued_at, original_samples, expanded_samples, matched):
    original_time = kst_timestamp(prediction["issued_at_kst"])
    cutoff, features = verified_features(registry, evidence, issued_at)
    if issued_at < original_time:
        raise ValueError("Shadow record must follow the original prediction")
    original_cohort = make_b_cohort(original_samples, matched, original_time)
    original_past = eligible_history(original_cohort.values(), original_time, 0, registry["label_timing"])
    if prediction["training_stock_codes"] != [row["code"] for row in original_past]:
        raise ValueError("Original training membership differs")
    original_ranges = range_diagnostics(features, np.array([row["features"] for row in original_past]))

    cohort = make_b_cohort(expanded_samples, matched, issued_at)
    index = TARGETS.index(TARGET)
    past = eligible_history(cohort.values(), issued_at, index, registry["label_timing"])
    if len(past) < MIN_HISTORY:
        raise ValueError("Insufficient labels for prospective exit comparison")
    training = np.array([row["features"] for row in past])
    outcomes = np.array([row["returns"][index] for row in past])
    diagnostics = range_diagnostics(features, training)
    expected, _, _ = fit_predict(training, outcomes, features, baseline_prediction(outcomes.tolist())["loss_probability"])
    return {
        "schema": "ipo_exit_shadow_v1",
        "stock_code": prediction["stock_code"], "name": prediction["name"],
        "issued_at_kst": issued_at.isoformat(), "cutoff_kst": cutoff.isoformat(),
        "original_prediction_target": prediction["target"], "original_input_ranges": original_ranges,
        "target": TARGET, "expected_open_to_close_return": expected,
        "shadow_training_stock_codes": [row["code"] for row in past], "shadow_input_ranges": diagnostics,
        "sell_cost_assumption": "equal_for_both_exit_times",
        "decisions": exit_decisions(expected, diagnostics),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prediction", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    args = parser.parse_args()
    prediction = json.loads(args.prediction.read_bytes())
    verify_prediction(prediction, args.evidence, args.registry)
    registry = json.loads(args.registry.read_bytes())
    evidence = json.loads(args.evidence.read_bytes())
    audit, old_prices, extra_prices, cohort = [ROOT / source for source in SOURCES[:4]]
    batch = json.loads(audit.read_bytes())
    publications = read_csv(old_prices) + read_csv(extra_prices)
    original = make_samples(batch, publications)
    expanded = make_samples(batch, publications + read_csv(ADDITIONAL_PRICES))
    result = record(registry, prediction, evidence, datetime.now(KST), original, expanded, json.loads(cohort.read_bytes()))
    payload = {**result, "prediction_sha256": digest(args.prediction), "registry_sha256": digest(args.registry),
               "evidence_sha256": digest(args.evidence), "additional_price_evidence_sha256": digest(ADDITIONAL_PRICES),
               "recorder_sha256": digest(Path(__file__))}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(encoded)


if __name__ == "__main__":
    main()
