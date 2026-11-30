"""Evaluate locked STEP 06 settings on the final historical IPO cohort."""

import json
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from statistics import mean

import numpy as np
from audit_model_b_inputs import make_b_cohort
from backtest_ipo_exit_timing import SCENARIOS, replay
from evaluate_model_a_baseline import (
    DOCS,
    TARGETS,
    kst_timestamp,
    make_samples,
    read_csv,
)
from export_ipo_forward_records import encode
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from record_model_b_forward_prediction import REGISTRY, digest
from tune_ipo_forward_models import (
    ABLATION,
    EPSILON,
    LABEL_TIMING,
    SOURCES,
    VALIDATION,
    errors,
    examples,
    model,
    predict_all,
    verify_a,
    verify_b,
)

TUNING = DOCS / "ipo-step-06-model-tuning.json"
TUNING_SHA256 = "1971f0e562ff278540b445076427d56b2ac9de5f15721ded1ce105c82186cfc8"
GROUPS = {"model_a": 2, "model_b_two_inputs": 2, "model_b_four_inputs": 4}
EXIT_RULES = tuple(f"{key}_{version}" for key in GROUPS for version in ("fixed", "candidate"))


def locked_inputs():
    verify_a(json.loads(DEFAULT_REGISTRY.read_bytes()))
    verify_b(json.loads(REGISTRY.read_bytes()))
    if digest(TUNING) != TUNING_SHA256:
        raise ValueError("The selected STEP 06 artifact has changed")
    tuning = json.loads(TUNING.read_bytes())
    dependencies = [*(DOCS / name for name in SOURCES), VALIDATION, ABLATION,
                    Path(__file__).with_name("tune_ipo_forward_models.py"), Path(model.__file__)]
    if (tuning["label_timing"] != LABEL_TIMING or tuning["numpy"] != np.__version__
            or tuning["source_sha256"] != {path.name: digest(path) for path in dependencies}):
        raise ValueError("The holdout runtime or data differs from STEP 06")
    audit, matched, *prices = dependencies[:len(SOURCES)]
    batch = json.loads(audit.read_bytes())
    samples = make_samples(batch, [row for path in prices for row in read_csv(path)])
    end = kst_timestamp(tuning["holdout_start_exclusive_kst"])
    start = kst_timestamp(tuning["validation_start_kst"])
    train = [row for row in samples if row["cutoff"] < end]
    holdout = [row for row in samples if row["cutoff"] >= end]
    validation_codes = {row["code"] for row in train if row["cutoff"] >= start}
    if len(train) != 117 or len(holdout) != 21 or holdout[0]["cutoff"] != end:
        raise ValueError("The final historical cohort differs from the frozen split")
    for groups in tuning["targets"].values():
        if any(set(group["validation_stock_codes"]) != validation_codes for group in groups.values()):
            raise ValueError("The tuning cohorts differ from the frozen split")
    filings = json.loads(matched.read_bytes())
    b_train = make_b_cohort(train, filings, end)
    b_holdout = make_b_cohort(holdout, filings, max(row["cutoff"] for row in holdout) + timedelta(days=1))
    if b_holdout.keys() != {row["code"] for row in holdout}:
        raise ValueError("Model B did not match the Model A holdout")
    cohorts = {"model_a": (holdout, train)}
    b = ([b_holdout[row["code"]] for row in holdout], list(b_train.values()))
    cohorts.update({key: b for key in GROUPS if key != "model_a"})
    return tuning, batch, holdout, cohorts


def metric_summary(data, metric, predictions, naive, fixed, chosen_alpha, default_alpha):
    fixed_error = errors(data, fixed, metric)
    chosen_error = errors(data, predictions, metric)
    delta = [chosen - original for chosen, original in zip(chosen_error, fixed_error, strict=True)]
    cutoffs = {row["cutoff_kst"] for row in data}
    leave_one = [mean(value for row, value in zip(data, delta, strict=True) if row["cutoff_kst"] != cutoff)
                 for cutoff in cutoffs]
    naive_error, actual_delta = mean(errors(data, naive, metric)), mean(delta)
    candidate_error = mean(chosen_error)
    passes = actual_delta < -EPSILON and candidate_error < naive_error - EPSILON and max(leave_one) <= EPSILON
    return {"baseline": naive_error, "fixed": mean(fixed_error), "candidate": candidate_error,
            "delta_vs_fixed": actual_delta, "leave_one_cutoff_delta_bounds": [min(leave_one), max(leave_one)],
            "lower_than_both_and_stable": passes, "alpha_changed": chosen_alpha != default_alpha}


def compare(data, settings):
    fixed_ridge, fixed_logistic = model.config.RIDGE_ALPHA, model.config.LOGIT_ALPHA
    chosen_ridge = settings["mae"]["selected_alpha"]
    chosen_logistic = settings["brier"]["selected_alpha"]
    fixed = predict_all(data, fixed_ridge, fixed_logistic)
    candidate = predict_all(data, chosen_ridge, chosen_logistic)
    result = {
        "n": len(data), "loss_cases": sum(row["target"] < 0 for row in data),
        "chosen_alphas": {"ridge": chosen_ridge, "logistic": chosen_logistic},
        "training_ipos_range": [min(row["n"] for row in data), max(row["n"] for row in data)],
        "rows": [{"stock_code": row["stock_code"], "cutoff_kst": row["cutoff_kst"], "actual_return": row["target"],
                  "training_ipos": row["n"], "baseline_return": row["baseline"]["median_return"],
                  "baseline_loss_probability": row["baseline"]["loss_probability"],
                  "fixed_return": original[0], "candidate_return": chosen[0],
                  "fixed_loss_probability": original[1], "candidate_loss_probability": chosen[1]}
                 for row, original, chosen in zip(data, fixed, candidate, strict=True)],
    }
    for metric, field, index, chosen, default in (
        ("mae", "median_return", 0, chosen_ridge, fixed_ridge),
        ("brier", "loss_probability", 1, chosen_logistic, fixed_logistic),
    ):
        result[metric] = metric_summary(
            data, metric, [entry[index] for entry in candidate], [row["baseline"][field] for row in data],
            [entry[index] for entry in fixed], chosen, default,
        )
    return result


def exit_cases(batch, holdout, forecasts):
    market = {row["stock_code"]: row for row in batch["rows"]}
    signal = {key: {row["stock_code"]: row for row in result["rows"]} for key, result in forecasts.items()}
    cases = []
    for row in holdout:
        code = row["code"]
        source = market[code]
        quote = source["krx_quote"]
        offer = Decimal(source["matched_source_values"]["offer_price"]["value"])
        opening, closing = quote["open_krw"], quote["close_krw"]
        if int(offer) != offer or float(Decimal(closing) / opening - 1) != row["returns"][1]:
            raise ValueError(f"Holdout prices do not match the return label for {code}")
        values = {f"{key}_{version}": variants[code][f"{version}_return"]
                  for key, variants in signal.items() for version in ("fixed", "candidate")}
        cases.append({"stock_code": code, "offer_krw": int(offer), "open_krw": opening,
                      "close_krw": closing, "forecasts": values})
    return cases


def evaluate():
    tuning, batch, holdout, cohorts = locked_inputs()
    targets = {
        target: {key: compare(examples(evaluation, train, index, GROUPS[key]), tuning["targets"][target][key])
                 for key, (evaluation, train) in cohorts.items()}
        for index, target in enumerate(TARGETS)
    }
    cases = exit_cases(batch, holdout, targets["target_02"])
    return {
        "schema": "ipo_historical_holdout_v1", "tuning_sha256": TUNING_SHA256,
        "source_sha256": {**tuning["source_sha256"], Path(__file__).name: digest(Path(__file__)),
                          "backtest_ipo_exit_timing.py": digest(Path(__file__).with_name("backtest_ipo_exit_timing.py"))},
        "label_timing": LABEL_TIMING, "training_excludes_all_holdout_ipos": True,
        "holdout_first_cutoff_kst": holdout[0]["cutoff"].isoformat(),
        "holdout_last_cutoff_kst": holdout[-1]["cutoff"].isoformat(),
        "stock_codes": [row["code"] for row in holdout],
        "targets": targets,
        "exit_execution_assumption": "observed_open_and_close_with_hypothetical_sell_side_costs",
        "sell_cost_scenarios": {name: replay(cases, *costs, forecast_rules=EXIT_RULES) for name, costs in SCENARIOS.items()},
    }


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(evaluate()))
