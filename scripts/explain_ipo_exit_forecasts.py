"""Compute exact interventional SHAP values for the IPO exit return forecasts."""

import json
import math
import sys
from statistics import mean

import numpy as np
from audit_ipo_validation_slices import LABEL_TIMING, SOURCES
from audit_model_b_inputs import VARIANTS, make_b_cohort
from compare_model_a_inputs import config
from evaluate_model_a_baseline import (
    DOCS,
    TARGETS,
    eligible_history,
    kst_timestamp,
    make_samples,
    read_csv,
)
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from record_model_a_forward_prediction import require_frozen_sources as verify_a
from record_model_b_forward_prediction import REGISTRY, digest
from record_model_b_forward_prediction import require_frozen_sources as verify_b

BACKTEST = DOCS / "ipo-step-07-exit-timing-backtest.json"
TARGET = "target_02"
INPUTS = ("offer_price_krw", "institutional_competition", "retail_competition", "final_lockup_pct")
RULES = {
    "model_a": (0, 1),
    "model_b_two_inputs": VARIANTS["two_inputs"],
    "model_b_retail": VARIANTS["with_retail_competition"],
    "model_b_final_lockup": VARIANTS["with_final_lockup"],
    "model_b_four_inputs": VARIANTS["four_inputs"],
}


def exact_values(function, background, current):
    num_features = len(current)
    coalitions = {}
    for mask in range(1 << num_features):
        columns = [index for index in range(num_features) if mask & (1 << index)]
        masked = background.copy()
        masked[:, columns] = current[columns]
        coalitions[mask] = float(function(masked).mean())
    effects = []
    for index in range(num_features):
        bit = 1 << index
        effects.append(math.fsum(
            (coalitions[mask | bit] - value) / (num_features * math.comb(num_features - 1, mask.bit_count()))
            for mask, value in coalitions.items() if not mask & bit
        ))
    return coalitions[0], coalitions[(1 << num_features) - 1], effects


def explain(past, current, columns, target, recorded):
    raw_training = np.array([row["features"] for row in past])[:, columns]
    raw_inputs = np.array(current["features"])[list(columns)]
    training = np.log(raw_training)
    inputs = np.log(raw_inputs)
    center = training.mean(axis=0)
    spread = training.std(axis=0)
    spread[spread == 0] = 1
    background = (training - center) / spread
    observation = (inputs - center) / spread
    outcomes = np.log1p([row["returns"][target] for row in past])
    intercept = outcomes.mean()
    weights = np.linalg.solve(background.T @ background + config.RIDGE_ALPHA * np.eye(len(columns)),
                              background.T @ (outcomes - intercept))
    base, fitted, effects = exact_values(lambda x: np.expm1(intercept + x @ weights), background, observation)
    if not (math.isclose(fitted, recorded, rel_tol=1e-12, abs_tol=1e-12)
            and math.isclose(base + math.fsum(effects), recorded, rel_tol=1e-12, abs_tol=1e-12)):
        raise ValueError(f"SHAP values did not reproduce recorded forecast: {current['code']}")
    values = {INPUTS[column]: current["features"][column] - int(column == 3) for column in columns}
    return {
        "base_expected_return": base, "forecast_return": recorded, "training_ipos": len(past), "inputs": values,
        "shap": {INPUTS[column]: effect for column, effect in zip(columns, effects, strict=True)},
        "training_input_range": {
            INPUTS[column]: [float(raw_training[:, index].min()) - int(column == 3),
                             float(raw_training[:, index].max()) - int(column == 3)]
            for index, column in enumerate(columns)
        },
        "training_same_input_counts": {INPUTS[column]: int(np.count_nonzero(raw_training[:, index] == raw_inputs[index]))
                                       for index, column in enumerate(columns)},
    }


def main():
    verify_a(json.loads(DEFAULT_REGISTRY.read_bytes()))
    verify_b(json.loads(REGISTRY.read_bytes()))
    paths = [DOCS / name for name in SOURCES]
    audit, matched, *price_paths = paths
    reports = json.loads(BACKTEST.read_bytes())
    if any(digest(DOCS / name) != value for name, value in reports["source_sha256"].items()):
        raise ValueError("Historical backtest sources changed")
    samples = make_samples(json.loads(audit.read_bytes()), [row for path in price_paths for row in read_csv(path)])
    end = kst_timestamp(reports["holdout_start_a_cutoff_kst"])
    a = {row["code"]: row for row in samples if row["cutoff"] < end}
    b = make_b_cohort(samples, json.loads(matched.read_bytes()), end)
    target = TARGETS.index(TARGET)
    rows = []
    for case in reports["cases"]:
        code = case["stock_code"]
        explanations = {}
        for rule, columns in RULES.items():
            cohort = a if rule == "model_a" else b
            current = cohort[code]
            cutoff_key = "model_a_cutoff_kst" if rule == "model_a" else "model_b_cutoff_kst"
            if current["cutoff"] != kst_timestamp(case[cutoff_key]):
                raise ValueError(f"Historical cutoff differs: {code}")
            past = eligible_history(cohort.values(), current["cutoff"], target, LABEL_TIMING)
            explanations[rule] = explain(past, current, columns, target, case["forecasts"][rule])
        rows.append({"stock_code": code, "name": case["name"], "models": explanations})
    summary = {}
    for rule in RULES:
        detail = [row["models"][rule] for row in rows]
        summary[rule] = {
            "positive_forecasts": sum(row["forecast_return"] > 0 for row in detail),
            "base_return_range": [min(row["base_expected_return"] for row in detail),
                                  max(row["base_expected_return"] for row in detail)],
            "mean_absolute_shap": {key: mean(abs(row["shap"][key]) for row in detail) for key in detail[0]["shap"]},
        }
    result = {
        "schema": "ipo_exit_forecast_shap_v1", "target": TARGET, "label_timing": LABEL_TIMING,
        "method": "exact_interventional_shap_with_point_in_time_training_background",
        "source_sha256": {path.name: digest(path) for path in (*paths, BACKTEST)},
        "sample_count": len(rows), "summary": summary, "rows": rows,
    }
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
