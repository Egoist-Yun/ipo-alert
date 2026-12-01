"""Rule R1/R2 decisions, subscription-period competition records, KRX scoring and report."""

import datetime as dt
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "detail_2352.html"


@pytest.fixture(autouse=True)
def scripts_path(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))


def at(text):
    return dt.datetime.fromisoformat(text)


PAGE = """<table><tr><td>시장구분</td><td>코스닥</td></tr><tr><td>종목명</td><td><b>{name}</b></td></tr><tr><td>종목코드</td><td>{code}</td></tr>
<tr><td>공모청약일</td><td>2026.12.01 ~ 2026.12.02</td></tr><tr><td>신규상장일</td><td>2026.12.10</td></tr>
<tr><td>희망공모가액</td><td>13,000 ~ 15,000 원</td></tr><tr><td>확정공모가</td><td>{price} 원</td></tr>
<tr><td>기관경쟁률</td><td>{inst}</td></tr><tr><td>의무보유확약</td><td>{lock}</td></tr>
<tr><td>청약경쟁률</td><td>{retail}</td></tr></table>"""


def page(name="Example", price="13,000", inst="100.00:1", lock="1.50%", retail="", code="999990", sub="2026.12.01 ~ 2026.12.02"):
    return lambda url: PAGE.format(name=name, price=price, inst=inst, lock=lock, retail=retail, code=code).replace(
        "2026.12.01 ~ 2026.12.02", sub)


@pytest.fixture
def rule(tmp_path, monkeypatch):
    import run_subscription_rule as rule

    monkeypatch.setattr(rule, "PROTOCOL", tmp_path / "protocol.json")
    rule.freeze(now=at("2026-11-30T12:00:00+09:00"))
    monkeypatch.setattr(rule, "get_html", page())
    return rule


def test_decide_rules():
    import run_subscription_rule as rule

    base = {"inst_competition": 300.0, "lockup_pct": 10.0, "final_price": 15000, "band_low": 13000}
    assert rule.decide({**base, "inst_competition": 299.99})["r1_skip"] is True
    assert rule.decide(base)["r1_skip"] is False
    assert rule.decide({**base, "lockup_pct": 4.9, "final_price": 13000})["r2_flag"] is True
    assert rule.decide({**base, "lockup_pct": 4.9, "inst_competition": 299.0})["r2_flag"] is True
    assert rule.decide({**base, "lockup_pct": 4.9})["r2_flag"] is False
    assert rule.decide({**base, "lockup_pct": 5.0, "final_price": 13000})["r2_flag"] is False


def test_decision_from_fixture(rule, monkeypatch, tmp_path):
    from ipo.fetch import decode_page

    monkeypatch.setattr(rule, "get_html", lambda url: decode_page(FIXTURE.read_bytes(), url))
    rule.record_decision("0175C0", 2352, tmp_path / "out", rule.setup(), now=at("2026-11-17T20:00:00+09:00"))
    saved = json.loads((tmp_path / "out" / "0175C0-decision.json").read_bytes())
    assert (saved["final_price"], saved["band_low"], saved["inst_competition"], saved["lockup_pct"]) == (
        19000, 19000, 173.42, 0.57)
    assert saved["r1_skip"] is True and saved["r2_flag"] is True
    assert saved["name"] == "유캐스트" and saved["source_url"].endswith("?o=v&no=2352")


def test_rejects_before_demand_result(rule, monkeypatch, tmp_path):
    monkeypatch.setattr(rule, "get_html", page(inst="-", lock="0.00%"))
    with pytest.raises(ValueError, match="demand-forecast result"):
        rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    assert not list((tmp_path / "out").glob("*"))


def test_rejects_after_subscription_start(rule, tmp_path):
    with pytest.raises(ValueError, match="subscription"):
        rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-12-01T00:00:00+09:00"))
    rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T23:59:00+09:00"))
    with pytest.raises(ValueError, match="already"):
        rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T23:59:30+09:00"))


@pytest.fixture
def decided(rule, tmp_path):
    directory = tmp_path / "out"
    rule.record_decision("999990", 1, directory, rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    return rule, directory


@pytest.mark.parametrize("label, early, late", [
    ("day1_close", "2026-12-01T15:59:00+09:00", "2026-12-01T16:01:00+09:00"),
    ("day2_pm", "2026-12-02T11:59:00+09:00", "2026-12-02T12:01:00+09:00"),
    ("final", "2026-12-02T15:59:00+09:00", "2026-12-02T16:01:00+09:00"),
])
def test_competition_label_windows(decided, label, early, late):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", label, directory, now=at(early))
    assert not (directory / f"999990-competition-{label}.json").exists()
    rule.record_competition("999990", label, directory, now=at(late))
    assert (directory / f"999990-competition-{label}.json").exists()


def test_day2_pm_closes_at_16(decided):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", "day2_pm", directory, now=at("2026-12-02T16:01:00+09:00"))
    rule.record_competition("999990", "day2_pm", directory, now=at("2026-12-02T15:59:00+09:00"))


def test_competition_missing_value_is_recorded_as_null(decided, monkeypatch):
    rule, directory = decided
    rule.record_competition("999990", "day1_close", directory, now=at("2026-12-01T17:00:00+09:00"))
    saved = json.loads((directory / "999990-competition-day1_close.json").read_bytes())
    assert saved["retail_competition"] is None and saved["decision_sha256"]
    monkeypatch.setattr(rule, "get_html", page(retail="0.49:1 (비례 1:1)"))
    rule.record_competition("999990", "final", directory, now=at("2026-12-02T17:00:00+09:00"))
    final = json.loads((directory / "999990-competition-final.json").read_bytes())
    assert (final["retail_competition"], final["raw_text"]) == (0.49, "0.49:1 (비례 1:1)")


def test_competition_rejects_repeat_unknown_label_and_missing_decision(decided, tmp_path):
    rule, directory = decided
    rule.record_competition("999990", "final", directory, now=at("2026-12-02T17:00:00+09:00"))
    with pytest.raises(ValueError, match="already"):
        rule.record_competition("999990", "final", directory, now=at("2026-12-02T17:05:00+09:00"))
    with pytest.raises(ValueError, match="label"):
        rule.record_competition("999990", "day3", directory, now=at("2026-12-02T17:05:00+09:00"))
    with pytest.raises(ValueError, match="decision"):
        rule.record_competition("111111", "final", directory, now=at("2026-12-02T17:05:00+09:00"))


def krx_source(code, open_price):
    return {"url": "https://data-dbg.krx.co.kr/svc/apis/sto/ksq_bydd_trd?basDd=20261210",
            "retrieved_at_kst": "2026-12-10T17:30:00+09:00", "source_sha256": "a" * 64,
            "rows": [{"BAS_DD": "20261210", "ISU_CD": code, "ISU_NM": "Example", "MKT_NM": "KOSDAQ",
                      "TDD_OPNPRC": str(open_price), "TDD_CLSPRC": str(open_price), "TDD_LWPRC": str(open_price - 500),
                      "TDD_HGPRC": str(open_price + 500),
                      "ACC_TRDVOL": "100000"}]}


def record_two(rule, directory, monkeypatch):
    cases = [("111111", page(price="13,000", inst="100.00:1", lock="1.50%", retail="4.00:1", code="111111"), 11700),
             ("222222", page(price="15,000", inst="500.00:1", lock="10.00%", retail="2.00:1", code="222222"), 16500)]
    for code, html, open_price in cases:
        monkeypatch.setattr(rule, "get_html", html)
        rule.record_decision(code, 1, directory, rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
        rule.record_competition(code, "final", directory, now=at("2026-12-02T17:00:00+09:00"))
        path = directory / f"{code}-decision.json"
        rule.write_immutable_json(directory / f"{code}-score.json", {
            "schema": "subscription_rule_score_v1", "decision_sha256": rule.digest(path),
            "scored_at_kst": "2026-12-10T17:40:00+09:00", "market": "KOSDAQ",
            "krx_source": krx_source(code, open_price), "open_krw": open_price})


def test_report_precision_recall_and_allocation(rule, tmp_path, monkeypatch):
    directory = tmp_path / "out"
    record_two(rule, directory, monkeypatch)
    out = rule.report(directory, rule.setup())
    assert (out["decisions"], out["scored"], out["losses"], out["allocation_missing"]) == (2, 2, 1, 0)
    lost = 2_500_000 + 13_000
    lost = lost * (11700 / 13000 - 1) - 2000
    for name in ("r1", "r2"):
        assert out[name]["skipped"] == 1 and out[name]["skipped_losses"] == 1
        assert out[name]["precision"] == 1.0 and out[name]["recall"] == 1.0
        assert out[name]["allocation_delta_krw"] == pytest.approx(-lost)
    assert out["competition_coverage"]["final"] == {"recorded": 2, "with_value": 2}
    assert out["competition_coverage"]["day1_close"] == {"recorded": 0, "with_value": 0}
    first = next(row for row in out["records"] if row["stock_code"] == "111111")
    assert first["actual_loss"] is True and first["pnl_krw"] == pytest.approx(lost)


def test_report_flags_missing_final_competition(rule, tmp_path, monkeypatch):
    directory = tmp_path / "out"
    record_two(rule, directory, monkeypatch)
    (directory / "111111-competition-final.json").unlink()
    out = rule.report(directory, rule.setup())
    assert out["allocation_missing"] == 1 and out["r1"]["allocation_delta_krw"] == 0
    assert out["r1"]["skipped_losses"] == 1


def test_report_detects_changed_files(rule, tmp_path, monkeypatch):
    directory = tmp_path / "out"
    record_two(rule, directory, monkeypatch)
    path = directory / "111111-decision.json"
    original = path.read_bytes()
    path.write_bytes(original.replace(b'"r1_skip": true', b'"r1_skip": false'))
    with pytest.raises(ValueError, match="differ"):
        rule.report(directory, rule.setup())
    path.write_bytes(original.replace(b'"final_price": 13000', b'"final_price": 13001'))
    with pytest.raises(ValueError, match="differ"):
        rule.report(directory, rule.setup())


def test_decision_rejects_page_for_other_stock(rule, tmp_path):
    with pytest.raises(ValueError, match="stock code"):
        rule.record_decision("9999X0", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    assert not list((tmp_path / "out").glob("*"))
    rule.record_decision(" 999990 ".strip().lower(), 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    assert json.loads((tmp_path / "out" / "999990-decision.json").read_bytes())["page_stock_code"] == "999990"


def test_decision_rejects_zero_competition(rule, monkeypatch, tmp_path):
    monkeypatch.setattr(rule, "get_html", page(inst="0.00:1"))
    with pytest.raises(ValueError, match="demand-forecast result"):
        rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    assert not list((tmp_path / "out").glob("*"))


def test_day1_close_rejects_after_day2_noon(decided):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", "day1_close", directory, now=at("2026-12-02T12:00:00+09:00"))
    rule.record_competition("999990", "day1_close", directory, now=at("2026-12-02T11:59:59+09:00"))


def test_final_rejects_on_listing_day(decided):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", "final", directory, now=at("2026-12-10T00:00:00+09:00"))
    rule.record_competition("999990", "final", directory, now=at("2026-12-09T23:59:59+09:00"))


@pytest.mark.parametrize("label, early, ok", [
    ("day1_close", "2026-12-01T15:59:59+09:00", "2026-12-01T16:00:00+09:00"),
    ("day2_pm", "2026-12-02T11:59:59+09:00", "2026-12-02T12:00:00+09:00"),
    ("final", "2026-12-02T15:59:59+09:00", "2026-12-02T16:00:00+09:00"),
])
def test_window_boundaries_to_the_second(decided, label, early, ok):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", label, directory, now=at(early))
    rule.record_competition("999990", label, directory, now=at(ok))


def test_single_day_subscription_windows(rule, monkeypatch, tmp_path):
    directory = tmp_path / "out"
    monkeypatch.setattr(rule, "get_html", page(sub="2026.12.01 ~ 2026.12.01"))
    rule.record_decision("999990", 1, directory, rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    for label, when in (("day1_close", "2026-12-01T17:00:00+09:00"), ("day2_pm", "2026-12-01T14:00:00+09:00")):
        with pytest.raises(ValueError, match="window"):
            rule.record_competition("999990", label, directory, now=at(when))
    rule.record_competition("999990", "final", directory, now=at("2026-12-01T16:00:00+09:00"))


def fake_days(rule, monkeypatch, rows):
    """rows: market -> list of (code, open)."""
    def read_day(day, market, key, cache):
        source = krx_source("000000", 1)
        source["url"] = rule.BASE + rule.ENDPOINTS[market] + "?basDd=" + day.replace("-", "")
        source["rows"] = [krx_source(code, price)["rows"][0] for code, price in rows.get(market, [])]
        return source
    monkeypatch.setattr(rule, "read_day", read_day)
    monkeypatch.setattr(rule, "provider_key", lambda name, env: "key")


def decided_one(rule, monkeypatch, tmp_path):
    directory = tmp_path / "out"
    monkeypatch.setattr(rule, "get_html", page(code="111111"))
    rule.record_decision("111111", 1, directory, rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    return directory


NOW = at("2026-12-10T17:40:00+09:00")


def test_score_file_picks_single_market_row(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("111111", 11700), ("333333", 5000)], "KOSPI": [("444444", 7000)]})
    rule.score_file("111111", directory, None, now=NOW)
    saved = json.loads((directory / "111111-score.json").read_bytes())
    assert (saved["market"], saved["open_krw"]) == ("KOSDAQ", 11700)
    assert [row["ISU_CD"] for row in saved["krx_source"]["rows"]] == ["111111"]
    assert rule.report(directory, rule.setup())["scored"] == 1


def test_score_rejects_code_in_both_markets(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("111111", 11700)], "KOSPI": [("111111", 11700)]})
    with pytest.raises(ValueError, match="exactly one"):
        rule.score_file("111111", directory, None, now=NOW)
    assert not (directory / "111111-score.json").exists()


def test_score_rejects_missing_row(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("333333", 5000)]})
    with pytest.raises(ValueError, match="exactly one"):
        rule.score_file("111111", directory, None, now=NOW)


def test_score_requires_closed_listing_session_fixed_clock(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {})
    with pytest.raises(ValueError, match="not closed"):
        rule.score_file("111111", directory, None, now=at("2026-12-10T15:29:59+09:00"))
    with pytest.raises(ValueError, match="exactly one"):  # at 15:30:00 the close check passes; the empty KRX data stops it next
        rule.score_file("111111", directory, None, now=at("2026-12-10T15:30:00+09:00"))
    assert not (directory / "111111-score.json").exists()


def test_score_rejects_name_mismatch_row(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("111111", 11700)]})
    inner = rule.read_day

    def renamed(day, market, key, cache):
        source = inner(day, market, key, cache)
        for row in source["rows"]:
            row["ISU_NM"] = "Another Company"
        return source
    monkeypatch.setattr(rule, "read_day", renamed)
    with pytest.raises(ValueError, match="issuer differs"):
        rule.score_file("111111", directory, None, now=NOW)
    assert not (directory / "111111-score.json").exists()


def test_score_rejects_source_retrieved_before_close(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("111111", 11700)]})
    inner = rule.read_day

    def early(day, market, key, cache):
        source = inner(day, market, key, cache)
        source["retrieved_at_kst"] = "2026-12-10T15:29:59+09:00"
        return source
    monkeypatch.setattr(rule, "read_day", early)
    with pytest.raises(ValueError, match="after listing-day close"):
        rule.score_file("111111", directory, None, now=NOW)
    assert not (directory / "111111-score.json").exists()


def test_score_twice_rejected(rule, monkeypatch, tmp_path):
    directory = decided_one(rule, monkeypatch, tmp_path)
    fake_days(rule, monkeypatch, {"KOSDAQ": [("111111", 11700)]})
    rule.score_file("111111", directory, None, now=NOW)
    first = (directory / "111111-score.json").read_bytes()
    with pytest.raises(ValueError, match="already"):
        rule.score_file("111111", directory, None, now=at("2026-12-10T18:00:00+09:00"))
    assert (directory / "111111-score.json").read_bytes() == first


def test_day2_pm_rejects_at_16_00(decided):
    rule, directory = decided
    with pytest.raises(ValueError, match="window"):
        rule.record_competition("999990", "day2_pm", directory, now=at("2026-12-02T16:00:00+09:00"))
    assert not (directory / "999990-competition-day2_pm.json").exists()
    rule.record_competition("999990", "day2_pm", directory, now=at("2026-12-02T15:59:59+09:00"))


def test_decision_rejects_blank_page_stock_code(rule, monkeypatch, tmp_path):
    monkeypatch.setattr(rule, "get_html", page(code=""))
    with pytest.raises(ValueError, match="stock code"):
        rule.record_decision("999990", 1, tmp_path / "out", rule.setup(), now=at("2026-11-30T20:00:00+09:00"))
    assert not list((tmp_path / "out").glob("*"))


@pytest.mark.xfail(strict=True, reason="report() reads only the three known labels, so a stray label file is ignored")
def test_report_rejects_unknown_competition_label_file(decided):
    rule, directory = decided
    (directory / "999990-competition-day3.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        rule.report(directory, rule.setup())
