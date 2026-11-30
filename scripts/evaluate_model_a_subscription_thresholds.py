"""Sweep Model A skip thresholds and replay a historically selectable threshold."""

import json
import sys
from pathlib import Path

from evaluate_ipo_holdout import locked_inputs
from evaluate_model_a_subscription_risk import (
    ALLOCATION_KRW, DOCS, MIN_HISTORY, TIMING, digest, eligible_history, encode, evaluate, kst_timestamp, replay,
    summarize,
)

THRESHOLDS_PCT = (None, *range(5, 100, 5))


def at_threshold(rows, threshold_pct):
    adjusted = []
    for row in rows:
        skip = {"all_subscribe": False}
        for name, forecast in row["predictions"].items():
            skip[name] = threshold_pct is not None and forecast["loss_probability"] >= threshold_pct / 100
        adjusted.append({**row, "skip": skip})
    return summarize(adjusted)


def sweep(rows):
    table = []
    for threshold_pct in THRESHOLDS_PCT:
        metrics = at_threshold(rows, threshold_pct)
        table.append({"threshold_pct": threshold_pct, "rules": metrics["rules"]})
    return {"count": len(rows), "losses": sum(row["actual_loss"] for row in rows), "thresholds": table}


def choose(table, rule):
    return max(table, key=lambda entry: (entry["rules"][rule]["delta_vs_all_krw"],
                                         entry["threshold_pct"] if entry["threshold_pct"] is not None else 101))


def best_whole_percent(rows):
    table = [(threshold, at_threshold(rows, threshold)["rules"]["model_a"])
             for threshold in (None, *range(1, 101))]
    best_delta = max(metrics["delta_vs_all_krw"] for _, metrics in table)
    return {"thresholds_pct": [threshold for threshold, metrics in table if metrics["delta_vs_all_krw"] == best_delta],
            "delta_vs_all_krw": best_delta}


def experiment():
    results_path = DOCS / "ipo-step-07-model-a-subscription-risk.json"
    raw = results_path.read_bytes()
    if raw != encode(evaluate()):
        raise ValueError("The fixed-threshold backtest did not reproduce")
    original = json.loads(raw)
    _, batch, holdout, cohorts = locked_inputs()
    training = cohorts["model_a"][1]
    sources = {row["stock_code"]: row for row in batch["rows"]}
    freeze = holdout[0]["cutoff"]
    calibration = [
        {**replay(row, sources[row["code"]], training), "label_public_by_kst": row["public"][0].isoformat()}
        for row in training
        if row["public"][0] is not None and row["public"][0] <= freeze
        and len(eligible_history(training, row["cutoff"], 0, TIMING)) >= MIN_HISTORY
    ]
    grouped = {name: cohort["rows"] for name, cohort in original["cohorts"].items()}
    additional_later = [row for row in grouped["additional_model_a_cases"] if kst_timestamp(row["cutoff_kst"]) >= freeze]
    combined = [row for group in grouped.values() for row in group]
    calibration_sweep = sweep(calibration)
    selected = {rule: choose(calibration_sweep["thresholds"], rule)["threshold_pct"]
                for rule in ("model_a", "historical_frequency")}
    evaluated = {}
    for name, rows in (("reused_final_holdout", grouped["reused_final_holdout"]),
                       ("additional_cases_at_or_after_freeze", additional_later)):
        evaluated[name] = {"count": len(rows), "losses": sum(row["actual_loss"] for row in rows),
                           "rules": {rule: at_threshold(rows, cutoff)["rules"][rule]
                                     for rule, cutoff in {"all_subscribe": None, **selected}.items()}}

    return {"schema": "model_a_subscription_threshold_sweep_v1", "target": original["target"],
            "allocation_krw": ALLOCATION_KRW, "threshold_pct": THRESHOLDS_PCT,
            "selection_objective": "maximum_same_allocation_profit_then_higher_threshold_then_all_subscribe",
            "freeze_cutoff_kst": freeze.isoformat(), "source_sha256": {results_path.name: digest(results_path),
                                                                        Path(__file__).name: digest(Path(__file__))},
            "calibration": {**calibration_sweep, "selected_thresholds_pct": selected,
                            "rows": [{key: row[key] for key in ("stock_code", "cutoff_kst", "label_public_by_kst",
                                                                "actual_return", "actual_loss", "predictions")}
                                     for row in calibration]},
            "chronological_check": evaluated,
            "exploratory": {**{name: sweep(rows) for name, rows in grouped.items()},
                            "combined": {**sweep(combined), "best_whole_percent": best_whole_percent(combined)}}}


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(experiment()))
