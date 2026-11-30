"""Check public KIND and DART evidence for the registered forward watchlist."""

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from audit_ipo_cohort import normalize
from collect_ipo_cohort import CELL, KST, ROW, amount, clean, pages
from collect_ipo_dart_receipts import DART, EQUITY, ISSUER, RECEIPT, RESULTS, fetch
from export_ipo_forward_records import DOCS, encode
from prepare_model_a_forward_cohort import PERIOD

DEFAULT_REGISTRY = DOCS / "ipo-step-05-model-b-forward-intake.json"
WATCH_STATUSES = {"watch_pending_official_identity_and_results", "watch_pending_kind_listing_and_results"}


def dart_filings(body, candidate, start, end):
    page = RESULTS.search(clean(body))
    if page is None:
        if "조회된 데이터가 없습니다" in clean(body):
            return []
        raise ValueError("Unexpected DART search response")
    current, last, total = (int(value.replace(",", "")) for value in page.groups())
    if current != 1 or last != 1:
        raise ValueError("DART search is incomplete")
    seen = set()
    filings = []
    for _, row in ROW.findall(body):
        receipt = RECEIPT.search(row)
        if receipt is None:
            continue
        if receipt[1] in seen:
            raise ValueError("DART returned a duplicate receipt")
        seen.add(receipt[1])
        cells = CELL.findall(row)
        if len(cells) != 6:
            raise ValueError("Unexpected DART filing row")
        issuer = ISSUER.search(cells[1][1])
        if issuer is None:
            raise ValueError("DART filing has no identifiable issuer")
        if normalize(clean(issuer[2])) != normalize(candidate["name"]):
            continue
        if candidate.get("corp_code") not in (None, issuer[1]):
            raise ValueError("DART issuer code differs from the registry")
        filed = date.fromisoformat(clean(cells[4][1]).replace(".", "-"))
        if not start <= filed <= end:
            raise ValueError("DART filing date is outside the search range")
        title = clean(cells[2][1])
        compact = "".join(title.split())
        filings.append({"receipt_no": receipt[1], "corp_code": issuer[1], "filed_on": filed.isoformat(),
                        "title": title, "url": f"{DART}/dsaf001/main.do?rcpNo={receipt[1]}",
                        "final_terms": "발행조건확정" in compact and EQUITY in compact,
                        "issue_results": "증권발행실적보고서" in compact})
    if len(seen) != total or len({row["corp_code"] for row in filings}) > 1:
        raise ValueError("DART filing total or issuer identity is inconsistent")
    return sorted(filings, key=lambda item: (item["filed_on"], item["receipt_no"]), reverse=True)


def kind_schedule(offerings, candidate):
    matched = []
    for (process,), cells, source in offerings:
        if len(cells) != 9:
            raise ValueError("Unexpected KIND offering row")
        if normalize(cells[0]) != normalize(candidate["name"]):
            continue
        if candidate.get("kind_process_id") not in (None, process):
            raise ValueError("KIND offering process differs from the registry")
        matched.append((process, cells, source))
    if not matched:
        return None
    if len(matched) != 1:
        raise ValueError("KIND returned multiple offering schedules for one issuer")
    process, cells, (url, sha256, retrieved) = matched[0]
    subscription = PERIOD.fullmatch(cells[3])
    return {"process_id": process, "subscription_start": subscription[1] if subscription else None,
            "subscription_end": subscription[2] if subscription else None, "offer_price_krw": amount(cells[5]),
            "scheduled_listing_date": cells[7] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[7]) else None,
            "source": {"url": url, "sha256": sha256, "retrieved_at_kst": retrieved}}


def check(registry, checked, scratch):
    candidates = [row for row in registry["rows"] if row["status"] in WATCH_STATUSES]
    today = checked.date()
    start = today - timedelta(days=90)
    horizon = date.fromisoformat(registry["schedule_horizon"])
    offerings = []
    if candidates:
        for year in range(min(today.year, horizon.year), max(today.year, horizon.year) + 1):
            offerings.extend(pages("pubofrprogcom.do", {
                "method": "searchPubofrProgComSub", "forward": "pubofrprogcom_sub",
                "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31",
            }, 1))
    rows = []
    for index, candidate in enumerate(candidates):
        query = urlencode({"textCrpNm": candidate["name"], "startDate": start.strftime("%Y%m%d"),
                           "endDate": today.strftime("%Y%m%d"), "maxResults": 100, "currentPage": 1})
        result = fetch(f"{DART}/dsab007/detailSearch.ax?{query}", scratch / f"dart-{index}.json")
        filings = dart_filings(result["body"], candidate, start, today)
        schedule = kind_schedule(offerings, candidate)
        rows.append({
            "name": candidate["name"], "watch_status": candidate["status"], "kind_offering": schedule,
            "dart_source": {key: result[key] for key in ("url", "sha256", "retrieved_at")},
            "dart_filings": filings,
            "model_a_terms_found": any(filing["final_terms"] for filing in filings),
            "model_b_issue_results_found": any(filing["issue_results"] for filing in filings),
        })
    kind_sources = [
        {"url": url, "sha256": sha256, "retrieved_at_kst": retrieved}
        for url, sha256, retrieved in dict.fromkeys(source for _, _, source in offerings)
    ]
    return {"schema": "ipo_forward_candidate_check_v1", "checked_at_kst": checked.isoformat(),
            "dart_start_date": start.isoformat(), "kind_sources": kind_sources, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    args = parser.parse_args()
    try:
        registry = json.loads(args.registry.read_bytes())
        if registry["schema"] != "model_b_forward_intake_v1":
            raise ValueError("Unsupported forward registry schema")
        with TemporaryDirectory() as scratch:
            report = check(registry, datetime.now(KST), Path(scratch))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Candidate check incomplete: {error}\n")
    sys.stdout.buffer.write(encode(report))


if __name__ == "__main__":
    main()
