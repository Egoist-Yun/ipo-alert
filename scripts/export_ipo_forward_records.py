"""Export the existing forward forecasts and outcomes as a common read model."""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

from collect_ipo_krx_daily import BASE, ENDPOINTS
from evaluate_model_a_baseline import DOCS, TARGETS, kst_timestamp

FORECAST_TYPES = {
    "model_a_forward_prediction_v1": "model_a",
    "model_b_forward_prediction_v1": "model_b",
    "ipo_exit_shadow_v1": "exit_shadow",
}
SCORE_LINKS = {
    "model_a_forward_score_v1": ("prediction_sha256", "model_a", "prediction_issued_at_kst"),
    "model_b_forward_score_v1": ("prediction_sha256", "model_b", "prediction_issued_at_kst"),
    "ipo_exit_shadow_score_v1": ("shadow_sha256", "exit_shadow", "shadow_issued_at_kst"),
}
SELL_COST_BPS = (0, 20)


def artifact_paths(directory):
    return sorted({*directory.glob("ipo-step-05-model-*-forward*.json"),
                   *directory.glob("ipo-step-07-exit-shadow-*.json")})


def artifact_files(directory):
    for path in artifact_paths(directory):
        raw = path.read_bytes()
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError(f"Expected a JSON object in {path.name}")
        yield {"file": path.name, "sha256": hashlib.sha256(raw).hexdigest()}, data


def only_row(rows, field, value):
    candidates = [row for row in rows if row.get(field) == value]
    if len(candidates) != 1:
        raise ValueError(f"Expected a unique registry row for {field} {value}")
    return candidates[0]


def forecast_entries(data, model):
    if model == "model_a":
        for scenario, targets in sorted(data["predictions"].items()):
            for target, result in sorted(targets.items()):
                for variant, field in (("baseline", "median_return"), ("candidate", "return")):
                    stats = result.get(variant)
                    yield forecast(target, scenario, variant, stats, field, result["training_ipos"])
    elif model == "model_b":
        for variant, stats in sorted(data["predictions"].items()):
            yield forecast(data["target"], "documented_publication", variant, stats, "return",
                           len(data["training_stock_codes"]))
    else:
        for variant in ("unguarded", "range_guarded"):
            yield {
                **forecast(data["target"], "documented_publication", variant,
                           {"return": data["expected_open_to_close_return"], "loss_probability": None},
                           "return", len(data["shadow_training_stock_codes"])),
                "decision": data["decisions"][variant],
            }


def forecast(target, scenario, variant, stats, field, training):
    if type(training) is not int or training < 0:
        raise ValueError("Training sample count is invalid")
    result = None if stats is None else stats[field]
    probability = None if stats is None else stats["loss_probability"]
    if ((result is not None and (type(result) not in (int, float) or not math.isfinite(result)))
            or (probability is not None and (type(probability) not in (int, float) or not 0 <= probability <= 1))):
        raise ValueError("Forecast return or probability is invalid")
    return {"target": target, "scenario": scenario, "variant": variant, "predicted_return": result,
            "loss_probability": probability, "training_ipos": training}


def model_a_returns(offer_krw, open_krw, close_krw):
    prices = (offer_krw, open_krw, close_krw)
    validate_prices(prices)
    offer, opening, closing = map(Decimal, prices)
    return dict(zip(TARGETS, map(float, (opening / offer - 1, closing / opening - 1, closing / offer - 1))))


def validate_prices(prices):
    if any(type(price) is not int or price <= 0 for price in prices):
        raise ValueError("Score prices must be positive integers")


def model_b_scoring(offer, opening, predictions):
    validate_prices((offer, opening))
    actual = float(Decimal(opening) / offer - 1)
    loss = actual < 0
    metrics = {
        name: {"absolute_error": abs(forecast["return"] - actual),
               "brier": (forecast["loss_probability"] - loss) ** 2}
        for name, forecast in predictions.items()
    }
    return {"actual_return": actual, "actual_loss": loss, "metrics": metrics,
            "four_minus_two_absolute_error": metrics["four_inputs"]["absolute_error"] - metrics["two_inputs"]["absolute_error"]}


def exit_scoring(offer, opening, closing, decisions):
    validate_prices((offer, opening, closing))
    offer, opening, closing = map(Decimal, (offer, opening, closing))
    changed = decisions["unguarded"] != decisions["range_guarded"]
    scenarios = {}
    for bps in SELL_COST_BPS:
        net = 1 - Decimal(bps) / 10_000
        prices = {"open": opening * net / offer - 1, "close": closing * net / offer - 1}
        returns = {name: prices[action] for name, action in decisions.items()}
        scenarios[str(bps)] = {
            "returns_from_offer_price": {name: float(value) for name, value in returns.items()},
            "range_guard_effect": float(returns["range_guarded"] - returns["unguarded"]) if changed else None,
        }
    return {"actual_open_to_close": float(closing / opening - 1), "decision_changed": changed,
            "hypothetical_equal_sell_cost_bps": scenarios}


def model_a_metrics(forecasts, actuals):
    metrics = {}
    for entry in forecasts:
        actual = actuals[entry["target"]]
        prediction, probability = entry["predicted_return"], entry["loss_probability"]
        value = {
            "absolute_error": abs(prediction - actual) if prediction is not None else None,
            "brier": (probability - (actual < 0)) ** 2 if probability is not None else None,
        }
        metrics.setdefault(entry["scenario"], {}).setdefault(entry["target"], {})[entry["variant"]] = value
    return metrics


def build_record(ref, data, model, artifacts):
    registry_ref, registry = artifacts[data["registry_sha256"]]
    evidence_ref, evidence = artifacts[data["evidence_sha256"]]
    code = data["stock_code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code) or evidence["stock_code"] != code:
        raise ValueError("Forecast and evidence stock codes differ")
    cutoff = kst_timestamp(data["cutoff_kst"])
    if kst_timestamp(data["issued_at_kst"]) >= cutoff:
        raise ValueError("Forecast was issued at or after its cutoff")
    if model == "model_a":
        row = only_row(registry["rows"], "kind_process_id", data["kind_process_id"])
        listing = row.get("kind_scheduled_listing_date")
        if row["cutoff_kst"] != data["cutoff_kst"] or evidence["kind_process_id"] != data["kind_process_id"]:
            raise ValueError("Model A subscription cutoff or identity differs")
    else:
        row = only_row(registry["rows"], "stock_code", code)
        listing = row["listing_date"]
        if date.fromisoformat(listing) != cutoff.date() or evidence["listing_date"] != listing or data["name"] != row["name"]:
            raise ValueError("Model B listing cutoff or identity differs")
    if listing is not None:
        date.fromisoformat(listing)
    sources = {"forecast": ref, "registry": registry_ref, "evidence": evidence_ref}
    if model == "exit_shadow":
        original_ref, original = artifacts[data["prediction_sha256"]]
        if (original["schema"] != "model_b_forward_prediction_v1"
                or original["stock_code"] != code or original["target"] != data["original_prediction_target"]
                or any(original[key] != data[key] for key in ("registry_sha256", "evidence_sha256", "cutoff_kst"))):
            raise ValueError("Shadow record does not match its original prediction")
        sources["original_prediction"] = original_ref
    return {
        "model": model, "stock_code": code, "name": row["name"], "scheduled_listing_date": listing,
        "issued_at_kst": data["issued_at_kst"], "cutoff_kst": data["cutoff_kst"], "status": "awaiting_result",
        "forecasts": list(forecast_entries(data, model)), "outcome": None, "evaluation": None,
        "sources": sources,
    }


def attach_score(record, score_ref, score, stamp_key, artifacts):
    if record["evaluation"] is not None:
        raise ValueError("Multiple scores refer to one forecast")
    if ((record["stock_code"], record["name"], record["scheduled_listing_date"], record["issued_at_kst"]) !=
            (score["stock_code"], score["name"], score["listing_date"], score[stamp_key])
            or kst_timestamp(score["scored_at_kst"]) <= kst_timestamp(record["issued_at_kst"])):
        raise ValueError("Score identity, listing or timestamp differs")
    if record["model"] in {"model_a", "model_b"}:
        for link in ("registry", "evidence"):
            if score[f"{link}_sha256"] != record["sources"][link]["sha256"]:
                raise ValueError("Score provenance differs")
    if record["model"] == "model_a":
        actuals = model_a_returns(score["offer_krw"], score["open_krw"], score["close_krw"])
        metrics = model_a_metrics(record["forecasts"], actuals)
        if actuals != score["actual_returns"] or metrics != score["metrics_by_scenario"]:
            raise ValueError("Model A score does not match the KRX prices and predictions")
        offer = score["offer_krw"]
        outcome = {"offer_krw": offer, "open_krw": score["open_krw"], "close_krw": score["close_krw"],
                   "actual_returns": actuals}
        evaluation = {"metrics_by_scenario": metrics}
    elif record["model"] == "model_b":
        if {score["target"]} != {entry["target"] for entry in record["forecasts"]}:
            raise ValueError("Model B score target differs")
        _, prediction = artifacts[record["sources"]["forecast"]["sha256"]]
        offer = prediction["offer_price_krw"]
        expected = model_b_scoring(offer, score["krx_open_krw"], prediction["predictions"])
        if (score["offer_price_krw"] != offer or score["actual_loss"] is not expected["actual_loss"]
                or any(score[key] != value for key, value in expected.items())):
            raise ValueError("Model B score does not match the KRX prices and predictions")
        outcome = {"offer_krw": offer, "open_krw": score["krx_open_krw"], "close_krw": None,
                   "actual_returns": {score["target"]: expected["actual_return"]}}
        evaluation = {"metrics": expected["metrics"], "candidate_minus_baseline_absolute_error":
                      expected["four_minus_two_absolute_error"]}
    else:
        if score["prediction_sha256"] != record["sources"]["original_prediction"]["sha256"]:
            raise ValueError("Exit score original prediction differs")
        decisions = {entry["variant"]: entry["decision"] for entry in record["forecasts"]}
        _, prediction = artifacts[record["sources"]["original_prediction"]["sha256"]]
        _, shadow = artifacts[record["sources"]["forecast"]["sha256"]]
        offer = prediction["offer_price_krw"]
        expected = exit_scoring(offer, score["open_krw"], score["close_krw"], decisions)
        if (score["offer_krw"] != offer or score["decisions"] != decisions
                or score["decision_changed"] is not expected["decision_changed"]
                or score["expected_open_to_close"] != shadow["expected_open_to_close_return"]
                or score["outside_training_range"] != shadow["decisions"]["outside_training_range"]
                or any(score[key] != value for key, value in expected.items())):
            raise ValueError("Exit score does not match the KRX prices and saved rule decisions")
        outcome = {"offer_krw": offer, "open_krw": score["open_krw"], "close_krw": score["close_krw"],
                   "actual_returns": {"target_02": expected["actual_open_to_close"]}}
        evaluation = {"decision_changed": expected["decision_changed"], "hypothetical_equal_sell_cost_bps":
                      expected["hypothetical_equal_sell_cost_bps"]}
    krx = score["krx_evidence"]
    observed = kst_timestamp(krx["retrieved_at_kst"])
    listing_day = date.fromisoformat(score["listing_date"])
    market = score["market"]
    if (market not in ENDPOINTS or krx["url"] != f"{BASE + ENDPOINTS[market]}?basDd={listing_day:%Y%m%d}"
            or observed.date() < listing_day
            or observed > kst_timestamp(score["scored_at_kst"])
            or not re.fullmatch(r"[0-9a-f]{64}", krx["source_sha256"])):
        raise ValueError("Invalid KRX outcome evidence")
    earliest = time(9) if record["model"] == "model_b" else time(15, 30)
    if observed.date() == listing_day and observed.time() < earliest:
        raise ValueError("KRX data was retrieved before the required session boundary")
    if record["model"] != "model_a":
        _, evidence = artifacts[record["sources"]["evidence"]["sha256"]]
        if evidence["kind"]["market"] != market:
            raise ValueError("Score market differs from the registered KIND market")
    record.update(status="scored", outcome={**outcome, "krx_evidence": krx},
                  evaluation={**evaluation, "scored_at_kst": score["scored_at_kst"]})
    record["sources"]["score"] = score_ref


def export(directory):
    if not directory.is_dir():
        raise ValueError("Forward record directory does not exist")
    files = list(artifact_files(directory))
    artifacts = {ref["sha256"]: (ref, data) for ref, data in files}
    rows = {}
    for ref, data in files:
        model = FORECAST_TYPES.get(data.get("schema"))
        if model:
            if ref["sha256"] in rows:
                raise ValueError("Duplicate forecast artifact")
            rows[ref["sha256"]] = build_record(ref, data, model, artifacts)
    for ref, data in files:
        if not ref["file"].endswith("-score.json"):
            continue
        link, model, stamp = SCORE_LINKS[data["schema"]]
        record = rows[data[link]]
        if record["model"] != model:
            raise ValueError("Score references the wrong forecast type")
        if model == "model_a":
            _, evidence = artifacts[record["sources"]["evidence"]["sha256"]]
            if evidence["kind_offer_price_krw"] != data["offer_krw"]:
                raise ValueError("Model A score differs from the recorded offer price")
        attach_score(record, ref, data, stamp, artifacts)
    records = sorted(rows.values(), key=lambda row: (row["model"], row["stock_code"], row["cutoff_kst"]))
    if len(records) != len({(row["model"], row["stock_code"], row["cutoff_kst"]) for row in records}):
        raise ValueError("Duplicate model, stock and cutoff")
    return {"schema": "ipo_forward_records_v1",
            "counts": {status: sum(row["status"] == status for row in records) for status in ("awaiting_result", "scored")},
            "records": records}


def encode(records):
    return (json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def write_immutable_json(output, payload):
    encoded = encode(payload)
    temporary = None
    try:
        with NamedTemporaryFile(dir=output.parent, prefix=".ipo-record-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DOCS)
    args = parser.parse_args()
    try:
        result = export(args.directory)
    except (KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Cannot export forward records: {error}\n")
    sys.stdout.buffer.write(encode(result))


if __name__ == "__main__":
    main()
