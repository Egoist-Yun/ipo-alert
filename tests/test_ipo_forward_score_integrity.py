"""Regression tests for validating score files before publishing the shared record."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def forward_files(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from collect_ipo_krx_daily import BASE, ENDPOINTS
    from export_ipo_forward_records import artifact_paths, encode
    from refresh_ipo_forward_records import refresh
    from score_ipo_exit_shadow import score as exit_score
    from score_model_b_forward_prediction import score as model_b_score

    docs = ROOT / "docs"
    for path in artifact_paths(docs):
        (tmp_path / path.name).write_bytes(path.read_bytes())

    prediction = (tmp_path / "ipo-step-05-model-b-forward-0175C0-prediction.json").read_bytes()
    shadow = (tmp_path / "ipo-step-07-exit-shadow-0175C0.json").read_bytes()
    preregistered = json.loads(prediction)
    observation = "2026-11-30T16:00:00+09:00"
    market = "KOSDAQ"
    verified_source = {
        "url": BASE + ENDPOINTS[market] + "?basDd=20261130",
        "retrieved_at_kst": observation, "source_sha256": "a" * 64,
        "rows": [{"BAS_DD": "20261130", "ISU_CD": "0175C0", "ISU_NM": preregistered["name"],
                  "MKT_NM": market, "TDD_OPNPRC": "19000", "TDD_CLSPRC": "19500",
                  "TDD_LWPRC": "18900", "TDD_HGPRC": "20000", "ACC_TRDVOL": "1000"}],
    }
    scored_at = datetime.fromisoformat(observation)
    model_b = model_b_score(preregistered, market, verified_source, scored_at)
    model_b.update(prediction_sha256=hashlib.sha256(prediction).hexdigest(),
                   registry_sha256=preregistered["registry_sha256"], evidence_sha256=preregistered["evidence_sha256"])
    exit_rule = exit_score(json.loads(shadow), preregistered, market, verified_source, scored_at)
    exit_rule.update(shadow_sha256=hashlib.sha256(shadow).hexdigest(), prediction_sha256=model_b["prediction_sha256"])
    paths = {"model_b": tmp_path / "ipo-step-05-model-b-forward-0175C0-score.json",
             "exit": tmp_path / "ipo-step-07-exit-shadow-0175C0-score.json"}
    scores = {"model_b": model_b, "exit": exit_rule}
    for model, path in paths.items():
        path.write_bytes(encode(scores[model]))
    return refresh, paths, scores


def test_valid_scores_publish_and_retain_a_zero_return(tmp_path, forward_files):
    refresh, _, _ = forward_files
    output = tmp_path / "snapshot.json"
    assert refresh(tmp_path, output)
    records = json.loads(output.read_bytes())
    assert records["counts"] == {"awaiting_result": 0, "scored": 2}
    actual = {row["model"]: row["outcome"]["actual_returns"] for row in records["records"]}
    assert actual["model_b"] == {"target_01": 0.0}
    assert actual["exit_shadow"]["target_02"] == pytest.approx(19500 / 19000 - 1)
    assert not refresh(tmp_path, output)


@pytest.mark.parametrize(("model", "keys", "value"), [
    ("model_b", ("actual_return",), -0.5),
    ("model_b", ("actual_loss",), True),
    ("model_b", ("offer_price_krw",), 1000),
    ("model_b", ("four_minus_two_absolute_error",), 1.0),
    ("model_b", ("metrics", "two_inputs", "brier"), 0.75),
    ("exit", ("actual_open_to_close",), -0.5),
    ("exit", ("hypothetical_equal_sell_cost_bps", "20", "range_guard_effect"), 0.5),
    ("exit", ("hypothetical_equal_sell_cost_bps", "0", "returns_from_offer_price", "unguarded"), 1.0),
    ("exit", ("krx_evidence", "retrieved_at_kst"), "2026-11-30T15:29:59+09:00"),
])
def test_mismatched_scores_preserve_the_last_valid_snapshot(tmp_path, forward_files, model, keys, value):
    refresh, paths, scores = forward_files
    output = tmp_path / "snapshot.json"
    assert refresh(tmp_path, output)
    before = output.read_bytes(), output.stat().st_mtime_ns
    changed = scores[model]
    for key in keys[:-1]:
        changed = changed[key]
    changed[keys[-1]] = value
    paths[model].write_text(json.dumps(scores[model], ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match="does not match|session boundary"):
        refresh(tmp_path, output)
    assert (output.read_bytes(), output.stat().st_mtime_ns) == before
    assert not list(tmp_path.glob("*.tmp"))
