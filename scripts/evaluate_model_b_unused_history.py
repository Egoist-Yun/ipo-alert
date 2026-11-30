"""Replay both frozen Model B variants on unused KIND IPOs using verified public evidence."""

import argparse
import json
import warnings
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Lock
from zipfile import BadZipFile
from xml.etree import ElementTree

from audit_ipo_cohort import normalize
from audit_ipo_dart_times import look_up
from audit_ipo_official_batch import unique_rows
from audit_model_b_inputs import LABEL_TIMING, SOURCES, STEP_07, fit_variants, make_b_cohort, summarize_variants
from collect_ipo_dart_receipts import EQUITY
from collect_ipo_krx_daily import prices, provider_key, read_day
from collect_ipo_opendart import FIELDS, api, xml_members
from collect_model_b_batch import DART_HOST, collect_inputs
from evaluate_model_a_baseline import DOCS, MIN_HISTORY, eligible_history, kst_timestamp, make_samples, read_csv
from record_model_b_forward_prediction import REGISTRY, digest, require_frozen_sources


def krx_identity(candidate, known, cache, key):
    if known:
        return known["stock_code"], known["krx_quote"]
    day, market = candidate["listing_date"], candidate["market"]
    source = read_day(day, market, key, cache)
    matches = [row["ISU_CD"] for row in source["rows"]
               if row["ISU_CD"].startswith(candidate["kind_issue_id"])
               and normalize(row["ISU_NM"]) == normalize(candidate["name"])]
    if len(matches) != 1:
        return None, None
    code = matches[0]
    return code, prices(source, code, market)


def terms(candidate, code, corp, cutoff, cache, key, extract):
    # Match the existing terms definition. Read the original DART values independently of the calendar.
    start = date.fromisoformat(candidate["subscription_start"])
    listing = cutoff.date()
    query = {"corp_code": corp, "bgn_de": (start - timedelta(days=30)).strftime("%Y%m%d"),
             "end_de": (start - timedelta(days=1)).strftime("%Y%m%d"),
             "pblntf_detail_ty": "C001", "page_count": 100}
    raw = api("list.json", key, cache / f"list-{code}.json", **query)
    response = json.loads(raw)
    items = response.get("list", [])
    if response["status"] != "013" and (response["total_page"] != 1 or len(items) != response["total_count"]):
        raise ValueError("Incomplete terms filing search")
    finalized = [row for row in items if "발행조건확정" in row["report_nm"] and EQUITY in row["report_nm"]]
    if not finalized:
        return {"status": "no_final_terms_filing"}
    day = max(row["rcept_dt"] for row in finalized)
    reports = {}
    for row in finalized:
        if row["rcept_dt"] != day:
            continue
        receipt = row["rcept_no"]
        if (row["corp_code"] != corp or row["stock_code"] != code or len(receipt) != 14 or not receipt.isdigit()
                or receipt[:8] != day or not query["bgn_de"] <= day <= query["end_de"] or receipt in reports):
            raise ValueError("DART terms identity differs from candidate")
        reports[receipt] = {"dart_corp_code": corp, "issuer": row["corp_name"], "title": row["report_nm"]}
    timing_cache = cache / code
    timing_cache.mkdir(exist_ok=True)
    public = look_up(date.fromisoformat(day).isoformat(), reports, timing_cache, DART_HOST)
    if any("public_by_kst" not in entry for entry in public.values()):
        return {"status": "terms_publication_unresolved", "receipts": public}
    ordered = sorted(public, key=lambda receipt: public[receipt]["public_by_kst"], reverse=True)
    receipt = ordered[0]
    stamp = kst_timestamp(public[receipt]["public_by_kst"])
    if stamp >= cutoff or (len(ordered) > 1 and public[receipt]["public_by_kst"] == public[ordered[1]]["public_by_kst"]):
        return {"status": "terms_timing_unresolved", "receipts": public}
    document = api("document.xml", key, cache / f"{receipt}.zip", rcept_no=receipt)
    facts = {field: [] for field in FIELDS}
    for member, body in xml_members(document):
        found = extract(body, {"rcept_no": receipt, "rcept_dt": day, "report_nm": reports[receipt]["title"]}, member, listing)
        for field in FIELDS:
            facts[field].extend(found[field])
    values = {field: {Decimal(fact["value"]) for fact in entries} for field, entries in facts.items()}
    evidence = {"receipt_no": receipt, "filing_url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}",
                "zip_sha256": digest(cache / f"{receipt}.zip"), **public[receipt]}
    if values["offer_price"] != {Decimal(candidate["kind_listing_offer_price_krw"])}:
        return {**evidence, "status": "official_offer_price_unresolved"}
    competition = values["institutional_competition"]
    if len(competition) != 1 or any(not value.is_finite() or value <= 0 for value in competition):
        return {**evidence, "status": "institutional_competition_unresolved", "distinct_values": len(competition)}
    return {**evidence, "status": "verified", **{field: entries[0] for field, entries in facts.items()}}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("--provider-env", type=Path)
    cli.add_argument("--step-03-worktree", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    import ipo
    from bs4 import XMLParsedAsHTMLWarning

    ipo.__path__.append(str(args.step_03_worktree.resolve() / "ipo"))
    from ipo import sample_checks

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    require_frozen_sources(json.loads(REGISTRY.read_bytes()))
    audit_path, matched, *publications = [DOCS / name for name in SOURCES]
    scope = DOCS / "ipo-step-04-kind-cohort.csv"
    preliminary = DOCS / "ipo-step-04-model-a-preliminary.json"
    pilots = DOCS / "ipo-step-04-model-b-pilots.json"
    step_07 = json.loads(STEP_07.read_bytes())
    source_hashes = {name: digest(DOCS / name) for name in SOURCES}
    if source_hashes != step_07["source_sha256"] or step_07["label_timing"] != LABEL_TIMING:
        raise ValueError("Step 07 source or label timing differs")
    audit = json.loads(audit_path.read_bytes())
    archived = unique_rows(audit["rows"], "kind_process_id")
    samples = make_samples(audit, [row for path in publications for row in read_csv(path)])
    held_out = kst_timestamp(step_07["holdout_start_a_cutoff_kst"])
    training = make_b_cohort(samples, json.loads(matched.read_bytes()), held_out)
    preliminary_codes = {row["stock_code"] for row in json.loads(preliminary.read_bytes())["features"]}
    pilot_rows = json.loads(pilots.read_bytes())["rows"]
    if not preliminary_codes <= {row["stock_code"] for row in pilot_rows}:
        raise ValueError("A preliminary stock code has no archived pilot listing date")
    used = {(row["listing_date"], row["stock_code"][:5]) for row in pilot_rows}
    used.update((str(row["listing"]), row["code"][:5]) for row in samples)
    krx_cache = args.cache / "krx"
    dart_cache = args.cache / "dart"
    for cache in (krx_cache, dart_cache):
        cache.mkdir(parents=True, exist_ok=True)
    krx_key = provider_key("KRX_AUTH_KEY", args.provider_env)
    dart_key = provider_key("OPENDART_API_KEY", args.provider_env)
    krx_locks = defaultdict(Lock)
    corp_codes = {}
    for _, body in xml_members(api("corpCode.xml", dart_key, dart_cache / "corpCode.zip")):
        for entry in ElementTree.fromstring(body).findall("list"):
            code = entry.findtext("stock_code", "").strip()
            if code:
                corp_codes.setdefault(code, set()).add(entry.findtext("corp_code"))

    def review(candidate):
        row = {key: candidate[key] for key in ("kind_process_id", "name", "market", "listing_date")}
        previous = archived.get(row["kind_process_id"])
        if (candidate["listing_date"], candidate["kind_issue_id"]) in used:
            return {**row, "status": "previous_research_cohort"}
        cutoff = kst_timestamp(row["listing_date"] + "T00:00:00+09:00")
        past = eligible_history(training.values(), cutoff, 0, LABEL_TIMING)
        row.update(cutoff_kst=cutoff.isoformat(), training_ipos=len(past), prior_krx_quote=bool(previous))
        if len(past) < MIN_HISTORY:
            return {**row, "status": "insufficient_documented_training_labels"}
        try:
            with krx_locks[row["listing_date"], row["market"]]:
                code, quote = krx_identity(candidate, previous, krx_cache, krx_key)
        except (OSError, ValueError) as error:
            return {**row, "status": "krx_query_failed", "error": type(error).__name__}
        if not quote:
            return {**row, "status": "krx_identity_unresolved"}
        row.update(stock_code=code, krx_quote=quote)
        codes = corp_codes.get(code, set())
        if len(codes) != 1:
            return {**row, "status": "dart_corp_identity_unresolved"}
        corp = next(iter(codes))
        try:
            evidence = terms(candidate, code, corp, cutoff, dart_cache, dart_key, sample_checks.extract_disclosure)
        except (OSError, ValueError, BadZipFile) as error:
            return {**row, "status": "terms_source_error", "error": type(error).__name__}
        row["terms"] = evidence
        if evidence["status"] != "verified":
            return {**row, "status": evidence["status"]}
        return {**row, "status": "awaiting_results_evidence", "public_evidence": {"dart_corp_code": corp},
                "subscription_start": candidate["subscription_start"]}

    candidates = sorted((row for row in read_csv(scope) if row["status"] == "candidate"),
                        key=lambda row: (row["listing_date"], row["kind_process_id"]))
    with ThreadPoolExecutor(max_workers=4) as executor:
        rows = list(executor.map(review, candidates))
    pending = [row for row in rows if row["status"] == "awaiting_results_evidence"]
    unique_rows(pending, "stock_code")
    result_requests = [{**row, "cutoff_kst": row["subscription_start"] + "T00:00:00+09:00"} for row in pending]
    results = collect_inputs(result_requests, {}, dart_cache, dart_key, sample_checks)
    for row, evidence in zip(pending, results, strict=True):
        row["results"] = evidence
        row["status"] = evidence["status"]
        if evidence["status"] != "verified":
            continue
        cutoff = kst_timestamp(row["cutoff_kst"])
        if (evidence["stock_code"] != row["stock_code"] or evidence["cutoff_kst"] != row["cutoff_kst"]
                or not kst_timestamp(row["terms"]["public_by_kst"]) < kst_timestamp(evidence["public_by_kst"]) < cutoff):
            raise ValueError(f"Model B source identity or publication order differs: {row['stock_code']}")
        price, competition = (Decimal(row["terms"][field]["value"]) for field in FIELDS)
        retail = Decimal(evidence["retail_summary"]["competition"])
        lockup = Decimal(evidence["final_lockup"]["value_pct"])
        if not (retail.is_finite() and retail > 0 and lockup.is_finite() and 0 <= lockup <= 100):
            raise ValueError(f"Invalid Model B inputs: {row['stock_code']}")
        past = eligible_history(training.values(), cutoff, 0, LABEL_TIMING)
        row["training_labels"] = [{"stock_code": item["code"], "public_by_kst": item["public"][0].isoformat()}
                                  for item in past]
        features = tuple(float(value) for value in (price, competition, retail, 1 + lockup))
        fitted = fit_variants(past, {"features": features}, 0)
        row["predictions"] = {name: fitted[name] for name in ("two_inputs", "four_inputs")}
        row["actual_return"] = float(Decimal(row["krx_quote"]["open_krw"]) / price - 1)
        row["status"] = "scored"

    eligible = [row for row in rows if row["status"] != "previous_research_cohort"]
    scored = [row for row in eligible if row["status"] == "scored"]
    report = {"schema": "model_b_unused_history_v1", "target": "target_01", "label_timing": LABEL_TIMING,
              "source_sha256": {**source_hashes, **{file.name: digest(file) for file in (scope, preliminary, pilots, STEP_07)},
                                "dart_corp_code_zip": digest(dart_cache / "corpCode.zip"),
                                "step_03_parser": digest(Path(sample_checks.__file__))},
              "kind_candidates": len(rows), "previous_research_cohort": len(rows) - len(eligible),
              "unused_candidates": len(eligible), "minimum_training_ipos": MIN_HISTORY,
              "counts": Counter(row["status"] for row in eligible),
              "comparison": summarize_variants(scored, "two_inputs", "four_inputs") if scored else None,
              "rows": eligible}
    payload = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    args.output.write_bytes(payload.encode("utf-8"))


if __name__ == "__main__":
    main()
