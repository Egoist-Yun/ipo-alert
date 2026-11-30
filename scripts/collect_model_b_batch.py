"""Verify historical Model B inputs for the matched Model A cohort."""

import argparse
import hashlib
import json
import re
import sys
import warnings
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from audit_ipo_cohort import DOCS, read_csv
from audit_ipo_dart_times import look_up
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import provider_key
from collect_ipo_opendart import api, xml_members
from evaluate_model_a_baseline import MIN_HISTORY, TARGETS, eligible_history, make_samples


DART_HOST = "https://dart1.fss.or.kr"
RESULTS = "증권발행실적보고서"
INPUTS = ("offer_price", "institutional_competition")
SOURCES = (
    "ipo-step-04-official-batch-audit.json",
    "ipo-step-04-model-b-pilots.json",
    "ipo-step-05-price-publications.csv",
)


def ratio(numerator, denominator):
    return str((Decimal(numerator) / denominator).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def filings(row, cache, key):
    code = row["stock_code"]
    corp = row["public_evidence"]["dart_corp_code"]
    start = date.fromisoformat(row["cutoff_kst"][:10]).strftime("%Y%m%d")
    end = date.fromisoformat(row["listing_date"]).strftime("%Y%m%d")
    raw = api("list.json", key, cache / f"results-{code}.json", corp_code=corp,
              bgn_de=start, end_de=end, last_reprt_at="N", page_count=100)
    data = json.loads(raw)
    items = data.get("list", [])
    if data.get("status") != "013" and (data.get("total_page") != 1 or len(items) != data["total_count"]):
        raise ValueError("Incomplete filing search")
    matches = []
    for item in items:
        if RESULTS not in item["report_nm"]:
            continue
        receipt = item["rcept_no"]
        day = item["rcept_dt"]
        # The date embedded in the receipt can precede the DART publication date.
        if (item["corp_code"] != corp or item["stock_code"] != code or
                not re.fullmatch(r"\d{14}", receipt) or not start <= receipt[:8] <= day <= end):
            raise ValueError("Filing identity differs from cohort")
        matches.append({"receipt_no": receipt, "day": datetime.strptime(day, "%Y%m%d").date().isoformat(),
                        "dart_corp_code": corp, "title": item["report_nm"], "issuer": item["corp_name"]})
    if len({item["receipt_no"] for item in matches}) != len(matches):
        raise ValueError("Duplicate DART receipt")
    return sorted(matches, key=lambda item: item["receipt_no"]), hashlib.sha256(raw).hexdigest()


def source_values(report, listing, cache, key, parser):
    receipt = report["receipt_no"]
    raw = api("document.xml", key, cache / f"{receipt}.zip", rcept_no=receipt)
    if not raw.startswith(b"PK"):
        raise ValueError("DART filing document unavailable")
    filing = {"rcept_no": receipt, "rcept_dt": report["day"].replace("-", ""), "report_nm": report["title"]}
    summaries, lockups = [], []
    for member, body in xml_members(raw):
        soup = parser.BeautifulSoup(body, "html.parser")
        tables = (node for node in soup.find_all("table") if not node.find_parent("table"))
        for index, table in enumerate(tables, 1):
            heading, unit = parser.grouped_table_label(table)
            rows = parser.direct_table_rows(table)
            summary = parser.retail_summary(parser.table_text(rows), rows, heading, index)
            if summary and summary["applied"]:
                summaries.append({**summary, "member": member, "unit": unit})
        lockups.extend(parser.extract_disclosure(body, filing, member, listing)["final_lockup"])
    bases = {(item["applied"], item["initial"], item["final"]) for item in summaries}
    lockup_bases = {(item["calculation"]["total_institutional_shares"], item["calculation"]["unlocked_shares"])
                    for item in lockups}
    if len(bases) != 1 or len(lockup_bases) != 1:
        return {"status": "input_unresolved", "retail_candidate_count": len(bases),
                "lockup_candidate_count": len(lockup_bases), "zip_sha256": hashlib.sha256(raw).hexdigest()}
    summary = next((item for item in summaries if item["unit"] == "(단위:원,주,%)"), summaries[0])
    lockup = lockups[0]
    applied, initial, final = next(iter(bases))
    total, unlocked = next(iter(lockup_bases))
    percentage = ratio((total - unlocked) * 100, total)
    if Decimal(lockup["value"]) != Decimal(percentage):
        raise ValueError("Final lockup calculation differs from extracted value")
    return {
        "status": "verified",
        "zip_sha256": hashlib.sha256(raw).hexdigest(),
        "retail_summary": {
            "applications": applied, "initial_shares": initial, "final_shares": final,
            "competition": ratio(applied, initial), "member": summary["member"],
            "table": summary["table"], "row": summary["row"],
            "numerator_column": 5, "denominator_column": 2,
            "equivalent_summary_locations": [
                {key: item[key] for key in ("member", "table", "row")} for item in summaries if item is not summary
            ],
        },
        "final_lockup": {
            "value_pct": percentage, "locked_shares": total - unlocked, "institutional_shares": total,
            **{key: lockup[key] for key in ("member", "table", "row", "column", "section")},
            **lockup["calculation"],
        },
    }


def select_report(reports, evidence, cutoff):
    earlier = [entry for entry in reports if entry["day"] < cutoff.date().isoformat()]
    if not earlier:
        return "no_prelisting_results_filing", None
    latest_day = max(entry["day"] for entry in earlier)
    latest = [entry for entry in earlier if entry["day"] == latest_day]
    if any("public_by_kst" not in evidence[entry["receipt_no"]] for entry in latest):
        return "publication_minute_unresolved", None
    latest.sort(key=lambda entry: evidence[entry["receipt_no"]]["public_by_kst"], reverse=True)
    selected = latest[0]
    public_by = evidence[selected["receipt_no"]]["public_by_kst"]
    if len(latest) > 1 and evidence[latest[1]["receipt_no"]]["public_by_kst"] == public_by:
        return "revision_order_unresolved", None
    if datetime.fromisoformat(public_by) >= cutoff:
        return "publication_after_cutoff", None
    return "ready", selected


def collect_inputs(rows, pilots, cache, key, parser):
    working = [row for row in rows if row["stock_code"] not in pilots]
    by_day = defaultdict(dict)
    with ThreadPoolExecutor(max_workers=4) as executor:
        def search(row):
            try:
                return filings(row, cache, key)
            except (OSError, ValueError, KeyError) as error:
                return {"status": "filing_search_error", "error": str(error)}

        searches = dict(zip((row["stock_code"] for row in working), executor.map(search, working)))
        for row in working:
            result = searches[row["stock_code"]]
            if isinstance(result, dict):
                continue
            reports, _ = result
            earlier = [report for report in reports if report["day"] < row["listing_date"]]
            if earlier:
                day = max(report["day"] for report in earlier)
                for report in earlier:
                    if report["day"] == day:
                        by_day[day][report["receipt_no"]] = report
        evidence = {
            receipt: item for group in executor.map(
                lambda day: look_up(day, by_day[day], cache, DART_HOST), sorted(by_day)
            ) for receipt, item in group.items()
        }

        def verify(row):
            code = row["stock_code"]
            listing = date.fromisoformat(row["listing_date"])
            cutoff = datetime.combine(listing, time.min, KST)
            identity = {"stock_code": code, "name": row["name"], "listing_date": listing.isoformat(),
                        "cutoff_kst": cutoff.isoformat()}
            if code in pilots:
                pilot = pilots[code]
                assert pilot["cutoff_kst"] == cutoff.isoformat()
                assert datetime.fromisoformat(pilot["public_by_kst"]) <= cutoff
                return {**pilot, **identity, "status": "verified", "source": "step_04_pilot"}
            result = searches[code]
            if isinstance(result, dict):
                return {**identity, **result}
            reports, digest = result
            base = {**identity, "list_sha256": digest, "examined_receipts": [
                {**report, "publication": evidence.get(report["receipt_no"])} for report in reports
            ]}
            status, report = select_report(reports, evidence, cutoff)
            if not report:
                return {**base, "status": status}
            receipt = report["receipt_no"]
            try:
                values = source_values(report, listing, cache, key, parser)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
                values = {"status": "filing_document_error", "error": str(error)}
            return {**base, **values, "receipt_no": receipt, "source": "opendart",
                    "filing_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
                    **evidence[receipt]}

        return list(executor.map(verify, rows))


def readiness(samples, verified):
    eligible = [dict(row, cutoff=datetime.combine(row["listing"], time.min, KST))
                for row in samples if row["code"] in verified]
    result = {}
    for scenario in ("documented_publication", "feed_schedule_18_10", "feed_plus_3_calendar_days"):
        result[scenario] = {}
        for index, target in enumerate(TARGETS):
            history = [len(eligible_history(eligible, row["cutoff"], index, scenario)) for row in eligible]
            result[scenario][target] = {
                "max_prior_labels": max(history, default=0),
                "prediction_points_with_minimum_history": sum(count >= MIN_HISTORY for count in history),
            }
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("--provider-env", type=Path)
    cli.add_argument("--step-03-worktree", type=Path, required=True)
    cli.add_argument("--extra-price-publications", type=Path)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.step_03_worktree.resolve()))
    from bs4 import XMLParsedAsHTMLWarning
    from ipo import sample_checks

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    batch, pilot, prices = (DOCS / name for name in SOURCES)
    audit = json.loads(batch.read_bytes())
    price_evidence = read_csv(prices)
    sources = [batch, pilot, prices]
    if args.extra_price_publications:
        sources.append(args.extra_price_publications)
        price_evidence.extend(read_csv(args.extra_price_publications))
    samples = make_samples(audit, price_evidence)
    sample_codes = {row["code"] for row in samples}
    rows = [row for row in audit["rows"] if row["stock_code"] in sample_codes]
    pilots = {row["stock_code"]: row for row in json.loads(pilot.read_bytes())["rows"]
              if row["stock_code"] in sample_codes}
    for row in rows:
        if row["stock_code"] in pilots:
            existing = pilots[row["stock_code"]]
            actual = tuple(Decimal(existing["offer_price_and_institutional_competition"][key])
                           for key in ("offer_price_krw", "institutional_competition"))
            if actual != tuple(Decimal(row["matched_source_values"][key]["value"]) for key in INPUTS):
                raise ValueError("Pilot and matched cohort inputs differ")
    key = provider_key("OPENDART_API_KEY", args.provider_env)
    results = collect_inputs(rows, pilots, args.cache, key, sample_checks)
    verified = {row["stock_code"] for row in results if row["status"] == "verified"}
    report = {
        "schema": "model_b_matched_cohort_v1", "sample_count": len(rows),
        "min_history": MIN_HISTORY, "carryover_pilot_count": len(pilots),
        "counts": Counter(row["status"] for row in results),
        "source_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
        "step_03_parser_sha256": hashlib.sha256(Path(sample_checks.__file__).read_bytes()).hexdigest(),
        "historical_price_publication_count": sum(row["code"] in verified and all(row["public"]) for row in samples),
        "readiness": readiness(samples, verified),
        "rows": results,
    }
    payload = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if args.output:
        args.output.write_bytes(payload)
    else:
        sys.stdout.buffer.write(payload)


if __name__ == "__main__":
    main()
