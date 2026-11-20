# 검증 결과 및 제출 전 점검

> 2026-11-20 공식 셀프 체크리스트 32개 항목을 점검했다: [점검 결과](validation/self-check/SELF_CHECK_RESULT.md). 전체 테스트 167개 통과.

검증일: 2026-11-18~19, 한국 시각. Python 3.12.10 / FastAPI 0.141.1 / LangGraph 1.2.10 / GMS `gpt-4.1-mini`.

## 자동 모니터링 확장 검증

후속 CEX 주간 표본 테스트에서 전체 **105개 테스트가 통과**했다. 실제 CZR(+117.26%)·JCT(-52.41%)·KYO(-78.36%)를 별도 DB로 수집했고, 세 표본 모두 24시간 요청 블록 범위가 완료됐다. 이 과정에서 bytes32 풀 ID 누락과 보유 잔액·총공급량 불일치 처리를 수정했다. [후속 실제 테스트·한계·원본](WEEKLY_MOVERS_TEST.md). 아래 97개 결과와 USDC 수치는 앞선 검증 시점 기록이다.

앞선 자동 모니터 확장 당시 전체 테스트는 **97개 통과**(기존 72 + 모니터링 25)다. [최종 출력](validation/monitoring-tests.txt). 일일 예산·동시 대상 상한·주기 실행·일시정지·재개·재시작 임대·블록 분할/실패 재개·겹친 범위·동일 거래의 여러 logIndex·잘못된 로그·체인 재조직·관리 주소 범위·실제 시각/동일 풀 비교·첫 조회 미판정·참조 사건 순서 재현·후보 피드 편향/부분 실패 처리를 검증했다. Windows socketpair 제한으로 비동기 테스트는 승인된 로컬 실행 환경에서 수행했다. 자동 모니터링은 LLM 호출을 하지 않는다.

실제 공개 API·로컬 서버를 실행해 Ethereum 후보 2개의 **무입력 자동 등록**, 24시간 확정 블록 범위 완료, 원본 이벤트 저장을 확인했다. USDC는 11개 측정 기록을 쌓으며 백필을 이어받아 **7,188/7,188 요청 블록(100%), 전송 이벤트 569,484개**를 확보했다(2026-11-19 15:25 KST 측정). 이는 제공자가 반환한 확정 블록 창의 조회 완료다. 자동 후보 2개는 같은 창에서 전송 0개를 반환했고 DEX 풀은 확보하지 못했다. 풀 미확인을 유동성 0으로 채우지 않았다. PAID 관련 Etherscan 영수증 5개의 소유권 변경·구현 변경·burn·mint·후속 풀 전송 로그를 보존했다. 일부 참조 거래만 확인한 것이며 전체 사건 그래프나 탐지 정확도 검증을 의미하지 않는다. [실제 조회 기록](validation/monitoring-live.json).

CUA 브라우저로 자동 탐색 버튼, 후보 자동 등록, 주소 입력 하나만 노출되는 메인 화면, 일시정지·재개 후 이력 유지, 실제 수집률·이력·전송 그래프·권한 범위·참조 영수증 링크와 390px 화면의 가로 넘침 부재를 확인했다. 콘솔 경고·오류는 0개였다. [메인 화면](screenshots/monitoring-overview.jpg), [범위 완료·지표](screenshots/monitoring-evidence.jpg), [흐름·권한](screenshots/monitoring-flow.jpg), [참조 사건](screenshots/monitoring-cases.jpg), [모바일](screenshots/monitoring-mobile.jpg).

1시간·24시간 비교는 단위 테스트에서 검증했으며 실제 첫날에 존재하지 않는 과거 기록을 생성하지 않았다. 실제 시간 경과가 필요한 비교 값과 전체 권한 검증은 계속 판정 불가로 표시한다. 아래는 확장 전 Agent 기능의 검증 기록이다.

## 자동 테스트

필수 기능 **45개**는 11월 19일 새 `.venv` 설치 환경에서 먼저 통과했다. 심화 확장 당시 테스트는 **72개**였으며 현재 97개 결과는 상단에 기록했다. `pip check`도 통과했다. 외부 제공자와 LLM은 모의 응답이며 Chroma 실제 로컬 색인·검색 테스트도 포함한다. 실제 크레딧을 소비하는 검증과 구분한다.

```powershell
python -m unittest discover -s tests -v
```

최신 전체 출력: [advanced-tests.txt](validation/advanced-tests.txt). 최초 새 환경 45개 기록: [clean-install-tests.txt](validation/clean-install-tests.txt). 전일 42개 기록: [unit-tests.txt](validation/unit-tests.txt).

검증 범위: 제공자 인증·요금제·호출 제한·HTML/JSON 오류·시간 초과, 정확한 수량, 24시간 경계, 전송 이벤트/거래 구분, 반복 페이지·페이지 상한, 누락값 유지, 조건 판단·허용 재계획·상한·결과 재사용, 주소 고정, 대화 변경분 병합, 로깅 분리, 계획 CRUD·시간 중복 안내, 로그 수정 API 부재, 동일 풀 시계열 비교.

추가 회귀 검증: 잘못된 모델 도구 인자를 `INVALID_TOOL_PLAN`으로 차단하고 외부 호출 0회를 확인했다. 과거 비교 자료가 오래됐거나 미래·다른 토큰·다른 풀·잘못된 시각인 경우 감소율 판정을 하지 않는다. 1시간 비교의 3분 오차 경계와 실제 비교 간격 3,780초 표시도 검증했다.

## 대표 시나리오 (모의 API 7개)

모의 공개 API를 주입해 실제 LangGraph·이벤트·SQLite 흐름을 실행했다. 테스트용 토큰과 금액은 실제 시장 데이터가 아니다.

```powershell
python -X utf8 scripts/export_scenarios.py
```

| 시나리오 | 기대 | 실제 | 처리 시간(로컬) | 차이 |
|---|---|---|---|---|
| 한 번에 조건 충족 | 10분·13회, completed, 재계획 0회 | 일치 | 221ms | 없음 |
| 재계획 필요 | 5분·25회에서 허용한 10분·13회로 변경, 재계획 1회 | 일치, 동일 Tool 입력 재호출 없음 | 335ms | 없음 |
| 상한 도달 | 허용 주기들을 검토하되 재계획 2회에서 중단 | unsatisfied 및 상한 사유 | 497ms | 없음 |
| Tool 하나 실패 | GoPlus 누락에도 다른 조회·계획 진행, 해당 지표는 판정 불가 | 일치 | 229ms | 없음 |
| Tool 불필요 | 사용법 응답, 외부 Tool 0회 | 일치 | 63ms | 없음 |
| 필수 조건 누락 | 시각·주기를 되묻고 외부 Tool 0회 | 일치 | 59ms | 없음 |
| 자료 없는 풀 제외 | 거래량 누락 풀을 사유와 함께 제외하고 다음 풀 선택, 재계획 1회 | 일치 | 343ms | 없음 |

모의 시나리오의 처리 시간은 외부 API·LLM 네트워크를 뺀 로컬 그래프·SQLite 시간이다. 실제 네트워크 포함 시간은 아래 절에 있다.

각 요청·최종 응답·전체 이벤트·기대/실제 차이: [scenarios.json](validation/scenarios.json). 상태만 하드코딩해 만든 자료가 아니라 동일 실행 엔진의 출력이다.

## 실제 API·GMS 대표 시나리오와 처리 시간 (2026-11-20)

공식 셀프 체크리스트 점검 중 실제 DEX Screener·GoPlus·Etherscan과 GMS `gpt-4.1-mini`로 다시 실행했다. 처리 시간은 네트워크를 포함한 Agent 1회 실행 시간이다. 원본: [23-scenarios-live.json](validation/self-check/23-scenarios-live.json).

| 시나리오 | 요청 | 기대 | 실제 | 처리 시간 | 차이 |
|---|---|---|---|---|---|
| 한 번에 충족 | 조건 입력: 14~16시, 10분, 상한 20 | completed, 재계획 0 | completed, 재계획 0, 13회 | 10.2초 | 없음 |
| 재계획 필요 | 자연어: 5분 선호·상한 20·10분 허용·유동성 30% 기준·소스 검증 | completed, 재계획 1, 13회 | completed, 재계획 1, 13회, 조회 재사용 | 15.0초 | 수정 후 없음(아래) |
| 상한 도달 | 조건 입력: 1분 선호, 상한 5, 허용 2~6분 | unsatisfied, 재계획 상한 3 | unsatisfied, 재계획 3, 사유 응답 | 10.5초 | 없음 |
| Tool 하나 실패 | 조건 입력 + GoPlus 장애 주입 | 나머지 조회·판단 진행 | completed, `UPSTREAM_UNAVAILABLE` 기록 | 10.6초 | 없음 |
| Tool 불필요 | 자연어: 사용법 질문 | Tool 0회 | completed, Tool 0회 | 1.0초 | 없음 |
| 조건 누락 | 자연어: 주소만 | needs_input, Tool 0회 | needs_input, Tool 0회 | 1.6초 | 없음 |

모든 시나리오가 16초 이내로 끝나 사용에 지장이 없다. 실행 중에는 즉시 202를 반환하고 화면이 진행 상태를 표시한다.

**발견한 차이와 수정.** 수정 전 첫 실행에서 재계획 시나리오가 `failed`(`INVALID_TOOL_PLAN`)로 끝났다. GMS가 계획 생성에 필수인 `get_token_transfers`를 선택하지 않았고(같은 요청의 Tool 선택 5회 중 2회), 그래프는 필수 조회가 하나라도 빠지면 실행 전체를 실패 처리했다. 거절한 Tool 계획도 이벤트에 남지 않았다.

- 원인: plan 단계가 모델의 선택 누락을 복구할 방법 없이 실패로만 처리.
- 수정: `app/agent/graph.py` plan 단계에서 필수 조회(세 제공자, 일정 확인 요청 시 캘린더)를 확정 조건으로 규칙 보충하고, `decision` 이벤트에 `llm_selected`·`supplemented`·이유를 기록한다. 주소·기간 등 인자 위반은 기존처럼 실행 전에 거절하되 거절 근거를 기록한다. 테스트 `tests/test_tool_plan.py` 4개를 추가했다.
- 재검증: 같은 자연어 요청을 실제 GMS로 8회 실행해 8회 모두 completed. 그중 3회는 모델이 필수 조회를 빠뜨려 규칙으로 보충됐다(13.4~15.6초). [반복 실행](validation/self-check/06-fix-repeat-runs.json), [보충된 실행 전체 로그](validation/self-check/06-fix-supplemented-run.json).

## 실제 GMS·API 통합

실제 키는 서버 `.env`에서만 읽었다. 테스트 데이터는 Ethereum의 공개 토큰 주소 `0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48`다. 이는 API 형식 검증용 예시이며 투자 추천이 아니다.

11월 19일 새 가상환경의 서버에서 다시 실행했다. 요청: “내일 14~16시, 5분 선호, 유동성 조회 최대 20회, 부족하면 10분 허용”. 계획 날짜는 11월 20일이다.

- 실행 결과: `completed`.
- GMS 요청 분석·Tool 선택: 2회.
- 실제 선택: `find_token_pools`, `get_token_security`, `get_token_transfers`.
- DEX Screener·GoPlus·Etherscan 모두 성공, Tool 실패 0건.
- 25회 조건 미충족 → 10분·13회로 재계획 1회.
- 재계획 중 동일 조회 결과 재사용.
- 확장 구조의 실행 이벤트 45개 저장(기본 구조 검증에서는 34개).
- 최종 토큰 상태: **판정 불가**. 관찰 기준 일부 미지정, 전송 페이지 제한, 비교 스냅샷 및 실권한 검증 부족을 명시.

근거: [요약](validation/live-summary.json), [전체 실행 및 이벤트](validation/live-run.json).

11월 18일 추가 검증(이하 로그의 날짜는 재실행한 대표 요청과 다름):

- “같은 조건에서 종료 시각만 내일 오후 5시로”: 토큰·시작·주기 선호·상한 유지, 최종 19회 계획. [후속 요청 로그](validation/live-followup.json)
- “안녕, 사용법 알려줘”: LLM 분석 1회, 외부 Tool 0회. [사용법 로그](validation/live-help.json)
- 저장된 원본 GoPlus Tool 응답 조회 200·ok true.
- Ethereum 컨트랙트 소스 조회 200·검증 정보 확인. [엔드포인트 확인](validation/endpoint-check.json)

원본 Tool 응답은 SQLite의 원본 이벤트에 보관한다. `live-run.json`의 큰 응답은 조회 링크로 나타나며 원본은 실행 데이터가 남아 있는 로컬 서버에서 해당 URL로 확인한다. 실행 DB는 키·사용자 데이터와 함께 Git에서 제외되므로 다른 환경에서는 실검증을 다시 실행한다.

## 브라우저 확인

- 데스크톱 1440×1000: 플래너·결과·로그·계획 목록 확인.
- 실제 실행 결과 다시 열기 → 계획 저장 → 계획 이름 수정 → 목록 반영 확인.
- 모바일 390×844: 날짜 입력 필드의 가로 넘침을 발견해 grid 최소 폭과 단일 열 배치를 수정. 재확인 시 문서 폭 375px, viewport 390px로 가로 넘침 없음.
- 브라우저 콘솔 error 0건.

11월 19일 재확인: 본문·입력 16px, 필드·상태 14px로 확대했다. 데스크톱 1440×1000, 모바일 390×844에서 계획 저장·이름 수정·로그 상세·결과 다시 열기를 확인했다. 모바일 문서 폭 375px로 가로 넘침이 없으며 연결 확인 문구도 표시된다. 브라우저 콘솔 error 0건. 최신 화면으로 아래 스크린샷을 갱신했다. 로컬 시연 계획은 2개이며 DB는 제출물에서 제외한다.

화면 근거:

- [플래너·실제 관찰 결과](screenshots/planner-result.jpg)
- [저장·수정한 시연 계획](screenshots/saved-plans.jpg)
- [실행 기록](screenshots/execution-log.jpg)
- [모바일 플래너](screenshots/mobile-planner.jpg)
- [모바일 계획](screenshots/mobile-plans.jpg)

## 보안·한계 점검

- `.env` 및 `data/tokenwatch.db`가 Git 제외 대상임을 확인했다.
- app/frontend/docs/scripts/tests/prompts 텍스트에 실제 Etherscan·GMS 키가 포함되지 않았음을 값 기반 검색으로 확인했다(키 값 출력 안 함).
- 화면에 키 입력란이나 키 응답이 없고, 공급자 원문 오류를 일반 오류로 치환한다.
- 로깅 Agent 미연결·구독자 저장 실패 상황에서도 메인 응답 완료를 테스트했다.
- 미래 관찰 계획과 현재 데이터 조회를 구분한다. 미래 위험·수익을 예측하지 않는다.
- 권한 집중은 실권한 전체 미검증으로 판정 불가다. 초기 비교 이력이 없어도 0% 감소·정상으로 채우지 않는다.

## 제출 전 셀프 점검

- [x] 필수 F3001~F3019 구현 및 대응표 작성
- [x] 외부 제공자 3종 실제 호출, LLM 연결·Tool 선택 확인
- [x] 요청 분석·조건 판단·재계획·상한·Memory 검증
- [x] 별도 로깅 Agent와 로그 목록·상세·삭제, 수정 API 부재 확인
- [x] 계획 CRUD·시간 중복 안내, 화면 연동 확인
- [x] 요구사항·Agent·Tool·API·검증 문서 및 README 작성
- [x] 대표 시나리오·실제 실행 로그·스크린샷 포함
- [x] 공식 3일차 셀프 체크리스트 32개 항목 점검: [점검 결과](validation/self-check/SELF_CHECK_RESULT.md)

위 Agent 검증 시점에는 자동 감시가 없었다. 현재 자동 수집 검증은 상단에 기록했다. 외부 알림, 거래·지갑 서명, 유료 플랜 구매 및 클라우드 배포는 수행하지 않았다. 심화 기능과 남은 실제 연결은 아래 및 자체 점검표를 따른다.

## 심화 확장 검증

- F3020: 세 가지 명세 이상 규칙, 근거 부족, 고정 인자 변경, 진단 실패 격리를 테스트했다. 의도적 fixture의 반복 호출에 실제 GMS 진단 1회가 붙었다. 정상 경로는 로깅 LLM 0회다.
- F3021: 타입 메시지, 정상 Worker 0회, 치명적/필수 누락/모든 인자 고정 시 Worker 0회, 같은 도구 복구·고정 인자 보존·상한, Worker 요청·새 로깅 이상에 따른 Planner 재계획을 테스트했다. 실제 GMS Worker의 계획 변경 요청도 fixture에서 확인했다.
- 구조 비교: 기존/분리 Worker off/분리 Worker on, 세 시나리오 총 9회. 로컬 시간·재계획·호출 수·전체 이벤트를 [비교 기록](validation/architecture-comparison.json)에 저장했다. 모의 API/LLM 비교이므로 네트워크 성능이나 실제 모델 성공률로 해석하지 않는다.
- F3022: 실제 GMS가 `search_documents`를 선택하고 실제 Chroma 자료의 문서 id·출처를 포함해 설명했다. LLM 3회, Worker/로깅 0회. 존재하지 않는 인용을 차단하는 테스트를 포함했다. [실제 문서 실행](validation/advanced-live-knowledge.json), [요약](validation/advanced-live-summary.json). 현재 색인은 프로젝트 참고 문서이며 **기존 2회차 DB 재사용은 미확인**이다.
- F3023: 실제 로컬 등록·조회·중복 방지, 계획 ID만 허용, 일정 충돌·조회 실패 처리. Google 모의 클라이언트로 같은 스키마·저장된 시각·종일 시간대·페이지 순회를 확인했다. [로컬 API 근거](validation/advanced-live-calendar.json). **실제 Google OAuth 연결 후 검증은 미완료**다.
- 화면: 데스크톱·모바일 문서/일정, 실제 RAG 결과·실행 판정, 등록 버튼, Swagger 경로 확인. 모바일 문서 폭 375px/viewport 390px, 콘솔 error 0건. [문서·일정](screenshots/resources-desktop.jpg), [모바일](screenshots/resources-mobile.jpg), [RAG](screenshots/rag-agent.jpg), [실행 판정](screenshots/agent-verification.jpg), [API](screenshots/swagger-api.jpg), [계획·로그 API](screenshots/swagger-plans-logs.jpg).

원문 대조와 잔여 자료: [SELF_CHECKLIST.md](SELF_CHECKLIST.md). Google 연동과 2회차 이식을 완료로 오기하지 않도록 요구사항 대응표에도 같은 상태를 표시했다.
