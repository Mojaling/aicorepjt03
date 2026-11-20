# 3회차 셀프 체크리스트 점검 결과

점검 유형: 셀프 · 앱 작성자: 이원희 · 점검자: 이원희 / 팀원 · 점검 일시: [체크리스트 파일](셀프체크리스트_결과.xlsx) 기재

결과 파일: [셀프체크리스트_결과.xlsx](셀프체크리스트_결과.xlsx) · 집계: **통과 31 · 실패 0 · 미확인 1 · 해당없음 0** (전체 32)

## 점검 방법

- 현재 작업 트리를 별도 복사본에서 Python 3.12.15로 실행했다. 원본 `data/` DB와 저장 계획은 건드리지 않고 점검용 SQLite를 따로 만들었다.
- 단위 테스트 167개 통과: [00-unittest-167.txt](00-unittest-167.txt).
- 외부 API는 실제 DEX Screener·GoPlus·Etherscan, LLM은 실제 GMS `gpt-4.1-mini`를 호출했다. 예시 토큰은 USDC 공개 주소이며 투자 추천이 아니다.
- 실제 데이터로 만들기 어려운 경우만 주입했다: GoPlus 장애(7번), 로그 저장 실패(17번), 속성 누락·제외 후보(3·12번 모의 제공자), 반복 호출·계획 외 Tool 이벤트(28번), Worker·Planner 호출 조건(29·30번 모의 LLM). 각 증빙 파일에 `data_kind`·`note`로 표시했다.
- 화면은 헤드리스 Chromium(1440×1000)으로 `/legacy.html`을 조작하고 캡처했다. 키 누락·잘못된 키 화면은 별도 서버 인스턴스에서 환경 변수만 바꿔 확인했다(.env는 수정하지 않음).
- 키 값은 출력하지 않고 바이트 일치 여부만 검사했다.

## 1차 점검에서 실패한 항목과 수정

| # | 1차 결과 | 수정 | 재점검 |
|---|---|---|---|
| 6 | 실패: GMS가 필수 Tool을 빠뜨리면 `INVALID_TOOL_PLAN`으로 실행 전체 실패, 선택 결과 미기록 | `app/agent/graph.py` plan 단계에서 필수 조회 규칙 보충, `llm_selected`·`supplemented`·거절 근거 이벤트 기록, `tests/test_tool_plan.py` 4개 | 실제 GMS 8회 모두 완료(3회 보충) |
| 23 | 실패: 위 차이의 수정 내용 없음, 처리 시간 열 없음 | `docs/VERIFICATION.md`에 실제 API 시나리오·처리 시간·차이·원인·수정 기록, 모의 시나리오 7개 재출력 | 통과 |
| 26 | 실패: README에 Agent용 외부 API 한도·약관과 TOOLS.md 링크 없음 | README에 키 발급·무료 범위·호출 제한·약관 표와 링크 추가 | 통과 |
| 27 | 실패: 기획 검증 결과 절 없음, 6번 실패, 체크리스트 미포함 | `docs/REQUIREMENTS.md`에 기획 검증 결과 절과 `planning-validation.json` 추가, 커밋·README 연결·압축본 재생성 | 통과 |

그 밖에 'Tool 명세' 창이 로컬 Tool도 '외부 API'로 표시하던 문구를 고쳤다(`frontend/app.js`).

## 항목별 결과

| # | 요구사항 | 결과 | 확인 내용 · 사유 | 증빙 |
|---|---|---|---|---|
| 1 | F3001 | 통과 | Tool 7개(외부 API 4·로컬 3)의 이름·설명·입력 스키마를 TOOLS.md와 대조. Tool마다 정상 1회·잘못된 입력·키 비움 실행 → 예외 없이 {ok:false,error} 반환. 키 비움은 Etherscan 2개=MISSING_API_KEY, 로컬 3개는 설정 누락(NO_INDEX·CALENDAR_NOT_CONFIGURED)으로 대체, DEX Screener·GoPlus는 키가 없는 공개 API라 해당 없음. 화면 'Tool 명세' 창이 로컬 Tool도 '외부 API'로 표시하던 문구를 type 값에 맞게 수정(screenshots/01-tool-dialog-types.png) | [01-tools.json](01-tools.json), [01-tool-dialog-types.png](screenshots/01-tool-dialog-types.png) |
| 2 | F3002 | 통과 | 기준 미지정 시 후보 조회는 현재 시각(queried_at), 전송 조회는 최근 24시간 기본값 적용. 7일 뒤 날짜로 계획 요청 → 응답 데이터 한계에 '현재 자료이며 미래 날짜 상태가 아님'과 실제 조회 시각 표시. 조회 불가 기준(500시간·8일)은 실패/되묻기 | [02-default-basis.json](02-default-basis.json) |
| 3 | F3002 · F3003 | 통과 | find_token_pools 출력 token_address가 get_token_security 입력으로 전달(argument_source 기록). 누락 플래그는 null 유지. 24h 거래량이 빈 풀은 값을 채우지 않고 제외 사유와 함께 다음 풀로 재계획(모의 제공자 행 주입) | [03-identifier-chain.json](03-identifier-chain.json) |
| 4 | F3004 | 통과 | Etherscan 전송: tx hash·from/to·탐색기 링크 반환(USDC 5,000건, 페이지 상한으로 complete=false 표시). 소스 검증: 이름·검증 여부·프록시. 결과 없음은 ok+빈 목록, 후보 없음은 NO_POOLS | [04-support-tool.json](04-support-tool.json) |
| 5 | F3005 | 통과 | 실제 GMS. 대표 요청에서 주소·기간·5분·허용 10분·상한 20·유동성 30% 추출, 말하지 않은 기준은 null. 조건 일부 누락 요청은 needs_input으로 되묻고 Tool 0회 | [05-condition-extraction.json](05-condition-extraction.json) |
| 6 | F3006 | 통과 | 계획·호출 순서 로그, 인사 요청 Tool 0회, 그래프 노드=설계 문서 확인. 수정 전에는 자연어 대표 요청에서 GMS가 get_token_transfers를 빠뜨리면(Tool 선택 5회 중 2회) INVALID_TOOL_PLAN으로 실행 전체가 실패하고 선택 결과도 로그에 없었다. app/agent/graph.py plan 단계에서 필수 조회(세 제공자, 일정 확인 요청 시 캘린더)를 확정 조건으로 규칙 보충하고 decision 이벤트에 llm_selected·supplemented·이유를 기록하도록 수정(인자 위반은 계속 실행 전 거절하되 근거 기록). 테스트 4개 추가. 수정 후 같은 요청을 실제 GMS로 8회 실행해 모두 completed, 3회는 보충 | [06-plan-and-graph.json](06-plan-and-graph.json), [06-fix-repeat-runs.json](06-fix-repeat-runs.json), [06-fix-supplemented-run.json](06-fix-supplemented-run.json), [06-tool-plan-failures.json](06-tool-plan-failures.json), `tests/test_tool_plan.py` |
| 7 | F3007 · NF3003 | 통과 | 앞선 Tool 결과 주소가 후속 3개 Tool 입력으로 전달. GoPlus 장애 주입 시 UPSTREAM_UNAVAILABLE 사유가 로그·결과에 남고 전송·소스 조회·판단·응답까지 completed, 이어진 다른 요청도 정상 | [07-chaining-and-failure.json](07-chaining-and-failure.json) |
| 8 | F3008 | 통과 | 5분=25회>20 미충족, 10분=13회 충족, 역산 최소 주기 7분이 응답·계산 근거와 일치. 24시간 전 동일 풀 자료가 없어 유동성 감소율은 지어내지 않고 판정 불가+사유 | [08-constraint-calculation.json](08-constraint-calculation.json) |
| 9 | F3009 | 통과 | 미충족 → 허용한 10분으로 재계획 1회. 재계획 후 4개 Tool 결과는 tool_cached로 재사용, Tool별 실제 요청 1회 | [09-replan-reuse.json](09-replan-reuse.json), [22-timeline-replan.png](screenshots/22-timeline-replan.png) |
| 10 | F3009 · NF3004 | 통과 | 1분 선호·상한 5회·허용 2~6분 → 재계획 3회(MAX_REPLANS) 후 replan_limit, unsatisfied와 사유 응답. Tool 요청 4회로 반복 없음 | [10-replan-limit.json](10-replan-limit.json) |
| 11 | F3010 | 통과 | 실제 GMS. 같은 세션 '종료 시각만 17시로' → ends_at만 변경, 주소·시작·주기·허용 대안·상한·기준 유지. 10분·19회 계획 생성 | [11-memory-followup.json](11-memory-followup.json) |
| 12 | F3011 | 통과 | 계획 초안(풀), 4개 지표의 기준·한계·출처, 계산 근거가 한 화면에 표시. 실제 데이터에서는 제외 후보가 생기지 않아 모의 제공자(첫 풀 거래량 누락)로 '제외한 풀과 사유' 표시 확인 | [12-response-composition.json](12-response-composition.json), [ui-12.json](ui-12.json), [12-13-result-response.png](screenshots/12-13-result-response.png), [12-excluded-candidates.png](screenshots/12-excluded-candidates.png) |
| 13 | F3011 | 통과 | 암호화폐(금융) 도메인. 결과와 페이지 하단에 '투자 조언이나 범죄·사기 판단이 아닌 참고 정보' 안내 표시 | [ui-13.json](ui-13.json), [12-13-result-response.png](screenshots/12-13-result-response.png) |
| 14 | F3012 · F3013 | 통과 | 두 세션 동시 실행: 단계 진입·종료, Tool 요청·응답·duration_ms가 세션별로 저장되고 섞이지 않음. LLM 의도 분류·Tool 선택이 intent/tools와 reason으로 decision 이벤트에 남음 | [14-session-events.json](14-session-events.json) |
| 15 | F3012 | 통과 | EventBus 구독 해제 후 요청 → 메인 Agent completed·응답 생성, 저장 이벤트 0건 | [15-logger-detached.json](15-logger-detached.json) |
| 16 | F3013 | 통과 | LLM 진입점 계측 상태로 정상 세션 2건 실행 → LLM 0회. 자연어 대표 실행도 LoggingAgent 0회. 수집·저장 코드에 LLM 참조 없음 | [16-logging-no-llm.json](16-logging-no-llm.json) |
| 17 | F3013 | 통과 | 발행 이벤트와 저장 로그가 순서·시각·payload까지 동일(가공 없음). 저장 함수에 오류 주입 → 실행은 completed, 실패는 구독자 내부에서 격리, 복구 후 저장 정상 | [17-raw-log-and-storage-failure.json](17-raw-log-and-storage-failure.json) |
| 18 | F3014 | 통과 | /api/logs·/api/runs 목록, 세션 상세(이벤트 id 오름차순), 실행·세션 로그 삭제 동작. /docs(openapi)에 로그 PUT/PATCH 없음, 호출 시 405. 계획은 유지 | [ui-18.json](ui-18.json), [18-log-detail.png](screenshots/18-log-detail.png) |
| 19 | F3015 | 통과 | 화면에서 계획 저장 → 목록·상세에 토큰·풀·기간·주기·횟수와 created_at 표시. 같은 시간 계획 추가 저장 시 201과 overlaps 안내 | [ui-19.json](ui-19.json), [19-20-plans-before.png](screenshots/19-20-plans-before.png) |
| 20 | F3016 | 통과 | 계획 관리 화면에서 이름·주기 수정 → 목록에 즉시 반영(서버 updated_at 갱신), 삭제 → 카드 즉시 제거·상세 404 | [ui-20.json](ui-20.json), [20-plans-edited.png](screenshots/20-plans-edited.png), [20-plans-deleted.png](screenshots/20-plans-deleted.png) |
| 21 | F3017 · F3018 | 통과 | 대화·계획·로그가 서로 다른 경로. API.md의 핵심 경로·메서드와 PlanDraft·ChatRequest 필드가 /openapi.json과 일치. 브라우저 요청 기록에서 플래너 화면 POST /api/chat·GET /api/runs, 계획 화면 GET/PUT/DELETE /api/plans 확인 | [ui-21.json](ui-21.json), [ui-network-and-console.json](ui-network-and-console.json), [21-swagger.png](screenshots/21-swagger.png) |
| 22 | F3019 | 통과 | 진행 중 배지→완료, 단계·Tool 호출 이력이 순서대로 표시되고 재계획 지점 강조. Etherscan 키 비움 시 Tool별 MISSING_API_KEY 안내와 '조회 실패', LLM 키 비움 시 상단 설정 안내·'설정 필요' 상태 | [ui-22.json](ui-22.json), [22-processing-state.png](screenshots/22-processing-state.png), [22-timeline-replan.png](screenshots/22-timeline-replan.png), [22-tool-failure-missing-key.png](screenshots/22-tool-failure-missing-key.png), [22-missing-llm-key-notice.png](screenshots/22-missing-llm-key-notice.png) |
| 23 | 필수 · NF3005 | 통과 | 실제 API·GMS로 5개 유형(+조건 누락) 실행: 처리 시간 1.0~15.0초로 사용 지장 없음, 최종 응답·로그·차이 기록. 모의 7개 시나리오(제외 후보 포함)는 처리 시간 열과 함께 VERIFICATION.md에 반영. 수정 전 발견한 차이(INVALID_TOOL_PLAN)의 원인·수정 내용·재검증 결과를 VERIFICATION.md와 23-scenarios-live.json(fix_history)에 기록 | [23-scenarios-live.json](23-scenarios-live.json), `docs/VERIFICATION.md`, `docs/validation/scenarios.json` |
| 24 | 필수 | 통과 | 제출물(Git 추적)에 대표 요청 1건 전체 로그 45개 이벤트, 재계획 1회(5→10분)·캐시 재사용 포함. 오늘 재실행한 전체 로그도 추가 | [live-representative-run.json](live-representative-run.json), `docs/validation/live-run.json` |
| 25 | NF3001 · NF3002 | 통과 | Git 추적 173개, 작업 폴더 256개(.env·.venv·data 제외), 제출 압축본 2개 내부, 전체 커밋 이력에서 실제 키 4종 값 불일치. 잘못된 키로 오류 유도 시 화면·API 응답에 키·원문 오류·요청 URL 없음 | [25-secrets-and-error-exposure.json](25-secrets-and-error-exposure.json), [25-invalid-etherscan-key-result.png](screenshots/25-invalid-etherscan-key-result.png), [25-invalid-llm-key-toast.png](screenshots/25-invalid-llm-key-toast.png) |
| 26 | NF3006 · NF3007 | 통과 | frontend/와 app/ 분리, Agent(app/agent)·Tool(app/tools) 파일 분리. README에 Agent용 외부 API(Etherscan·GoPlus·DEX Screener·GMS)의 키 발급·무료 범위·호출 제한·약관 링크 표와 TOOLS.md 링크를 추가했고, TOOLS.md에도 제공자별 한도·약관이 있음 | [26-structure-and-sources.json](26-structure-and-sources.json), `README.md`, `docs/TOOLS.md` |
| 27 | 필수 | 통과 | 요구사항 정의서에 기획 검증 결과 절(외부 API 호출 확인, LLM만으로 틀리는 점, 실제 응답과 Tool 출력 구조 대조, 도구 연결 확인, 설계 시험, 설계 변경 표)과 재확인 원본 planning-validation.json 추가. 1~22번 검사 전부 통과, 단위 테스트 167개 통과. 체크리스트·증빙을 커밋하고 README에서 연결, 제출 압축본을 다시 만들어 포함 여부와 키·.env 미포함을 확인(27-package-check.json) | [27-deliverables.json](27-deliverables.json), [27-package-check.json](27-package-check.json), [00-unittest-167.txt](00-unittest-167.txt), `docs/REQUIREMENTS.md`, `docs/validation/planning-validation.json` |
| 28 | F3020 | 통과 | 반복 호출·계획 외 Tool(원본 로그에 이벤트 주입)·과도한 재계획(AUDIT_REPLAN_THRESHOLD=2, 실제 3회)이 각각 경고와 근거 event_ids로 식별. 경고에만 실제 GMS 원인 분석 1회가 diagnosis로 분리, 정상 실행 LLM 0회, 이벤트 없는 실행은 판정 불가. 결과는 execution_audit·verification 메시지로 Planner가 참조 | [28-audit-F3020.json](28-audit-F3020.json) |
| 29 | F3021 | 통과 | 정상 경로 Planner 2·Worker 0·Logging 0회. task_list·work_result·verification 메시지가 정해진 형식으로 로그에 남음. 로깅 이상 → 작업 목록 revision 0→1, Worker 계획 변경 요청 → Planner 재계획. 호출 조건은 모의 LLM으로 검증, 실제 GMS Worker·진단은 11-19 fixture와 28번에서 확인 | [29-planner-worker-F3021.json](29-planner-worker-F3021.json), `docs/validation/agent-llm-fixture.json` |
| 30 | F3021 | 통과 | 정상·API 키 오류·필수 인자 누락은 Worker LLM 0회. 결과 없음은 같은 Tool의 검색어만 고쳐 재호출, 고정 인자 변경 시도는 차단. 기존/Worker 끔/켬 9회 비교(재계획·LLM 호출·시간) 재생성 | [30-worker-llm-conditions.json](30-worker-llm-conditions.json), `docs/validation/architecture-comparison.json` |
| 31 | F3022 | 통과 | 실제 GMS가 search_documents를 선택·호출, 답변에 근거 문서 id·제목·출처 URL 포함(LLM 3회). 색인 경로를 비우면 NO_INDEX와 '판정 불가' 응답. 색인은 프로젝트 참고 문서이며 2회차 DB 이식은 범위 밖 | [31-rag-F3022.json](31-rag-F3022.json) |
| 32 | F3023 | **미확인** | 로컬 구현체 조회·등록(plan_id만 입력, 제목·시각은 저장소에서 읽음), 일정 충돌 시 unsatisfied·빈 시간은 completed로 제약 반영은 실제 확인. Google 구현체는 모의 Google API 클라이언트로 입출력 키가 같음만 확인했고, OAuth 클라이언트·계정 연결이 없어 실제 Google 조회·등록은 실행하지 못함 | [32-calendar-F3023.json](32-calendar-F3023.json) |

## 남은 미확인

- **32번 F3023**: Google OAuth 클라이언트와 계정을 연결해 실제 조회·등록을 확인하기 전까지 미확인으로 둔다. 로컬 구현체와 일정 충돌의 제약 반영, Google 어댑터의 입출력 형식(모의 클라이언트)은 확인했다. 연결 절차: [GOOGLE_CALENDAR_SETUP.md](../../GOOGLE_CALENDAR_SETUP.md).
