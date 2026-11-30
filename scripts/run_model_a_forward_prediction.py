"""Record a verified pre-subscription Model A forecast and refresh the shared snapshot."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from export_ipo_forward_records import DOCS, artifact_paths, export, only_row
from record_model_a_forward_prediction import DEFAULT_REGISTRY
from refresh_ipo_forward_records import DEFAULT_OUTPUT, refresh

RECORDER = Path(__file__).resolve().with_name("record_model_a_forward_prediction.py")


def run(evidence_path, registry_path, directory):
    artifacts = artifact_paths(directory)
    if evidence_path not in artifacts or registry_path not in artifacts:
        raise ValueError("Model A evidence and registry must be named forward JSON files in the record directory")
    registry_raw = registry_path.read_bytes()
    evidence_raw = evidence_path.read_bytes()
    registry_hash = hashlib.sha256(registry_raw).hexdigest()
    evidence_hash = hashlib.sha256(evidence_raw).hexdigest()
    registry, evidence = json.loads(registry_raw), json.loads(evidence_raw)
    if registry["schema"] != "model_a_forward_intake_v1":
        raise ValueError("Unsupported Model A registry schema")
    code = evidence["stock_code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        raise ValueError("Invalid official stock code")
    snapshot = directory / DEFAULT_OUTPUT.name
    records = export(directory)["records"]
    for record in records:
        if record["model"] != "model_a":
            continue
        sources = record["sources"]
        original = json.loads((directory / sources["forecast"]["file"]).read_bytes())
        if record["stock_code"] != code and original["kind_process_id"] != evidence["kind_process_id"]:
            continue
        if sources["evidence"]["sha256"] != evidence_hash or sources["registry"]["sha256"] != registry_hash:
            raise ValueError("A Model A forecast already exists for this stock or offering with different source files")
        refresh(directory, snapshot)
        return code, False

    candidate = only_row(registry["rows"], "kind_process_id", evidence["kind_process_id"])
    if candidate["kind_offer_price_krw"] is None:
        raise ValueError("A registry snapshot with a confirmed KIND offer price is required")
    if (candidate["kind_offer_price_krw"] != evidence["kind_offer_price_krw"]
            or candidate["kind_url"] != evidence["public_evidence"]["kind_url"]):
        raise ValueError("KIND offer price or source differs from the Model A registry")
    output = directory / f"ipo-step-05-model-a-forward-{code}-prediction.json"
    with TemporaryDirectory(dir=directory) as scratch:
        staging = Path(scratch)
        staged_evidence = staging / "evidence.json"
        staged_registry = staging / "registry.json"
        staged_output = staging / output.name
        staged_evidence.write_bytes(evidence_raw)
        staged_registry.write_bytes(registry_raw)
        subprocess.run([
            sys.executable, "-B", str(RECORDER), str(staged_evidence), str(staged_output),
            "--registry", str(staged_registry),
        ], check=True)
        if evidence_path.read_bytes() != evidence_raw or registry_path.read_bytes() != registry_raw:
            raise ValueError("Model A sources changed while recording the forecast")
        output.hardlink_to(staged_output)
    refresh(directory, snapshot)
    return code, True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--directory", type=Path, default=DOCS)
    args = parser.parse_args()
    directory = args.directory.resolve()
    registry = args.registry.resolve() if args.registry is not None else directory / DEFAULT_REGISTRY.name
    try:
        code, created = run(args.evidence.resolve(), registry, directory)
    except (AttributeError, KeyError, OSError, subprocess.CalledProcessError, TypeError, ValueError) as error:
        parser.exit(1, f"Model A prediction interrupted: {error}\n")
    print(f"{code}: Model A forecast created" if created else f"{code}: existing Model A forecast reused")


if __name__ == "__main__":
    main()
