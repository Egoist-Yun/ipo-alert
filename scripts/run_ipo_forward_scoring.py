"""Score the eligible records for one IPO, refresh the snapshot and print performance."""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from collect_ipo_cohort import KST
from export_ipo_forward_records import DOCS, encode, export
from refresh_ipo_forward_records import DEFAULT_OUTPUT, refresh
from score_ipo_exit_shadow import market_close
from score_model_a_forward_prediction import listing_close
from score_model_b_forward_prediction import market_open
from summarize_ipo_forward_performance import summarize

SCRIPTS = Path(__file__).resolve().parent
SCORE_MODELS = ("model_b", "exit_shadow", "model_a")


def score_command(record, directory, provider_env):
    sources = record["sources"]
    forecast = directory / sources["forecast"]["file"]
    evidence = directory / sources["evidence"]["file"]
    registry = directory / sources["registry"]["file"]
    model = record["model"]
    if model in {"model_a", "model_b"}:
        if not forecast.name.endswith("-prediction.json"):
            raise ValueError("Forecast filename must end with -prediction.json")
        scorer = f"score_{model}_forward_prediction.py"
        inputs = [forecast, evidence]
        output = forecast.with_name(forecast.name.removesuffix("-prediction.json") + "-score.json")
    else:
        scorer = "score_ipo_exit_shadow.py"
        inputs = [forecast, directory / sources["original_prediction"]["file"], evidence]
        output = forecast.with_name(forecast.stem + "-score.json")
    command = [sys.executable, "-B", str(SCRIPTS / scorer), *map(str, inputs), str(output), "--registry", str(registry)]
    if provider_env is not None:
        command.extend(("--provider-env", str(provider_env)))
    return command


def run(stock_code, directory, provider_env=None):
    records = [record for record in export(directory)["records"]
               if record["stock_code"] == stock_code and record["model"] in SCORE_MODELS]
    if not records:
        raise ValueError(f"No supported forward forecast for {stock_code}")
    now = datetime.now(KST)
    failed = False
    for record in sorted(records, key=lambda row: SCORE_MODELS.index(row["model"])):
        model = record["model"]
        if record["status"] == "scored":
            print(f"{model}: existing score verified", file=sys.stderr)
            continue
        if model == "model_a":
            if record["scheduled_listing_date"] is None:
                print("model_a: no listing date in the registered forecast", file=sys.stderr)
                continue
            starts_at = listing_close(record["scheduled_listing_date"])
        else:
            starts_at = (market_open if model == "model_b" else market_close)(record)
        if now < starts_at:
            print(f"{model}: waiting until {starts_at.isoformat()}", file=sys.stderr)
            continue
        command = score_command(record, directory, provider_env)
        completed = subprocess.run(command, stdout=sys.stderr, check=False)
        failed |= completed.returncode != 0
        status = "created score" if completed.returncode == 0 else "scoring failed"
        print(f"{model}: {status}", file=sys.stderr)

    output = directory / DEFAULT_OUTPUT.name
    refresh(directory, output)
    raw = output.read_bytes()
    performance = summarize(json.loads(raw), hashlib.sha256(raw).hexdigest())
    return performance, failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_code", help="Stock code from a saved forward forecast")
    parser.add_argument("--directory", type=Path, default=DOCS, help="Directory containing the forecast artifacts")
    parser.add_argument("--provider-env", type=Path)
    args = parser.parse_args()
    try:
        performance, failed = run(args.stock_code.strip().upper(), args.directory, args.provider_env)
        report = encode(performance)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Forward scoring interrupted: {error}\n")
    sys.stdout.buffer.write(report)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
