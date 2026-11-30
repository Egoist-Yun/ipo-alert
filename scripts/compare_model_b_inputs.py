"""Compare two and four IPO inputs at the same historical prelisting cutoff."""

import argparse
import hashlib
import json
from datetime import datetime, time
from pathlib import Path

import numpy as np

from collect_ipo_cohort import KST
from compare_model_a_inputs import SCENARIOS, fit_predict, summarize
from evaluate_model_a_baseline import (
    DOCS, MIN_HISTORY, TARGETS, baseline_prediction, eligible_history, make_samples, read_csv, split_boundaries,
)


def compare(samples, batch):
    validation_start, holdout_start = split_boundaries(samples)
    verified = {row["stock_code"]: row for row in batch["rows"] if row["status"] == "verified"}
    if len(verified) != sum(row["status"] == "verified" for row in batch["rows"]):
        raise ValueError("Duplicate Model B ticker")
    cohort = []
    for sample in samples:
        source = verified.get(sample["code"])
        if source is None or sample["cutoff"] >= holdout_start:
            continue
        cutoff = datetime.combine(sample["listing"], time.min, KST)
        public_by = datetime.fromisoformat(source["public_by_kst"])
        if cutoff.isoformat() != source["cutoff_kst"] or public_by >= cutoff:
            raise ValueError("Model B input cutoff mismatch")
        retail = float(source["retail_summary"]["competition"])
        lockup = float(source["final_lockup"]["value_pct"])
        if not (np.isfinite(retail) and retail > 0 and 0 <= lockup <= 100):
            raise ValueError("Invalid Model B input")
        cohort.append({**sample, "cutoff": cutoff, "validation": sample["cutoff"] >= validation_start,
                       "b_features": (*sample["features"], retail, 1 + lockup)})
    validation = [row for row in cohort if row["validation"]]
    result = {}
    for scenario in SCENARIOS:
        predictions = {target: [] for target in TARGETS}
        for row in validation:
            for index, target in enumerate(TARGETS):
                history = eligible_history(cohort, row["cutoff"], index, scenario)
                actual = row["returns"][index]
                item = {"stock_code": row["code"], "cutoff_kst": row["cutoff"].isoformat(),
                        "training_ipos": len(history), "actual_return": actual, "actual_loss": actual < 0}
                if len(history) >= MIN_HISTORY:
                    returns = np.array([past["returns"][index] for past in history])
                    baseline = baseline_prediction(returns.tolist())
                    for feature, prefix in (("features", "baseline"), ("b_features", "candidate")):
                        expected, probability, fallback = fit_predict(
                            np.array([past[feature] for past in history]), returns,
                            row[feature], baseline["loss_probability"],
                        )
                        item.update({f"{prefix}_return": expected, f"{prefix}_loss_probability": probability,
                                     f"{prefix}_logistic_fallback": fallback})
                    item["logistic_fallback"] = item["candidate_logistic_fallback"]
                predictions[target].append(item)
        result[scenario] = {"summary": {target: summarize(rows) for target, rows in predictions.items()},
                            "predictions": predictions}
    return {"validation_start_a_cutoff_kst": validation_start.isoformat(),
            "holdout_start_a_cutoff_kst": holdout_start.isoformat(),
            "pre_holdout_verified_count": len(cohort), "validation_count": len(validation), "scenarios": result}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("matched_cohort", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--extra-price-publications", type=Path)
    args = cli.parse_args()
    audit = DOCS / "ipo-step-04-official-batch-audit.json"
    prices = DOCS / "ipo-step-05-price-publications.csv"
    paths = [audit, prices, args.matched_cohort]
    price_evidence = read_csv(prices)
    if args.extra_price_publications:
        paths.append(args.extra_price_publications)
        price_evidence.extend(read_csv(args.extra_price_publications))
    digests = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    batch = json.loads(args.matched_cohort.read_bytes())
    for path in [audit, prices] + ([args.extra_price_publications] if args.extra_price_publications else []):
        if batch["source_sha256"][path.name] != digests[path.name]:
            raise ValueError("Model B batch and comparison source differ")
    samples = make_samples(json.loads(audit.read_bytes()), price_evidence)
    report = {"schema": "model_b_matched_input_comparison_v1", "source_sha256": digests,
              "minimum_history": MIN_HISTORY, "numpy": np.__version__, **compare(samples, batch)}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
