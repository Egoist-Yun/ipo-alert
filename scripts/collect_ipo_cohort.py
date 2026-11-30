"""Build a research cohort from the public KIND new-listing and IPO progress lists."""

import argparse
import csv
import hashlib
import html
import re
import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import urlopen

KIND = "https://kind.krx.co.kr/listinvstg/"
KST = timezone(timedelta(hours=9))
MARKETS = {"1": "KOSPI", "2": "KOSDAQ"}
ROW = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.I | re.S)
CELL = re.compile(r"<td\b([^>]*)>(.*?)</td>", re.I | re.S)
DETAIL = re.compile(r"fnDetailView\('([^']+)'(?:,'([^']+)')?\)")
PAGE = re.compile(r"<em>([\d,]+)</em>\s*건\s*:\s*<strong>(\d+)</strong>\s*/\s*(\d+)")
SPAC = re.compile(r"스팩|기업인수목적|\bSPAC\b", re.I)


def clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def amount(text):
    digits = text.replace(",", "")
    return int(digits) if digits.isdecimal() and int(digits) > 0 else None


def pages(path, params, detail_size):
    index, seen = 1, set()
    while True:
        url = KIND + path + "?" + urlencode({
            **params, "orderMode": 1, "orderStat": "D", "currentPageSize": 100, "pageIndex": index,
        })
        with urlopen(url, timeout=25) as response:
            raw = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
        retrieved = datetime.now(KST).isoformat(timespec="seconds")
        body = raw.decode(charset)
        page = PAGE.search(body)
        if page is None:
            raise ValueError(f"Missing KIND total: {url}")
        total, actual, last = (int(x.replace(",", "")) for x in page.groups())
        if actual != index:
            raise ValueError(f"KIND returned page {actual} for request {index}")
        source = (url, hashlib.sha256(raw).hexdigest(), retrieved)
        for attrs, row in ROW.findall(body):
            detail = DETAIL.search(attrs)
            if not detail:
                continue
            args = tuple(arg for arg in detail.groups() if arg is not None)
            if len(args) != detail_size or args in seen:
                raise ValueError(f"Unexpected or duplicate KIND row: {args}")
            seen.add(args)
            yield args, [clean(cell) for _, cell in CELL.findall(row)], source
        if index >= last:
            if len(seen) != total:
                raise ValueError(f"KIND returned {len(seen)} of {total} expected rows: {url}")
            return
        index += 1


def collect(start, end):
    offerings = {}
    for year in range(start.year - 1, end.year + 1):
        params = {"method": "searchPubofrProgComSub", "forward": "pubofrprogcom_sub",
                  "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31"}
        for (process,), cells, source in pages("pubofrprogcom.do", params, 1):
            if len(cells) != 9 or process in offerings:
                raise ValueError(f"Unexpected offering layout or repeated process: {process}")
            offerings[process] = (cells, source[0])

    for year in range(start.year, end.year + 1):
        lower, upper = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        for market, label in MARKETS.items():
            params = {"method": "searchListingTypeSub", "forward": "listingtype_sub",
                      "fromDate": lower.isoformat(), "toDate": upper.isoformat(),
                      "marketType": market, "country": "410", "listTypeArrStr": "01|",
                      "secuGrpArrStr": "ST|FS|", "choicTypeArrStr": "02|03|"}
            for (kind_id, process), cells, source in pages("listingcompany.do", params, 2):
                name, listed, listing_type, security, industry, country, broker, price, size = cells
                if listing_type != "신규상장" or country != "대한민국" or security != "주권":
                    raise ValueError(f"KIND did not apply listing filters: {cells}")
                if not lower <= date.fromisoformat(listed) <= upper:
                    raise ValueError(f"Out-of-range KIND listing: {listed}")
                offering, offering_url = offerings.get(process, (None, None))
                schedule = re.search(r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})",
                                     offering[3]) if offering else None
                if SPAC.search(name):
                    status = "excluded_spac"
                elif not offering or not schedule or offering[7] != listed:
                    status = "review_missing_offering_match"
                elif amount(price) != amount(offering[5]) or not amount(price):
                    status = "review_offer_price"
                elif not (date.fromisoformat(schedule[1]) <= date.fromisoformat(schedule[2])
                          < date.fromisoformat(listed)):
                    status = "review_subscription_schedule"
                else:
                    status = "candidate"
                yield {
                    "kind_issue_id": kind_id, "kind_process_id": process, "name": name, "market": label,
                    "listing_date": listed, "status": status, "industry": industry, "lead_broker": broker,
                    "kind_listing_offer_price_krw": amount(price), "kind_listing_offer_amount_text": size,
                    "kind_offering_offer_price_krw": amount(offering[5]) if offering else None,
                    "subscription_start": schedule[1] if schedule else None,
                    "subscription_end": schedule[2] if schedule else None,
                    "kind_listing_url": source[0], "kind_listing_sha256": source[1],
                    "kind_listing_retrieved_at": source[2], "kind_offering_url": offering_url,
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("start must be on or before end")
    rows = sorted(collect(args.start, args.end), key=lambda r: (r["listing_date"], r["kind_process_id"]))
    if not rows or len({row["kind_process_id"] for row in rows}) != len(rows):
        parser.exit(1, "No rows or repeated listing process ID\n")
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
