"""Replay prelisting exit rules on KRX opening and closing price benchmarks."""

import json
import math
import sys
from decimal import Decimal
from statistics import mean, median

from audit_ipo_validation_slices import SOURCES
from evaluate_model_a_baseline import DOCS
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from record_model_a_forward_prediction import require_frozen_sources as verify_a
from record_model_b_forward_prediction import REGISTRY, digest
from record_model_b_forward_prediction import require_frozen_sources as verify_b

SCENARIOS = {
    "zero": (0, 0),
    "common_20_bps": (20, 20),
    "opening_extra_30_bps": (50, 20),
    "closing_extra_30_bps": (20, 50),
    "opening_extra_100_bps": (120, 20),
    "closing_extra_100_bps": (20, 120),
}
FORECASTS = ("model_a", "model_b_two_inputs", "model_b_retail", "model_b_final_lockup", "model_b_four_inputs")
SLICES = DOCS / "ipo-step-07-model-ab-error-slices.json"
ABLATION = DOCS / "ipo-step-07-model-b-input-ablation.json"


def replay(cases, opening_cost_bps, closing_cost_bps, *, forecast_rules=FORECASTS):
    open_net = 1 - opening_cost_bps / 10_000
    close_net = 1 - closing_cost_bps / 10_000
    hurdle = open_net / close_net - 1
    observations = []
    for case in cases:
        offer, opening, closing = (case[key] for key in ("offer_krw", "open_krw", "close_krw"))
        outcomes = {"open": opening * open_net / offer - 1, "close": closing * close_net / offer - 1}
        exits = {"always_open": "open", "always_close": "close"}
        exits.update({rule: "close" if case["forecasts"][rule] > hurdle else "open" for rule in forecast_rules})
        observations.append({"stock_code": case["stock_code"], "actual": outcomes, "exit_by_rule": exits})

    summaries = {}
    for rule in ("always_open", "always_close", *forecast_rules):
        close_count = sum(row["exit_by_rule"][rule] == "close" for row in observations)
        returns = [row["actual"][row["exit_by_rule"][rule]] for row in observations]
        deltas = [value - row["actual"]["open"] for row, value in zip(observations, returns, strict=True)]
        summaries[rule] = {
            "close_count": close_count, "mean_return": mean(returns), "median_return": median(returns),
            "loss_count": sum(value < 0 for value in returns), "mean_delta_vs_always_open": mean(deltas),
            "better_than_open_count": sum(value > 0 for value in deltas),
            "worse_than_open_count": sum(value < 0 for value in deltas),
        }
    return {
        "opening_cost_bps": opening_cost_bps, "closing_cost_bps": closing_cost_bps,
        "minimum_predicted_open_to_close_return": hurdle, "summary": summaries, "rows": observations,
    }


def build_cases(audit, slices, ablation):
    by_code = {row["stock_code"]: row for row in audit["rows"]}
    a_rows = slices["targets"]["target_02"]["rows"]
    b_rows = {row["stock_code"]: row for row in ablation["targets"]["target_02"]["rows"]}
    if len(a_rows) != len(b_rows) or {row["stock_code"] for row in a_rows} != b_rows.keys():
        raise ValueError("A and B strategy cohorts differ")
    cases = []
    for a in a_rows:
        code = a["stock_code"]
        b = b_rows[code]
        source = by_code[code]
        price = Decimal(source["matched_source_values"]["offer_price"]["value"])
        opening, closing = (source["krx_quote"][field] for field in ("open_krw", "close_krw"))
        actual = float(Decimal(closing) / opening - 1)
        if (not 0 < price == int(price) or source["listing_date"] != a["listing_date"]
                or b["listing_date"] != a["listing_date"] or a["actual_return"] != actual or b["actual_return"] != actual
                or not a["model_a"]["cutoff_kst"] < b["cutoff_kst"] < f"{a['listing_date']}T09:00:00+09:00"):
            raise ValueError(f"Outcome, identity or cutoff differs: {code}")
        variants = b["predictions"]
        forecasts = {
            "model_a": a["model_a"]["candidate_return"],
            "model_b_two_inputs": variants["two_inputs"]["return"],
            "model_b_retail": variants["with_retail_competition"]["return"],
            "model_b_final_lockup": variants["with_final_lockup"]["return"],
            "model_b_four_inputs": variants["four_inputs"]["return"],
        }
        if any(not math.isfinite(value) for value in forecasts.values()):
            raise ValueError(f"Non-finite forecast: {code}")
        cases.append({
            "stock_code": code, "name": a["name"], "listing_date": a["listing_date"],
            "offer_krw": int(price), "open_krw": opening, "close_krw": closing,
            "model_a_cutoff_kst": a["model_a"]["cutoff_kst"], "model_b_cutoff_kst": b["cutoff_kst"],
            "forecasts": forecasts,
        })
    return cases


def main():
    verify_a(json.loads(DEFAULT_REGISTRY.read_bytes()))
    verify_b(json.loads(REGISTRY.read_bytes()))
    audit_path = DOCS / SOURCES[0]
    slices = json.loads(SLICES.read_bytes())
    ablation = json.loads(ABLATION.read_bytes())
    for report in (slices, ablation):
        if any(digest(DOCS / name) != expected for name, expected in report["source_sha256"].items()):
            raise ValueError("Prior validation sources differ")
    cases = build_cases(json.loads(audit_path.read_bytes()), slices, ablation)
    result = {
        "schema": "ipo_exit_timing_benchmark_v1",
        "source_sha256": {path.name: digest(path) for path in (audit_path, SLICES, ABLATION)},
        "validation_start_a_cutoff_kst": slices["validation_start_a_cutoff_kst"],
        "holdout_start_a_cutoff_kst": slices["holdout_start_a_cutoff_kst"],
        "execution_assumption": "observed_open_and_close_with_hypothetical_sell_side_costs",
        "weighting": "equal_offer_value_per_ipo",
        "sample_count": len(cases), "cases": cases,
        "scenarios": {name: replay(cases, *costs) for name, costs in SCENARIOS.items()},
    }
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
