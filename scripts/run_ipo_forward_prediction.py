"""Register verified Model B evidence and record the two prospective forecasts."""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from collect_ipo_cohort import KST
from export_ipo_forward_records import DOCS, artifact_paths, encode, export
from record_model_b_forward_prediction import (
    digest,
    require_frozen_sources,
    verified_features,
)
from refresh_ipo_forward_records import DEFAULT_OUTPUT, refresh

SCRIPTS = Path(__file__).resolve().parent
REGISTRY_NAME = "ipo-step-05-model-b-forward-intake.json"
WATCH_STATUSES = {
    "watch_pending_official_identity_and_results",
    "watch_pending_kind_listing_and_results",
}


def register(registry, evidence, issued_at):
    kind = evidence["kind"]
    rows = registry["rows"]
    by_identity = [row for row in rows if row["name"] == kind["name"] or row.get("stock_code") == evidence["stock_code"]]
    if len(by_identity) != 1:
        raise ValueError("Evidence must match one IPO in the base registry")
    candidate = by_identity[0]
    if candidate["status"] not in WATCH_STATUSES | {"awaiting_verified_inputs"}:
        raise ValueError("IPO is outside the eligible forward cohort")
    identity = {"name": kind["name"], "market": kind["market"], "stock_code": evidence["stock_code"],
                "corp_code": evidence["corp_code"]}
    if any(candidate.get(key) not in (None, value) for key, value in identity.items()):
        raise ValueError("Evidence differs from the candidate's registered identity")
    if candidate["status"] == "awaiting_verified_inputs":
        return registry
    registered = {**candidate, **identity, "status": "awaiting_verified_inputs",
                  "listing_date": kind["listing_date"], "registered_at_kst": issued_at.isoformat()}
    return {**registry, "rows": [registered if row is candidate else row for row in rows]}


def run_recorder(script, inputs, registry):
    command = [sys.executable, "-B", str(SCRIPTS / script), *map(str, inputs), "--registry", str(registry)]
    subprocess.run(command, check=True)


def run(evidence_path, directory, base_registry):
    paths = artifact_paths(directory)
    if evidence_path not in paths:
        raise ValueError("Place the evidence JSON in the forward record directory with its standard filename")
    evidence_bytes = evidence_path.read_bytes()
    evidence = json.loads(evidence_bytes)
    if evidence["schema"] != "model_b_forward_evidence_v1":
        raise ValueError("Unsupported Model B evidence schema")
    code = evidence["stock_code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        raise ValueError("Invalid official stock code")
    prefix = f"ipo-step-05-model-b-forward-{code}"
    if evidence_path.name != f"{prefix}-evidence.json":
        raise ValueError(f"Expected evidence name {prefix}-evidence.json")
    output = directory / DEFAULT_OUTPUT.name
    forecasts = [row for row in export(directory)["records"]
                 if row["stock_code"] == code and row["model"] in {"model_b", "exit_shadow"}]
    prediction_rows = [row for row in forecasts if row["model"] == "model_b"]
    shadow_rows = [row for row in forecasts if row["model"] == "exit_shadow"]
    if len(prediction_rows) > 1 or len(shadow_rows) > 1:
        raise ValueError("IPO has multiple forward records for the same model")
    existing = prediction_rows[0]["sources"] if prediction_rows else None
    if existing and existing["evidence"]["sha256"] != digest(evidence_path):
        raise ValueError("Existing prediction is linked to different evidence")
    if existing and shadow_rows:
        shadow = shadow_rows[0]["sources"]
        if shadow["original_prediction"]["sha256"] != existing["forecast"]["sha256"]:
            raise ValueError("Existing exit-rule record is linked to a different prediction")
        refresh(directory, output)
        return code, False

    prediction = directory / (existing["forecast"]["file"] if existing else f"{prefix}-prediction.json")
    registry = directory / (existing["registry"]["file"] if existing else f"{prefix}-intake.json")
    shadow = directory / f"ipo-step-07-exit-shadow-{code}.json"
    with TemporaryDirectory(dir=directory) as scratch:
        work = Path(scratch)
        staged_evidence = work / evidence_path.name
        staged_evidence.write_bytes(evidence_bytes)
        staged_registry = registry
        if not registry.exists():
            issued_at = datetime.now(KST)
            data = json.loads(base_registry.read_bytes())
            require_frozen_sources(data)
            data = register(data, evidence, issued_at)
            verified_features(data, evidence, issued_at)
            staged_registry = work / registry.name
            staged_registry.write_bytes(encode(data))
        staged_prediction = prediction
        if not existing:
            staged_prediction = work / prediction.name
            run_recorder("record_model_b_forward_prediction.py", [staged_evidence, staged_prediction], staged_registry)
        staged_shadow = work / shadow.name
        run_recorder("record_ipo_exit_shadow.py", [staged_prediction, staged_evidence, staged_shadow], staged_registry)
        if evidence_path.read_bytes() != evidence_bytes:
            raise ValueError("Evidence changed while recording forecasts")
        # Hard links publish whole files and fail if the destination already exists.
        if staged_registry != registry:
            registry.hardlink_to(staged_registry)
        if staged_prediction != prediction:
            prediction.hardlink_to(staged_prediction)
        shadow.hardlink_to(staged_shadow)
    refresh(directory, output)
    return code, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_code", help="Stock code from a verified Model B evidence file")
    parser.add_argument("--directory", type=Path, default=DOCS)
    parser.add_argument("--registry", type=Path, help="Base candidate registry with the original hashes")
    args = parser.parse_args()
    code = args.stock_code.strip().upper()
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        parser.error("Invalid official stock code")
    evidence = args.directory / f"ipo-step-05-model-b-forward-{code}-evidence.json"
    try:
        code, created = run(evidence, args.directory, args.registry or args.directory / REGISTRY_NAME)
    except (AttributeError, KeyError, OSError, subprocess.CalledProcessError, TypeError, ValueError) as error:
        parser.exit(1, f"Forward prediction interrupted: {error}\n")
    print(f"{code}: prospective records created" if created else f"{code}: existing records reused")


if __name__ == "__main__":
    main()
