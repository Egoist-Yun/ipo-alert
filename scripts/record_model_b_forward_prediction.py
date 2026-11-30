"""Record the preregistered two- and four-input Model B forecasts before listing."""

import argparse
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np

from collect_ipo_cohort import KST
from collect_model_b_batch import ratio
from compare_model_a_inputs import fit_predict
from evaluate_model_a_baseline import MIN_HISTORY, baseline_prediction, eligible_history, kst_timestamp, make_samples, read_csv
from record_model_a_forward_prediction import DART_HOSTS, DOCS, ROOT, digest

REGISTRY = DOCS / "ipo-step-05-model-b-forward-intake.json"
SOURCES = (
    "docs/ipo-step-04-official-batch-audit.json",
    "docs/ipo-step-05-price-publications.csv",
    "docs/ipo-step-05-model-b-price-publications.csv",
    "docs/ipo-step-05-model-b-matched-cohort.json",
    "docs/ipo-step-05-model-b-comparison.json",
    "scripts/compare_model_a_inputs.py",
    "scripts/evaluate_model_a_baseline.py",
    "scripts/collect_model_b_batch.py",
    "scripts/record_model_a_forward_prediction.py",
    "scripts/record_model_b_forward_prediction.py",
    "ipo/config.py",
)


def require_frozen_sources(registry):
    if (registry["schema"] != "model_b_forward_intake_v1" or registry["numpy"] != np.__version__
            or registry["target"] != "target_01" or registry["minimum_history"] != MIN_HISTORY
            or registry["label_timing"] != "documented_publication"
            or set(registry["frozen_source_sha256"]) != set(SOURCES)):
        raise ValueError("Unexpected frozen method, runtime, or source set")
    for source in SOURCES:
        if digest(ROOT / source) != registry["frozen_source_sha256"][source]:
            raise ValueError(f"Frozen source changed: {source}")


def valid_source(url, hosts):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in hosts:
        raise ValueError("Unexpected source host")
    return parsed


def verify_dart(source, name, corp, cutoff, issued_at):
    receipt = source["receipt_no"]
    minute = kst_timestamp(source["published_minute_kst"])
    public_by = kst_timestamp(source["public_by_kst"])
    if (not re.fullmatch(r"\d{14}", receipt) or receipt[:8] > minute.strftime("%Y%m%d")
            or source["corp_code"] != corp or source["name"] != name
            or minute.second or minute.microsecond or public_by != minute + timedelta(minutes=1)
            or not public_by <= issued_at < cutoff):
        raise ValueError("DART evidence is invalid or unavailable at prediction time")
    document = valid_source(source["filing_url"], DART_HOSTS)
    daily = valid_source(source["source_url"], DART_HOSTS)
    if (parse_qs(document.query).get("rcpNo") != [receipt]
            or parse_qs(daily.query).get("selectDate") != [minute.strftime("%Y.%m.%d")]
            or any(not re.fullmatch(r"[0-9a-f]{64}", source[key]) for key in ("zip_sha256", "source_sha256"))):
        raise ValueError("DART document or publication evidence differs")
    return public_by


def verify_location(fact, coordinates):
    if (not fact["member"]
            or any(type(fact[key]) is not int or fact[key] <= 0 for key in coordinates)):
        raise ValueError("Missing DART source location")


def verified_features(registry, evidence, issued_at):
    code, corp = evidence["stock_code"], evidence["corp_code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code) or not re.fullmatch(r"\d{8}", corp):
        raise ValueError("Invalid official issuer identity")
    entries = [row for row in registry["rows"] if row.get("stock_code") == code]
    if len(entries) != 1 or entries[0]["status"] != "awaiting_verified_inputs":
        raise ValueError("IPO is outside the registered forward cohort")
    candidate = entries[0]
    listing = date.fromisoformat(candidate["listing_date"])
    cutoff = datetime.combine(listing, time.min, KST)
    frozen_at = kst_timestamp(registry["frozen_at_kst"])
    if (not frozen_at <= issued_at < cutoff
            or listing > date.fromisoformat(registry["schedule_horizon"])
            or kst_timestamp(candidate["registered_at_kst"]) < frozen_at
            or kst_timestamp(candidate["registered_at_kst"]) > issued_at):
        raise ValueError("IPO prediction is outside the prospective window")
    kind = evidence["kind"]
    if ((kind["stock_code"], kind["name"], kind["listing_date"], kind["market"]) !=
            (code, candidate["name"], str(listing), candidate["market"])
            or evidence["listing_date"] != str(listing) or corp != candidate["corp_code"]
            or kind["market"] not in {"KOSPI", "KOSDAQ"}
            or any(not re.fullmatch(r"[0-9a-f]{64}", kind[key])
                   for key in ("source_sha256", "offering_sha256"))):
        raise ValueError("KIND schedule or stock identity differs from registry")
    valid_source(kind["source_url"], {"kind.krx.co.kr"})
    valid_source(kind["offering_url"], {"kind.krx.co.kr"})
    terms, results = evidence["terms"], evidence["results"]
    published_terms = verify_dart(terms, candidate["name"], corp, cutoff, issued_at)
    published_results = verify_dart(results, candidate["name"], corp, cutoff, issued_at)
    if ("증권발행실적보고서" not in results["title"] or published_terms >= published_results
            or "발행조건확정" not in terms["title"]):
        raise ValueError("DART terms and results filings are out of sequence")
    price, institutional = terms["offer_price"], terms["institutional_competition"]
    for fact, unit in ((price, "KRW"), (institutional, "ratio")):
        verify_location(fact, ("table", "row", "column"))
        if fact["receipt_no"] != terms["receipt_no"] or fact["unit"] != unit:
            raise ValueError("Final terms cell does not belong to the validated receipt")
    offer, competition = float(price["value"]), float(institutional["value"])
    if not (np.isfinite(offer) and offer > 0 and offer.is_integer() and offer == kind["offer_price_krw"]
            and np.isfinite(competition) and competition > 0):
        raise ValueError("DART and KIND confirmed offer prices disagree or inputs are invalid")
    retail, lockup = results["retail_summary"], results["final_lockup"]
    verify_location(retail, ("table", "row", "numerator_column", "denominator_column"))
    verify_location(lockup, ("table", "row", "column"))
    for value in (retail["applications"], retail["initial_shares"], lockup["institutional_shares"]):
        if type(value) is not int or value <= 0:
            raise ValueError("Invalid allocation basis")
    if (type(lockup["locked_shares"]) is not int or not 0 <= lockup["locked_shares"] <= lockup["institutional_shares"]
            or ratio(retail["applications"], retail["initial_shares"]) != retail["competition"]
            or ratio(lockup["locked_shares"] * 100, lockup["institutional_shares"]) != lockup["value_pct"]):
        raise ValueError("DART results do not reproduce the two additional inputs")
    return cutoff, (offer, competition, float(retail["competition"]), 1 + float(lockup["value_pct"]))


def predict(registry, evidence, issued_at, historical, matched):
    cutoff, values = verified_features(registry, evidence, issued_at)
    if any(row["code"] == evidence["stock_code"] for row in historical):
        raise ValueError("Forward IPO already appears in the historical sample")
    verified = {row["stock_code"]: row for row in matched["rows"] if row["status"] == "verified"}
    cutoff_history = [dict(row, cutoff=datetime.combine(row["listing"], time.min, KST))
                      for row in historical if row["code"] in verified]
    past = eligible_history(cutoff_history, issued_at, 0, registry["label_timing"])
    if len(past) < MIN_HISTORY:
        raise ValueError("Insufficient historically available matched outcomes")
    returns = np.array([row["returns"][0] for row in past])
    features = np.array([(*row["features"], float(verified[row["code"]]["retail_summary"]["competition"]),
                          1 + float(verified[row["code"]]["final_lockup"]["value_pct"])) for row in past])
    baseline = baseline_prediction(returns.tolist())
    predictions = {}
    for label, width in (("two_inputs", 2), ("four_inputs", 4)):
        expected, probability, fallback = fit_predict(
            features[:, :width], returns, values[:width], baseline["loss_probability"]
        )
        predictions[label] = {"return": expected, "loss_probability": probability, "logistic_fallback": fallback}
    return {
        "schema": "model_b_forward_prediction_v1", "stock_code": evidence["stock_code"],
        "name": evidence["kind"]["name"], "issued_at_kst": issued_at.isoformat(),
        "cutoff_kst": cutoff.isoformat(), "target": registry["target"], "offer_price_krw": int(values[0]),
        "training_stock_codes": [row["code"] for row in past], "predictions": predictions,
        "retail_competition": values[2],
        "training_retail_competition_range": [float(features[:, 2].min()), float(features[:, 2].max())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    args = parser.parse_args()
    registry = json.loads(args.registry.read_bytes())
    evidence = json.loads(args.evidence.read_bytes())
    require_frozen_sources(registry)
    batch = json.loads((ROOT / SOURCES[0]).read_bytes())
    historical = make_samples(batch, read_csv(ROOT / SOURCES[1]) + read_csv(ROOT / SOURCES[2]))
    matched = json.loads((ROOT / SOURCES[3]).read_bytes())
    prediction = predict(registry, evidence, datetime.now(KST), historical, matched)
    payload = {**prediction, "evidence_sha256": digest(args.evidence), "registry_sha256": digest(args.registry)}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(encoded)


if __name__ == "__main__":
    main()
