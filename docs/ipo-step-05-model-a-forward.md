# STEP 05 · Model A 독립 후속 평가

청약 손실 회피 실험의 예측·채점 명령과 최신 후보 상태는 [45% 사전 검증](ipo-step-07-model-a-45-forward.md)에 있다. 이 문서의 증거 수집 절차는 해당 실험에도 적용한다.

## 평가 등록

2026-11-27 17:40 KST에 모델 코드, NumPy 버전, 기준선, 기존 입력과 타깃 증거의 버전을 고정했다. 직전 비교에 쓰인 138종의 마지막 청약 시작일은 2026-11-06이다. 사전 예측 여부를 입증하기 위해 등록 다음 날인 2026-11-28 KST 이후에 시작하는 청약을 새 평가에 포함한다. 첫 일정 조회 범위는 2026-12-31까지다.

등록 이후 국내 코스피·코스닥 일반 IPO를 청약일 기준으로 추적한다. 스팩 등 기존 범위 제외 사례는 별도로 기록한다. KIND가 청약일·상장일을 변경하면 공식 변경 근거를 먼저 확인한다. 공모가와 기관 수요예측 경쟁률이 모두 청약 전 공시에서 확인되고 종목 식별과 가격 대조가 끝나면 같은 시점의 기준선과 후보 예측을 한 파일에 저장한다. 상장 후 KRX 정규장 시가·종가로 타깃 01~03을 계산해 두 예측의 MAE와 Brier를 짝지어 비교한다. 실제 공개 시각과 KRX 전송 일정에 기반한 가정은 각각 집계한다.

## 2026-11-27 확인 결과

| 11-27 KIND 공모기업 현황에 등재된 후보 | 청약 예정 | 상장 예정 | 입력 상태 |
| --- | --- | --- | --- |
| 이노보테라퓨틱스 | 12-07~12-08 | 12-16 | 기관 수요예측 기간 중. 확정 공모가와 발행조건 확정 공시 미확인 |
| 씨아이에스케미칼 | 12-10~12-11 | 12-22 | 기관 수요예측 시작 예정 11-30. 확정 공모가와 발행조건 확정 공시 미확인 |

KIND에 표시된 두 회사의 공모가 칸은 비어 있었고, 11-27까지 OpenDART 지분증권 신고 목록에서 발행조건 확정 공시를 확인하지 못했다. 현재 사전 예측 기록과 평가 점수는 0건이다. 하나에어로·엠비디·유캐스트는 등록 전에 청약을 시작했으므로 사후 대조 범위에 둔다. 유캐스트는 11-30 상장 예정이지만 Model A의 청약 전 기준 시각은 이미 지났다. [KIND 공모기업 현황](https://kind.krx.co.kr/listinvstg/pubofrprogcom.do?method=searchPubofrProgComMain) · [이노보테라퓨틱스 정정신고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261109000160) · [씨아이에스케미칼 정정신고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261127001324)

## 2026-11-28 추가 확인

11-28 18:50 KST에 OpenDART를 다시 조회했다. 엔키화이트햇·이노보테라퓨틱스·씨아이에스케미칼 3사의 공시 목록 12건은 이전 조회와 일치했고, 발행조건 확정 공시는 확인되지 않았다. [조회 기록](ipo-step-05-model-a-forward-check-2026-11-28.json)

KIND 공모기업 현황과 별도로 DART 지분증권 공시를 확인해 엔키화이트햇을 추적 후보로 추가했다. 정정신고서는 일반청약을 **12-01~12-02**, 확정 공모가 공고를 **11-30 예정**으로 안내한다. KIND 상장예비심사 현황에서 10-07 심사 승인을 확인했다. 11-28 조회 시점에는 발행조건 확정 공시, KIND 공모기업 현황의 가격, 종목코드가 확인되지 않아 예측 등록은 대기 중이다. 사전 예측과 평가 점수는 0건이다. [DART 정정신고서](https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261118000343) · [KIND 상장예비심사 현황](https://kind.krx.co.kr/listinvstg/listinvstgcom.do?method=searchListInvstgCorpMain)

2026-11-30 09:28 KST 조회에서는 엔키화이트햇·이노보테라퓨틱스·씨아이에스케미칼의 발행조건 확정 공시를 찾지 못했다. 엔키화이트햇은 이번 KIND 공모기업 현황에서도 조회되지 않았으며, 실제 Model A 기록은 대기 중이다.

## 사전 예측 기록 절차

KIND 업무번호·확정 공모가·청약 시작일과 OpenDART 법인코드·공시 접수번호를 대조한다. 증거 JSON에 `stock_code`, `dart_corp_code`, `kind_process_id`, `cutoff_kst`, `kind_offer_price_krw`를 기록한다. `public_evidence`에는 `receipt_no`, `published_minute_kst`, `public_by_kst`, `filing_url`, `dart_time_url`, `kind_url`을 담는다. `matched_source_values.offer_price`와 `matched_source_values.institutional_competition`에는 검증값·단위·접수번호·XML 파일과 표·행·열 위치를 기록한다.

### 공통 기록까지 갱신

KIND에 확정 공모가가 공개되면 `prepare_model_a_forward_cohort.py`로 새 명단을 생성한다. 아래 날짜는 기존 평가 범위의 종료일이며, 파일명의 `<날짜>`와 `<종목코드>`는 실제 값으로 바꾼다. 이전 예측이 참조하는 명단 파일은 보관한다.

~~~sh
python -B scripts/prepare_model_a_forward_cohort.py 2026-12-31 --output "docs/ipo-step-05-model-a-forward-intake-<날짜>.json"
python -B scripts/collect_model_a_forward_evidence.py "docs/ipo-step-05-model-a-forward-intake-<날짜>.json" "<KIND 업무번호>" "<종목코드>" "<OpenDART 법인코드>" --provider-env "<OpenDART 설정 경로>" --step-03-worktree "<STEP 03 워크트리>" --output "docs/ipo-step-05-model-a-forward-<종목코드>-evidence.json"
python -B scripts/run_model_a_forward_prediction.py "docs/ipo-step-05-model-a-forward-<종목코드>-evidence.json" --registry "docs/ipo-step-05-model-a-forward-intake-<날짜>.json"
~~~

두 번째 명령은 확정 공모가와 상장 일정이 있는 KIND 명단을 바탕으로 OpenDART의 종목코드·법인코드와 최신 발행조건 확정 공시를 대조한다. DART 공개 시각과 원문에서 두 입력의 값·표 위치를 찾아 증거 JSON을 만든다. 공시의 종목코드가 비어 있거나 원문에서 경쟁률을 하나로 확인하기 어려우면 검토를 위해 중단한다.

마지막 명령은 증거 파일의 KIND 경로와 공모가가 새 명단과 일치하는지 확인하고, 기존 기록기로 청약일 00:00 KST 이전에 예측을 저장한 뒤 공통 JSON을 갱신한다. 동일한 증거와 명단으로 다시 실행하면 기존 예측을 사용한다. [후속 후보 공시 조회](ipo-step-05-model-b-forward.md#후속-후보-다시-확인)

### 예측 파일만 생성

~~~sh
python -B scripts/record_model_a_forward_prediction.py "<검증된 증거 JSON>" "<새 예측 JSON 경로>"
~~~

이 도구는 실행 당시 시각으로 예측을 기록하고, 청약 기준 시각이 지났거나 값과 근거가 어긋나면 저장을 중단한다. 기존 파일 경로는 덮어쓰지 않는다. 학습 결과의 가용 여부도 실제 기록 시각에 맞춰 판정한다. 합성 입력으로 정상 경로와 기준 시각 도과, 미공개 입력, 공모가 불일치, 미등록 종목, 기존 표본 중복의 다섯 가지 실패 경로를 확인했다.

[등록 명단과 출처·해시](ipo-step-05-model-a-forward-intake.json) · [직전 예비 비교](ipo-step-05-model-a-comparison.md)

## 상장 후 채점

~~~sh
python -B scripts/run_ipo_forward_scoring.py "<종목코드>" --provider-env "<KRX 설정 경로>"
~~~

채점기는 사전 예측을 저장된 입력·등록 파일과 당시 학습 자료로 재현한다. 등록된 상장일의 정규장이 끝난 뒤 KRX 일별 시세가 제공되면 공모가→시가, 시가→종가, 공모가→종가의 실제 수익률을 계산한다. 세 목표의 절대오차와 Brier는 예측을 작성한 시나리오별로 기록한다. 학습 표본 부족으로 비어 있던 예측은 해당 지표도 비워 두고 집계의 분모에서 제외한다.

배치는 별도 채점 파일을 만들고 공통 기록과 성능 집계를 갱신한다. 등록 파일에 상장일이 없거나 등록 날짜와 실제 거래일이 어긋나면 그 근거를 확인한 뒤 재검토한다. [공통 기록 및 배치 계약](ipo-forward-record-contract.md)
