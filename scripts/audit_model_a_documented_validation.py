"""Re-evaluate Model A with expanded documented price availability."""

import argparse
import json
import sys
from pathlib import Path
from statistics import median

from compare_model_a_inputs import compare, summarize
from evaluate_model_a_baseline import (
    DOCS,
    TARGETS,
    eligible_history,
    kst_timestamp,
    make_samples,
    read_csv,
)
from record_model_a_forward_prediction import (
    DEFAULT_REGISTRY,
    digest,
    require_frozen_sources,
)


def diagnostics(rows, metadata):
    for row in rows:
        if "candidate_return" not in row:
            continue
        info = metadata[row["stock_code"]]
        price, competition = info["features"]
        yield {
            **row, "name": info["name"], "offer_price_krw": int(price), "institutional_competition": competition,
            "baseline_absolute_error": abs(row["actual_return"] - row["baseline_return"]),
            "candidate_absolute_error": abs(row["actual_return"] - row["candidate_return"]),
        }


def annotate(report, samples, names):
    scenario = report["scenarios"]["documented_publication"]
    metadata = {row["code"]: {**row, "name": names[row["code"]]} for row in samples}
    return {
        target: [dict(row, absolute_error_delta=row["candidate_absolute_error"] - row["baseline_absolute_error"])
                 for row in diagnostics(scenario["predictions"][target], metadata)]
        for target in TARGETS
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recent-price-publications", type=Path)
    args = parser.parse_args()
    cohort, base_prices, additional_prices, frozen_report = (
        DOCS / name for name in ("ipo-step-04-official-batch-audit.json", "ipo-step-05-price-publications.csv",
                                "ipo-step-05-model-b-price-publications.csv", "ipo-step-05-model-a-comparison.json")
    )
    require_frozen_sources(json.loads(DEFAULT_REGISTRY.read_bytes()))
    audit = json.loads(cohort.read_bytes())
    original = json.loads(frozen_report.read_bytes())
    price_evidence = read_csv(base_prices) + read_csv(additional_prices)
    recent_path = args.recent_price_publications
    recent = read_csv(recent_path) if recent_path else []
    samples = make_samples(audit, price_evidence + recent)
    current = compare(samples)
    if len(samples) != original["sample_count"] or any(
        current[key] != original[key] for key in ("validation_start_kst", "validation_end_exclusive_kst")
    ):
        raise ValueError("Frozen validation cohort or split differs")
    timing_checks = ("feed_schedule_18_10", "feed_plus_3_calendar_days")
    if any(current["scenarios"][key] != original["scenarios"][key] for key in timing_checks):
        raise ValueError("Unchanged feed scenarios failed to reproduce")
    cases = annotate(current, samples, {row["stock_code"]: row["name"] for row in audit["rows"]})
    sample_years = {}
    for year in sorted({row["listing"].year for row in samples}):
        year_samples = [row for row in samples if row["listing"].year == year]
        documented = [row for row in year_samples if all(row["public"])]
        sample_years[year] = {"historical_ipos": len(year_samples), "documented_ipos": len(documented)}
    slices = {}
    for target, rows in cases.items():
        fields = {
            "competition_under_1000": [row for row in rows if row["institutional_competition"] < 1000],
            "competition_at_least_1000": [row for row in rows if row["institutional_competition"] >= 1000],
            **{f"subscription_year_{year}": [row for row in rows if row["cutoff_kst"].startswith(year)]
               for year in sorted({row["cutoff_kst"][:4] for row in rows})},
        }
        slices[target] = {key: summarize(group) for key, group in fields.items()}
    result = {
        "schema": "model_a_documented_validation_audit_v1",
        "source_sha256": {path.name: digest(path) for path in
                          (cohort, base_prices, additional_prices, frozen_report, DEFAULT_REGISTRY)},
        "sample_count": len(samples), "sample_coverage_by_listing_year": sample_years,
        "documented_price_count": sum(all(row["public"]) for row in samples),
        "validation_start_kst": current["validation_start_kst"],
        "validation_end_exclusive_kst": current["validation_end_exclusive_kst"],
        "verified_original_feed_scenarios": list(timing_checks),
        "metrics": current["scenarios"]["documented_publication"]["metrics"],
        "absolute_error_median_delta": {target: median(row["absolute_error_delta"] for row in rows) if rows else None
                                        for target, rows in cases.items()},
        "slices": slices, "predictions": cases,
    }
    if recent_path:
        result["source_sha256"][recent_path.name] = digest(recent_path)
        scenario = "documented_publication"
        first_cutoff = kst_timestamp(current["validation_start_kst"])
        before = make_samples(audit, price_evidence)
        original_history = eligible_history(before, first_cutoff, 0, scenario)
        current_history = eligible_history(samples, first_cutoff, 0, scenario)
        if not {r["stock_code"] for r in recent} <= {r["code"] for r in current_history}:
            raise ValueError("Recent price evidence must precede the validation window")
        latest = sorted(current_history, key=lambda row: (row["listing"], row["code"]))[-len(original_history):]
        dropped = {r["code"] for r in current_history} - {r["code"] for r in latest}
        trimmed = [
            dict(row, public=(None, None, None)) if row["code"] in dropped else row for row in samples
        ]
        result["recency_check"] = {
            "additional_ipos": len(recent), "original_training_ipos_at_first_cutoff": len(original_history),
            "expanded_training_ipos_at_first_cutoff": len(current_history),
            "equal_size_policy": "keep_most_recent_by_listing_date_and_stock_code",
            "excluded_old_training_codes": sorted(dropped),
            "equal_size_metrics": compare(trimmed)["scenarios"][scenario]["metrics"],
        }
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
