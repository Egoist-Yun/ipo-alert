"""Replay a Model A forecast and score it against official listing-day prices."""

import argparse
import hashlib
import json
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory

from collect_ipo_cohort import KST
from collect_ipo_krx_daily import ENDPOINTS, provider_key, read_day
from evaluate_model_a_baseline import DOCS, kst_timestamp, make_samples, read_csv
from export_ipo_forward_records import (
    forecast_entries,
    model_a_metrics,
    model_a_returns,
    only_row,
)
from record_model_a_forward_prediction import (
    DEFAULT_REGISTRY,
    predict,
    require_frozen_sources,
)
from score_model_b_forward_prediction import verified_quote, write_score


def listing_close(listing):
    if listing is None:
        raise ValueError("Model A has no registered listing date")
    return datetime.combine(date.fromisoformat(listing), time(15, 30), KST)


def replay(prediction, evidence_raw, registry_raw):
    if prediction["schema"] != "model_a_forward_prediction_v1":
        raise ValueError("Unsupported Model A forecast schema")
    documents = {"evidence_sha256": evidence_raw, "registry_sha256": registry_raw}
    expected_hashes = {key: hashlib.sha256(raw).hexdigest() for key, raw in documents.items()}
    if any(prediction[key] != value for key, value in expected_hashes.items()):
        raise ValueError("Evidence or registry differs from the saved Model A forecast")
    evidence, registry = json.loads(evidence_raw), json.loads(registry_raw)
    require_frozen_sources(registry)
    candidate = only_row(registry["rows"], "kind_process_id", prediction["kind_process_id"])
    if any(prediction[key] != evidence[key] for key in ("kind_process_id", "stock_code", "cutoff_kst")):
        raise ValueError("Model A evidence identity differs from the forecast")
    if (candidate["kind_offer_price_krw"] not in (None, evidence["kind_offer_price_krw"])
            or candidate["kind_url"] != evidence["public_evidence"]["kind_url"]):
        raise ValueError("Model A KIND evidence differs from the registry")
    listing = listing_close(candidate.get("kind_scheduled_listing_date"))
    if listing.date() <= kst_timestamp(prediction["cutoff_kst"]).date():
        raise ValueError("Model A listing must follow the subscription cutoff")
    batch = json.loads((DOCS / "ipo-step-04-official-batch-audit.json").read_bytes())
    history = make_samples(batch, read_csv(DOCS / "ipo-step-05-price-publications.csv"))
    saved_at = kst_timestamp(prediction["issued_at_kst"])
    if predict(registry, evidence, saved_at, history) != prediction["predictions"]:
        raise ValueError("Stored Model A forecast differs from the frozen replay")
    return candidate, evidence["kind_offer_price_krw"]


def score(prediction, name, offer, listing, market, source, scored_at):
    close = listing_close(listing)
    if scored_at < close or kst_timestamp(source["retrieved_at_kst"]) < close:
        raise ValueError("Model A requires KRX data retrieved after the listing session closes")
    instrument = {"name": name, "stock_code": prediction["stock_code"],
                  "cutoff_kst": datetime.combine(close.date(), time.min, KST).isoformat()}
    quote = verified_quote(instrument, market, source, scored_at)
    opening, closing = quote["open_krw"], quote["close_krw"]
    actuals = model_a_returns(offer, opening, closing)
    return {
        "schema": "model_a_forward_score_v1",
        "stock_code": prediction["stock_code"], "name": name, "listing_date": listing, "market": market,
        "scored_at_kst": scored_at.isoformat(), "prediction_issued_at_kst": prediction["issued_at_kst"],
        "offer_krw": offer, "open_krw": opening, "close_krw": closing,
        "actual_returns": actuals, "metrics_by_scenario": model_a_metrics(forecast_entries(prediction, "model_a"), actuals),
        "krx_evidence": {key: quote[key] for key in ("url", "retrieved_at_kst", "source_sha256")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prediction", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--provider-env", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    raw = args.prediction.read_bytes()
    prediction = json.loads(raw)
    candidate, offer = replay(prediction, args.evidence.read_bytes(), args.registry.read_bytes())
    listing = candidate["kind_scheduled_listing_date"]
    if datetime.now(KST) < listing_close(listing):
        raise ValueError("Listing session has not closed yet")
    key = provider_key("KRX_AUTH_KEY", args.provider_env)
    with TemporaryDirectory() as scratch:
        sources = {market: read_day(listing, market, key, Path(scratch)) for market in ENDPOINTS}
    matches = [(market, source) for market, source in sources.items()
               if any(row["ISU_CD"] == prediction["stock_code"] for row in source["rows"])]
    if len(matches) != 1:
        raise ValueError("Model A stock must exist in exactly one KRX listing-day market")
    market, source = matches[0]
    result = score(prediction, candidate["name"], offer, listing, market, source, datetime.now(KST))
    write_score(args.output, {**result, "prediction_sha256": hashlib.sha256(raw).hexdigest(),
                             "registry_sha256": prediction["registry_sha256"],
                             "evidence_sha256": prediction["evidence_sha256"]})


if __name__ == "__main__":
    main()
