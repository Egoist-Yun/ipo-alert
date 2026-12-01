"""Record simple pre-subscription rules (R1, R2), subscription-period competition rates and KRX opening results."""

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from audit_ipo_cohort import ROOT

sys.path.insert(0, str(ROOT))
from bs4 import BeautifulSoup  # noqa: E402
from collect_ipo_cohort import KST  # noqa: E402
from collect_ipo_krx_daily import BASE, ENDPOINTS, provider_key, read_day  # noqa: E402
from evaluate_model_a_baseline import DOCS, kst_timestamp  # noqa: E402
from export_ipo_forward_records import encode, write_immutable_json  # noqa: E402
from ipo.collect import detail_url  # noqa: E402
from ipo.fetch import get_html  # noqa: E402
from ipo.parse import _label_value, parse_detail  # noqa: E402
from record_model_a_forward_prediction import digest  # noqa: E402
from run_model_a_45_forward import krx_open  # noqa: E402
from score_model_a_forward_prediction import listing_close  # noqa: E402

PROTOCOL_V1 = DOCS / "ipo-subscription-rule-protocol.json"
PROTOCOL = DOCS / "ipo-subscription-rule-protocol-v2.json"
DIRECTORY = DOCS / "ipo-subscription-rule"
PROTOCOL_SCHEMA = "subscription_rule_protocol_v2"
R1 = "inst_competition < 300 -> skip"
R2 = "lockup_pct < 5 and (final_price <= band_low or inst_competition < 300) -> flag"
SOURCES = ("scripts/run_subscription_rule.py",)
LABELS = ("day1_close", "day2_pm", "final")
MARGIN_KRW, CAP_FACTOR, FEE_KRW = 10_000_000, 2, 2_000


def decide(page):
    r1 = page["inst_competition"] < 300
    r2 = page["lockup_pct"] < 5 and (page["final_price"] <= page["band_low"] or page["inst_competition"] < 300)
    return {"r1_skip": r1, "r2_flag": r2}


def freeze(path=None, now=None):
    path = path or PROTOCOL
    if path.exists():
        raise ValueError("The subscription rule protocol is already frozen")
    protocol = {"schema": PROTOCOL_SCHEMA, "frozen_at_kst": (now or datetime.now(KST)).isoformat(timespec="seconds"),
                "r1": R1, "r2": R2, "supersedes_protocol_sha256": digest(PROTOCOL_V1), "source_sha256": {name: digest(ROOT / name) for name in SOURCES}}
    write_immutable_json(path, protocol)
    return protocol


def setup():
    protocol = json.loads(PROTOCOL.read_bytes())
    if (protocol["schema"], protocol["r1"], protocol["r2"]) != (PROTOCOL_SCHEMA, R1, R2):
        raise ValueError("The preregistered subscription rules differ")
    if protocol["supersedes_protocol_sha256"] != digest(PROTOCOL_V1):
        raise ValueError("The superseded subscription rule v1 protocol differs")
    if protocol["source_sha256"] != {name: digest(ROOT / name) for name in SOURCES}:
        raise ValueError("Preregistered subscription rule source differs")
    return protocol


def save(path, payload):
    try:
        write_immutable_json(path, payload)
    except FileExistsError:
        raise ValueError(f"{path.name} was already recorded") from None


def fetch_page(no_38, now=None):
    url = detail_url(no_38)
    html = get_html(url)
    soup = BeautifulSoup(html, "html.parser")
    return {"url": url, "html": html, "fetched": now or datetime.now(KST), "page": parse_detail(html),
            "name": _label_value(soup, "종목명") or "", "page_code": _label_value(soup, "종목코드") or "",
            "raw_competition": _label_value(soup, "청약경쟁률")}


def normal_code(code):
    return "".join(code.split()).upper()


def start_of(day):
    return datetime.combine(date.fromisoformat(day), time(0), KST)


def record_decision(code, no_38, directory, protocol, now=None):
    """Save the R1/R2 verdict from the 38 detail page once the demand-forecast result is out, before subscription."""
    got = fetch_page(no_38, now)
    page, fetched = got["page"], got["fetched"]
    needed = ("final_price", "band_low", "inst_competition", "lockup_pct", "sub_start", "sub_end", "listing_date")
    if page["inst_competition"] is None or page["inst_competition"] <= 0 or page["final_price"] is None:
        raise ValueError("38 page has no demand-forecast result yet; nothing was saved")
    if any(page[key] is None for key in needed):
        raise ValueError("38 page lacks a field the rules need; nothing was saved")
    if normal_code(got["page_code"]) != normal_code(code):
        raise ValueError("The 38 page stock code differs from the requested stock code; nothing was saved")
    if fetched >= start_of(page["sub_start"]):
        raise ValueError("The snapshot was taken at or after the subscription start")
    directory.mkdir(parents=True, exist_ok=True)
    save(directory / f"{code}-decision.json", {
        "schema": "subscription_rule_decision_v1", "protocol_sha256": digest(PROTOCOL), "stock_code": code,
        "page_stock_code": normal_code(got["page_code"]), "no_38": no_38, "name": got["name"],
        "source_url": got["url"], "fetched_at_kst": fetched.isoformat(),
        "html_sha256": hashlib.sha256(got["html"].encode("utf-8")).hexdigest(),
        **{key: page[key] for key in needed}, **decide(page)})


def read_decision(code, directory):
    path = directory / f"{code}-decision.json"
    if not path.exists():
        raise ValueError(f"No decision is recorded for {code}")
    return path, json.loads(path.read_bytes())


def record_competition(code, label, directory, now=None):
    """Save the retail competition rate shown on the 38 page during or right after subscription."""
    if label not in LABELS:
        raise ValueError(f"Unknown competition label: {label}")
    path, decision = read_decision(code, directory)
    got = fetch_page(decision["no_38"], now)
    fetched = got["fetched"]
    first, last = start_of(decision["sub_start"]), start_of(decision["sub_end"])
    window = {"day1_close": (first + timedelta(hours=16), last + timedelta(hours=12)),
              "day2_pm": (last + timedelta(hours=12), last + timedelta(hours=16)),
              "final": (last + timedelta(hours=16), start_of(decision["listing_date"]))}[label]
    if (first == last and label != "final") or not window[0] <= fetched < window[1]:
        raise ValueError(f"{label} must be recorded inside its time window")
    save(directory / f"{code}-competition-{label}.json", {
        "schema": "subscription_competition_v1", "decision_sha256": digest(path), "label": label,
        "fetched_at_kst": fetched.isoformat(), "html_sha256": hashlib.sha256(got["html"].encode("utf-8")).hexdigest(),
        "retail_competition": got["page"]["retail_competition"], "raw_text": got["raw_competition"] or None})


def score_file(code, directory, env, now=None):
    path, decision = read_decision(code, directory)
    now = now or datetime.now(KST)
    if now < listing_close(decision["listing_date"]):
        raise ValueError("Listing session has not closed yet")
    key = provider_key("KRX_AUTH_KEY", env)
    with TemporaryDirectory() as scratch:
        sources = {market: read_day(decision["listing_date"], market, key, Path(scratch)) for market in ENDPOINTS}
    matches = [(market, {**source, "rows": [row for row in source["rows"] if row["ISU_CD"] == code]})
               for market, source in sources.items() if any(row["ISU_CD"] == code for row in source["rows"])]
    if len(matches) != 1:
        raise ValueError("IPO must appear in exactly one KRX listing-day market")
    market, source = matches[0]
    opening = krx_open(listed(decision), market, source, now)
    save(directory / f"{code}-score.json", {
        "schema": "subscription_rule_score_v1", "decision_sha256": digest(path), "scored_at_kst": now.isoformat(),
        "market": market, "krx_source": source, "open_krw": opening})


def listed(decision):
    return {"stock_code": decision["stock_code"], "name": decision["name"], "listing_date": decision["listing_date"]}


def profit(final_price, opening, competition):
    """Report-only profit: equal-share assumption with a 10 million won margin and a flat fee."""
    if competition is None or competition <= 0:
        return None
    allocation = min(MARGIN_KRW / competition, CAP_FACTOR * MARGIN_KRW) + final_price
    return allocation * (opening / final_price - 1) - FEE_KRW


def rule_summary(rows, field):
    chosen = [row for row in rows if row[field]]
    losses = sum(row["actual_loss"] for row in rows)
    caught = sum(row["actual_loss"] for row in chosen)
    return {"skipped": len(chosen), "skipped_losses": caught,
            "precision": caught / len(chosen) if chosen else None, "recall": caught / losses if losses else None,
            "allocation_delta_krw": -sum(row["pnl_krw"] for row in chosen if row["pnl_krw"] is not None)}


def report(directory, protocol):
    rows, coverage = [], {label: {"recorded": 0, "with_value": 0} for label in LABELS}
    paths = sorted(directory.glob("*-decision.json"))
    codes = {path.name.removesuffix("-decision.json") for path in paths}
    if {path.name.split("-")[0] for path in directory.glob("*-score.json")} - codes or {
            path.name.split("-")[0] for path in directory.glob("*-competition-*.json")} - codes:
        raise ValueError("A score or competition record has no matching decision")
    for path in paths:
        decision = json.loads(path.read_bytes())
        code = decision["stock_code"]
        if path.name != f"{code}-decision.json" or decision["protocol_sha256"] != digest(PROTOCOL):
            raise ValueError("Decision file differs from the preregistered protocol")
        if {key: decision[key] for key in ("r1_skip", "r2_flag")} != decide(decision):
            raise ValueError("Decision verdict differs from its stored inputs")
        competition = {}
        for label in LABELS:
            record = directory / f"{code}-competition-{label}.json"
            if record.exists():
                saved = json.loads(record.read_bytes())
                if saved["decision_sha256"] != digest(path):
                    raise ValueError("Competition record and decision hashes differ")
                competition[label] = saved["retail_competition"]
                coverage[label]["recorded"] += 1
                coverage[label]["with_value"] += saved["retail_competition"] is not None
        row = {key: decision[key] for key in ("stock_code", "name", "r1_skip", "r2_flag", "final_price")}
        row.update(competition=competition, status="awaiting_krx", pnl_krw=None)
        score_path = directory / f"{code}-score.json"
        if score_path.exists():
            result = json.loads(score_path.read_bytes())
            if result["schema"] != "subscription_rule_score_v1" or result["decision_sha256"] != digest(path):
                raise ValueError("Score and decision hashes differ")
            opening = krx_open(listed(decision), result["market"], result["krx_source"],
                               kst_timestamp(result["scored_at_kst"]))
            if result["open_krw"] != opening:
                raise ValueError("Stored opening price differs from KRX evidence")
            row.update(status="scored", open_krw=opening, actual_return=opening / decision["final_price"] - 1,
                       actual_loss=opening < decision["final_price"],
                       pnl_krw=profit(decision["final_price"], opening, competition.get("final")))
        rows.append(row)
    scored = [row for row in rows if row["status"] == "scored"]
    return {"schema": "subscription_rule_report_v1", "protocol_sha256": digest(PROTOCOL), "decisions": len(rows),
            "scored": len(scored), "losses": sum(row["actual_loss"] for row in scored),
            "r1": rule_summary(scored, "r1_skip"), "r2": rule_summary(scored, "r2_flag"),
            "competition_coverage": coverage,
            "allocation_missing": sum(row["pnl_krw"] is None for row in scored), "records": rows}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--directory", type=Path, default=DIRECTORY)
    commands = cli.add_subparsers(dest="mode", required=True)
    commands.add_parser("freeze")
    decision = commands.add_parser("decide")
    decision.add_argument("stock_code")
    decision.add_argument("no_38", type=int)
    competition = commands.add_parser("competition")
    competition.add_argument("stock_code")
    competition.add_argument("label", choices=LABELS)
    score = commands.add_parser("score")
    score.add_argument("stock_code")
    score.add_argument("--provider-env", type=Path)
    commands.add_parser("report")
    args = cli.parse_args()
    code = getattr(args, "stock_code", "").upper()
    if code and not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        cli.error("Invalid KRX security code")
    try:
        if args.mode == "freeze":
            sys.stdout.buffer.write(encode(freeze()))
            return
        protocol = setup()
        if args.mode == "decide":
            record_decision(code, args.no_38, args.directory, protocol)
        elif args.mode == "competition":
            record_competition(code, args.label, args.directory)
        elif args.mode == "score":
            score_file(code, args.directory, args.provider_env)
        sys.stdout.buffer.write(encode(report(args.directory, protocol)))
    except ValueError as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
