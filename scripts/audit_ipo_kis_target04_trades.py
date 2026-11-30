"""Collect or check KIS trade evidence for the Model D entry-price candidate."""

import argparse
import hashlib
import json
import re
import sys
import time as timer
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path

import requests
from capture_ipo_kis_open import KEYS
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import provider_key
from evaluate_model_a_baseline import kst_timestamp
from export_ipo_forward_records import encode, write_immutable_json

PATH = "/uapi/domestic-stock/v1/quotations/inquire-time-itemconclusion"
TR_ID = "FHPST01060000"
SCHEMA = "ipo_kis_target04_trade_capture_v1"


def session_bounds(listing):
    return tuple(datetime.combine(listing, clock, KST) for clock in (time(9), time(9, 5), time(15, 30)))


def checked_window(stock, listing, as_of):
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", stock):
        raise ValueError("Invalid KRX stock code")
    if as_of.tzinfo is not None or as_of.microsecond:
        raise ValueError("Use a local KST query time with whole-second precision")
    opening, boundary, close = session_bounds(listing)
    end = datetime.combine(listing, as_of, KST)
    if not boundary <= end <= close:
        raise ValueError("The KRX query must end between 09:05 and 15:30 KST")
    return opening, end


def collect_windows(stock, listing, query_times, env_path, worktree):
    ends = [checked_window(stock, listing, as_of)[1] for as_of in query_times]
    now = datetime.now(KST)
    if now.date() != listing or now < max(ends):
        raise ValueError("KIS trade history requires the listing date and a query time that has passed")
    sys.path.insert(0, str(worktree.resolve()))
    from ipo.sample_sources import KIS, ProbeError, Sources

    values = {key: provider_key(key, env_path) for key in KEYS}
    with requests.Session() as session:
        session.trust_env = False
        source = Sources(values, lambda *_: None, request=session.request)
        operation = "authentication"
        try:
            headers = {"authorization": source.token("kis"), "appkey": values[KEYS[0]], "appsecret": values[KEYS[1]],
                       "tr_id": TR_ID, "custtype": "P"}
            operation = "query"
            for index, end in enumerate(ends):
                if index:
                    timer.sleep(2)
                yield read_window(source, headers, KIS, stock, listing, end)
        except ProbeError as error:
            code = getattr(error, "code", None)
            detail = f", {code}" if isinstance(code, str) and re.fullmatch(r"[0-9A-Z_]+", code) else ""
            raise ValueError(f"KIS trade {operation} failed ({error.status}{detail})") from None


def read_window(source, headers, api_base, stock, listing, end):
    requested = datetime.now(KST)
    if requested.date() != listing:
        raise ValueError("KIS trade query crossed the listing date")
    response = source.call("kis", "GET", api_base + PATH, retry=False, headers=headers,
                           params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock,
                                   "FID_INPUT_HOUR_1": end.strftime("%H%M%S")})
    received = datetime.now(KST)
    payload = source.json(response)
    source.broker_status("kis", payload)
    if payload.get("rt_cd") != "0" or not isinstance(payload.get("output2"), list):
        raise ValueError("KIS did not return a trade list")
    if requested.date() != listing or received.date() != listing:
        raise ValueError("KIS trade query crossed the listing date")
    return {"schema": SCHEMA, "stock_code": stock, "listing_date": listing.isoformat(), "market_code": "J",
            "tr_id": TR_ID, "as_of_kst": end.isoformat(), "requested_at_kst": requested.isoformat(),
            "received_at_kst": received.isoformat(), "response_sha256": hashlib.sha256(response.content).hexdigest(),
            "rows": [trade_fields(row) for row in payload["output2"]]}


def trade_fields(row):
    price = row.get("stck_prpr")
    if price is None:
        price = row.get("stck_pbpr")
    if price is None or not {"stck_cntg_hour", "cnqn", "acml_vol"} <= row.keys():
        raise ValueError(f"KIS trade fields differ from the expected response: {', '.join(sorted(row))}")
    return {"stck_cntg_hour": row["stck_cntg_hour"], "stck_pbpr": price,
            "cnqn": row["cnqn"], "acml_vol": row["acml_vol"]}


def save_windows(stock, listing, query_times, directory, env_path, worktree):
    pending = []
    for query in sorted(set(query_times)):
        end = checked_window(stock, listing, query)[1]
        output = directory / f"{stock}-{listing:%Y%m%d}-kis-target04-{query:%H%M%S}.json"
        if output.exists():
            raw = output.read_bytes()
            capture = json.loads(raw)
            captured_end = kst_timestamp(capture["as_of_kst"])
            if captured_end != end or capture["stock_code"] != stock:
                raise ValueError("An existing KIS capture belongs to a different query window")
            assess(raw, end)
        else:
            pending.append((query, output))
    for capture, (_, output) in zip(
        collect_windows(stock, listing, [query for query, _ in pending], env_path, worktree) if pending else (),
        pending,
        strict=True,
    ):
        raw = encode(capture)
        assess(raw, kst_timestamp(capture["as_of_kst"]))
        directory.mkdir(parents=True, exist_ok=True)
        write_immutable_json(output, capture)
    return {"stock_code": stock, "listing_date": listing.isoformat(), "saved_windows": len(pending),
            "reused_windows": len(set(query_times)) - len(pending)}


def ordered_trades(capture, opening, end):
    trades = {}
    for row in capture["rows"]:
        label = row["stck_cntg_hour"]
        if not re.fullmatch(r"[0-9]{6}", label):
            raise ValueError("Unexpected KIS trade time")
        trade_time = datetime.combine(opening.date(), time.fromisoformat(label), KST)
        if not opening <= trade_time <= end:
            raise ValueError("KIS trade is outside the requested regular-session range")
        raw = [row[key] for key in ("stck_pbpr", "cnqn", "acml_vol")]
        if any(type(value) not in (int, str) or not re.fullmatch(r"[0-9]+", str(value)) for value in raw):
            raise ValueError("Unexpected KIS trade fields")
        price, volume, cumulative = map(int, raw)
        if price <= 0 or not 0 < volume <= cumulative or cumulative in trades:
            raise ValueError("Invalid or duplicated KIS trade volume")
        trades[cumulative] = (trade_time, price, volume)
    ordered = sorted(trades.items())
    for (_, previous), (_, trade) in pairwise(ordered):
        if previous[0] > trade[0]:
            raise ValueError("KIS trade time disagrees with cumulative volume order")
    return ordered


def validated_capture(raw):
    capture = json.loads(raw)
    listing = date.fromisoformat(capture["listing_date"])
    end = kst_timestamp(capture["as_of_kst"])
    requested = kst_timestamp(capture["requested_at_kst"])
    received = kst_timestamp(capture["received_at_kst"])
    opening, expected_end = checked_window(capture["stock_code"], listing, end.time())
    if (capture["schema"] != SCHEMA or capture["market_code"] != "J" or capture["tr_id"] != TR_ID
            or not re.fullmatch(r"[0-9a-f]{64}", capture["response_sha256"])
            or end != expected_end or not end <= requested <= received or received.date() != listing):
        raise ValueError("Invalid KIS capture provenance")
    return (capture["stock_code"], listing), end, ordered_trades(capture, opening, end)


def assess(raw, ready_at, additional=()):
    identity, end, primary = validated_capture(raw)
    stock, listing = identity
    trades = dict(primary)
    sources = [hashlib.sha256(raw).hexdigest()]
    for other in additional:
        other_identity, other_end, rows = validated_capture(other)
        if other_identity != identity:
            raise ValueError("KIS capture identities differ")
        end = max(end, other_end)
        sources.append(hashlib.sha256(other).hexdigest())
        for volume, trade in rows:
            if trades.setdefault(volume, trade) != trade:
                raise ValueError("Overlapping KIS captures disagree")
    _, boundary, _ = session_bounds(listing)
    if not boundary <= ready_at <= end:
        raise ValueError("The five-minute data readiness time must be within the capture window")
    # A second-resolution trade in the same second as fractional readiness may be earlier.
    earliest = ready_at.replace(microsecond=0) + timedelta(seconds=bool(ready_at.microsecond))
    ordered = sorted(trades.items())
    if any(previous[0] > following[0] for (_, previous), (_, following) in pairwise(ordered)):
        raise ValueError("Merged KIS trades are out of chronological order")
    result = None
    coverage = None
    status = "no_trade_at_or_after_readiness"
    for index, (cumulative, (trade_time, price, volume)) in enumerate(ordered):
        if trade_time < earliest:
            continue
        predecessor = ordered[index - 1] if index else None
        uncovered = cumulative - predecessor[0] - volume if predecessor else None
        if uncovered is not None and uncovered < 0:
            raise ValueError("KIS trade volume overlaps its preceding trade")
        coverage = {"preceding_trade_second_kst": predecessor[1][0].isoformat() if predecessor else None,
                    "observed_trade_second_kst": trade_time.isoformat(),
                    "uncovered_volume_shares": uncovered}
        if uncovered != 0:
            status = "boundary_coverage_unverified"
        else:
            status = "trade_price_candidate"
            result = {"price_krw": price, "trade_second_kst": trade_time.isoformat(), "trade_volume": volume,
                      "cumulative_volume": cumulative, "preceding_cumulative_volume": ordered[index - 1][0]}
        break
    return {"schema": "ipo_kis_target04_trade_audit_v1", "stock_code": stock,
            "listing_date": listing.isoformat(), "capture_sha256": sources[0], "capture_sha256s": list(dict.fromkeys(sources)),
            "supplied_ready_at_kst": ready_at.isoformat(), "first_eligible_trade_second_kst": earliest.isoformat(),
            "status": status, "coverage": coverage, "candidate": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    collector = modes.add_parser("collect")
    collector.add_argument("stock_code")
    collector.add_argument("listing_date", type=date.fromisoformat)
    collector.add_argument("as_of_kst", type=time.fromisoformat)
    collector.add_argument("--provider-env", type=Path, required=True)
    collector.add_argument("--step-03-worktree", type=Path, required=True)
    windows = modes.add_parser("collect-windows")
    windows.add_argument("stock_code")
    windows.add_argument("listing_date", type=date.fromisoformat)
    windows.add_argument("output_dir", type=Path)
    windows.add_argument("as_of_kst", type=time.fromisoformat, nargs="+")
    windows.add_argument("--provider-env", type=Path, required=True)
    windows.add_argument("--step-03-worktree", type=Path, required=True)
    auditor = modes.add_parser("audit")
    auditor.add_argument("capture", type=Path)
    auditor.add_argument("--additional-capture", type=Path, action="append", default=[])
    auditor.add_argument("--ready-at", type=kst_timestamp, required=True)
    args = parser.parse_args()
    try:
        if args.mode == "collect":
            (result,) = collect_windows(args.stock_code, args.listing_date, [args.as_of_kst],
                                        args.provider_env, args.step_03_worktree)
        elif args.mode == "collect-windows":
            result = save_windows(args.stock_code, args.listing_date, args.as_of_kst, args.output_dir,
                                  args.provider_env, args.step_03_worktree)
        else:
            result = assess(args.capture.read_bytes(), args.ready_at, (path.read_bytes() for path in args.additional_capture))
        output = encode(result)
    except (AttributeError, ImportError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Target 04 trade evidence unavailable: {error}\n")
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    main()
