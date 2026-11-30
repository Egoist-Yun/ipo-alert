"""Exercise the preregistered rule with a synthetic future IPO and KRX result."""

import json
from pathlib import Path

import pytest


def test_prospective_forecast_and_score_replay(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import run_model_a_45_forward as trial
    from record_model_a_forward_prediction import DEFAULT_REGISTRY

    health = trial.setup()
    registry = json.loads(DEFAULT_REGISTRY.read_bytes())
    code, process = "999990", "20261201000001"
    cutoff, listing = "2026-12-07T00:00:00+09:00", "2026-12-16"
    kind_url = "https://kind.krx.co.kr/listinvstg/pubofrprogcom.do"
    registry["rows"] = [{"stock_code": code, "kind_process_id": process, "name": "Example",
                         "status": "awaiting_verified_inputs", "cutoff_kst": cutoff,
                         "kind_scheduled_listing_date": listing, "kind_offer_price_krw": 10000,
                         "kind_url": kind_url, "kind_page_sha256": "a" * 64}]
    receipt = "20261204000001"
    location = {"receipt_no": receipt, "member": "filing.xml", "table": 1, "row": 2, "column": 3}
    evidence = {"schema": "model_a_forward_evidence_v1", "stock_code": code, "kind_process_id": process,
                "dart_corp_code": "99999999", "cutoff_kst": cutoff, "kind_offer_price_krw": 10000,
                "public_evidence": {"receipt_no": receipt, "published_minute_kst": "2026-12-04T10:00:00+09:00",
                                    "public_by_kst": "2026-12-04T10:01:00+09:00", "kind_url": kind_url,
                                    "filing_url": f"https://dart.fss.or.kr/?rcpNo={receipt}",
                                    "dart_time_url": "https://dart.fss.or.kr/?selectDate=2026.12.04",
                                    **{key: "a" * 64 for key in ("dart_time_sha256", "kind_sha256", "dart_document_sha256",
                                                                  "opendart_search_sha256")}},
                "matched_source_values": {"offer_price": {**location, "value": "10000", "unit": "KRW"},
                                          "institutional_competition": {**location, "value": "5.00", "unit": "ratio"}}}
    with pytest.raises(ValueError, match="before the cutoff"):
        trial.forecast(registry, evidence, trial.kst_timestamp(cutoff), *health)
    with pytest.raises(ValueError, match="prior to preregistration"):
        trial.forecast(registry, evidence, trial.kst_timestamp("2026-11-29T00:00:00+09:00"), *health)

    saved = trial.forecast(registry, evidence, trial.kst_timestamp("2026-12-04T10:02:00+09:00"), *health)
    assert saved["training_ipos"] == 41
    assert saved["skip"]["model_a"] == (saved["predictions"]["model_a"]["loss_probability"] >= 0.45)
    prediction_path = tmp_path / f"{code}-prediction.json"
    trial.write_immutable_json(prediction_path, saved)
    assert trial.report(tmp_path, health)["scored"] == 0
    source = {"url": "https://data-dbg.krx.co.kr/svc/apis/sto/ksq_bydd_trd?basDd=20261216",
              "retrieved_at_kst": "2026-12-16T17:30:00+09:00", "source_sha256": "a" * 64,
              "rows": [{"BAS_DD": "20261216", "ISU_CD": code, "ISU_NM": "Example", "MKT_NM": "KOSDAQ",
                        "TDD_OPNPRC": "9000", "TDD_CLSPRC": "9500", "TDD_LWPRC": "8500", "TDD_HGPRC": "9700",
                        "ACC_TRDVOL": "100000"}]}
    result = {"schema": trial.SCORE_SCHEMA, "forecast_sha256": trial.digest(prediction_path),
              "market": "KOSDAQ", "scored_at_kst": "2026-12-16T17:40:00+09:00", "open_krw": 9000, "krx_source": source}
    score_path = tmp_path / f"{code}-score.json"
    trial.write_immutable_json(score_path, result)
    report = trial.report(tmp_path, health)
    assert report["scored"] == report["summary"]["losses"] == 1
    assert report["records"][0]["actual_return"] == -0.1
    assert report["summary"]["rules"]["model_a"]["delta_vs_all_krw"] == (100000 if saved["skip"]["model_a"] else 0)
    score_path.write_bytes(trial.encode({**result, "open_krw": 9500}))
    with pytest.raises(ValueError, match="differs from KRX evidence"):
        trial.report(tmp_path, health)
