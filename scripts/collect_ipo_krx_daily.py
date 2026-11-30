"""Collect KRX listing-day prices for KIND candidates using the workspace provider file."""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from audit_ipo_cohort import DOCS, MARKETS, read_csv
from collect_ipo_cohort import KST

BASE = "https://data-dbg.krx.co.kr/svc/apis/sto/"
ENDPOINTS = {"KOSPI": "stk_bydd_trd", "KOSDAQ": "ksq_bydd_trd"}


def provider_key(name, provider_env):
    if os.environ.get(name):
        return os.environ[name]
    if provider_env:
        match = re.search(rf"^\s*(?:export\s+)?{name}\s*=\s*(.+)$",
                          provider_env.read_text(encoding="utf-8-sig"), re.M)
        if match:
            return match[1].strip().strip("\"'")
    raise ValueError(f"{name} is unavailable")


def read_day(day, market, key, cache):
    url = BASE + ENDPOINTS[market] + "?" + urlencode({"basDd": day.replace("-", "")})
    path = cache / f"{market}-{day}.json"
    if path.exists():
        record = json.loads(path.read_bytes())
        if record["url"] != url:
            raise ValueError("KRX cache query differs")
        return record
    time.sleep(0.35)
    with urlopen(Request(url, headers={"AUTH_KEY": key}), timeout=15) as response:
        payload = response.read()
    rows = json.loads(payload).get("OutBlock_1")
    if not isinstance(rows, list) or not rows:
        raise ValueError("No rows in KRX result")
    if any(row.get("BAS_DD", "").replace("-", "") != day.replace("-", "") for row in rows):
        raise ValueError("KRX result contains another trading date")
    record = {"url": url, "retrieved_at_kst": datetime.now(KST).isoformat(),
              "source_sha256": hashlib.sha256(payload).hexdigest(), "rows": rows}
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    pending.replace(path)
    return record


def prices(source, code, market):
    matches = [row for row in source["rows"] if row.get("ISU_CD") == code]
    if len(matches) != 1:
        return None
    row = matches[0]
    reported_market = row.get("MKT_NM")
    if reported_market not in {MARKETS[market], "유가증권" if market == "KOSPI" else "KOSDAQ", market}:
        raise ValueError("KRX quote market disagrees with KIND")
    fields = ("TDD_OPNPRC", "TDD_CLSPRC", "TDD_LWPRC", "TDD_HGPRC", "ACC_TRDVOL")
    opn, close, low, high, volume = (int(str(row[field]).replace(",", "")) for field in fields)
    if not (0 < low <= min(opn, close) <= max(opn, close) <= high and volume > 0):
        raise ValueError("KRX OHLC or volume is invalid")
    return {"open_krw": opn, "close_krw": close, "name_at_krx": row.get("ISU_NM"),
            **{k: source[k] for k in ("url", "retrieved_at_kst", "source_sha256")}}


def run(candidates, key, cache):
    groups = defaultdict(list)
    for item in candidates:
        groups[item["listing_date"], item["market"]].append(item)

    def collect(group):
        day, market = group
        try:
            result = read_day(day, market, key, cache)
        except (OSError, ValueError) as error:
            status = f"http_{error.code}" if isinstance(error, HTTPError) else type(error).__name__
            return [{"kind_process_id": r["kind_process_id"], "stock_code": r["stock_code"],
                     "listing_date": day, "market": market, "status": status, "quote": None}
                    for r in groups[group]]
        rows = []
        for item in groups[group]:
            try:
                quote = prices(result, item["stock_code"], market)
                status = "krx_daily_verified" if quote else "stock_code_not_unique"
            except (KeyError, ValueError, TypeError):
                quote, status = None, "invalid_krx_quote"
            rows.append({"kind_process_id": item["kind_process_id"], "stock_code": item["stock_code"],
                         "listing_date": day, "market": market, "status": status, "quote": quote})
        return rows

    with ThreadPoolExecutor(max_workers=2) as executor:
        return [row for group in executor.map(collect, sorted(groups)) for row in group]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--provider-env", type=Path)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    rows = read_csv(DOCS / "ipo-step-04-kind-stock-codes.csv")[:args.limit]
    key = provider_key("KRX_AUTH_KEY", args.provider_env)
    args.cache.mkdir(parents=True, exist_ok=True)
    # Check both service permissions before submitting the full date range.
    for market in ENDPOINTS:
        sample = next((r for r in rows if r["market"] == market), None)
        if sample:
            try:
                read_day(sample["listing_date"], market, key, args.cache)
            except (OSError, ValueError) as error:
                status = f"HTTP {error.code}" if isinstance(error, HTTPError) else type(error).__name__
                parser.exit(1, f"KRX {market} preflight failed: {status}\n")
    result = run(rows, key, args.cache)
    sys.stdout.buffer.write((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode())


if __name__ == "__main__":
    main()
