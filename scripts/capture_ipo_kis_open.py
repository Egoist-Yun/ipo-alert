"""Capture timestamped KIS minute-chart responses around an IPO's opening."""

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from datetime import time as wall_time
from pathlib import Path

import requests
from collect_ipo_cohort import KST
from collect_ipo_krx_daily import provider_key

OFFSETS = (-12, 1, 6, 15, 35, 54, 58, 61, 66, 78, 120, 180, 240, 250, 275,
           290, 295, 298, 301, 304, 307, 312, 320, 335, 350, 375, 420)
BAR_FIELDS = ("stck_bsop_date", "stck_cntg_hour", "stck_oprc", "stck_hgpr",
              "stck_lwpr", "stck_prpr", "cntg_vol", "acml_tr_pbmn")
KEYS = ("KIS_APP_KEY", "KIS_APP_SECRET")
STOP = {"invalid_credentials", "expired_credentials", "access_denied", "rate_limited", "provider_halted"}
PATH = "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice"


def append(stream, status, **evidence):
    stream.write(json.dumps({"status": status, **evidence}, ensure_ascii=False) + "\n")
    stream.flush()


def capture(stock, opening, source, api_base, error_type, stream, *, clock=None, sleep=time.sleep):
    now = clock or (lambda: datetime.now(KST))
    day = opening.strftime("%Y%m%d")
    append(stream, "started", stock_code=stock, session_open=opening.isoformat(), observed_at=now().isoformat())
    try:
        token = source.token("kis")
    except error_type as error:
        append(stream, error.status, code=error.code, operation="authentication", observed_at=now().isoformat())
        return 3
    headers = {"authorization": token, "appkey": source.env[KEYS[0]], "appsecret": source.env[KEYS[1]],
               "tr_id": "FHKST03010230"}
    last_request = None
    for offset in OFFSETS:
        scheduled = opening + timedelta(seconds=offset)
        current = now()
        if scheduled < current or (last_request and scheduled - last_request < timedelta(seconds=2)):
            append(stream, "missed_slot", scheduled_at=scheduled.isoformat())
            continue
        sleep((scheduled - current).total_seconds())
        last_request = now()
        observation = {"scheduled_at": scheduled.isoformat(), "requested_at": last_request.isoformat()}
        try:
            response = source.call(
                "kis", "GET", api_base + PATH, retry=False, headers=headers,
                params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": stock,
                        "FID_INPUT_DATE_1": day, "FID_INPUT_HOUR_1": last_request.strftime("%H%M%S"),
                        "FID_PW_DATA_INCU_YN": "N", "FID_FAKE_TICK_INCU_YN": "N"},
            )
            observation.update(received_at=now().isoformat(timespec="milliseconds"),
                               server_date=response.headers.get("Date"),
                               response_sha256=hashlib.sha256(response.content).hexdigest())
            payload = source.json(response)
            source.broker_status("kis", payload)
            if payload.get("rt_cd") != "0":
                append(stream, "provider_error", **observation)
                continue
            bars = payload.get("output2")
            if not isinstance(bars, list) or any(not isinstance(bar, dict) for bar in bars):
                append(stream, "invalid_payload", **observation)
                continue
            selected = [{key: bar.get(key) for key in BAR_FIELDS} for bar in bars
                        if bar.get("stck_bsop_date") == day
                        and isinstance(label := bar.get("stck_cntg_hour"), str)
                        and re.fullmatch(r"[0-9]{6}", label)
                        and "090000" <= label <= "090700"]
            append(stream, "ok", bars=selected, provider_rows=len(bars), **observation)
        except error_type as error:
            observation.setdefault("received_at", now().isoformat(timespec="milliseconds"))
            append(stream, error.status, code=error.code, **observation)
            if error.status in STOP:
                return 4
    append(stream, "observation_completed", observed_at=now().isoformat())
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stock_code")
    cli.add_argument("listing_date", type=date.fromisoformat)
    cli.add_argument("output", type=Path)
    cli.add_argument("--provider-env", type=Path, required=True)
    cli.add_argument("--step-03-worktree", type=Path, required=True)
    cli.add_argument("--dry-run", action="store_true")
    args = cli.parse_args()
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", args.stock_code):
        cli.error("Invalid KRX stock code")
    opening = datetime.combine(args.listing_date, wall_time(9), KST)
    sys.path.insert(0, str(args.step_03_worktree.resolve()))
    from ipo.sample_sources import KIS, ProbeError, Sources

    values = {key: provider_key(key, args.provider_env) for key in KEYS}
    if args.dry_run:
        print(f"{args.stock_code} | {opening.isoformat()} | {len(OFFSETS)} scheduled observations")
        return 0
    now = datetime.now(KST)
    if not opening - timedelta(minutes=2) <= now <= opening + timedelta(seconds=10):
        cli.error("Outside capture start window (08:58:00–09:00:10 KST)")
    with requests.Session() as session, args.output.open("x", encoding="utf-8") as stream:
        session.trust_env = False
        source = Sources(values, lambda *_: None, request=session.request)
        try:
            return capture(args.stock_code, opening, source, KIS, ProbeError, stream)
        except (KeyError, OSError, TypeError, ValueError) as error:
            append(stream, "capture_failed", error_type=type(error).__name__)
            return 1


if __name__ == "__main__":
    sys.exit(main())
