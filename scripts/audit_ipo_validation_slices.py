"""Review Model A and B errors on matched validation IPOs using documented prices."""

import json
import sys

from compare_model_a_inputs import compare as compare_a
from compare_model_a_inputs import summarize
from compare_model_b_inputs import compare as compare_b
from evaluate_model_a_baseline import DOCS, MIN_HISTORY, TARGETS, make_samples, read_csv
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from record_model_a_forward_prediction import require_frozen_sources as verify_a
from record_model_b_forward_prediction import REGISTRY, digest
from record_model_b_forward_prediction import require_frozen_sources as verify_b

LABEL_TIMING = "documented_publication"
COMPETITION_SPLIT = 1000
SOURCES = (
    "ipo-step-04-official-batch-audit.json",
    "ipo-step-05-model-b-matched-cohort.json",
    "ipo-step-05-price-publications.csv",
    "ipo-step-05-model-b-price-publications.csv",
    "ipo-step-05-model-a-2025-price-publications.csv",
)


def error_delta(row):
    actual = row["actual_return"]
    return abs(row["candidate_return"] - actual) - abs(row["baseline_return"] - actual)


def analyze(a_rows, b_rows, metadata):
    b_by_code = {row["stock_code"]: row for row in b_rows}
    codes = {row["stock_code"] for row in a_rows}
    if len(codes) != len(a_rows) or len(b_by_code) != len(b_rows) or codes != b_by_code.keys():
        raise ValueError("Models do not share the validation cohort")
    groups = {"all": []}
    observations = []
    for a in a_rows:
        code = a["stock_code"]
        b = b_by_code[code]
        info = metadata[code]
        if a["actual_return"] != b["actual_return"] or a["cutoff_kst"] >= b["cutoff_kst"]:
            raise ValueError(f"Actual return or model cutoffs differ unexpectedly: {code}")
        if min(a["training_ipos"], b["training_ipos"]) < MIN_HISTORY:
            raise ValueError(f"Insufficient documented training labels: {code}")
        competition = info["features"][1]
        competition_group = "institutional_under_1000" if competition < COMPETITION_SPLIT else "institutional_at_least_1000"
        for group in ("all", f"listing_year_{info['listing_date'][:4]}", competition_group):
            groups.setdefault(group, []).append((a, b))
        observations.append({
            "stock_code": code, "name": info["name"], "listing_date": info["listing_date"],
            "institutional_competition": competition, "actual_return": a["actual_return"],
            "model_a": {**a, "absolute_error_delta": error_delta(a)},
            "model_b": {**b, "absolute_error_delta": error_delta(b)},
        })
    summaries = {}
    for name, pairs in sorted(groups.items()):
        summaries[name] = {"count": len(pairs)}
        for index, label in enumerate(("model_a", "model_b")):
            rows = [pair[index] for pair in pairs]
            summaries[name][label] = {**summarize(rows), "improved_count": sum(error_delta(row) < 0 for row in rows)}
    return {"slices": summaries, "rows": observations}


def main():
    verify_a(json.loads(DEFAULT_REGISTRY.read_bytes()))
    verify_b(json.loads(REGISTRY.read_bytes()))
    audit_path, matched_path, *price_paths = [DOCS / name for name in SOURCES]
    audit = json.loads(audit_path.read_bytes())
    matched = json.loads(matched_path.read_bytes())
    samples = make_samples(audit, [row for path in price_paths for row in read_csv(path)])
    audit_rows = {row["stock_code"]: row for row in audit["rows"]}
    metadata = {row["code"]: {**audit_rows[row["code"]], "features": row["features"]} for row in samples}
    a = compare_a(samples)
    b = compare_b(samples, matched)
    start, end = a["validation_start_kst"], a["validation_end_exclusive_kst"]
    if (start, end) != (b["validation_start_a_cutoff_kst"], b["holdout_start_a_cutoff_kst"]):
        raise ValueError("Models do not share validation boundaries")
    result = {
        "schema": "ipo_validation_slice_audit_v1", "label_timing": LABEL_TIMING,
        "source_sha256": {name: digest(DOCS / name) for name in SOURCES},
        "validation_start_a_cutoff_kst": start, "holdout_start_a_cutoff_kst": end,
        "documented_price_count": sum(all(row["public"]) for row in samples),
        "targets": {
            target: analyze(a["scenarios"][LABEL_TIMING]["predictions"][target],
                            b["scenarios"][LABEL_TIMING]["predictions"][target], metadata)
            for target in TARGETS
        },
    }
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
