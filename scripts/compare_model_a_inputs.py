"""Compare two pre-subscription inputs against the frozen validation baseline."""

import hashlib
import json
import sys
from statistics import mean

import numpy as np

from audit_ipo_cohort import ROOT
from evaluate_model_a_baseline import (
    DOCS, MIN_HISTORY, TARGETS, baseline_prediction, eligible_history,
    make_samples, read_csv, split_boundaries,
)

sys.path.insert(0, str(ROOT))
from ipo import config

SCENARIOS = ("documented_publication", "feed_schedule_18_10", "feed_plus_3_calendar_days")


def fit_predict(features, returns, prediction_features, baseline_probability):
    logged = np.log(features)
    center = logged.mean(axis=0)
    spread = logged.std(axis=0)
    spread[spread == 0] = 1
    train = (logged - center) / spread
    predict = (np.log(prediction_features) - center) / spread
    outcomes = np.log1p(returns)
    outcome_mean = outcomes.mean()
    weights = np.linalg.solve(train.T @ train + config.RIDGE_ALPHA * np.eye(train.shape[1]),
                              train.T @ (outcomes - outcome_mean))
    predicted_return = float(np.expm1(outcome_mean + predict @ weights))
    losses = (returns < 0).astype(float)
    if losses.min() == losses.max():
        return predicted_return, baseline_probability, True

    design = np.column_stack((np.ones(len(train)), train))
    penalty = np.diag([0.0] + [config.LOGIT_ALPHA] * train.shape[1])
    coefficients = np.zeros(design.shape[1])
    for _ in range(30):
        probability = 1 / (1 + np.exp(-np.clip(design @ coefficients, -30, 30)))
        gradient = design.T @ (probability - losses) + penalty @ coefficients
        hessian = (design.T * (probability * (1 - probability) + 1e-6)) @ design + penalty
        update = np.linalg.solve(hessian, gradient)
        coefficients -= update
        if np.max(np.abs(update)) < 1e-7:
            break
    else:
        raise ValueError("Regularized logistic regression did not converge")
    score = np.clip(coefficients[0] + predict @ coefficients[1:], -30, 30)
    probability = float(np.clip(1 / (1 + np.exp(-score)), config.PROB_CLIP, 1 - config.PROB_CLIP))
    return predicted_return, probability, False


def summarize(rows):
    scored = [row for row in rows if "candidate_return" in row]
    eligibility = {"validation_ipos": len(rows), "paired_scores": len(scored),
                   "max_training_ipos": max((r["training_ipos"] for r in rows), default=0)}
    if not scored:
        return {**eligibility, "metrics": None}
    days = sorted({r["cutoff_kst"] for r in scored})
    metrics = {}
    for name, label, field, power in (("mae", "actual_return", "return", 1),
                                       ("brier", "actual_loss", "loss_probability", 2)):
        base = [abs(r[label] - r[f"baseline_{field}"]) ** power for r in scored]
        candidate = [abs(r[label] - r[f"candidate_{field}"]) ** power for r in scored]
        paired = [new - old for new, old in zip(candidate, base)]
        leave_one = [mean(d for r, d in zip(scored, paired) if r["cutoff_kst"] != day)
                     for day in days] if len(days) > 1 else []
        metrics[name] = {
            "baseline": mean(base), "candidate": mean(candidate), "candidate_minus_baseline": mean(paired),
            "leave_one_cutoff_delta_bounds": [min(leave_one), max(leave_one)] if leave_one else None,
        }
    return {**eligibility, "scored_losses": sum(r["actual_loss"] for r in scored),
            "logistic_fallbacks": sum(r["logistic_fallback"] for r in scored), "metrics": metrics}


def compare(samples):
    validation_start, validation_end = split_boundaries(samples)
    earlier = [row for row in samples if row["cutoff"] < validation_end]
    validation = [row for row in earlier if row["cutoff"] >= validation_start]
    report = {}
    for scenario in SCENARIOS:
        predictions = {target: [] for target in TARGETS}
        for row in validation:
            for index, target in enumerate(TARGETS):
                past = eligible_history(earlier, row["cutoff"], index, scenario)
                item = {"stock_code": row["code"], "cutoff_kst": row["cutoff"].isoformat(),
                        "training_ipos": len(past)}
                if len(past) >= MIN_HISTORY:
                    returns = np.array([item["returns"][index] for item in past])
                    baseline = baseline_prediction(returns.tolist())
                    expected_return, probability, fallback = fit_predict(
                        np.array([item["features"] for item in past]), returns, row["features"],
                        baseline["loss_probability"],
                    )
                    item.update(actual_return=row["returns"][index], actual_loss=row["returns"][index] < 0,
                                baseline_return=baseline["median_return"], candidate_return=expected_return,
                                baseline_loss_probability=baseline["loss_probability"],
                                candidate_loss_probability=probability, logistic_fallback=fallback)
                predictions[target].append(item)
        report[scenario] = {"metrics": {k: summarize(v) for k, v in predictions.items()},
                            "predictions": predictions}
    return {"validation_start_kst": validation_start.isoformat(),
            "validation_end_exclusive_kst": validation_end.isoformat(), "scenarios": report}


def main():
    paths = [DOCS / name for name in ("ipo-step-04-official-batch-audit.json", "ipo-step-05-price-publications.csv")]
    samples = make_samples(json.loads(paths[0].read_bytes()), read_csv(paths[1]))
    report = {
        "schema": "model_a_input_comparison_v1", "sample_count": len(samples),
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        "settings": {"numpy": np.__version__, "minimum_history": MIN_HISTORY, "ridge_alpha": config.RIDGE_ALPHA,
                     "logistic_alpha": config.LOGIT_ALPHA, "probability_clip": config.PROB_CLIP},
        **compare(samples),
    }
    sys.stdout.buffer.write((json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
