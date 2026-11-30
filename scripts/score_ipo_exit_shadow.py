"""Score the paired exit rules using the KRX listing-day open and close."""

import argparse
import hashlib
import json
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import record_ipo_exit_shadow as recorder
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import provider_key, read_day
from evaluate_model_a_baseline import kst_timestamp, make_samples, read_csv
from record_model_b_forward_prediction import REGISTRY, ROOT, SOURCES, digest
from score_model_b_forward_prediction import (
    market_open,
    verified_quote,
    verify_prediction,
    write_score,
)

SELL_COST_BPS = (0, 20)


def market_close(prediction):
    return datetime.combine(market_open(prediction).date(), time(15, 30), KST)


def verify_shadow(shadow, prediction, prediction_hash, evidence_path, registry_path):
    checksums = {
        "prediction_sha256": prediction_hash, "registry_sha256": digest(registry_path),
        "evidence_sha256": digest(evidence_path),
        "recorder_sha256": digest(Path(recorder.__file__)),
        "additional_price_evidence_sha256": digest(recorder.ADDITIONAL_PRICES),
    }
    if any(shadow[key] != expected for key, expected in checksums.items()):
        raise ValueError("Shadow evidence or recorder differs from the saved record")
    market = verify_prediction(prediction, evidence_path, registry_path)
    audit_path, prior_prices, more_prices, matched_path = [ROOT / source for source in SOURCES[:4]]
    batch = json.loads(audit_path.read_bytes())
    publications = read_csv(prior_prices) + read_csv(more_prices)
    past = make_samples(batch, publications)
    expanded = make_samples(batch, publications + read_csv(recorder.ADDITIONAL_PRICES))
    expected = recorder.record(
        json.loads(registry_path.read_bytes()), prediction, json.loads(evidence_path.read_bytes()),
        kst_timestamp(shadow["issued_at_kst"]), past, expanded, json.loads(matched_path.read_bytes()),
    )
    if shadow != {**expected, **checksums}:
        raise ValueError("Shadow decisions differ from the frozen replay")
    return market


def score(shadow, prediction, market, source, scored_at):
    close = market_close(prediction)
    if scored_at < close:
        raise ValueError("Listing session has not closed yet")
    if kst_timestamp(source["retrieved_at_kst"]) < close:
        raise ValueError("KRX response was retrieved before the listing session closed")
    quote = verified_quote(prediction, market, source, scored_at)
    offer = Decimal(prediction["offer_price_krw"])
    open_krw, close_krw = (Decimal(quote[key]) for key in ("open_krw", "close_krw"))
    decisions = {key: shadow["decisions"][key] for key in ("unguarded", "range_guarded")}
    changed = decisions["unguarded"] != decisions["range_guarded"]
    scenarios = {}
    for bps in SELL_COST_BPS:
        net = 1 - Decimal(bps) / 10_000
        exit_by_price = {"open": open_krw * net / offer - 1, "close": close_krw * net / offer - 1}
        returns = {name: exit_by_price[action] for name, action in decisions.items()}
        scenarios[str(bps)] = {
            "returns_from_offer_price": {name: float(value) for name, value in returns.items()},
            "range_guard_effect": float(returns["range_guarded"] - returns["unguarded"]) if changed else None,
        }
    return {
        "schema": "ipo_exit_shadow_score_v1", "stock_code": prediction["stock_code"], "name": prediction["name"],
        "listing_date": close.date().isoformat(), "market": market, "scored_at_kst": scored_at.isoformat(),
        "shadow_issued_at_kst": shadow["issued_at_kst"], "decisions": decisions, "decision_changed": changed,
        "outside_training_range": shadow["decisions"]["outside_training_range"],
        "open_krw": int(open_krw), "close_krw": int(close_krw), "offer_krw": int(offer),
        "expected_open_to_close": shadow["expected_open_to_close_return"],
        "actual_open_to_close": float(close_krw / open_krw - 1),
        "krx_evidence": {key: quote[key] for key in ("url", "retrieved_at_kst", "source_sha256")},
        "hypothetical_equal_sell_cost_bps": scenarios,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shadow", type=Path)
    parser.add_argument("prediction", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    parser.add_argument("--provider-env", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    original = args.prediction.read_bytes()
    prediction = json.loads(original)
    close = market_close(prediction)
    if datetime.now(KST) < close:
        raise ValueError("Listing session has not closed yet")
    shadow_raw = args.shadow.read_bytes()
    shadow = json.loads(shadow_raw)
    market = verify_shadow(shadow, prediction, hashlib.sha256(original).hexdigest(), args.evidence, args.registry)
    key = provider_key("KRX_AUTH_KEY", args.provider_env)
    with TemporaryDirectory() as scratch:
        source = read_day(close.date().isoformat(), market, key, Path(scratch))
    result = score(shadow, prediction, market, source, datetime.now(KST))
    payload = {**result, "shadow_sha256": hashlib.sha256(shadow_raw).hexdigest(),
               "prediction_sha256": shadow["prediction_sha256"]}
    write_score(args.output, payload)


if __name__ == "__main__":
    main()
