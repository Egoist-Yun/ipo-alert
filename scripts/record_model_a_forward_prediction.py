"""Generate a timestamped local Model A prediction from verified pre-subscription evidence."""

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np

from audit_ipo_cohort import DOCS, ROOT, read_csv
from collect_ipo_cohort import KST
from compare_model_a_inputs import SCENARIOS, fit_predict
from evaluate_model_a_baseline import MIN_HISTORY, TARGETS, baseline_prediction, eligible_history, kst_timestamp, make_samples

DEFAULT_REGISTRY = DOCS / "ipo-step-05-model-a-forward-intake.json"
DART_HOSTS = {"dart.fss.or.kr", "dart1.fss.or.kr", "dart2.fss.or.kr"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_frozen_sources(registry):
    if registry["schema"] != "model_a_forward_intake_v1":
        raise ValueError("Unsupported cohort registry")
    for name, expected in registry["frozen_source_sha256"].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or digest(path) != expected:
            raise ValueError(f"Frozen model or source has changed: {name}")
    settings = json.loads((DOCS / "ipo-step-05-model-a-comparison.json").read_bytes())["settings"]
    if np.__version__ != settings["numpy"]:
        raise ValueError("NumPy version differs from the frozen comparison")


def verified_inputs(registry, filing, issued_at):
    code = filing["stock_code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        raise ValueError("Invalid stock code")
    candidates = [row for row in registry["rows"] if row["kind_process_id"] == filing["kind_process_id"]]
    if len(candidates) != 1 or candidates[0]["status"] != "awaiting_verified_inputs":
        raise ValueError("Offering is outside the registered forward cohort")
    candidate = candidates[0]
    corp_code = filing["dart_corp_code"]
    if (not re.fullmatch(r"[0-9]{8}", corp_code)
            or candidate.get("opendart_check", {}).get("corp_code", corp_code) != corp_code):
        raise ValueError("OpenDART company differs from the registered offering")
    cutoff = kst_timestamp(candidate["cutoff_kst"])
    frozen = kst_timestamp(registry.get("protocol_frozen_at_kst", registry["captured_at_kst"]))
    if not kst_timestamp(registry["captured_at_kst"]) <= frozen <= issued_at < cutoff:
        raise ValueError("Prediction must be generated after registration and before the cutoff")
    if filing["cutoff_kst"] != cutoff.isoformat():
        raise ValueError("The verified subscription cutoff differs from the registered date")
    source = filing["public_evidence"]
    receipt = source["receipt_no"]
    minute = kst_timestamp(source["published_minute_kst"])
    public_by = kst_timestamp(source["public_by_kst"])
    if (not re.fullmatch(r"[0-9]{14}", receipt) or receipt[:8] != minute.strftime("%Y%m%d")
            or minute.second or minute.microsecond or public_by != minute + timedelta(minutes=1)
            or public_by > issued_at):
        raise ValueError("DART evidence was unavailable at prediction time")
    filing_url, time_url, schedule_url = (urlsplit(source[key]) for key in ("filing_url", "dart_time_url", "kind_url"))
    if (any(url.scheme != "https" for url in (filing_url, time_url, schedule_url))
            or filing_url.netloc not in DART_HOSTS or time_url.netloc not in DART_HOSTS
            or parse_qs(filing_url.query).get("rcpNo") != [receipt]
            or parse_qs(time_url.query).get("selectDate") != [minute.strftime("%Y.%m.%d")]
            or schedule_url.netloc != "kind.krx.co.kr"):
        raise ValueError("DART receipt or KIND source is inconsistent")
    values = []
    for field, unit in (("offer_price", "KRW"), ("institutional_competition", "ratio")):
        fact = filing["matched_source_values"][field]
        value = float(fact["value"])
        if (fact["receipt_no"] != receipt or fact["unit"] != unit or not fact.get("member")
                or any(not isinstance(fact[k], int) or fact[k] < 1 for k in ("table", "row", "column"))
                or not math.isfinite(value) or value <= 0):
            raise ValueError(f"Invalid DART source value or location: {field}")
        values.append(value)
    if values[0] != int(values[0]) or values[0] != filing["kind_offer_price_krw"]:
        raise ValueError("DART and KIND confirmed offer prices disagree")
    return values


def predict(registry, filing, issued_at, historical_samples):
    values = verified_inputs(registry, filing, issued_at)
    if any(row["code"] == filing["stock_code"] for row in historical_samples):
        raise ValueError("Forward IPO already appears in the historical sample")
    results = {}
    for scenario in SCENARIOS:
        targets = {}
        for index, target in enumerate(TARGETS):
            past = eligible_history(historical_samples, issued_at, index, scenario)
            result = {"training_ipos": len(past)}
            if len(past) >= MIN_HISTORY:
                returns = np.array([row["returns"][index] for row in past])
                baseline = baseline_prediction(returns.tolist())
                candidate, probability, fallback = fit_predict(np.array([row["features"] for row in past]),
                                                                returns, values, baseline["loss_probability"])
                result.update(baseline=baseline, candidate={"return": candidate, "loss_probability": probability},
                              logistic_fallback=fallback)
            targets[target] = result
        results[scenario] = targets
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path, help="New JSON file for the dated prediction")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    args = parser.parse_args()
    registry = json.loads(args.registry.read_bytes())
    filing = json.loads(args.evidence.read_bytes())
    require_frozen_sources(registry)
    batch = json.loads((DOCS / "ipo-step-04-official-batch-audit.json").read_bytes())
    historical = make_samples(batch, read_csv(DOCS / "ipo-step-05-price-publications.csv"))
    issued_at = datetime.now(KST)
    predictions = predict(registry, filing, issued_at, historical)
    output = {"schema": "model_a_forward_prediction_v1", "issued_at_kst": issued_at.isoformat(),
              "evidence_sha256": digest(args.evidence), "registry_sha256": digest(args.registry),
              "kind_process_id": filing["kind_process_id"], "stock_code": filing["stock_code"],
              "cutoff_kst": filing["cutoff_kst"], "predictions": predictions}
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
