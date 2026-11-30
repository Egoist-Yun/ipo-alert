"""Join official price, filing values, and public timing without inferring receipt times."""

import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime

from audit_ipo_cohort import DOCS, ROOT, read_csv


def unique_rows(rows, key):
    index = {row[key]: row for row in rows}
    if len(index) != len(rows):
        raise ValueError(f"Repeated {key}")
    return index


def result():
    files = {
        "krx": DOCS / "ipo-step-04-krx-daily-coverage.json",
        "dart": DOCS / "ipo-step-04-opendart-values.json",
        "minutes": DOCS / "ipo-step-04-opendart-minutes.json",
        "preliminary": DOCS / "ipo-step-04-model-a-preliminary.json",
        "price_publications": DOCS / "ipo-step-04-label-publications.csv",
        "cohort_audit": DOCS / "ipo-step-04-cohort-audit.json",
        "history": ROOT / "data/history.json",
        "active": ROOT / "data/ipos.json",
    }
    hashes = {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()}
    source = {key: json.loads(path.read_bytes()) for key, path in files.items() if key != "price_publications"}
    index_field = "kind_process_id"
    quotes = unique_rows(source["krx"], index_field)
    disclosures = unique_rows(source["dart"]["rows"], index_field)
    public = unique_rows(source["minutes"], index_field)
    previous = unique_rows(source["preliminary"]["features"], "stock_code")
    reference_prices = {row["no"]: row for row in source["history"] + source["active"]["ipos"]}
    calendar_map = {row[index_field]: reference_prices[row["calendar_no"]]
                    for row in source["cohort_audit"]["calendar_matches"] if row["priority_for_official_verification"]}
    publications = unique_rows(read_csv(files["price_publications"]), "stock_code")
    if quotes.keys() != disclosures.keys() or quotes.keys() != public.keys() or quotes.keys() != calendar_map.keys():
        raise ValueError("Official batch and calendar selection differ")
    counts = Counter()
    rows = []
    for process, quote_row in sorted(quotes.items(), key=lambda item: (item[1]["listing_date"], item[0])):
        filing_row = disclosures[process]
        minutes = public[process]["selected_filing_candidates"]
        code, day = quote_row["stock_code"], quote_row["listing_date"]
        if (code, day) != (filing_row["stock_code"], filing_row["listing_date"]):
            raise ValueError(f"Quote and DART security differ: {process}")
        quote = quote_row["quote"]
        old_prices = calendar_map[process]
        mismatch = quote is not None and (
            (quote["open_krw"], quote["close_krw"]) != (old_prices["open_price"], old_prices["first_close"]))
        counts["krx_prices_present"] += int(quote is not None)
        counts["calendar_price_mismatches"] += int(mismatch)
        counts["matched_dart_source_fields"] += int(filing_row["status"] == "both_fields_match")
        docs = {doc["receipt_no"]: doc for doc in filing_row.get("examined_documents", [])
                if set(doc["matched"]) == {"offer_price", "institutional_competition"}}
        timed_matches = [minute for minute in minutes if "public_by_kst" in minute]
        pilot = previous.get(code)
        if pilot and pilot["evidence"]["receipt_no"] in docs:
            timed_matches.append({"receipt_no": pilot["evidence"]["receipt_no"], "public_by_kst": pilot["public_by_kst"],
                                  "source_url": pilot["evidence"]["dart_time_url"]})
        timed = min(timed_matches, key=lambda item: (item["public_by_kst"], item["receipt_no"]), default=None)
        cutoff = filing_row["subscription_start"] + "T00:00:00+09:00"
        if timed and (timed["receipt_no"] not in docs
                      or datetime.fromisoformat(timed["public_by_kst"]) > datetime.fromisoformat(cutoff)):
            raise ValueError(f"Disclosure timing does not match and precede cutoff: {code}")
        publication = publications.get(code)
        if publication and quote and (
                publication["listing_date"], int(publication["open_krw"]), int(publication["close_krw"])
        ) != (day, quote["open_krw"], quote["close_krw"]):
            raise ValueError(f"Historical price publication does not match KRX: {code}")
        counts["newly_verified_prices_and_pre_cutoff_inputs"] += int(bool(quote and timed and not pilot))
        counts["prices_and_pre_cutoff_inputs"] += int(bool(quote and timed))
        counts["prices_and_historical_price_publication"] += int(bool(quote and publication))
        counts["both_inputs_and_historical_price_publication"] += int(bool(quote and timed and publication))
        evidence = {
            "kind_process_id": process, "stock_code": code, "name": public[process]["name"],
            "listing_date": day, "cutoff_kst": cutoff,
            "krx_quote": quote, "dart_value_status": filing_row["status"], "public_evidence": timed,
            "historical_price_publication": publication,
        }
        if timed:
            evidence["matched_source_values"] = docs[timed["receipt_no"]]["matched"]
        if mismatch:
            evidence["calendar_price_difference"] = {"open_krw": old_prices["open_price"], "close_krw": old_prices["first_close"]}
        rows.append(evidence)
    return {"source_sha256": hashes, "counts": dict(counts), "rows": rows}


if __name__ == "__main__":
    sys.stdout.buffer.write((json.dumps(result(), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
