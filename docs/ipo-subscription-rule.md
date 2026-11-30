# 청약 전 단순 규칙과 청약 중 경쟁률 기록

신규 IPO마다 세 가지를 기록한다. (1) 청약 시작 전 38 상세 페이지 값으로 고정 규칙의 판정을 저장한다. (2) 청약 1일차 마감 후, 2일차 오후, 최종의 일반청약 경쟁률을 저장한다. (3) 상장일 KRX 공식 시가로 채점하고 비례 배정 손익까지 보고한다. 모델 적합은 없고 Model A·A2와 독립이다. [고정 설정(v2)](ipo-subscription-rule-protocol-v2.json) · [v1](ipo-subscription-rule-protocol.json). v1 커밋 뒤 종목코드 대조·경쟁률 창 상한·0 이하 경쟁률 거부를 보완해 코드 해시가 바뀌었고, v2가 v1을 해시로 참조한다.

## 규칙

- **R1(주 규칙):** `inst_competition < 300`이면 청약을 건너뛴다(`skip`).
- **R2(보조, 기록만):** `lockup_pct < 5` 그리고 (`final_price <= band_low` 또는 `inst_competition < 300`)이면 `flag`.

근거는 2022~2023-06 평가다. R1(기관 경쟁률 300 미만 건너뜀)은 하락의 74%를 포착했다. 3변수 모델과의 손익 차이 신뢰구간은 −81만~+535만 원이라 우열이 없었다. 38의 공모가·기관 경쟁률·확약은 DART 검증값과 138/138, 9/9 일치했다. 이 근거는 규칙을 정하는 데 쓴 구간의 결과이며 사전 검증이 아니다.

## 저장 조건

- 판정은 38 페이지의 종목코드가 입력 코드와 같고, 스냅샷 시각이 청약 시작일 00:00 KST 전이고 확정공모가·희망공모가 하단·기관 경쟁률·확약 비율·청약일·상장일이 모두 있을 때만 저장한다. 수요예측 전 페이지는 기관 경쟁률이 비거나 0 이하이고 확약을 0%로 보여주므로 거부한다.
- 경쟁률 라벨은 `day1_close`(청약 1일차 16:00 이후~2일차 12:00 전), `day2_pm`(2일차 12:00~16:00 전), `final`(2일차 16:00 이후~상장일 00:00 전)뿐이다. 청약이 하루뿐이면 `final`만 허용한다. 같은 라벨은 한 번만 저장한다. 청약 중 경쟁률이 비어 있으면 `retail_competition: null`로 남긴다.
- 채점은 상장일 장 마감 뒤 KRX 공식 시가로 한다. 손실은 시가가 공모가보다 낮을 때이며 같으면 손실이 아니다.
- 손익(보고용): 증거금 1,000만 원, 배정액 = min(1,000만 / 최종 경쟁률, 2,000만) + 공모가 1주, 손익 = 배정액 × (시가 / 공모가 − 1) − 2,000원. 최종 경쟁률이 없으면 손익에서 빼고 `allocation_missing`에 센다.

## 실행

1. 판정: 수요예측 결과 공시 후 청약 전날까지. `python -B scripts/run_subscription_rule.py decide <종목코드> <no_38>`
2. 1일차 마감 후(16시 이후): `python -B scripts/run_subscription_rule.py competition <종목코드> day1_close`
3. 2일차 12~16시: `python -B scripts/run_subscription_rule.py competition <종목코드> day2_pm`
4. 2일차 16시 이후: `python -B scripts/run_subscription_rule.py competition <종목코드> final`
5. 상장일 장 마감 후: `python -B scripts/run_subscription_rule.py score <종목코드>` (`KRX_AUTH_KEY` 필요)
6. 집계: `python -B scripts/run_subscription_rule.py report`

현재 판정 0건, 채점 0건이다.
