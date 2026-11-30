"""Check the subscription replay's cutoff, threshold and break-even boundaries."""

from datetime import date, timedelta
from pathlib import Path


def test_replay_excludes_late_labels_and_treats_a_tie_as_break_even(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import evaluate_model_a_subscription_risk as risk

    cutoff = risk.kst_timestamp("2026-10-05T00:00:00+09:00")
    published = cutoff - timedelta(minutes=1)
    history = {"code": "000001", "listing": date(2026, 10, 2), "cutoff": cutoff - timedelta(days=7),
               "public": (cutoff,), "returns": (-0.1,), "features": (10000, 12)}
    training = [history, {**history, "code": "000002", "public": (cutoff + timedelta(minutes=1),),
                          "returns": (0.5,)}]
    sample = {"code": "000003", "listing": date(2026, 10, 10), "cutoff": cutoff,
              "returns": (0.0,), "features": (10000, 10)}
    source = {"name": "Example", "matched_source_values": {"offer_price": {"value": "10000"}},
              "krx_quote": {"open_krw": 10000},
              "public_evidence": {"receipt_no": "20261004000001", "public_by_kst": published.isoformat()}}
    monkeypatch.setattr(risk, "MIN_HISTORY", 1)

    def fixed_prediction(features, returns, prediction_features, baseline):
        assert returns.tolist() == [-0.1]
        return -0.2, risk.THRESHOLD, False

    monkeypatch.setattr(risk, "fit_predict", fixed_prediction)
    row = risk.replay(sample, source, training)
    assert row["training_labels"] == [{"stock_code": history["code"], "public_by_kst": cutoff.isoformat()}]
    assert row["skip"]["model_a"] is True
    assert row["actual_loss"] is False
    summary = risk.summarize([row])
    model = summary["rules"]["model_a"]
    assert summary["flat"] == 1
    assert model["skipped_flat"] == 1
    assert model["avoided_losses"] == 0 and model["skipped_gains"] == 0
    assert model["delta_vs_all_krw"] == 0
    assert model["loss_recall_wilson_95"] is None
