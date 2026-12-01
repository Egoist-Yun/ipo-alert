"""Record and score Model A2 (Model A plus the demand-forecast lockup ratio) next to the fixed Model A rule."""

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import numpy as np

import run_model_a_45_forward as trial
from audit_ipo_cohort import ROOT
from collect_ipo_cohort import KST
from compare_model_a_inputs import config, fit_predict
from evaluate_ipo_holdout import locked_inputs
from evaluate_model_a_baseline import DOCS, eligible_history, kst_timestamp, make_samples
from evaluate_model_a_subscription_risk import DOCS as RISK_DOCS, extra_samples, read_csv
from export_ipo_forward_records import encode, write_immutable_json
from bs4 import BeautifulSoup
from ipo.collect import detail_url
from ipo.fetch import get_html
from ipo.parse import _label_value, parse_detail
from record_model_a_forward_prediction import digest

DIRECTORY = DOCS / "ipo-model-a2-forward"
SNAPSHOT_SCHEMA = "model_a2_lockup_snapshot_v1"
PREDICTION_SCHEMA = "model_a2_forward_prediction_v1"
PROTOCOL_V1 = DOCS / "ipo-step-07-model-a2-forward-protocol.json"
PROTOCOL = DOCS / "ipo-step-07-model-a2-forward-protocol-v2.json"
A_PROTOCOL = DOCS / "ipo-step-07-model-a-45-forward-protocol.json"
LOCKUP_CSV = DOCS / "ipo-step-07-model-a2-lockup.csv"
RISK = DOCS / "ipo-step-07-model-a-subscription-risk.json"
PROTOCOL_SCHEMA = "model_a2_forward_protocol_v2"
FEATURES = ["log_offer", "log_institutional_competition", "lockup_pct"]
THRESHOLDS = [0.45, 0.25]
SOURCES = ("docs/ipo-step-07-model-a2-lockup.csv", "data/history.json",
           "scripts/run_model_a2_forward.py", "scripts/build_model_a2_lockup.py")
LIVE_SOURCE = "data/history.json"
EXPLORATORY_NOTE =("A2 변수는 이미 평가에 쓴 43종을 본 뒤 정했다. 예정 유통비율은 학습 117종 중 90종 결측으로 제외했고, "
                    "시장 분위기 변수는 두 표본에서 개선 방향이 엇갈려 제외했다. 이 43종 결과는 검증이 아니라 탐색이다.")


def design(offer, competition, lockup):
    return np.array([np.log(offer), np.log(competition), lockup], dtype=float)


def fit_loss_probability(train, losses, query, baseline):
    """L2 logistic loss probability; lockup gaps in training are filled with the training median."""
    train, query = np.array(train, dtype=float), np.array(query, dtype=float)
    gaps = np.isnan(train[:, 2])
    if gaps.all():
        raise ValueError("No training IPO has a lockup ratio")
    train[gaps, 2] = np.median(train[~gaps, 2])
    if np.isnan(query).any():
        raise ValueError("The new IPO has no lockup ratio")
    losses = np.asarray(losses, dtype=float)
    if losses.min() == losses.max():
        return baseline
    center, spread = train.mean(axis=0), train.std(axis=0)
    spread[spread == 0] = 1
    scaled, point = (train - center) / spread, (query - center) / spread
    matrix = np.column_stack((np.ones(len(scaled)), scaled))
    penalty = np.diag([0.0] + [config.LOGIT_ALPHA] * scaled.shape[1])
    weights = np.zeros(matrix.shape[1])
    for _ in range(50):
        probability = 1 / (1 + np.exp(-np.clip(matrix @ weights, -30, 30)))
        update = np.linalg.solve((matrix.T * (probability * (1 - probability) + 1e-6)) @ matrix + penalty,
                                 matrix.T @ (probability - losses) + penalty @ weights)
        weights -= update
        if np.max(np.abs(update)) < 1e-7:
            break
    else:
        raise ValueError("Regularized logistic regression did not converge")
    score = np.clip(weights[0] + point @ weights[1:], -30, 30)
    return float(np.clip(1 / (1 + np.exp(-score)), config.PROB_CLIP, 1 - config.PROB_CLIP))


def read_lockups(path=LOCKUP_CSV):
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["stock_code"]: float(row["lockup_pct"]) if row["lockup_pct"] else np.nan
                for row in csv.DictReader(handle)}


def replay():
    """Re-score the 43 IPOs already used for Model A with and without the lockup ratio (exploratory)."""
    _, _, holdout, cohorts = locked_inputs()
    pool = {row["code"]: row for row in cohorts["model_a"][1]}
    lockups = read_lockups()
    risk = json.loads(RISK.read_bytes())
    candidates = json.loads((RISK_DOCS / "ipo-step-07-model-b-unused-history.json").read_bytes())
    used = {row["code"] for row in cohorts["model_a"][1] + holdout}
    used.update(row["stock_code"] for row in
                json.loads((RISK_DOCS / "ipo-step-04-model-b-pilots.json").read_bytes())["rows"])
    extras, _ = extra_samples(candidates["rows"], read_csv(RISK_DOCS / "ipo-step-04-kind-cohort.csv"), used,
                              cohorts["model_a"][1])
    features = {row["code"]: row["features"] for row in holdout}
    features.update({row["code"]: row["features"] for row in make_samples({"rows": extras}, [])})
    result = {}
    for name, cohort in risk["cohorts"].items():
        a, a2, labels = [], [], []
        for row in cohort["rows"]:
            training = [pool[label["stock_code"]] for label in row["training_labels"]]
            returns = np.array([item["returns"][0] for item in training])
            base = row["predictions"]["historical_frequency"]["loss_probability"]
            offer, competition = features[row["stock_code"]]
            p_a = fit_predict(np.array([item["features"] for item in training]), returns, (offer, competition), base)[1]
            lockup = np.array([lockups[item["code"]] for item in training])
            query = lockups[row["stock_code"]]
            if np.isnan(query):
                query = np.nanmedian(lockup)
            train = np.array([design(*item["features"], value) for item, value in zip(training, lockup, strict=True)])
            a.append(p_a)
            a2.append(fit_loss_probability(train, returns < 0, design(offer, competition, query), base))
            labels.append(float(row["actual_loss"]))
        labels = np.array(labels)
        result[name] = {"brier_a": float(np.mean((np.array(a) - labels) ** 2)),
                        "brier_a2": float(np.mean((np.array(a2) - labels) ** 2)), "n": len(labels)}
    return result


def freeze(path=None, now=None):
    path = path or PROTOCOL
    if path.exists():
        raise ValueError("The Model A2 protocol is already frozen")
    protocol = {"schema": PROTOCOL_SCHEMA, "frozen_at_kst": (now or datetime.now(KST)).isoformat(timespec="seconds"),
                "features": FEATURES, "thresholds": THRESHOLDS, "primary_metric": "brier",
                "a_protocol_sha256": digest(A_PROTOCOL), "supersedes_protocol_sha256": digest(PROTOCOL_V1),
                "source_sha256": {name: digest(ROOT / name) for name in SOURCES},
                "exploratory_note": EXPLORATORY_NOTE}
    write_immutable_json(path, protocol)
    return protocol


def setup():
    protocol = json.loads(PROTOCOL.read_bytes())
    if (protocol["schema"], protocol["features"], protocol["thresholds"], protocol["primary_metric"]) != (
            PROTOCOL_SCHEMA, FEATURES, THRESHOLDS, "brier"):
        raise ValueError("The preregistered Model A2 rule differs")
    if protocol["supersedes_protocol_sha256"] != digest(PROTOCOL_V1):
        raise ValueError("The superseded Model A2 v1 protocol differs")
    if protocol["a_protocol_sha256"] != digest(A_PROTOCOL):
        raise ValueError("The Model A protocol differs from the one Model A2 was frozen against")
    # data/history.json is rewritten by the live collector; its hash is recorded at freeze time, but the frozen CSV
    # derived from it is what the forecasts depend on.
    if {k: v for k, v in protocol["source_sha256"].items() if k != LIVE_SOURCE} != {
            name: digest(ROOT / name) for name in SOURCES if name != LIVE_SOURCE}:
        raise ValueError("Preregistered Model A2 source files differ")
    return protocol


def normal_name(name):
    return "".join(name.split())


def capture(code, no_38, directory, a_directory, health, now=None):
    """Save the lockup ratio from the 38 detail page once its demand-forecast result is out, before subscription."""
    saved = trial.read_forecast(a_directory / f"{code}-prediction.json", health)
    url = detail_url(no_38)
    html = get_html(url)
    fetched = now or datetime.now(KST)
    page = parse_detail(html)
    name = _label_value(BeautifulSoup(html, "html.parser"), "종목명") or ""
    if normal_name(name) != normal_name(saved["name"]):
        raise ValueError("The 38 page name differs from the Model A forecast name")
    if page["inst_competition"] is None or page["final_price"] is None:
        raise ValueError("38 page has no demand-forecast result yet; nothing was saved")
    if page["final_price"] != saved["offer_krw"]:
        raise ValueError("The 38 page offer price differs from the Model A forecast")
    expected = Decimal(saved["evidence"]["matched_source_values"]["institutional_competition"]["value"])
    if abs(Decimal(str(page["inst_competition"])) - expected) > max(Decimal("0.01"), expected / 1000):
        raise ValueError("The 38 page institutional competition differs from the DART value in the Model A forecast")
    if page["lockup_pct"] is None:
        raise ValueError("The 38 page shows no lockup ratio; nothing was saved")
    directory.mkdir(parents=True, exist_ok=True)
    write_immutable_json(directory / f"{code}-lockup.json", {
        "schema": SNAPSHOT_SCHEMA, "stock_code": code, "source_url": url,
        "fetched_at_kst": fetched.isoformat(), "html_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
        "lockup_pct": page["lockup_pct"]})


def predict(a_path, snapshot_path, issued_at, protocol, health):
    saved = trial.read_forecast(a_path, health)
    snapshot = json.loads(snapshot_path.read_bytes())
    code, cutoff = saved["stock_code"], kst_timestamp(saved["cutoff_kst"])
    if snapshot["schema"] != SNAPSHOT_SCHEMA or snapshot["stock_code"] != code or snapshot["lockup_pct"] is None:
        raise ValueError("Lockup snapshot is invalid or belongs to another IPO")
    if kst_timestamp(snapshot["fetched_at_kst"]) >= cutoff:
        raise ValueError("Lockup snapshot was fetched at or after the cutoff")
    if not kst_timestamp(protocol["frozen_at_kst"]) <= issued_at < cutoff:
        raise ValueError("A2 forecast is outside the window between preregistration and the cutoff")
    if kst_timestamp(snapshot["fetched_at_kst"]) > issued_at:
        raise ValueError("Lockup snapshot was fetched after the forecast was issued")
    past = eligible_history(health[1], kst_timestamp(saved["issued_at_kst"]), 0, trial.TIMING)
    if len(past) != saved["training_ipos"]:
        raise ValueError("A2 training IPOs differ from the Model A forecast")
    table = read_lockups()
    if any(row["code"] not in table for row in past):
        raise ValueError("A training IPO is missing from the lockup CSV")
    returns = np.array([row["returns"][0] for row in past])
    lockups = np.array([table[row["code"]] for row in past])
    competition = float(Decimal(saved["evidence"]["matched_source_values"]["institutional_competition"]["value"]))
    train = np.array([design(*row["features"], value) for row, value in zip(past, lockups, strict=True)])
    baseline = saved["predictions"]["historical_frequency"]["loss_probability"]
    probabilities = {"model_a": saved["predictions"]["model_a"]["loss_probability"],
                     "model_a2": fit_loss_probability(train, returns < 0, design(
                         saved["offer_krw"], competition, snapshot["lockup_pct"]), baseline)}
    return {"schema": PREDICTION_SCHEMA, "protocol_sha256": digest(PROTOCOL), "stock_code": code,
            "issued_at_kst": issued_at.isoformat(), "cutoff_kst": saved["cutoff_kst"],
            "a_prediction_sha256": digest(a_path), "lockup_snapshot_sha256": digest(snapshot_path),
            "training_ipos": len(past), "lockup_imputed_training": int(np.isnan(lockups).sum()),
            "predictions": probabilities,
            "skip": {str(level): {name: value >= level for name, value in probabilities.items()}
                     for level in THRESHOLDS}}


def rule_summary(rows, name, level):
    gains = [Decimal(trial.ALLOCATION_KRW) * (row["open_krw"] - row["offer_krw"]) / row["offer_krw"]
             for row in rows if row["predictions"][name] >= level]
    avoided, missed = -sum(value for value in gains if value < 0), sum(value for value in gains if value > 0)
    return {"skipped": len(gains), "avoided_losses": sum(value < 0 for value in gains),
            "loss_avoided_krw": float(avoided), "profit_missed_krw": float(missed),
            "delta_vs_all_krw": float(avoided - missed)}


def report(directory, a_directory, protocol, health):
    saved = {}
    for path in sorted(directory.glob("*-prediction.json")):
        stored = json.loads(path.read_bytes())
        code = stored["stock_code"]
        if path.name != f"{code}-prediction.json":
            raise ValueError("A2 forecast filename and security differ")
        a_path, snapshot_path = a_directory / f"{code}-prediction.json", directory / f"{code}-lockup.json"
        if digest(a_path) != stored["a_prediction_sha256"]:
            raise ValueError("A forecast hash differs")
        if digest(snapshot_path) != stored["lockup_snapshot_sha256"]:
            raise ValueError("Lockup snapshot hash differs")
        if stored != predict(a_path, snapshot_path, kst_timestamp(stored["issued_at_kst"]), protocol, health):
            raise ValueError(f"Stored A2 forecast differs from the frozen replay: {path.name}")
        saved[code] = stored
    a_records = {row["stock_code"]: row for row in trial.report(a_directory, health)["records"]}
    rows = [{**a_records[code], "predictions": stored["predictions"]} for code, stored in saved.items()
            if a_records[code]["status"] == "scored"]
    brier = {name: float(np.mean([(row["predictions"][name] - row["actual_loss"]) ** 2 for row in rows]))
             if rows else None for name in ("model_a", "model_a2")}
    return {"schema": "model_a2_forward_report_v1", "protocol_sha256": digest(PROTOCOL), "forecasts": len(saved),
            "scored": len(rows), "brier_a": brier["model_a"], "brier_a2": brier["model_a2"],
            "rules_045": {name: rule_summary(rows, name, 0.45) for name in ("model_a", "model_a2")},
            "rules_025": {name: rule_summary(rows, name, 0.25) for name in ("model_a", "model_a2")},
            "a_scored_without_a2": sum(row["status"] == "scored" and code not in saved
                                       for code, row in a_records.items()),
            "records": [{"stock_code": code, "status": a_records[code]["status"], "predictions": stored["predictions"],
                         "skip": stored["skip"]} for code, stored in saved.items()]}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=DIRECTORY)
    cli.add_argument("--a-directory", type=Path, default=trial.DIRECTORY)
    commands = cli.add_subparsers(dest="mode", required=True)
    commands.add_parser("freeze")
    grab = commands.add_parser("capture")
    grab.add_argument("stock_code")
    grab.add_argument("no_38", type=int)
    forecast = commands.add_parser("predict")
    forecast.add_argument("stock_code")
    commands.add_parser("report")
    args = cli.parse_args()
    code = getattr(args, "stock_code", "").upper()
    if code and not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        cli.error("Invalid KRX security code")
    try:
        if args.mode == "freeze":
            sys.stdout.buffer.write(encode(freeze()))
            return
        protocol, health = setup(), trial.setup()
        if args.mode == "capture":
            capture(code, args.no_38, args.directory, args.a_directory, health)
            return
        if args.mode == "predict":
            args.directory.mkdir(parents=True, exist_ok=True)
            saved = predict(args.a_directory / f"{code}-prediction.json", args.directory / f"{code}-lockup.json",
                            datetime.now(KST), protocol, health)
            write_immutable_json(args.directory / f"{code}-prediction.json", saved)
        sys.stdout.buffer.write(encode(report(args.directory, args.a_directory, protocol, health)))
    except ValueError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
