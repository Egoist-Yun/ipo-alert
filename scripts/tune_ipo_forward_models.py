"""Tune existing IPO regressions on the historical validation period."""

import json
import math
import sys
from pathlib import Path
from statistics import mean
from unittest.mock import patch

import compare_model_a_inputs as model
import numpy as np
from audit_ipo_validation_slices import LABEL_TIMING, SOURCES, verify_a, verify_b
from audit_model_b_inputs import make_b_cohort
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
from export_ipo_forward_records import encode
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from record_model_b_forward_prediction import REGISTRY, digest

VALIDATION = DOCS / "ipo-step-07-model-ab-error-slices.json"
ABLATION = DOCS / "ipo-step-07-model-b-input-ablation.json"
MULTIPLIERS = (0.25, 1, 4, 16)
MINORITY_MIN = 3
EPSILON = 1e-12


def validation_inputs(report):
    start = kst_timestamp(report["validation_start_a_cutoff_kst"])
    end = kst_timestamp(report["holdout_start_a_cutoff_kst"])
    paths = [DOCS / name for name in SOURCES]
    if {path.name: digest(path) for path in paths} != report["source_sha256"]:
        raise ValueError("Historical data differs from the frozen validation report")
    audit, matched, *prices = paths
    batch = json.loads(audit.read_bytes())
    rows = [row for row in batch["rows"] if row["cutoff_kst"] and kst_timestamp(row["cutoff_kst"]) < end]
    codes = {row["stock_code"] for row in rows}
    samples = make_samples({"rows": rows}, [row for path in prices for row in read_csv(path) if row["stock_code"] in codes])
    return start, end, samples, make_b_cohort(samples, json.loads(matched.read_bytes()), end)


def examples(validation, cohort, target, width):
    data = []
    for current in validation:
        date = current["cutoff"]
        past = eligible_history(cohort, date, target, LABEL_TIMING)
        if len(past) < MIN_HISTORY:
            raise ValueError(f"Insufficient historically available outcomes for {current['code']}")
        returns = np.array([row["returns"][target] for row in past])
        baseline = baseline_prediction(returns.tolist())
        data.append({
            "stock_code": current["code"], "cutoff_kst": date.isoformat(), "n": len(past),
            "target": current["returns"][target], "history_returns": returns,
            "history_features": np.array([row["features"][:width] for row in past]),
            "features": current["features"][:width], "baseline": baseline,
        })
    return data


def predict_all(data, ridge, logistic):
    # This offline experiment varies settings in process without changing the frozen source files.
    with patch.multiple(model.config, RIDGE_ALPHA=ridge, LOGIT_ALPHA=logistic):
        return [model.fit_predict(
            row["history_features"], row["history_returns"], row["features"], row["baseline"]["loss_probability"]
        ) for row in data]


def choose(data, metric, settings, predictions, fixed_alpha, fixed, naive):
    cutoffs = sorted({row["cutoff_kst"] for row in data})
    losses = sum(row["target"] < 0 for row in data)
    support = metric == "mae" or min(losses, len(data) - losses) >= MINORITY_MIN
    comparisons = []
    for value, errors in zip(settings, predictions, strict=True):
        deltas = [new - old for new, old in zip(errors, fixed, strict=True)]
        leave_one = [mean(delta for row, delta in zip(data, deltas, strict=True) if row["cutoff_kst"] != cutoff)
                     for cutoff in cutoffs]
        comparisons.append({"alpha": value, "score": mean(errors), "delta_vs_fixed": mean(deltas),
                            "leave_one_cutoff_delta_bounds": [min(leave_one), max(leave_one)]})
    eligible = [row for row in comparisons if support and row["delta_vs_fixed"] < -EPSILON
                and row["score"] < mean(naive) - EPSILON and row["leave_one_cutoff_delta_bounds"][1] <= EPSILON]
    best = min(eligible, key=lambda row: (row["score"], row["alpha"])) if eligible else None
    return {
        "naive_score": mean(naive), "fixed_score": mean(fixed),
        "selected_alpha": best["alpha"] if best else fixed_alpha,
        "selected_score": best["score"] if best else mean(fixed),
        "selection": "candidate" if best else ("keep_fixed" if support else "keep_fixed_low_class_support"),
        "grid": comparisons,
    }


def errors(data, values, metric):
    if metric == "mae":
        return [abs(row["target"] - value) for row, value in zip(data, values, strict=True)]
    return [(value - (row["target"] < 0)) ** 2 for row, value in zip(data, values, strict=True)]


def tune(data, source, variant):
    if len({row["cutoff_kst"] for row in data}) < 2:
        raise ValueError("The validation period must span at least two cutoff groups")
    ridge, logistic = model.config.RIDGE_ALPHA, model.config.LOGIT_ALPHA
    fixed = predict_all(data, ridge, logistic)
    for row, prediction in zip(data, fixed, strict=True):
        saved, code = source[row["stock_code"]], row["stock_code"]
        expected = saved["predictions"][variant] if variant else {
            "return": saved["candidate_return"], "loss_probability": saved["candidate_loss_probability"]
        }
        if (row["n"] != saved["training_ipos"] or row["target"] != saved["actual_return"]
                or row["cutoff_kst"] != saved["cutoff_kst"]
                or not all(math.isclose(new, expected[key], rel_tol=EPSILON, abs_tol=EPSILON)
                           for new, key in zip(prediction[:2], ("return", "loss_probability"), strict=True))):
            raise ValueError(f"Frozen comparison did not reproduce for {code}")
    result = {"validation_ipos": len(data), "loss_cases": sum(row["target"] < 0 for row in data),
              "validation_stock_codes": [row["stock_code"] for row in data]}
    for metric, base, parameter, index in (("mae", "median_return", ridge, 0),
                                           ("brier", "loss_probability", logistic, 1)):
        grid = [parameter * value for value in MULTIPLIERS]
        fixed_errors = errors(data, [entry[index] for entry in fixed], metric)
        naive_errors = errors(data, [row["baseline"][base] for row in data], metric)
        candidates = []
        for alpha in grid:
            forecasts = fixed if alpha == parameter else predict_all(
                data, alpha if index == 0 else ridge, alpha if index == 1 else logistic
            )
            candidates.append(errors(data, [forecast[index] for forecast in forecasts], metric))
        result[metric] = choose(data, metric, grid, candidates, parameter, fixed_errors, naive_errors)
    return result


def experiment():
    verify_a(json.loads(DEFAULT_REGISTRY.read_bytes()))
    verify_b(json.loads(REGISTRY.read_bytes()))
    reference = json.loads(VALIDATION.read_bytes())
    b_reference = json.loads(ABLATION.read_bytes())
    if b_reference["source_sha256"][VALIDATION.name] != digest(VALIDATION):
        raise ValueError("Model B reference does not match the validation artifact")
    start, end, samples, model_b = validation_inputs(reference)
    validation = [row for row in samples if row["cutoff"] >= start]
    b_validation = [model_b[row["code"]] for row in validation]
    groups = {}
    for index, target in enumerate(TARGETS):
        a = {row["stock_code"]: row["model_a"] for row in reference["targets"][target]["rows"]}
        b = {row["stock_code"]: row for row in b_reference["targets"][target]["rows"]}
        codes = {row["code"] for row in validation}
        if a.keys() != codes or b.keys() != codes:
            raise ValueError("Validation codes differ from the fixed cohort")
        groups[target] = {
            "model_a": tune(examples(validation, samples, index, 2), a, None),
            **{f"model_b_{variant}": tune(examples(b_validation, model_b.values(), index, width), b, variant)
               for variant, width in (("two_inputs", 2), ("four_inputs", 4))},
        }
    return {
        "schema": "ipo_historical_model_tuning_v1", "label_timing": LABEL_TIMING, "numpy": np.__version__,
        "validation_start_kst": start.isoformat(), "holdout_start_exclusive_kst": end.isoformat(),
        "source_sha256": {**reference["source_sha256"], VALIDATION.name: digest(VALIDATION), ABLATION.name: digest(ABLATION),
                          **{path.name: digest(path) for path in (Path(__file__), Path(model.__file__))}},
        "policy": {"alpha_multipliers": MULTIPLIERS, "min_validation_minority_for_brier": MINORITY_MIN,
                   "requires_lower_error_than_fixed_and_naive": True, "requires_no_leave_one_cutoff_regression": True},
        "targets": groups,
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(experiment()))
