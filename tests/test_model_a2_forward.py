"""Model A2 (A plus the demand-forecast lockup ratio) shadow record."""

import csv
import datetime as dt
from pathlib import Path

import pytest

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def scripts_path(monkeypatch):
    monkeypatch.syspath_prepend(SCRIPTS)


def test_lockup_rows_match_unique_only():
    import build_model_a2_lockup as build

    history = [
        {"no": 1, "final_price": 10000, "listing_date": "2026-01-10", "lockup_pct": 30.0, "is_spac": False},
        {"no": 2, "final_price": 10000, "listing_date": "2026-01-10", "lockup_pct": 40.0, "is_spac": False},
        {"no": 3, "final_price": 5000, "listing_date": "2026-02-10", "lockup_pct": 12.5, "is_spac": False},
    ]
    samples = [
        {"code": "111111", "listing": dt.date(2026, 1, 10), "features": (10000.0, 5.0)},
        {"code": "222222", "listing": dt.date(2026, 2, 10), "features": (5000.0, 7.0)},
    ]
    rows = build.build_rows(history, samples)
    assert [row["match"] for row in rows] == ["ambiguous", "unique"]
    assert rows[0]["lockup_pct"] == "" and rows[0]["source_no"] == ""
    assert rows[1]["lockup_pct"] == "12.5" and rows[1]["source_no"] == 3


def test_frozen_lockup_csv_coverage():
    from evaluate_ipo_holdout import locked_inputs

    _, _, _, cohorts = locked_inputs()
    with (ROOT / "docs" / "ipo-step-07-model-a2-lockup.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["stock_code"]: row for row in csv.DictReader(handle)}
    pool = {sample["code"] for sample in cohorts["model_a"][1]}
    assert len(pool) == 117 and pool <= rows.keys()
    assert sum(rows[code]["lockup_pct"] == "" for code in pool) == 6


def test_replay_matches_exploration():
    import run_model_a2_forward as a2

    result = a2.replay()
    holdout, extra = result["reused_final_holdout"], result["additional_model_a_cases"]
    assert (holdout["n"], extra["n"]) == (21, 22)
    assert holdout["brier_a"] == pytest.approx(0.21947, abs=1e-5)
    assert extra["brier_a"] == pytest.approx(0.12033, abs=1e-5)
    assert holdout["brier_a2"] == pytest.approx(0.20252, abs=1e-4)
    assert extra["brier_a2"] == pytest.approx(0.10019, abs=1e-4)


def test_fit_falls_back_when_one_class():
    import numpy as np
    import run_model_a2_forward as a2

    train = np.array([[9.0, 5.0, 10.0], [9.5, 6.0, 20.0], [10.0, 4.0, 30.0]])
    assert a2.fit_loss_probability(train, np.zeros(3), np.array([9.5, 5.0, 20.0]), 0.123) == 0.123


def test_training_median_imputation():
    import numpy as np
    import run_model_a2_forward as a2

    rng = np.random.default_rng(0)
    train = np.column_stack((rng.normal(9, 1, 20), rng.normal(5, 1, 20), rng.uniform(0, 50, 20)))
    losses = (rng.uniform(size=20) < 0.4).astype(float)
    query = np.array([9.0, 5.0, 25.0])
    train[[1, 7], 2] = np.nan
    probability = a2.fit_loss_probability(train, losses, query, 0.4)
    assert np.isfinite(probability) and 0.02 <= probability <= 0.98
    train[:, 2] = np.nan
    with pytest.raises(ValueError, match="lockup"):
        a2.fit_loss_probability(train, losses, query, 0.4)


CUTOFF, LISTING, CODE = "2026-12-07T00:00:00+09:00", "2026-12-16", "999990"
DETAIL_HTML = """<table><tr><td>시장구분</td><td>코스닥</td></tr><tr><td>종목명</td><td><b>Example</b></td></tr>
<tr><td>확정공모가</td><td>{price}원</td></tr><tr><td>기관경쟁률</td><td>{comp}</td></tr>
<tr><td>의무보유확약</td><td>{lock}</td></tr></table>"""


def detail(price="10,000", comp="5.00:1", lock="12.50%"):
    return lambda url: DETAIL_HTML.format(price=price, comp=comp, lock=lock)


def synthetic_a_forecast(directory, competition="5.00"):
    import json
    import run_model_a_45_forward as trial
    from record_model_a_forward_prediction import DEFAULT_REGISTRY

    health = trial.setup()
    registry = json.loads(DEFAULT_REGISTRY.read_bytes())
    process, receipt = "20261201000001", "20261204000001"
    kind_url = "https://kind.krx.co.kr/listinvstg/pubofrprogcom.do"
    registry["rows"] = [{"stock_code": CODE, "kind_process_id": process, "name": "Example",
                         "status": "awaiting_verified_inputs", "cutoff_kst": CUTOFF,
                         "kind_scheduled_listing_date": LISTING, "kind_offer_price_krw": 10000,
                         "kind_url": kind_url, "kind_page_sha256": "a" * 64}]
    location = {"receipt_no": receipt, "member": "filing.xml", "table": 1, "row": 2, "column": 3}
    evidence = {"schema": "model_a_forward_evidence_v1", "stock_code": CODE, "kind_process_id": process,
                "dart_corp_code": "99999999", "cutoff_kst": CUTOFF, "kind_offer_price_krw": 10000,
                "public_evidence": {"receipt_no": receipt, "published_minute_kst": "2026-12-04T10:00:00+09:00",
                                    "public_by_kst": "2026-12-04T10:01:00+09:00", "kind_url": kind_url,
                                    "filing_url": f"https://dart.fss.or.kr/?rcpNo={receipt}",
                                    "dart_time_url": "https://dart.fss.or.kr/?selectDate=2026.12.04",
                                    **{key: "a" * 64 for key in ("dart_time_sha256", "kind_sha256", "dart_document_sha256",
                                                                  "opendart_search_sha256")}},
                "matched_source_values": {"offer_price": {**location, "value": "10000", "unit": "KRW"},
                                          "institutional_competition": {**location, "value": competition, "unit": "ratio"}}}
    saved = trial.forecast(registry, evidence, trial.kst_timestamp("2026-12-04T10:02:00+09:00"), *health)
    directory.mkdir()
    trial.write_immutable_json(directory / f"{CODE}-prediction.json", saved)
    return health


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch)


def make_world(tmp_path, monkeypatch, competition="5.00"):
    import run_model_a2_forward as a2

    a_dir, a2_dir = tmp_path / "a", tmp_path / "a2"
    health = synthetic_a_forecast(a_dir, competition)
    monkeypatch.setattr(a2, "PROTOCOL", tmp_path / "protocol.json")
    a2.freeze(now=dt.datetime.fromisoformat("2026-12-01T00:00:00+09:00"))
    monkeypatch.setattr(a2, "get_html", detail())
    return a2, a_dir, a2_dir, health, a2.setup(), a_dir / f"{CODE}-prediction.json"


def at(text):
    return dt.datetime.fromisoformat(text)


def test_snapshot_after_cutoff_is_rejected(world):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-07T00:00:01+09:00"))
    with pytest.raises(ValueError, match="at or after the cutoff"):
        a2.predict(a_path, a2_dir / f"{CODE}-lockup.json", at("2026-12-06T09:00:00+09:00"), protocol, health)


def test_forecast_before_freeze_is_rejected(world):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    with pytest.raises(ValueError, match="preregistration"):
        a2.predict(a_path, a2_dir / f"{CODE}-lockup.json", at("2026-11-30T09:00:00+09:00"), protocol, health)


def test_missing_lockup_saves_nothing(world, monkeypatch):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    monkeypatch.setattr(a2, "get_html", detail(lock="-"))
    with pytest.raises(ValueError, match="no lockup ratio"):
        a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    assert not list(a2_dir.glob("*"))


def test_report_detects_changed_a_forecast_and_counts_unmatched_scores(world):
    import json
    a2, a_dir, a2_dir, health, protocol, a_path = world
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    saved = a2.predict(a_path, a2_dir / f"{CODE}-lockup.json", at("2026-12-06T09:00:00+09:00"), protocol, health)
    assert saved["lockup_imputed_training"] >= 0 and saved["training_ipos"] == 41
    assert set(saved["skip"]) == {"0.45", "0.25"}
    a2.write_immutable_json(a2_dir / f"{CODE}-prediction.json", saved)
    first = a2.report(a2_dir, a_dir, protocol, health)
    assert (first["forecasts"], first["scored"], first["a_scored_without_a2"]) == (1, 0, 0)
    assert first["brier_a"] is None
    (a2_dir / f"{CODE}-prediction.json").rename(a2_dir / "moved.json")
    source = {"url": "https://data-dbg.krx.co.kr/svc/apis/sto/ksq_bydd_trd?basDd=20261216",
              "retrieved_at_kst": "2026-12-16T17:30:00+09:00", "source_sha256": "a" * 64,
              "rows": [{"BAS_DD": "20261216", "ISU_CD": CODE, "ISU_NM": "Example", "MKT_NM": "KOSDAQ",
                        "TDD_OPNPRC": "9000", "TDD_CLSPRC": "9500", "TDD_LWPRC": "8500", "TDD_HGPRC": "9700",
                        "ACC_TRDVOL": "100000"}]}
    import run_model_a_45_forward as trial
    trial.write_immutable_json(a_dir / f"{CODE}-score.json", {
        "schema": trial.SCORE_SCHEMA, "forecast_sha256": trial.digest(a_path), "market": "KOSDAQ",
        "scored_at_kst": "2026-12-16T17:40:00+09:00", "open_krw": 9000, "krx_source": source})
    assert a2.report(a2_dir, a_dir, protocol, health)["a_scored_without_a2"] == 1
    (a2_dir / "moved.json").rename(a2_dir / f"{CODE}-prediction.json")
    scored = a2.report(a2_dir, a_dir, protocol, health)
    assert (scored["scored"], scored["a_scored_without_a2"]) == (1, 0)
    assert scored["brier_a"] == pytest.approx((saved["predictions"]["model_a"] - 1) ** 2)
    assert scored["rules_045"]["model_a2"]["skipped"] == int(saved["predictions"]["model_a2"] >= 0.45)
    a_bytes = a_path.read_bytes()
    a_path.write_bytes(a_bytes.replace(b'"Example"', b'"Exampld"', 1))
    with pytest.raises(ValueError, match="A forecast hash differs"):
        a2.report(a2_dir, a_dir, protocol, health)
    assert json.loads(a_bytes)["stock_code"] == CODE


def test_setup_ignores_live_history_but_not_frozen_sources(world):
    import json
    a2 = world[0]
    stored = json.loads(a2.PROTOCOL.read_bytes())
    stored["source_sha256"]["data/history.json"] = "0" * 64
    a2.PROTOCOL.write_bytes(a2.encode(stored))
    a2.setup()
    stored["source_sha256"]["docs/ipo-step-07-model-a2-lockup.csv"] = "0" * 64
    a2.PROTOCOL.write_bytes(a2.encode(stored))
    with pytest.raises(ValueError, match="source files differ"):
        a2.setup()


def test_capture_waits_for_demand_result(world, monkeypatch):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    monkeypatch.setattr(a2, "get_html", detail(comp="-", lock="0.00%"))
    with pytest.raises(ValueError, match="no demand-forecast result yet"):
        a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    assert not list(a2_dir.glob("*"))


def test_capture_rejects_other_offer_price(world, monkeypatch):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    monkeypatch.setattr(a2, "get_html", detail(price="19,000"))
    with pytest.raises(ValueError, match="offer price differs"):
        a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    assert not list(a2_dir.glob("*"))


def test_capture_saves_detail_page_value(world):
    import json
    a2, a_dir, a2_dir, health, protocol, a_path = world
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    saved = json.loads((a2_dir / f"{CODE}-lockup.json").read_bytes())
    assert saved["lockup_pct"] == 12.5
    assert saved["source_url"] == "https://www.38.co.kr/html/fund/?o=v&no=2352"


def test_capture_rejects_other_institutional_competition(world, monkeypatch):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    monkeypatch.setattr(a2, "get_html", detail(comp="5.50:1"))
    with pytest.raises(ValueError, match="institutional competition"):
        a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    assert not list(a2_dir.glob("*"))
    monkeypatch.setattr(a2, "get_html", detail(comp="5.01:1"))
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))


def test_snapshot_fetched_after_issue_rejected(world):
    a2, a_dir, a2_dir, health, protocol, a_path = world
    a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
    snapshot = a2_dir / f"{CODE}-lockup.json"
    with pytest.raises(ValueError, match="after the forecast was issued"):
        a2.predict(a_path, snapshot, at("2026-12-05T08:59:00+09:00"), protocol, health)
    a2.predict(a_path, snapshot, at("2026-12-05T09:00:00+09:00"), protocol, health)


def test_v2_protocol_supersedes_committed_v1(world):
    import json
    a2, *_ = world
    stored = json.loads(a2.PROTOCOL.read_bytes())
    assert stored["schema"] == "model_a2_forward_protocol_v2"
    assert stored["supersedes_protocol_sha256"] == a2.digest(a2.PROTOCOL_V1)


@pytest.mark.parametrize("expected, observed, accepted", [
    ("5.00", "5.01", True), ("5.00", "5.02", False),
    ("5.01", "5.02", True), ("5.01", "5.03", False),
    ("500.00", "500.5", True), ("500.00", "501", False),
])
def test_capture_tolerance_boundaries(tmp_path, monkeypatch, expected, observed, accepted):
    a2, a_dir, a2_dir, health, protocol, a_path = make_world(tmp_path, monkeypatch, expected)
    monkeypatch.setattr(a2, "get_html", detail(comp=f"{observed}:1"))
    if accepted:
        a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
        assert (a2_dir / f"{CODE}-lockup.json").exists()
    else:
        with pytest.raises(ValueError, match="institutional competition"):
            a2.capture(CODE, 2352, a2_dir, a_dir, health, now=at("2026-12-05T09:00:00+09:00"))
        assert not list(a2_dir.glob("*"))
