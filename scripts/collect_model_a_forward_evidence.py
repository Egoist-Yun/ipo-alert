"""Collect Model A evidence from a registered KIND offering and finalized DART filing."""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from audit_ipo_cohort import normalize
from audit_ipo_dart_times import look_up
from collect_ipo_cohort import KST
from collect_ipo_dart_receipts import DART, EQUITY
from collect_ipo_krx_daily import provider_key
from collect_ipo_opendart import FIELDS, api, xml_members
from evaluate_model_a_baseline import kst_timestamp
from export_ipo_forward_records import encode, only_row, write_immutable_json

DART_DAILY = "https://dart1.fss.or.kr"


def registered_offering(registry, process, checked):
    if registry["schema"] != "model_a_forward_intake_v1":
        raise ValueError("Unsupported Model A registry")
    row = only_row(registry["rows"], "kind_process_id", process)
    if row["status"] != "awaiting_verified_inputs" or checked >= kst_timestamp(row["cutoff_kst"]):
        raise ValueError("Model A is outside its prospective subscription window")
    price = row["kind_offer_price_krw"]
    if type(price) is not int or price <= 0:
        raise ValueError("A confirmed KIND offer price is required")
    return row


def finalized_filing(response, candidate, stock, corp):
    rows = response.get("list", [])
    if response["status"] == "013":
        raise ValueError("DART has no finalized equity offering filing")
    if response["total_page"] != 1 or len(rows) != response["total_count"]:
        raise ValueError("DART filing search is incomplete")
    equity = [row for row in rows if EQUITY in "".join(row["report_nm"].split())]
    finalized = [row for row in equity if "발행조건확정" in row["report_nm"]]
    if not finalized:
        raise ValueError("DART has no finalized equity offering filing")
    latest = max(row["rcept_dt"] for row in equity)
    contemporaneous = [row for row in equity if row["rcept_dt"] == latest]
    if len(contemporaneous) != 1 or contemporaneous[0] not in finalized:
        raise ValueError("The latest equity filing has competing or unverified revisions")
    filing = contemporaneous[0]
    if (filing["corp_code"] != corp or filing["stock_code"] != stock
            or normalize(filing["corp_name"]) != normalize(candidate["name"])):
        raise ValueError("DART has not confirmed the KIND issuer and stock code")
    receipt = filing["rcept_no"]
    if not re.fullmatch(r"[0-9]{14}", receipt) or filing["rcept_dt"] != receipt[:8]:
        raise ValueError("DART receipt date differs from the public filing date")
    return filing


def distinct_facts(raw, filing, listing, extract, price):
    facts = {field: [] for field in FIELDS}
    for member, body in xml_members(raw):
        observed = extract(body, filing, member, listing)
        for field, matches in facts.items():
            matches.extend(observed[field])
    result = {}
    for field, unit in (("offer_price", "KRW"), ("institutional_competition", "ratio")):
        matches = facts[field]
        values = {Decimal(fact["value"]) for fact in matches}
        if len(values) != 1 or not all(value.is_finite() and value > 0 for value in values):
            raise ValueError(f"DART has no unique verified value for {field}")
        if field == "offer_price" and values != {price}:
            raise ValueError("Final DART and KIND offer prices disagree")
        if any(fact["unit"] != unit or fact["receipt_no"] != filing["rcept_no"] or not fact["member"]
               or any(type(fact[key]) is not int or fact[key] < 1 for key in ("table", "row", "column"))
               for fact in matches):
            raise ValueError(f"Invalid document location or unit for {field}")
        result[field] = matches[0]
    return result


def collect(candidate, stock, corp, checked, cache, key, extract):
    cutoff = kst_timestamp(candidate["cutoff_kst"])
    cutoff_day = cutoff.date()
    listing = candidate.get("kind_scheduled_listing_date")
    if not listing or datetime.fromisoformat(listing).date() <= cutoff_day:
        raise ValueError("A KIND listing date later than subscription is required")
    start = (cutoff_day - timedelta(days=30)).strftime("%Y%m%d")
    end = checked.strftime("%Y%m%d")
    search = api("list.json", key, cache / "filings.json", corp_code=corp, bgn_de=start,
                 end_de=end, pblntf_detail_ty="C001", last_reprt_at="N", page_count=100)
    filing = finalized_filing(json.loads(search), candidate, stock, corp)
    receipt = filing["rcept_no"]
    day = datetime.strptime(filing["rcept_dt"], "%Y%m%d").date()
    if not start <= day.strftime("%Y%m%d") <= end:
        raise ValueError("DART returned an out-of-window filing")
    wanted = {receipt: {"dart_corp_code": corp, "issuer": filing["corp_name"], "title": filing["report_nm"]}}
    minute = look_up(day.isoformat(), wanted, cache, DART_DAILY)[receipt]
    if ("public_by_kst" not in minute or kst_timestamp(minute["public_by_kst"]) > checked
            or not checked < cutoff):
        raise ValueError("DART publication minute is not usable before subscription")
    document = api("document.xml", key, cache / "filing.zip", rcept_no=receipt)
    values = distinct_facts(document, filing, datetime.fromisoformat(listing).date(), extract, candidate["kind_offer_price_krw"])
    return {
        "schema": "model_a_forward_evidence_v1", "stock_code": stock, "dart_corp_code": corp,
        "kind_process_id": candidate["kind_process_id"], "cutoff_kst": candidate["cutoff_kst"],
        "kind_offer_price_krw": candidate["kind_offer_price_krw"],
        "public_evidence": {"receipt_no": receipt, "filing_url": f"{DART}/dsaf001/main.do?rcpNo={receipt}",
                            "dart_time_url": minute["source_url"], "kind_url": candidate["kind_url"],
                            "published_minute_kst": minute["published_minute_kst"], "public_by_kst": minute["public_by_kst"],
                            "dart_time_sha256": minute["source_sha256"], "kind_sha256": candidate["kind_page_sha256"],
                            "dart_document_sha256": hashlib.sha256(document).hexdigest(),
                            "opendart_search_sha256": hashlib.sha256(search).hexdigest()},
        "matched_source_values": values,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("kind_process_id")
    parser.add_argument("stock_code")
    parser.add_argument("corp_code")
    parser.add_argument("--output", type=Path, help="Write a new evidence file after collection and validation")
    parser.add_argument("--provider-env", type=Path)
    parser.add_argument("--step-03-worktree", type=Path, required=True)
    args = parser.parse_args()
    checked = datetime.now(KST)
    try:
        if not re.fullmatch(r"[0-9][0-9A-Z]{5}", args.stock_code) or not re.fullmatch(r"[0-9]{8}", args.corp_code):
            raise ValueError("Official KRX stock code and OpenDART issuer code are required")
        row = registered_offering(json.loads(args.registry.read_bytes()), args.kind_process_id, checked)
        sys.path.insert(0, str(args.step_03_worktree.resolve()))
        from ipo.sample_checks import extract_disclosure

        with TemporaryDirectory() as directory:
            key = provider_key("OPENDART_API_KEY", args.provider_env)
            result = collect(row, args.stock_code, args.corp_code, checked, Path(directory), key, extract_disclosure)
        if args.output is not None:
            write_immutable_json(args.output, result)
    except (BadZipFile, ImportError, InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Model A evidence unavailable: {error}\n")
    if args.output is None:
        sys.stdout.buffer.write(encode(result))


if __name__ == "__main__":
    main()
