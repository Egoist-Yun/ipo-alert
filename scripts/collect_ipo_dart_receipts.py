"""Find pre-subscription equity-filing receipts for the frozen KIND candidate list."""

import argparse
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from audit_ipo_cohort import DOCS, normalize, read_csv
from collect_ipo_cohort import CELL, KST, ROW, clean

DART = "https://dart.fss.or.kr"
RECEIPT = re.compile(r"/dsaf001/main\.do\?rcpNo=(\d{14})")
ISSUER = re.compile(r"<a\b[^>]*openCorpInfoNew\('([0-9]{8})'[^>]*>(.*?)</a>", re.S | re.I)
RESULTS = re.compile(r'\[(\d+)/([\d,]+)\]\s*\[총\s*([\d,]+)건\]')
EQUITY = "증권신고서(지분증권)"
PROSPECTUS = "투자설명서"


def fetch(url, target):
    if target.exists():
        result = json.loads(target.read_bytes())
        if result["url"] != url or hashlib.sha256(result["body"].encode("utf-8")).hexdigest() != result["text_sha256"]:
            raise ValueError(f"Cache identity mismatch: {target.name}")
        return result
    for attempt in range(2):
        time.sleep(0.35 + attempt)
        try:
            with urlopen(url, timeout=14) as response:
                raw = response.read()
                body = raw.decode(response.headers.get_content_charset() or "utf-8")
            result = {"url": url, "retrieved_at": datetime.now(KST).isoformat(),
                      "sha256": hashlib.sha256(raw).hexdigest(),
                      "text_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "body": body}
            pending = target.with_suffix(".tmp")
            pending.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            pending.replace(target)
            return result
        except HTTPError as error:
            if error.code not in {500, 502, 503, 504} or attempt:
                raise
        except (URLError, OSError, HTTPException):
            if attempt:
                raise


def candidates(row, cache, identity=None):
    subscription = date.fromisoformat(row["subscription_start"])
    start, end = subscription - timedelta(days=30), subscription - timedelta(days=1)
    names = {normalize(row["name"])}
    term = row["name"]
    cache_suffix = ""
    if identity and identity["status"] == "review_current_name":
        if identity["listing_date"] != row["listing_date"] or not re.fullmatch(r"[0-9A-Z]{6}", identity["stock_code"]):
            raise ValueError("Unexpected KIND code for name reconciliation")
        names.add(normalize(identity["kind_current_name"]))
        term = identity["stock_code"]
        cache_suffix = "-code"
    params = {
        "textCrpNm": term, "startDate": start.strftime("%Y%m%d"),
        "endDate": end.strftime("%Y%m%d"), "maxResults": 100, "currentPage": 1,
        "publicType": "C001",
    }
    url = DART + "/dsab007/detailSearch.ax?" + urlencode(params)
    result = fetch(url, cache / f"{row['kind_process_id']}{cache_suffix}.json")
    body = result["body"]
    pages = RESULTS.search(clean(body))
    if not pages and "조회된 데이터가 없습니다" not in clean(body):
        raise ValueError("Unexpected DART search response")
    if pages and pages[2] != "1":
        raise ValueError("DART search result exceeds one page")
    reports = []
    seen = set()
    for _, fragment in ROW.findall(body):
        match = RECEIPT.search(fragment)
        if not match:
            continue
        receipt = match[1]
        if receipt in seen:
            raise ValueError(f"Repeated search receipt {receipt}")
        seen.add(receipt)
        cells = [text for _, text in CELL.findall(fragment)]
        if len(cells) != 6:
            raise ValueError(f"Unexpected DART search table: {len(cells)} columns")
        _, company, report, _, filed, _ = cells
        issuer = ISSUER.search(company)
        title = clean(report)
        day = clean(filed).replace(".", "-")
        if not (start <= date.fromisoformat(day) <= end and day.replace("-", "") == receipt[:8]):
            raise ValueError(f"Unexpected filing date for {receipt}")
        if issuer and normalize(clean(issuer[2])) in names and (EQUITY in title or PROSPECTUS in title):
            reports.append({"receipt_no": receipt, "issuer": clean(issuer[2]), "dart_corp_code": issuer[1],
                            "title": title, "filed_on": day})
    if pages and len(seen) != int(pages[3].replace(",", "")):
        raise ValueError("Search row count differs from DART total")
    reports.sort(key=lambda item: (item["filed_on"], item["receipt_no"]), reverse=True)
    return {"search": {key: result[key] for key in ("url", "retrieved_at", "sha256")}, "receipts": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--resume", type=Path, help="Preserve receipt matches from a previous result")
    parser.add_argument("--kind-codes", type=Path, help="Use KIND codes for rows with renamed issuers")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    rows = read_csv(DOCS / "ipo-step-04-kind-cohort.csv")
    audit = json.loads((DOCS / "ipo-step-04-cohort-audit.json").read_bytes())
    wanted = {x["kind_process_id"] for x in audit["calendar_matches"] if x["priority_for_official_verification"]}
    rows = [row for row in rows if row["kind_process_id"] in wanted]
    if {row["kind_process_id"] for row in rows} != wanted:
        raise ValueError("KIND cohort and verification queue differ")
    rows = rows[:args.limit]
    previous = {}
    if args.resume:
        previous = {row["kind_process_id"]: row for row in json.loads(args.resume.read_bytes())}
    identifiers = {}
    if args.kind_codes:
        identifiers = {row["kind_process_id"]: row for row in read_csv(args.kind_codes)}

    def collect(row):
        identity = {key: row[key] for key in ("kind_process_id", "name", "listing_date", "subscription_start")}
        old_result = previous.get(row["kind_process_id"])
        if old_result and old_result["status"] == "receipt_candidate":
            if any(old_result[key] != value for key, value in identity.items()):
                raise ValueError(f"KIND cohort changed for {row['kind_process_id']}")
            return old_result
        try:
            result = candidates(row, args.cache, identifiers.get(row["kind_process_id"]))
        except (OSError, HTTPException, ValueError) as exc:
            status = f"http_{exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            if isinstance(exc, ValueError):
                print(f"{row['kind_process_id']}: {exc}", file=sys.stderr)
            return {**identity, "status": status}
        return {**identity, **result, "status": "receipt_candidate" if result["receipts"] else "no_receipt_match"}

    with ThreadPoolExecutor(max_workers=2) as executor:
        result = list(executor.map(collect, rows))
    sys.stdout.buffer.write((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
