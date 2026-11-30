# STEP 08 · IPO 예측 검증 화면

프로젝트 운영자가 종목별 사전 예측과 KRX 실측, 채점 상태를 확인하는 로컬 Streamlit 화면이다. 화면은 [공통 기록 JSON](../docs/ipo-forward-records.json)을 읽는다. 종목과 채점 상태로 필터링할 수 있고, 각 기록에서 예측 시각과 원본 파일 해시를 펼쳐 볼 수 있다.

~~~sh
python -m pip install -r dashboard/requirements.txt
python -m streamlit run dashboard/forward_records.py --server.address=127.0.0.1 --server.port=8519 --server.headless=true --browser.gatherUsageStats=false --theme.base=light --theme.primaryColor="#1b64da"
~~~

브라우저에서 `http://127.0.0.1:8519`로 접근한다. 다른 JSON을 확인하려면 `IPO_FORWARD_RECORDS`에 경로를 지정한다. 데이터 갱신은 [공통 기록 내보내기](../docs/ipo-forward-record-contract.md)를 사용한다.

기본 화면은 열린 동안 15초마다 원본 기록을 검증해 변경된 JSON을 반영한다. 다른 출력 경로를 지정하면 그 JSON을 조회한다. 별도 원본 디렉터리까지 자동으로 대조하려면 `IPO_FORWARD_SOURCE_DIR`도 함께 지정한다.

## 화면 설계

조회 목적은 먼저 채점 대기와 완료 건수를 확인하고, 이어 각 모델의 예상 수익률과 실제 결과를 비교하는 것이다. 기존 프로젝트의 파랑과 차가운 회색을 사용하고, 대기 상태는 옅은 주황과 상태명으로 표시했다. 관측값·채점값에는 숫자와 단위를 함께 표시한다. 실측이 없을 때는 대기 상태가 보이며, 실측 수익률이 0%인 경우에는 0.00%로 표시한다. 원본 파일과 해시는 펼침 영역에서 확인한다.

Streamlit 1.67로 종목·상태 필터, 채점 대기, 모의 채점 완료, 빈 기록, 잘못된 JSON을 검증했다. [Streamlit AppTest 문서](https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest)
