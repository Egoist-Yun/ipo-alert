# IPO 예측 프로젝트 진행 단계

[원본 인계 자료](../IPO_Prediction_Model_Codex.zip)의 STEP 01~10을 적용한다. 아래 상태는 2026-11-30 KST에 확인한 작업공간과 기록을 기준으로 한다.

원본 인계 ZIP과 장중 원본 로그는 로컬 보관 자료다. 단계별 검증 결과와 사용한 소스 해시는 이 문서에서 연결한 파일에 기록한다.

프로젝트의 1순위는 **Model A로 청약 전에 손실 위험이 높은 IPO를 걸러낼 수 있는지 검증하는 것**이다. 배정 주식을 시초가에 매도한다고 가정한다. 주 지표는 KRX 공식 시가가 공모가 미만일 확률이며, 공모가 대비 예상 수익률을 함께 기록한다. 시초가 이후 첫 5분 하락은 보조 목표다. Model B는 청약 종료 후 상장일 대응에, C·D는 보유 중 매도 판단에 사용한다. [청약 손실 회피 검증 계획](ipo-step-07-model-a-subscription-protocol.md)

| 단계 | 상태 | 확인된 산출물과 남은 작업 |
| --- | --- | --- |
| **STEP 01 · 예측 목적 및 타깃 변수 확정** | 설계 승인 완료 | A~D의 예측 시점과 네 타깃을 확정했다. Target 04는 개장 5분 시점 가격에서 종가까지의 수익률이며 백테스트의 실제 진입가 검증은 STEP 07에서 다룬다. [원본 STEP 01](../IPO_Prediction_Model_Codex.zip) |
| **STEP 02 · 데이터 수집 대상 및 독립변수 확정** | 설계 승인 완료 | 모델별 후보 변수와 입력 시점을 확정했다. 실제 확보율과 학습에 사용할 변수는 STEP 04~06에서 확인한다. [원본 STEP 02](../IPO_Prediction_Model_Codex.zip) |
| **STEP 03 · Python 자동 수집 프로그램 개발** | 부분 구현 | KIND·DART·KRX의 수집과 KIS 장중 수집을 구현했다. 전체 수집의 단일 운영 경로, 저장소 연동, 실패 후 재수집은 확인이 남아 있다. [공식 데이터 대조와 장중 수집](ipo-step-04-preliminary.md) |
| **STEP 04 · 데이터 전처리 및 탐색적 분석** | 진행 중 | 194종 KRX 시가·종가, 138종 청약 전 공시 입력, 6종 KIS 과거 분봉을 대조했다. C·D에 필요한 장중 수신 시각, 분봉 종료 의미, 입력의 가용성을 계속 검증한다. [자료와 검증 범위](ipo-step-04-preliminary.md) · [과거 분봉 대조](ipo-step-04-kis-history-audit.json) |
| **STEP 05 · 머신러닝 모델 학습 및 비교** | A·B 예비 비교 완료 | 청약 전 공모가와 기관 경쟁률로 Model A의 손실 확률을 추정하고, 과거 손실 빈도와 비교했다. B는 청약 종료 후 상장일 대응으로 검증한다. C·D 학습에는 장중 자료 확인이 필요하다. [Model A 검증](ipo-step-07-model-a-subscription-risk.md) · [Model B 비교](ipo-step-05-model-b-comparison.md) · [공통 기록](ipo-forward-records.json) |
| **STEP 06 · 하이퍼파라미터 최적화** | 검증 구간 비교 완료 | 기존 검증 21종에서 A·B의 고정 설정과 후보를 비교했다. 수익률 설정 6개를 최종 평가 대상으로 고정하고 손실 확률 설정은 유지했다. 마지막 21종은 최종 평가용으로 보존했다. [후보 설정과 검증 결과](ipo-step-06-model-tuning.md) |
| **STEP 07 · 백테스팅 및 SHAP 분석** | A 청약 회피 43종 검증 완료 | 청약 회피 25% 규칙은 기존 21종에서 손익이 개선됐으나 추가 22종에서는 악화됐다. 기준선보다 Brier가 낮았으며 청약 회피 규칙의 운영 적용은 보류한다. A에 수요예측 확약 비율을 더한 A2는 같은 신규 IPO에서 병행 기록한다(탐색 단계). [A2 병행 기록](ipo-step-07-model-a2-forward.md) · [청약 손실 회피 결과](ipo-step-07-model-a-subscription-risk.md) · [이전 최종 평가](ipo-step-07-holdout.md) · [SHAP](ipo-step-07-exit-forecast-shap.md) |
| **STEP 08 · Streamlit 대시보드 개발** | 로컬 구현 | A·B 예측, 매도 규칙, 채점 상태와 근거 파일을 조회한다. 실제 채점과 C·D 관측 데이터 연결은 후속 검증 범위다. [로컬 화면](../dashboard/README.md) |
| **STEP 09 · 신규 IPO 데이터 갱신 및 예측 자동화** | 부분 구현 | 후속 공시 확인, 확인된 증거로 A·B 예측 저장, 상장 후 채점과 공통 JSON 갱신이 가능하다. 신규 공시부터 입력 근거를 확보하고 예측하는 전 과정은 확인이 남아 있다. [후속 종목 등록](ipo-step-05-model-b-forward.md#후속-종목-등록-및-예측) · [채점·갱신](ipo-forward-record-contract.md#step-09-자동-갱신) |
| **STEP 10 · 성능 관리 및 재학습** | 집계 구현 | 표본 수, MAE, Brier와 매도 규칙 차이를 집계한다. Model B의 실시간 사전 예측 종합 비교는 채점이 끝난 신규 IPO 20종에서 진행한다. 재학습·교체 기준과 검증 절차는 후속 범위다. [성능 집계](ipo-forward-record-contract.md#step-10-성능-집계) |

## 다음 진행 순서

1. **STEP 04·05·07 Model A 청약 손실 회피 검증.** 기존 최종 21종과 추가 22종에서 손실 회피와 수익 기회비용을 확인했다. 합산 표본에서는 41~46%의 손익이 가장 높았고, 앞선 18종에서 고른 25%의 이후 손익은 두 표본에서 엇갈렸다. 추가 독립 표본에서 45%를 고정해 검증한다. [고정 25% 검증](ipo-step-07-model-a-subscription-risk.md) · [임계값 비교](ipo-step-07-model-a-subscription-thresholds.md)
2. **STEP 09·10 실시간 사전 예측 누적.** Model A 45% 규칙을 고정했다. 공식 입력이 들어오면 청약 전에 저장하고 상장일 시가와 대조한다. 채점된 신규 IPO 20종이 쌓이면 B의 실시간 사전 예측을 종합 비교한다. 같은 신규 IPO에서 확약 비율을 더한 A2의 손실 확률도 함께 저장해 Brier를 비교한다. [A 실시간 검증](ipo-step-07-model-a-45-forward.md) · 모델 없이 기관 경쟁률 300 미만이면 건너뛰는 단순 규칙 R1의 판정과 청약 중 경쟁률도 병행 기록한다. [단순 규칙 기록](ipo-subscription-rule.md) · [A2 병행 기록](ipo-step-07-model-a2-forward.md) · [B 과거 비교](ipo-step-07-model-b-unused-history.md)
3. **STEP 04·09 상장일 관측과 매도 판단을 병행.** 유캐스트와 후속 IPO는 공식 자료가 들어오는 대로 등록 설정에 따라 채점한다. 첫 5분 하락과 C·D 매도 판단에 필요한 장중 자료의 시각과 체결 근거를 확인한다. [유캐스트 오전 실측](ipo-step-04-ucast-opening-audit.json)

## 단계 표시 정정

2026-11-29 KIS 과거 분봉 대조의 기존 STEP 06 표기를 STEP 04로 정정했다. STEP 06은 원본 계획의 하이퍼파라미터 최적화에 사용한다.
