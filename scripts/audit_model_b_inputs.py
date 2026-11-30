"""Measure each extra Model B input on the fixed Step 07 validation cohort."""

import json
import math
import sys
from datetime import datetime, time

import numpy as np
from audit_ipo_validation_slices import LABEL_TIMING, SOURCES, error_delta
from collect_ipo_cohort import KST
from compare_model_a_inputs import fit_predict, summarize
from evaluate_model_a_baseline import (
    DOCS,
    TARGETS,
    baseline_prediction,
    eligible_history,
    kst_timestamp,
    make_samples,
    read_csv,
)
from record_model_b_forward_prediction import REGISTRY, digest, require_frozen_sources

STEP_07 = DOCS / "ipo-step-07-model-ab-error-slices.json"
VARIANTS = {
    "two_inputs": (0, 1),
    "with_retail_competition": (0, 1, 2),
    "with_final_lockup": (0, 1, 3),
    "four_inputs": (0, 1, 2, 3),
}


def fit_variants(past, current, target):
    features = np.array([row["features"] for row in past])
    prediction_features = np.array(current["features"])
    returns = np.array([row["returns"][target] for row in past])
    fallback = baseline_prediction(returns.tolist())["loss_probability"]
    variants = {}
    for name, columns in VARIANTS.items():
        estimated, probability, used_fallback = fit_predict(
            features[:, columns], returns, prediction_features[list(columns)], fallback
        )
        variants[name] = {"return": estimated, "loss_probability": probability, "logistic_fallback": used_fallback}
    return variants


def summarize_variants(rows, reference, candidate):
    paired = []
    for row in rows:
        base, new = (row["predictions"][name] for name in (reference, candidate))
        paired.append({
            "cutoff_kst": row["cutoff_kst"], "training_ipos": row["training_ipos"],
            "actual_return": row["actual_return"], "actual_loss": row["actual_return"] < 0,
            "baseline_return": base["return"], "baseline_loss_probability": base["loss_probability"],
            "candidate_return": new["return"], "candidate_loss_probability": new["loss_probability"],
            "logistic_fallback": new["logistic_fallback"],
        })
    return {**summarize(paired), "improved_count": sum(error_delta(row) < 0 for row in paired)}


def audit_target(rows, cohort, target):
    forecasts = []
    for row in rows:
        previous = row["model_b"]
        current = cohort[row["stock_code"]]
        if current["cutoff"] != kst_timestamp(previous["cutoff_kst"]):
            raise ValueError(f"Model B cutoff differs for {row['stock_code']}")
        past = eligible_history(cohort.values(), current["cutoff"], target, LABEL_TIMING)
        if len(past) != previous["training_ipos"] or current["returns"][target] != row["actual_return"]:
            raise ValueError(f"Model B training count or actual return differs for {row['stock_code']}")
        variants = fit_variants(past, current, target)
        for name, prefix in (("two_inputs", "baseline"), ("four_inputs", "candidate")):
            if any(not math.isclose(variants[name][key], previous[f"{prefix}_{key}"], abs_tol=1e-12, rel_tol=1e-12)
                   for key in ("return", "loss_probability")):
                raise ValueError(f"Original Model B endpoint did not reproduce for {row['stock_code']}")
        forecasts.append({
            "stock_code": row["stock_code"], "name": row["name"], "listing_date": row["listing_date"],
            "cutoff_kst": previous["cutoff_kst"], "training_ipos": len(past),
            "actual_return": row["actual_return"], "predictions": variants,
        })

    comparisons = (
        ("two_inputs", "with_retail_competition"),
        ("two_inputs", "with_final_lockup"),
        ("two_inputs", "four_inputs"),
        ("with_retail_competition", "four_inputs"),
        ("with_final_lockup", "four_inputs"),
    )
    return {"comparisons": {f"{base}__to__{new}": summarize_variants(forecasts, base, new) for base, new in comparisons},
            "rows": forecasts}


def make_b_cohort(samples, matched, held_out):
    verified = {row["stock_code"]: row for row in matched["rows"] if row["status"] == "verified"}
    cohort = {}
    for sample in samples:
        if sample["cutoff"] >= held_out or sample["code"] not in verified:
            continue
        filing = verified[sample["code"]]
        cutoff = datetime.combine(sample["listing"], time.min, KST)
        if cutoff.isoformat() != filing["cutoff_kst"] or kst_timestamp(filing["public_by_kst"]) >= cutoff:
            raise ValueError(f"Model B filing was unavailable at cutoff: {sample['code']}")
        retail = float(filing["retail_summary"]["competition"])
        lockup = float(filing["final_lockup"]["value_pct"])
        if not (math.isfinite(retail) and retail > 0 and 0 <= lockup <= 100):
            raise ValueError(f"Invalid Model B values: {sample['code']}")
        cohort[sample["code"]] = {**sample, "cutoff": cutoff, "features": (*sample["features"], retail, 1 + lockup)}
    return cohort


def main():
    require_frozen_sources(json.loads(REGISTRY.read_bytes()))
    paths = [DOCS / name for name in SOURCES]
    audit, matched, *price_paths = paths
    previous = json.loads(STEP_07.read_bytes())
    digests = {path.name: digest(path) for path in paths}
    if digests != previous["source_sha256"] or previous["label_timing"] != LABEL_TIMING:
        raise ValueError("Step 07 inputs have changed")
    samples = make_samples(json.loads(audit.read_bytes()), [row for path in price_paths for row in read_csv(path)])
    held_out = kst_timestamp(previous["holdout_start_a_cutoff_kst"])
    cohort = make_b_cohort(samples, json.loads(matched.read_bytes()), held_out)
    result = {
        "schema": "model_b_input_ablation_v1", "label_timing": LABEL_TIMING,
        "source_sha256": {**digests, STEP_07.name: digest(STEP_07)},
        "validation_start_a_cutoff_kst": previous["validation_start_a_cutoff_kst"],
        "holdout_start_a_cutoff_kst": previous["holdout_start_a_cutoff_kst"],
        "targets": {target: audit_target(previous["targets"][target]["rows"], cohort, index)
                    for index, target in enumerate(TARGETS)},
    }
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
