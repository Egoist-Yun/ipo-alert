"""Record and score the fixed 45% Model A rule on truly prospective IPOs."""

import argparse
import json
import re
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from audit_ipo_cohort import ROOT
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import ENDPOINTS, provider_key, read_day
from evaluate_model_a_baseline import DOCS, MIN_HISTORY, kst_timestamp, make_samples, read_csv
from evaluate_model_a_subscription_risk import ALLOCATION_KRW, summarize
from export_ipo_forward_records import encode, only_row, write_immutable_json
from record_model_a_forward_prediction import digest, predict, require_frozen_sources
from score_model_a_forward_prediction import listing_close
from score_model_b_forward_prediction import verified_quote

PROTOCOL = DOCS / "ipo-step-07-model-a-45-forward-protocol.json"
DIRECTORY = DOCS / "ipo-model-a-45-forward"
TIMING = "documented_publication"
TARGET = "target_01"
THRESHOLD = 0.45
FORECAST_SCHEMA = "model_a_45_forward_prediction_v1"
SCORE_SCHEMA = "model_a_45_forward_score_v1"
AUDIT = "docs/ipo-step-04-official-batch-audit.json"
PUBLICATIONS = tuple(f"docs/ipo-step-05-{name}price-publications.csv" for name in ("", "model-b-", "model-a-2025-"))
SOURCES = {AUDIT, *PUBLICATIONS, "docs/ipo-step-07-model-a-subscription-thresholds.json", "ipo/config.py",
           "scripts/evaluate_model_a_baseline.py", "scripts/compare_model_a_inputs.py", "scripts/record_model_a_forward_prediction.py"}


def setup():
    protocol = json.loads(PROTOCOL.read_bytes())
    if (protocol["schema"], protocol["model"], protocol["target"], protocol["skip_at_or_above"], protocol["label_timing"],
        protocol["minimum_training_ipos"], protocol["allocation_krw"]) != (
            "model_a_45_forward_protocol_v1", "model_a", TARGET, THRESHOLD, TIMING, MIN_HISTORY, ALLOCATION_KRW):
        raise ValueError("The preregistered Model A rule differs")
    if protocol["source_sha256"] != {path: digest(ROOT / path) for path in SOURCES}:
        raise ValueError("Preregistered source files differ")
    history = make_samples(json.loads((ROOT / AUDIT).read_bytes()),
                           [row for path in PUBLICATIONS for row in read_csv(ROOT / path)])
    previous_path = DOCS / "ipo-step-07-model-a-subscription-risk.json"
    sweep = json.loads((DOCS / "ipo-step-07-model-a-subscription-thresholds.json").read_bytes())
    if sweep["source_sha256"][previous_path.name] != digest(previous_path):
        raise ValueError("Previous evaluation differs from the preregistered threshold study")
    previous = json.loads(previous_path.read_bytes())
    prior_evaluation = {row["stock_code"] for cohort in previous["cohorts"].values() for row in cohort["rows"]}
    return protocol, history, prior_evaluation


def forecast(registry, evidence, issued_at, protocol, history, prior_evaluation):
    require_frozen_sources(registry)
    code = evidence["stock_code"]
    if code in prior_evaluation or issued_at < kst_timestamp(protocol["frozen_at_kst"]):
        raise ValueError("Forecast is prior to preregistration or reuses an evaluated IPO")
    entry = only_row(registry["rows"], "kind_process_id", evidence["kind_process_id"])
    cutoff = kst_timestamp(entry["cutoff_kst"])
    listed = entry["kind_scheduled_listing_date"]
    public = evidence["public_evidence"]
    if (evidence["schema"] != "model_a_forward_evidence_v1"
            or listed is None or listing_close(listed).date() <= cutoff.date()
            or entry["kind_offer_price_krw"] != evidence["kind_offer_price_krw"]
            or entry["kind_url"] != public["kind_url"] or entry["kind_page_sha256"] != public["kind_sha256"]
            or any(not re.fullmatch(r"[a-f0-9]{64}", public[key]) for key in
                   ("kind_sha256", "dart_time_sha256", "dart_document_sha256", "opendart_search_sha256"))):
        raise ValueError("KIND listing, cutoff or terms differ from the evidence")
    result = predict(registry, evidence, issued_at, history)[TIMING][TARGET]
    if result["training_ipos"] < MIN_HISTORY:
        raise ValueError("Fewer than 20 verified past opening prices were available")
    predictions = {"model_a": result["candidate"], "historical_frequency": {
        "return": result["baseline"]["median_return"], "loss_probability": result["baseline"]["loss_probability"]}}
    return {"schema": FORECAST_SCHEMA, "protocol_sha256": digest(PROTOCOL), "stock_code": code,
            "name": entry["name"], "issued_at_kst": issued_at.isoformat(), "cutoff_kst": entry["cutoff_kst"],
            "listing_date": listed, "offer_krw": evidence["kind_offer_price_krw"],
            "training_ipos": result["training_ipos"], "predictions": predictions,
            "skip": {"all_subscribe": False, **{name: pred["loss_probability"] >= THRESHOLD
                                                  for name, pred in predictions.items()}},
            "registry": registry, "evidence": evidence}


def read_forecast(path, health):
    stored = json.loads(path.read_bytes())
    if stored != forecast(stored["registry"], stored["evidence"], kst_timestamp(stored["issued_at_kst"]), *health):
        raise ValueError(f"Stored forecast differs from the frozen replay: {path.name}")
    return stored


def krx_open(saved, market, source, scored_at):
    close = listing_close(saved["listing_date"])
    if not close <= kst_timestamp(source["retrieved_at_kst"]) <= scored_at:
        raise ValueError("Model A requires KRX official daily prices retrieved after listing-day close")
    return verified_quote({**saved, "cutoff_kst": saved["listing_date"] + "T00:00:00+09:00"},
                          market, source, scored_at)["open_krw"]


def score_file(path, saved, directory, env):
    listing = saved["listing_date"]
    if datetime.now(KST) < listing_close(listing):
        raise ValueError("Listing session has not closed yet")
    key = provider_key("KRX_AUTH_KEY", env)
    with TemporaryDirectory() as scratch:
        sources = {market: read_day(listing, market, key, Path(scratch)) for market in ENDPOINTS}
    matches = [(market, {**source, "rows": [row for row in source["rows"] if row["ISU_CD"] == saved["stock_code"]]})
               for market, source in sources.items() if any(row["ISU_CD"] == saved["stock_code"] for row in source["rows"])]
    if len(matches) != 1:
        raise ValueError("IPO must appear in exactly one KRX listing-day market")
    market, source = matches[0]
    now = datetime.now(KST)
    opening = krx_open(saved, market, source, now)
    write_immutable_json(directory / f"{saved['stock_code']}-score.json", {
        "schema": SCORE_SCHEMA, "forecast_sha256": digest(path), "scored_at_kst": now.isoformat(),
        "market": market, "krx_source": source, "open_krw": opening})


def report(directory, health):
    records, scored = [], []
    forecast_paths = sorted(directory.glob("*-prediction.json"))
    if {path.stem.removesuffix("-score") for path in directory.glob("*-score.json")} - {
            path.stem.removesuffix("-prediction") for path in forecast_paths}:
        raise ValueError("A score has no matching forecast")
    for path in forecast_paths:
        saved = read_forecast(path, health)
        code = saved["stock_code"]
        if path.name != f"{code}-prediction.json":
            raise ValueError("Model A forecast filename and security differ")
        row = {key: saved[key] for key in ("stock_code", "name", "issued_at_kst", "listing_date", "cutoff_kst", "offer_krw",
                                         "predictions", "skip", "training_ipos")}
        score_path = directory / f"{code}-score.json"
        if score_path.exists():
            result = json.loads(score_path.read_bytes())
            if result["schema"] != SCORE_SCHEMA or result["forecast_sha256"] != digest(path):
                raise ValueError("Model A score and forecast hashes differ")
            opening = krx_open(saved, result["market"], result["krx_source"], kst_timestamp(result["scored_at_kst"]))
            if result["open_krw"] != opening:
                raise ValueError("Stored opening price differs from KRX evidence")
            offer = row["offer_krw"]
            row.update(open_krw=opening, actual_return=float(Decimal(opening) / offer - 1), actual_loss=opening < offer)
            scored.append(row)
        records.append({**row, "status": "scored" if score_path.exists() else "awaiting_krx"})
    return {"schema": "model_a_45_forward_report_v1", "protocol_sha256": digest(PROTOCOL),
            "threshold": THRESHOLD, "forecasts": len(records), "scored": len(scored),
            "summary": summarize(scored), "records": records}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=DIRECTORY)
    commands = cli.add_subparsers(dest="mode", required=True)
    record = commands.add_parser("predict")
    record.add_argument("evidence", type=Path)
    record.add_argument("--registry", type=Path, required=True)
    score = commands.add_parser("score")
    score.add_argument("stock_code")
    score.add_argument("--provider-env", type=Path)
    commands.add_parser("report")
    args = cli.parse_args()
    health = setup()
    if args.mode == "predict":
        registry = json.loads(args.registry.read_bytes())
        evidence = json.loads(args.evidence.read_bytes())
        saved = forecast(registry, evidence, datetime.now(KST), *health)
        args.directory.mkdir(parents=True, exist_ok=True)
        write_immutable_json(args.directory / f"{saved['stock_code']}-prediction.json", saved)
    if args.mode == "score":
        code = args.stock_code.upper()
        if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
            cli.error("Invalid KRX security code")
        path = args.directory / f"{code}-prediction.json"
        score_file(path, read_forecast(path, health), args.directory, args.provider_env)
    sys.stdout.buffer.write(encode(report(args.directory, health)))


if __name__ == "__main__":
    main()
