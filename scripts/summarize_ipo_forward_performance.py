"""Summarize scored IPO forecasts without modifying the source snapshot."""

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from export_ipo_forward_records import DOCS, encode

MODEL_B_REVIEW_MIN_IPOS = 20


def metric(values):
    return {"n": len(values), "mean": mean(values) if values else None}


def optional_number(value):
    if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
        raise ValueError("Expected a finite number or null")
    return value


def number(value):
    if value is None:
        raise ValueError("Expected a finite number")
    return optional_number(value)


def group_summary(model, entries):
    variants = {}
    stock_codes = set()
    paired_errors = []
    paired_brier = []
    paired_losses = 0
    exit_costs = defaultdict(lambda: {"basic": [], "guarded": [], "effects": []})
    exit_decision_changes = 0
    scored = 0
    for record, forecasts in entries:
        for variant in forecasts:
            variants.setdefault(variant, {"errors": [], "brier": []})
        if record["status"] == "awaiting_result":
            continue
        if record["stock_code"] in stock_codes:
            raise ValueError(f"Multiple scores for {record['stock_code']} in the same evaluation group")
        stock_codes.add(record["stock_code"])
        scored += 1
        sample_errors = {}
        sample_brier = {}
        for variant, (prediction, actual) in forecasts.items():
            if actual is None:
                continue
            if (expected := optional_number(prediction["predicted_return"])) is not None:
                sample_errors[variant] = abs(expected - actual)
                variants[variant]["errors"].append(sample_errors[variant])
            if (probability := optional_number(prediction["loss_probability"])) is not None:
                if not 0 <= probability <= 1:
                    raise ValueError("Loss probability is outside [0, 1]")
                sample_brier[variant] = (probability - (actual < 0)) ** 2
                variants[variant]["brier"].append(sample_brier[variant])
        if model == "model_b" and {"two_inputs", "four_inputs"} <= sample_errors.keys():
            paired_errors.append(sample_errors["four_inputs"] - sample_errors["two_inputs"])
            paired_losses += int(forecasts["two_inputs"][1] < 0)
            if {"two_inputs", "four_inputs"} <= sample_brier.keys():
                paired_brier.append(sample_brier["four_inputs"] - sample_brier["two_inputs"])
        if model == "exit_shadow":
            evaluation = record["evaluation"]
            changed = evaluation["decision_changed"]
            if type(changed) is not bool:
                raise TypeError("Expected a boolean for decision_changed")
            exit_decision_changes += int(changed)
            for bps, result in evaluation["hypothetical_equal_sell_cost_bps"].items():
                outcomes = exit_costs[bps]
                returns = result["returns_from_offer_price"]
                outcomes["basic"].append(number(returns["unguarded"]))
                outcomes["guarded"].append(number(returns["range_guarded"]))
                effect = optional_number(result["range_guard_effect"])
                if changed != (effect is not None):
                    raise ValueError("Rule effect and changed decision do not agree")
                if changed:
                    outcomes["effects"].append(effect)
    summary = {
        "awaiting_result": len(entries) - scored,
        "scored": scored,
        "variants": {
            name: {"mae": metric(samples["errors"]), "brier": metric(samples["brier"])}
            for name, samples in sorted(variants.items())
        },
    }
    if model == "model_b":
        summary["paired_review"] = {
            "four_minus_two_mae": metric(paired_errors),
            "four_minus_two_brier": metric(paired_brier),
            "loss_cases": paired_losses,
            "min_ipos": MODEL_B_REVIEW_MIN_IPOS,
            "sample_threshold_met": len(paired_errors) >= MODEL_B_REVIEW_MIN_IPOS,
        }
    if model == "exit_shadow":
        summary["exit_rules"] = {
            "decision_changes": exit_decision_changes,
            "by_sell_cost_bps": {
                bps: {
                    "unguarded_return_from_offer": metric(samples["basic"]),
                    "range_guarded_return_from_offer": metric(samples["guarded"]),
                    "range_guard_effect": metric(samples["effects"]),
                }
                for bps, samples in sorted(exit_costs.items(), key=lambda item: int(item[0]))
            },
        }
    return summary


def summarize(snapshot, source_sha256):
    if snapshot["schema"] != "ipo_forward_records_v1":
        raise ValueError("Unsupported forward record schema")
    counts = {"awaiting_result": 0, "scored": 0}
    groups = defaultdict(list)
    for record in snapshot["records"]:
        status = record["status"]
        counts[status] += 1
        actuals = record["outcome"]["actual_returns"] if status == "scored" else {}
        forecasts = defaultdict(dict)
        for prediction in record["forecasts"]:
            target = prediction["target"]
            variants = forecasts[target, prediction["scenario"]]
            variant = prediction["variant"]
            if variant in variants:
                raise ValueError(f"Duplicate forecast variant {variant}")
            variants[variant] = (prediction, optional_number(actuals.get(target)))
        for (target, scenario), variants in forecasts.items():
            groups[record["model"], target, scenario].append((record, variants))
    if counts != snapshot["counts"]:
        raise ValueError("Forward record counts differ from the snapshot")
    return {
        "schema": "ipo_forward_performance_v1",
        "source_sha256": source_sha256,
        "counts": counts,
        "groups": [
            {"model": model, "target": target, "scenario": scenario, **group_summary(model, entries)}
            for (model, target, scenario), entries in sorted(groups.items())
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", nargs="?", type=Path, default=DOCS / "ipo-forward-records.json")
    args = parser.parse_args()
    try:
        raw = args.snapshot.read_bytes()
        summary = encode(summarize(json.loads(raw), hashlib.sha256(raw).hexdigest()))
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Cannot summarize forward performance: {error}\n")
    sys.stdout.buffer.write(summary)


if __name__ == "__main__":
    main()
