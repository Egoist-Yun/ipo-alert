"""Score an immutable Model B prediction against the KRX listing-day open."""

import argparse
import hashlib
import json
import re
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from audit_ipo_cohort import normalize
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import BASE, ENDPOINTS, prices, provider_key, read_day
from evaluate_model_a_baseline import kst_timestamp, make_samples, read_csv
from export_ipo_forward_records import write_immutable_json as write_score
from record_model_b_forward_prediction import (
    REGISTRY,
    ROOT,
    SOURCES,
    predict,
    require_frozen_sources,
)


def market_open(prediction):
    cutoff = kst_timestamp(prediction["cutoff_kst"])
    if cutoff.time() != time.min:
        raise ValueError("Unexpected prelisting cutoff")
    return datetime.combine(cutoff.date(), time(9), KST)


def verify_prediction(prediction, evidence_path, registry_path):
    documents = {"evidence_sha256": evidence_path.read_bytes(), "registry_sha256": registry_path.read_bytes()}
    hashes = {key: hashlib.sha256(raw).hexdigest() for key, raw in documents.items()}
    if any(prediction[key] != value for key, value in hashes.items()):
        raise ValueError("Evidence or registry differs from the recorded prediction")
    registry = json.loads(documents["registry_sha256"])
    evidence = json.loads(documents["evidence_sha256"])
    require_frozen_sources(registry)
    batch = json.loads((ROOT / SOURCES[0]).read_bytes())
    historical = make_samples(batch, read_csv(ROOT / SOURCES[1]) + read_csv(ROOT / SOURCES[2]))
    matched = json.loads((ROOT / SOURCES[3]).read_bytes())
    recorded = predict(registry, evidence, kst_timestamp(prediction["issued_at_kst"]), historical, matched)
    if prediction != {**recorded, **hashes}:
        raise ValueError("Stored prediction differs from the frozen replay")
    return evidence["kind"]["market"]


def verified_quote(prediction, market, source, scored_at):
    opening = market_open(prediction)
    if scored_at < opening:
        raise ValueError("Listing session has not opened yet")
    if not opening <= kst_timestamp(source["retrieved_at_kst"]) <= scored_at:
        raise ValueError("KRX data retrieval is outside the scoring window")
    expected = BASE + ENDPOINTS[market] + "?" + urlencode({"basDd": opening.strftime("%Y%m%d")})
    if source["url"] != expected or not re.fullmatch(r"[0-9a-f]{64}", source["source_sha256"]):
        raise ValueError("KRX source differs from the listing date or market")
    code = prediction["stock_code"]
    quote = prices(source, code, market)
    if not quote:
        raise ValueError("KRX did not return exactly one listing-day row for the stock")
    source_row = next(row for row in source["rows"] if row["ISU_CD"] == code)
    if (source_row["BAS_DD"].replace("-", "") != opening.strftime("%Y%m%d")
            or normalize(quote["name_at_krx"] or "") != normalize(prediction["name"])):
        raise ValueError("KRX trading date or issuer differs from the recorded prediction")
    return quote


def score(prediction, market, source, scored_at):
    quote = verified_quote(prediction, market, source, scored_at)
    listing_date = market_open(prediction).date().isoformat()
    actual_return = float(Decimal(quote["open_krw"]) / prediction["offer_price_krw"] - 1)
    loss = actual_return < 0
    metrics = {
        key: {"absolute_error": abs(forecast["return"] - actual_return),
              "brier": (forecast["loss_probability"] - loss) ** 2}
        for key, forecast in prediction["predictions"].items()
    }
    return {
        "schema": "model_b_forward_score_v1", "target": prediction["target"],
        "stock_code": prediction["stock_code"], "name": prediction["name"], "market": market, "listing_date": listing_date,
        "scored_at_kst": scored_at.isoformat(), "prediction_issued_at_kst": prediction["issued_at_kst"],
        "offer_price_krw": prediction["offer_price_krw"], "krx_open_krw": quote["open_krw"],
        "krx_evidence": {key: quote[key] for key in ("url", "retrieved_at_kst", "source_sha256")},
        "actual_return": actual_return, "actual_loss": loss, "metrics": metrics,
        "four_minus_two_absolute_error": metrics["four_inputs"]["absolute_error"] - metrics["two_inputs"]["absolute_error"],
        "training_ipos": len(prediction["training_stock_codes"]),
        "retail_competition": prediction["retail_competition"],
        "training_retail_competition_range": prediction["training_retail_competition_range"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prediction", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path, help="New JSON file for the scored prediction")
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    parser.add_argument("--provider-env", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    original = args.prediction.read_bytes()
    prediction = json.loads(original)
    opening = market_open(prediction)
    if datetime.now(KST) < opening:
        raise ValueError("Listing session has not opened yet")
    market = verify_prediction(prediction, args.evidence, args.registry)
    key = provider_key("KRX_AUTH_KEY", args.provider_env)
    with TemporaryDirectory() as scratch:
        source = read_day(opening.date().isoformat(), market, key, Path(scratch))
    result = score(prediction, market, source, datetime.now(KST))
    payload = {**result, "prediction_sha256": hashlib.sha256(original).hexdigest(),
               "registry_sha256": prediction["registry_sha256"], "evidence_sha256": prediction["evidence_sha256"]}
    write_score(args.output, payload)


if __name__ == "__main__":
    main()
