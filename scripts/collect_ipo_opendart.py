"""Collect official pre-subscription receipt dates and extract Model A filing values."""

import argparse
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

from audit_ipo_cohort import DOCS, ROOT, read_csv
from collect_ipo_cohort import KST
from collect_ipo_dart_receipts import EQUITY, PROSPECTUS
from collect_ipo_krx_daily import provider_key

BASE = "https://opendart.fss.or.kr/api/"
FIELDS = ("offer_price", "institutional_competition")


def api(path, key, cache_file, **params):
    if cache_file.exists():
        return cache_file.read_bytes()
    time.sleep(0.3)
    url = BASE + path + "?" + urlencode({"crtfc_key": key, **params})
    try:
        with urlopen(url, timeout=16) as response:
            data = response.read()
    except (OSError, HTTPException) as error:
        status = f"http_{error.code}" if isinstance(error, HTTPError) else type(error).__name__
        raise ValueError(f"DART request failed: {status}") from None
    status = "000" if data.startswith(b"PK") else (
        json.loads(data).get("status") if path.endswith(".json") else ElementTree.fromstring(data).findtext("status")
    )
    if status not in {"000", "013"}:
        raise ValueError(f"OpenDART status {status if re.fullmatch(r'\d{3}', str(status)) else 'unknown'}")
    pending = cache_file.with_suffix(".tmp")
    pending.write_bytes(data)
    pending.replace(cache_file)
    return data


def xml_members(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = [m for m in archive.infolist() if m.filename.lower().endswith(".xml")]
        if not members or sum(m.file_size for m in members) > 64 * 1024 * 1024:
            raise ValueError("Unsafe or missing XML payload")
        return [(m.filename, archive.read(m)) for m in members]


def extract_one(raw, filing, listing, extract, expected):
    matches = {field: [] for field in FIELDS}
    for member, body in xml_members(raw):
        facts = extract(body, filing, member, listing)
        for field in matches:
            matches[field].extend(facts[field])
    matched = {}
    for field, expected_value in zip(FIELDS, expected):
        values = {Decimal(fact["value"]) for fact in matches[field]}
        if values == {Decimal(str(expected_value))}:
            matched[field] = matches[field][0]
    return {"receipt_no": filing["rcept_no"], "filed_on": filing["rcept_dt"],
            "title": filing["report_nm"], "zip_sha256": hashlib.sha256(raw).hexdigest(),
            "matched": matched, "candidate_value_counts": {f: len(matches[f]) for f in FIELDS}}


def collect(row, corp_codes, cache, key, extract):
    code = row["stock_code"]
    corp = corp_codes.get(code)
    if not corp:
        return {"status": "corp_code_unresolved"}
    start = date.fromisoformat(row["subscription_start"])
    listing = date.fromisoformat(row["listing_date"])
    raw = api("list.json", key, cache / f"list-{code}.json", corp_code=corp,
              bgn_de=(start - timedelta(days=30)).strftime("%Y%m%d"),
              end_de=(start - timedelta(days=1)).strftime("%Y%m%d"),
              pblntf_detail_ty="C001", page_count=100)
    response = json.loads(raw)
    if response.get("total_page", 0) > 1:
        raise ValueError("DART result requires additional pages")
    filings = []
    for item in response.get("list", []):
        filed = datetime.strptime(item["rcept_dt"], "%Y%m%d").date()
        receipt = item["rcept_no"]
        if (item["corp_code"] != corp or not re.fullmatch(r"\d{14}", receipt)
                or item["rcept_dt"] != receipt[:8] or not start - timedelta(days=30) <= filed < start):
            raise ValueError("OpenDART receipt identity or date differs")
        if EQUITY in item["report_nm"] or PROSPECTUS in item["report_nm"]:
            filings.append(item)
    finalized = [r for r in filings if "발행조건확정" in r["report_nm"] and EQUITY in r["report_nm"]]
    ordered = sorted(finalized or filings, key=lambda r: (r["rcept_dt"], r["rcept_no"]), reverse=True)
    examined = []
    for filing in ordered[:2]:
        receipt = filing["rcept_no"]
        document = api("document.xml", key, cache / f"{receipt}.zip", rcept_no=receipt)
        result = extract_one(document, filing, listing, extract, row["expected"])
        examined.append(result)
        if set(result["matched"]) == set(FIELDS):
            break
    return {
        "status": "both_fields_match" if any(set(r["matched"]) == set(FIELDS) for r in examined)
        else "source_fields_unresolved" if filings else "no_qualifying_receipt",
        "dart_corp_code": corp, "receipt_count": len(filings),
        "search_sha256": hashlib.sha256(raw).hexdigest(), "examined_documents": examined,
    }


def input_rows():
    cohort = {r["kind_process_id"]: r for r in read_csv(DOCS / "ipo-step-04-kind-cohort.csv")}
    audits = json.loads((DOCS / "ipo-step-04-cohort-audit.json").read_bytes())["calendar_matches"]
    history = json.loads((ROOT / "data/history.json").read_bytes())
    active = json.loads((ROOT / "data/ipos.json").read_bytes())["ipos"]
    calendar = {r["no"]: r for r in history + active}
    priority = {r["kind_process_id"]: calendar[r["calendar_no"]] for r in audits
                if r["priority_for_official_verification"]}
    for row in read_csv(DOCS / "ipo-step-04-kind-stock-codes.csv"):
        process = row["kind_process_id"]
        yield {**row, "subscription_start": cohort[process]["subscription_start"],
               "expected": (cohort[process]["kind_listing_offer_price_krw"], priority[process]["inst_competition"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--provider-env", type=Path)
    parser.add_argument("--step-03-worktree", type=Path, required=True, help="Existing disclosure parser checkout")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    sys.path.insert(0, str(args.step_03_worktree.resolve()))
    from ipo.sample_checks import extract_disclosure

    cache = args.cache
    cache.mkdir(parents=True, exist_ok=True)
    key = provider_key("OPENDART_API_KEY", args.provider_env)
    master = api("corpCode.xml", key, cache / "corpCode.zip")
    found = {}
    for _, body in xml_members(master):
        for entry in ElementTree.fromstring(body).findall("list"):
            code = entry.findtext("stock_code", "").strip()
            corp = entry.findtext("corp_code")
            if not code or code in found and found[code] == corp:
                continue
            found[code] = corp if code not in found else None
    started_at = datetime.now(KST).isoformat()

    def inspect(row):
        identity = {k: row[k] for k in ("kind_process_id", "stock_code", "listing_date", "subscription_start")}
        try:
            result = collect(row, found, cache, key, extract_disclosure)
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile, ElementTree.ParseError):
            result = {"status": "source_error"}
        return {**identity, **result}

    with ThreadPoolExecutor(max_workers=2) as executor:
        result = list(executor.map(inspect, list(input_rows())[:args.limit]))
    report = {"started_at_kst": started_at, "corp_code_zip_sha256": hashlib.sha256(master).hexdigest(),
              "rows": result}
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
