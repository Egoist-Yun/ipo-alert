"""Local Streamlit view of the forward IPO evaluation records."""

import json
import os
import sys
from datetime import datetime
from html import escape
from pathlib import Path

import streamlit as st

DASHBOARD = Path(__file__).resolve().parent
DEFAULT_RECORDS = DASHBOARD.parent / "docs" / "ipo-forward-records.json"
MODELS = {"model_a": "청약 전 예측", "model_b": "상장 전 예측", "exit_shadow": "매도 규칙 비교"}
STATUS = {"awaiting_result": "채점 대기", "scored": "채점 완료"}
TARGETS = {"target_01": "공모가 → 시가", "target_02": "시가 → 종가", "target_03": "공모가 → 종가"}
SCENARIOS = {
    "documented_publication": "공개 근거",
    "feed_schedule_18_10": "거래소 전송 가정",
    "feed_plus_3_calendar_days": "전송 3일 지연 가정",
}
VARIANTS = {
    "baseline": "기준선", "candidate": "후보 모델", "two_inputs": "두 입력", "four_inputs": "네 입력",
    "unguarded": "기본 규칙", "range_guarded": "학습 범위 확인",
}
DECISIONS = {"open": "시초가 매도", "close": "종가 매도"}
REFRESH_SECONDS = 15


def load_records(path):
    payload = json.loads(path.read_bytes())
    if payload["schema"] != "ipo_forward_records_v1":
        raise ValueError("Unsupported record version")
    records = payload["records"]
    if not isinstance(records, list) or any(
        row["status"] not in STATUS or row["model"] not in MODELS
        or not isinstance(row["forecasts"], list)
        or (row["status"] == "scored" and (row["outcome"] is None or row["evaluation"] is None))
        or (row["status"] != "scored" and (row["outcome"] is not None or row["evaluation"] is not None))
        for row in records
    ):
        raise ValueError("Unexpected record layout")
    counts = {key: sum(row["status"] == key for row in records) for key in STATUS}
    if counts != payload["counts"]:
        raise ValueError("Record counts do not reconcile")
    return records, counts


def percent(value, *, signed=False):
    if value is None:
        return "—"
    return format(value, "+.2%" if signed and value else ".2%").replace("-", "−")


def won(value):
    return "—" if value is None else f"{value:,}원"


def date_time(value):
    return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")


def table(headers, rows, label):
    columns = "".join(f'<th scope="col">{escape(header)}</th>' for header in headers)
    body = "".join(
        "<tr>" + f'<th scope="row">{escape(str(row[0]))}</th>'
        + "".join(f"<td>{escape(str(cell))}</td>" for cell in row[1:]) + "</tr>"
        for row in rows
    )
    return (f'<div class="ipo-table-scroll" role="region" tabindex="0" aria-label="{escape(label)}">'
            f'<table class="ipo-table"><thead><tr>{columns}</tr></thead><tbody>{body}</tbody></table></div>')


def record_tables(record):
    shadow = record["model"] == "exit_shadow"
    scenario = record["model"] == "model_a"
    headers = ["구분", "예상 수익률", "매도 선택" if shadow else "손실 확률", "학습 종목"]
    if scenario:
        headers[:1] = ["타깃", "시나리오", "구분"]
    rows = []
    forecasts = record["forecasts"]
    if record["model"] == "model_b":
        forecasts = sorted(forecasts, key=lambda item: item["variant"] != "two_inputs")
    for item in forecasts:
        variant = VARIANTS.get(item["variant"], item["variant"])
        values = [variant, percent(item["predicted_return"], signed=True),
                  DECISIONS.get(item.get("decision"), "—") if shadow else percent(item["loss_probability"]),
                  f"{item['training_ipos']}종"]
        if scenario:
            values[:0] = [TARGETS.get(item["target"], item["target"]), SCENARIOS.get(item["scenario"], item["scenario"])]
        rows.append(values)
    parts = [table(headers, rows, "예측 결과")]
    outcome = record["outcome"]
    if outcome:
        actual = ", ".join(f"{TARGETS.get(key, key)} {percent(value, signed=True)}"
                           for key, value in outcome["actual_returns"].items())
        parts.append(table(["실측", "공모가", "시가", "종가"],
                           [[actual, won(outcome["offer_krw"]), won(outcome["open_krw"]), won(outcome["close_krw"])]],
                           "KRX 실측"))
    evaluation = record["evaluation"]
    if evaluation and "metrics" in evaluation:
        metrics = [[VARIANTS.get(key, key), f"{value['absolute_error'] * 100:.2f}%p", f"{value['brier']:.4f}"]
                   for key, value in evaluation["metrics"].items()]
        parts.append(table(["채점", "절대오차", "Brier"], metrics, "수익률 및 손실확률 채점"))
    if evaluation and "hypothetical_equal_sell_cost_bps" in evaluation:
        metrics = [[f"{cost}bp", percent(value["returns_from_offer_price"]["unguarded"], signed=True),
                    percent(value["returns_from_offer_price"]["range_guarded"], signed=True),
                    "미산정" if value["range_guard_effect"] is None else f"{value['range_guard_effect'] * 100:+.2f}%p"]
                   for cost, value in evaluation["hypothetical_equal_sell_cost_bps"].items()]
        parts.append(table(["비용 가정", "기본 규칙", "학습 범위 확인", "보류 효과"], metrics, "비용별 매도 결과"))
    return "".join(parts)


def display_record(record):
    title = MODELS[record["model"]]
    targets = " / ".join(dict.fromkeys(TARGETS.get(x["target"], x["target"]) for x in record["forecasts"]))
    label = escape(STATUS[record["status"]])
    date = escape(record["scheduled_listing_date"] or "일정 미확인")
    date_label = "상장일" if record["status"] == "scored" else "상장 예정"
    st.html(f"""
        <article class="ipo-record">
          <header class="ipo-record-head">
            <div><h3>{escape(title)}</h3><p>{escape(targets)}</p></div>
            <span class="ipo-status ipo-{record["status"]}">{label}</span>
          </header>
          <p class="ipo-identity">{escape(record["name"])} <span>{escape(record["stock_code"])}</span>
             <span class="ipo-listing">{date_label} {date}</span></p>
          {record_tables(record)}
        </article>""")
    with st.expander(f"{record['name']} {title}의 기록 근거"):
        st.caption(f"예측 기록 {date_time(record['issued_at_kst'])} KST")
        st.caption(f"예측 기준 {date_time(record['cutoff_kst'])} KST")
        source_rows = [
            [name, value["file"], value["sha256"]]
            for key, name in (("forecast", "예측"), ("registry", "등록"), ("evidence", "입력"), ("score", "채점"))
            if (value := record["sources"].get(key))
        ]
        st.html(table(["자료", "파일명", "SHA-256"], source_rows, "기록의 원본 파일"))


@st.fragment(run_every=REFRESH_SECONDS)
def render_records():
    path = Path(os.environ.get("IPO_FORWARD_RECORDS", str(DEFAULT_RECORDS)))
    source = os.environ.get("IPO_FORWARD_SOURCE_DIR")
    refresh_failed = False
    if source is not None or path == DEFAULT_RECORDS:
        scripts = str(DASHBOARD.parent / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        from refresh_ipo_forward_records import refresh

        try:
            refresh(Path(source) if source is not None else DEFAULT_RECORDS.parent, path)
        except (AttributeError, OSError, KeyError, TypeError, ValueError):
            refresh_failed = True
    try:
        records, counts = load_records(path)
    except (OSError, KeyError, TypeError, ValueError):
        st.error("예측 기록을 불러올 수 없습니다. 공통 JSON을 다시 생성한 뒤 화면을 새로고침하세요.")
        return
    if refresh_failed:
        st.warning("새 기록을 검증하지 못해 마지막으로 확인된 결과를 표시합니다.")
    st.html(f"""
        <dl class="ipo-summary" aria-label="전체 채점 현황">
          <div><dt>채점 대기</dt><dd>{counts['awaiting_result']}<span>건</span></dd></div>
          <div><dt>채점 완료</dt><dd>{counts['scored']}<span>건</span></dd></div>
        </dl>""")
    if not records:
        st.info("아직 사전 예측 기록이 없습니다.")
        return

    issuers = {row["stock_code"]: row["name"] for row in records}
    issuer_filter, status_filter = st.columns(2)
    with issuer_filter:
        issuer = st.selectbox("종목", [None, *sorted(issuers)],
                              format_func=lambda value: f"{issuers[value]} ({value})" if value else "전체 종목",
                              key="ipo_issuer")
    with status_filter:
        status = st.selectbox("채점 상태", [None, *STATUS],
                              format_func=lambda value: STATUS[value] if value else "전체 상태", key="ipo_status")
    visible = [row for row in records
               if (issuer is None or row["stock_code"] == issuer) and (status is None or row["status"] == status)]
    st.html(f'<h2 class="ipo-records-title">예측 기록 <span>{len(visible)}건</span></h2>')
    if not visible:
        st.info("선택한 조건에 해당하는 기록이 없습니다. 종목 또는 채점 상태를 바꿔 보세요.")
        return
    priority = {key: index for index, key in enumerate(MODELS)}
    for row in sorted(visible, key=lambda item: (
        item["scheduled_listing_date"] or "9999", item["stock_code"], priority[item["model"]], item["cutoff_kst"]
    )):
        display_record(row)


def main():
    st.set_page_config(page_title="IPO 예측 검증", layout="wide", initial_sidebar_state="collapsed")
    st.html(DASHBOARD / "forward_records.css")
    st.html("""
        <header class="ipo-masthead">
          <h1>IPO 예측 검증</h1>
          <p>상장 전에 기록한 예측을 KRX 시세와 비교합니다.</p>
        </header>""")
    render_records()


if __name__ == "__main__":
    main()
