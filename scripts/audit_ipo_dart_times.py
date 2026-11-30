"""Find publication minutes for the latest pre-subscription offering-filing candidates."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode

from audit_ipo_cohort import DOCS, normalize, read_csv
from collect_ipo_cohort import ROW, CELL, clean
from collect_ipo_dart_receipts import DART, EQUITY, ISSUER, RECEIPT, RESULTS, fetch


def report_candidates(row):
    receipts = row.get("receipts", [])
    if not receipts:
        return []
    finalized = [r for r in receipts if "[발행조건확정]" in r["title"] and EQUITY in r["title"]]
    choices = finalized or receipts
    latest = max(r["filed_on"] for r in choices)
    return [r for r in choices if r["filed_on"] == latest]


def daily_matches(body, day, wanted):
    hits = {}
    for _, fragment in ROW.findall(body):
        receipt = RECEIPT.search(fragment)
        if not receipt or receipt[1] not in wanted:
            continue
        cells = CELL.findall(fragment)
        if len(cells) != 6:
            raise ValueError("Unexpected DART daily table")
        clock, company, title, _, filed, _ = (value for _, value in cells)
        issuer = ISSUER.search(company)
        hhmm = clean(clock)
        if (not issuer or not re.fullmatch(r"\d{2}:\d{2}", hhmm)
                or clean(filed).replace(".", "-") != day):
            raise ValueError("DART daily row lacks verified issuer, date or minute")
        report = wanted[receipt[1]]
        if issuer[1] != report["dart_corp_code"] or (
                report.get("issuer") and normalize(clean(issuer[2])) != normalize(report["issuer"])):
            raise ValueError("DART daily issuer differs from search result")
        if normalize(clean(title)) != normalize(report["title"]) or receipt[1] in hits:
            raise ValueError("DART daily title differs or receipt is repeated")
        hits[receipt[1]] = datetime.fromisoformat(f"{day}T{hhmm}:00+09:00")
    return hits


def look_up(day, wanted, cache, host=DART):
    missing = dict(wanted)
    hits = {}
    try:
        page_index = 1
        while missing:
            url = host + "/dsac001/mainAll.do?" + urlencode({
                "mdayCnt": 0, "selectDate": day.replace("-", "."), "currentPage": page_index,
                "maxResults": 100, "series": "desc", "sort": "time",
            })
            result = fetch(url, cache / f"{day}-{page_index}.json")
            body = result["body"]
            page = RESULTS.search(clean(body))
            if not page or int(page[1]) != page_index:
                raise ValueError("Missing or unexpected DART daily page")
            matches = daily_matches(body, day, missing)
            for receipt, minute in matches.items():
                hits[receipt] = {
                    "published_minute_kst": minute.isoformat(),
                    "public_by_kst": (minute + timedelta(minutes=1)).isoformat(),
                    "source_url": result["url"], "source_sha256": result["sha256"],
                    "retrieved_at": result["retrieved_at"],
                }
                missing.pop(receipt)
            if page_index >= int(page[2].replace(",", "")):
                break
            page_index += 1
    except (OSError, HTTPException, ValueError) as exc:
        for receipt in missing:
            hits[receipt] = {"status": type(exc).__name__}
    else:
        for receipt in missing:
            hits[receipt] = {"status": "not_on_daily_list"}
    return hits


def krx_quotes(database, preliminary):
    raw = database.read_bytes()
    if hashlib.sha256(raw).hexdigest() != preliminary["source_sha256"]["sqlite"]:
        raise ValueError("SQLite snapshot differs from the preliminary dataset")
    with sqlite3.connect(":memory:") as db:
        db.deserialize(raw)
        db.execute("PRAGMA query_only = ON")
        return {
            (code[:5], day, market): {
                "stock_code": code, "open_krw": opn, "close_krw": close, "observed_at": at,
            }
            for code, day, market, opn, close, at in db.execute(
                """SELECT m.stock_code, m.listing_date, m.market, q.open, q.close, q.available_at
                   FROM ipo_master m JOIN model_targets t USING(stock_code, listing_date)
                   JOIN stock_daily q ON q.stock_code = m.stock_code AND q.trade_date = m.listing_date
                   WHERE q.source = 'KRX'"""
            )
        }


def audit(receipts, cohort, quotes, cache, host=DART):
    by_day = defaultdict(dict)
    for row in receipts:
        for report in report_candidates(row):
            by_day[report["filed_on"]][report["receipt_no"]] = report
    hits = {}
    with ThreadPoolExecutor(max_workers=2) as executor:
        for day_result in executor.map(lambda day: look_up(day, by_day[day], cache, host), sorted(by_day)):
            hits.update(day_result)
    for row in receipts:
        candidate = cohort[row["kind_process_id"]]
        if candidate["listing_date"] != row["listing_date"] or candidate["subscription_start"] != row["subscription_start"]:
            raise ValueError(f"KIND cohort differs from receipt search: {row['kind_process_id']}")
        reports = [{**report, **hits[report["receipt_no"]]} for report in report_candidates(row)]
        cutoff = datetime.fromisoformat(row["subscription_start"] + "T00:00:00+09:00")
        if any(datetime.fromisoformat(report["public_by_kst"]) > cutoff for report in reports if "public_by_kst" in report):
            raise ValueError(f"Receipt published after cutoff: {row['kind_process_id']}")
        quote = quotes.get((candidate["kind_issue_id"], row["listing_date"], candidate["market"]))
        yield {
            "kind_process_id": row["kind_process_id"], "name": candidate["name"],
            "listing_date": row["listing_date"], "subscription_start": row["subscription_start"],
            "receipt_search_status": row["status"], "selected_filing_candidates": reports,
            "archived_krx_quote": quote,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("receipts", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--host", choices=(DART, "https://dart1.fss.or.kr", "https://dart2.fss.or.kr"), default=DART)
    parser.add_argument("--opendart-values", action="store_true", help="Use receipts whose two source values match")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    quotes = krx_quotes(args.database, json.loads((DOCS / "ipo-step-04-model-a-preliminary.json").read_bytes()))
    receipts = json.loads(args.receipts.read_bytes())
    if args.opendart_values:
        receipts = [{
            **row,
            "receipts": [{
                "receipt_no": doc["receipt_no"], "dart_corp_code": row["dart_corp_code"],
                "title": doc["title"], "filed_on": datetime.strptime(doc["filed_on"], "%Y%m%d").date().isoformat(),
            } for doc in row.get("examined_documents", []) if
                set(doc["matched"]) == {"offer_price", "institutional_competition"}],
        } for row in receipts["rows"]]
    cohort = {r["kind_process_id"]: r for r in read_csv(DOCS / "ipo-step-04-kind-cohort.csv")}
    result = list(audit(receipts, cohort, quotes, args.cache, args.host))
    sys.stdout.buffer.write((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
