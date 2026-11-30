# Model A 45% 사전 검증

2026-11-30 10:29:50 KST에 실시간 검증 규칙을 고정했다. 이후 청약 전에 기록한 Model A 손실 확률이 **45% 이상**이면 가상으로 청약을 건너뛴다. 평가에 이미 사용한 종목과 학습 후보에 들어 있던 종목은 제외한다. 종목당 가상 배정액은 100만 원으로 같고, KRX 공식 시가에 전량 매도하며 비용·세금을 제외한다. 시가와 공모가가 같으면 손실은 0이다. 매 회차에 모두 청약, 같은 45%를 적용한 과거 손실 빈도, Model A를 같은 표본에서 비교한다. [고정 설정](ipo-step-07-model-a-45-forward-protocol.json) · [과거 임계값 비교](ipo-step-07-model-a-subscription-thresholds.md)

기존 첫 사전 기록기는 고정 가격 공개 파일 한 개를 사용해 현재 확보된 시가 학습 결과가 5건이었다. 이번 실시간 검증에는 과거 임계값 연구에 사용한 공개 근거 파일 세 개를 고정했다. 예측 시점까지 공개된 시가 결과만 사용하며 11월 30일 조회 기준으로 41종이 가용하다. 최소 20종이어야 확률을 기록한다. 청약 전 확정 공모가와 기관 수요예측 경쟁률의 원문, 공개 분, KIND 일정·가격이 검증된 경우만 예측을 저장한다.

## 현재 공식 자료 확인

2026-11-30 10:30 KST의 KIND·DART 조회와 10:32 KST의 KIND 등록 범위 재확인 기준이다. [공식 조회 기록](ipo-step-07-model-a-45-candidate-check.json)

| 후보 | KIND 청약 시작 | KIND 상장 예정 | 사전 예측 상태 |
| --- | --- | --- | --- |
| 이노보테라퓨틱스 | 2026-12-07 | 2026-12-16 | 확정 조건 및 공모가 확인 대기 |
| 씨아이에스케미칼 | 2027-01-21 | 2027-02-03 | 일정 변경 반영. 확정 조건 및 공모가 확인 대기 |
| 엔키화이트햇 | 조회되지 않음 | 조회되지 않음 | KIND 일정·가격과 DART 확정 조건 확인 대기 |

실제 사전 예측 0건, 채점 0건이다. KIND와 DART에서 공식 입력이 준비되면 청약 시작일 00:00 KST 전에 예측을 보존한다. 상장일 공식 KRX 일별 시세가 공개된 뒤 시가를 채점한다. [KIND 공모 현황](https://kind.krx.co.kr/listinvstg/pubofrprogcom.do?method=searchPubofrProgComMain) · [DART 공시 검색](https://dart.fss.or.kr/dsab007/main.do)

## 실행

공식 증거 수집은 [기존 Model A 입력 수집 절차](ipo-step-05-model-a-forward.md#사전-예측-기록-절차)를 사용한다. 명단 조회 기간은 청약 일정에 맞춰 잡는다. 예측부터 45% 검증 명령을 사용한다.

~~~sh
python -B scripts/run_model_a_45_forward.py predict "<검증 증거 JSON>" --registry "<새 KIND 명단 JSON>"
python -B scripts/run_model_a_45_forward.py score "<KRX 종목코드>" --provider-env "<KRX 설정 경로>"
python -B scripts/run_model_a_45_forward.py report
~~~

기본 출력 기록 폴더는 `docs/ipo-model-a-45-forward`다. 예측과 점수는 기존 파일에 덮어쓰지 않는다. 집계는 예측을 당시 근거에서 재현하고, 연결된 점수와 KRX 시가를 대조한 뒤 손실 회피 건수와 금액, 건너뛴 수익, 순손익 차이, Brier, 예상 수익률 MAE를 출력한다. 사전 예측과 공식 결과가 쌓이면 누적 손익과 실제 손실 표본 수를 보고 판단한다.
