# 요구사항 정의서 - ONCHAIN ANALYST

## 도메인 선정

Ethereum ERC-20 토큰을 사용자가 정한 시간·주기·관찰 기준으로 점검하는 계획 서비스다. 시장 수익성이나 매수·매도 대상을 추천하지 않는다. 서로 다른 제공자 3곳의 실제 API 호출을 확인했다. 저장 결과물은 토큰 주소, 날짜, 시작·종료 시각, 풀, 점검 주기, 관찰 기준을 가진 관찰 계획이다.

원 명세의 후보는 **동일 토큰을 포함하는 DEX 풀 후보**, 상세정보는 **토큰 보유자·권한 정보**, 보조정보는 **전송 내역·소스 검증 근거**로 대응한다. 다른 토큰을 투자 대안으로 제시하지 않는다.

## 대표 요청

1. “이 토큰을 내일 14~16시, 10분 간격으로 관찰할 계획을 만들어줘. 유동성 조회는 20회 이내로 해줘.”
2. “5분을 선호하지만 20회를 넘으면 10분도 허용할게.” → 25회에서 13회로 재계획.
3. “같은 조건에서 종료 시각만 17시로 바꿔줘.” → 주소·시작·기준은 유지하고 변경분만 갱신.
4. “이 토큰의 최근 전송만 확인해줘.” → 필요한 Tool만 선택하는 사실 조회.
5. “사용법 알려줘.” → 외부 Tool을 호출하지 않는다.

주소, 계획에 필요한 날짜·시각·주기가 누락되면 Tool 전에 되묻는다. 필수 데이터 부족은 판정 불가다. 원본 데이터 없이 LLM만으로 답하면 실제 풀 존재, 현재 보유 비중, 전송 건수 및 최신 유동성을 확인할 수 없어 위 요청의 근거를 채울 수 없다.

## 기획 검증 결과

2.7 기획 검증 항목의 기록이다. 첫 확인(11-18~19)과 제출 전 재확인(11-20)을 함께 적는다. 제출 전 재확인 원본: [planning-validation.json](validation/planning-validation.json).

### 도메인 조건 확인

- 외부 API 호출: 11-18 첫 구현은 Etherscan V2(BSC, `chainid=56`) 한 곳만 호출하는 전송 조회 API였다(커밋 `35862c3`). 이후 Ethereum(`chainid=1`)의 서로 다른 제공자 3곳(DEX Screener·GoPlus·Etherscan)으로 구성을 바꾸고 각각 코드로 호출해 응답을 받았다(확인일 11-18, [TOOLS.md](TOOLS.md), [endpoint-check.json](validation/endpoint-check.json)). 11-20 재호출에서도 세 곳 모두 응답했다.
- 대표 요청별로 Tool 결과 없이 LLM만으로 답하면 틀리는 점:

| 대표 요청 | LLM만으로 답할 때 틀리는 점 |
|---|---|
| 1. 14~16시·10분·조회 20회 이내 계획 | 실제 존재하는 풀 주소와 현재 유동성·거래량을 몰라 관찰 풀과 데이터 충족 여부를 지어낸다. |
| 2. 5분 선호, 20회 초과 시 10분 허용 | 횟수 계산은 가능해도 선택 풀의 필수 데이터 존재를 몰라 주기 변경과 풀 변경 중 무엇이 필요한지 판단하지 못한다. |
| 3. 종료 시각만 17시로 변경 | 바뀐 기간의 계획에 쓸 풀·조회 시각 근거가 없어 이전 결과를 근거 없이 재사용하거나 값을 지어낸다. |
| 4. 최근 전송만 확인 | 최근 24시간 전송 건수·tx hash·수량을 알 수 없어 숫자를 지어낸다. |
| 5. 사용법 질문 | Tool이 필요 없는 요청이라 LLM만으로 답해도 틀리지 않는다(Tool 0회 대조군). |

### Tool 설계 확인 (실제 응답과 출력 구조 대조)

| 제공자·Tool | 원본 응답 필드 → Tool 출력 | 제약 판단 속성 | 값이 비거나 결과가 없을 때 실제 응답 → 처리 |
|---|---|---|---|
| DEX Screener `find_token_pools` | `pairAddress`·`dexId`·`baseToken`/`quoteToken`·`liquidity.usd`·`volume.h24`/`h1`·`url` → `pool_address`·`dex`·기호·`liquidity_usd`·`volume_h24`·`url` | `liquidity_usd`, `volume_h24`(풀 데이터 조건) | 11-20 USDC 원본 30행 중 주소 형식·대상 토큰이 맞는 15개만 후보. 결과 없음은 빈 배열 `[]` → `NO_POOLS`. 누락 값은 0이 아니라 `null` |
| GoPlus `get_token_security` | `holders[].address/percent/balance/tag/is_contract`·`holder_count`·권한 플래그 → `holders[].share`(1=100%)·`permissions` | 상위 보유 비중 합계, 권한 플래그 | USDC 원본에 `is_mintable`·`transfer_pausable`·`owner_change_balance`·`can_take_back_ownership` 키가 없음 → `null` 유지·판정 불가. 미지원 주소는 `code=1`, `result={}` → `NO_SECURITY_DATA` |
| Etherscan `get_token_transfers` | `tokentx`의 `hash`·`from`·`to`·`value`·`tokenDecimal`·`blockNumber`·`timeStamp` → 전송 이벤트·탐색기 링크·블록 범위 | 24시간 경계, 대량 전송 기준 비교 | 전송 없음은 `status="0"`, `No transactions found`, `result=[]` → 실패가 아닌 빈 목록 성공. 페이지 상한이면 `complete=false` |
| Etherscan `get_contract_source` | `SourceCode`·`ContractName`·`Proxy`·`Implementation` → 검증 여부·이름·프록시·구현 주소 | 소스 검증 근거 | 조회 실패를 미검증으로 바꾸지 않음 |

각 출처의 호출 한도·이용 조건은 [Tool 정의서](TOOLS.md#출처한도이용-조건)에 기록했다.

### 도구 연결 확인

- `.env`의 GMS 접속 주소·키·모델(`gpt-4.1-mini`)로 LLM을 호출해 응답을 받았다. Tool 명세 7개를 함께 넘기면 요청에 맞는 Tool을 선택한다(11-20: 소스 검증 요청 → `get_contract_source`). 계획 요청의 Tool 선택은 [live-run.json](validation/live-run.json)(11-19)에서 확인했다.

### 설계 시험

- 대표 요청 2를 실행 단계(analyze → plan → execute → verify → evaluate → replan → … → respond) 순서대로 따라가며, 모든 Tool 입력이 요청 분석의 주소 또는 앞선 `find_token_pools` 출력(`argument_source`)으로 채워지는 것을 확인했다.
- 재계획: 5분 25회가 상한 20회를 넘어 허용한 10분·13회로 1회 재계획했고 조회 결과는 재사용했다. 충족할 수 없는 조건은 재계획 3회(상한) 뒤 사유와 함께 멈췄다([셀프 체크 10번](validation/self-check/10-replan-limit.json)).

### 검증에 따른 설계 변경

| 발견 | 변경 | 근거 |
|---|---|---|
| 첫 구현은 BSC 전송 조회 한 제공자만 사용 | Ethereum의 DEX Screener·GoPlus·Etherscan 관찰 계획 도메인으로 변경 | 커밋 `35862c3` → `326711b` |
| 모델이 다른 주소·기간 등 명세 밖 Tool 인자를 낼 수 있음 | 호출 전에 입력 스키마·고정 주소·24시간을 검증하고 위반은 `INVALID_TOOL_PLAN`으로 외부 호출 없이 거절 | [VERIFICATION.md](VERIFICATION.md), `tests/test_planner.py` |
| 과거 스냅샷이 다른 풀·오래된 시각일 수 있음 | 같은 토큰·풀과 목표 시각 허용 오차를 검사하고 실제 비교 간격을 기록 | [AGENT_DESIGN.md](AGENT_DESIGN.md) |
| GoPlus가 일부 권한 플래그를 주지 않음 | 누락 플래그를 `false`가 아닌 `null`로 두고 판정 불가 처리 | [planning-validation.json](validation/planning-validation.json) |
| 11-20 셀프 체크에서 GMS가 계획 생성의 필수 조회(`get_token_transfers`)를 빠뜨려 실행 전체가 실패 | 필수 조회는 확정 조건으로 규칙 보충하고 `llm_selected`·`supplemented`를 이벤트에 기록. 인자 위반 거절 근거도 기록 | [셀프 체크 06](validation/self-check/06-fix-repeat-runs.json), `tests/test_tool_plan.py` |

## 기능 요구사항 대응

| 번호 | 구현 | 근거 위치 |
|---|---|---|
| F3001 | 이름·용도·입력 스키마·공통 응답·제공자를 등록. 외부 Tool로 명시 | `app/tools/registry.py`, `/api/tools` |
| F3002 | DEX 풀 후보의 주소·이름·대상 토큰 식별자 반환. 기준은 현재 조회, 과거 후보를 추정하지 않음 | `MarketClient.get_pools` |
| F3003 | 토큰 식별자로 보유 비율·권한 플래그 조회, 누락값 유지 | `MarketClient.get_security` |
| F3004 | 다른 제공자인 Etherscan의 전송·소스 근거, hash·주소·탐색기 링크 반환 | `app/tools/etherscan.py` |
| F3005 | LLM으로 의도와 명시한 조건 변경분 추출, 미입력 필드는 되묻기 | `agent/llm.py`, graph `analyze` |
| F3006 | 실제 Tool 스키마를 LLM에 전달해 Tool·인자·순서를 선택하고 상태에 보관. 계획 생성의 필수 조회를 모델이 빠뜨리면 확정 조건으로 보충하고 보충·거절 근거를 이벤트에 기록 | graph `plan`, `tests/test_tool_plan.py` |
| F3007 | 후보 조회의 토큰 식별자를 후속 Tool 입력에 전달. 하나가 실패해도 다른 조회 진행 | graph `execute` |
| F3008 | 풀의 필수 데이터 존재와 계획의 조회 횟수 계산, 사용자 상한 비교 | graph `evaluate` |
| F3009 | 명시적 허용 주기·동일 토큰 풀 후보에서 대안 검토, 결과 재사용, 재계획 상한 | graph `replan` |
| F3010 | 세션별 이전 조건·최근 6왕복 요약 저장, 명시적 변경분만 병합 | `merge_conditions`, `Store.update_session` |
| F3011 | 관찰 계획·조회 근거·계산값·미충족 사유·안내를 함께 반환 | graph `respond`, `reporting.py` |
| F3012 | 단계 진입·종료, Tool 요청·응답·시간, 판단 이유 이벤트 발행 | `EventBus`, graph `event` |
| F3013 | 별도 LoggingAgent가 이벤트 구독·원형 저장. 수집·저장에 LLM 미사용 | `app/events.py`, `Store.append_event` |
| F3014 | 실행/세션 단위 로그 목록·상세·삭제. 수정 API 없음 | `/api/runs`, `/api/logs` |
| F3015 | 날짜·시각 포함 계획 저장·목록·상세, 시간 중복은 저장 후 안내 | `/api/plans`, `Store.save_plan` |
| F3016 | 계획 수정·삭제 및 화면 반영 | `PUT/DELETE /api/plans/{id}`, `frontend/app.js` |
| F3017 | FastAPI 대화·계획·로그 API | `app/main.py` |
| F3018 | API를 호출하는 별도 HTML/CSS/JS 프론트, 대화·계획 관리 화면 | `frontend/` |
| F3019 | 실행 중 상태·Tool 이력·재계획 지점·실패·키 설정 안내 | 타임라인·실행 기록·연결 확인 |
| F3020 | 규칙 이상 평가, 근거 이벤트, 이상만 LLM 진단. 정상/근거 부족/진단 실패 분리 | `agent/audit.py`, `events.py`, `test_advanced.py` |
| F3021 | Planner·Worker 작업 메시지, 고정 인자, 제한적 복구, 로깅 검증·재계획, 구조 비교 | `agent/planner.py`, `worker.py`, `messages.py`, `ADVANCED.md` |
| F3022 | Chroma 검색 Tool·문서 출처·NO_INDEX·실제 GMS RAG. 2회차 색인 재사용은 경로 대기 | `tools/knowledge.py`, `advanced-live-knowledge.json` |
| F3023 | 로컬/Google 캘린더, 계획 ID 전용 등록, 제약 판단. 실제 Google OAuth는 대기 | `tools/calendar.py`, `test_advanced.py`, `GOOGLE_CALENDAR_SETUP.md` |

후보 풀 기본 조회는 현재 자료다. 이전/미래 시점 풀 목록은 제공하지 않는다. 미래 날짜의 계획에도 현재 관찰 가능한 풀을 활용한다는 사실을 설계와 응답의 조회 시각으로 밝힌다. 관찰 기간의 미래 상태를 예측하거나 이미 관찰한 것처럼 표현하지 않는다.

## 비기능 요구사항

| 번호 | 구현·검증 |
|---|---|
| NF3001 | `.env`, SecretStr, Git 제외. 키 값은 응답·실행 로그에 기록하지 않음 |
| NF3002 | 공급자 예외·URL 원문을 외부 오류 응답에 넣지 않음. 알려진 키는 요청·로그 저장 전 제거 |
| NF3003 | 실패 코드와 판정 불가로 처리. 로깅 구독자 실패도 메인 응답을 중단하지 않음 |
| NF3004 | `MAX_REPLANS` 기본 3, 최대 5. LangGraph 자체 재귀 상한도 적용 |
| NF3005 | 실행 접수 즉시 202, UI polling으로 진행 표시. 실제 요청 시간은 로그에 기록 |
| NF3006 | `frontend/`, `app/agent/`, `app/tools/`, `events.py`, `storage.py` 책임 분리 |
| NF3007 | 제공자·공식 규격·한도·약관 참조를 `TOOLS.md`에 기록. 유료 API 자동 전환 없음 |

## 판정·운영 범위

- 단위: 토큰 수량은 문자열/정수·Decimal로 처리. `share=1`은 100%.
- 집중도는 주소 기준이며 LP·소각 주소를 임의로 제외하지 않는다.
- 기존 플래너의 조회 기준 미지정이나 페이지 제한은 판정 불가다. 자동 모니터는 공개한 기본 기준을 적용하고 블록 범위 미완료를 판정 불가로 표시한다.
- 유동성·거래량 비교는 같은 풀의 저장된 과거 자료가 있을 때만 수행한다.
- 권한 관련 플래그는 GoPlus 분석 결과다. 현재 구현은 관리자 역할 전체를 증명하지 못하므로 권한 집중과 전체 토큰 상태는 판정 불가다.
- 관찰 계획의 조건 충족은 토큰 안전 판정이 아니다.
- 저장된 계획은 수동 점검 계획이다. 별도 토큰 모니터링 메뉴에서 주기 수집·후보 탐색을 실행한다. 거래·외부 알림은 실행하지 않는다.
- 필수 F3001~F3019와 심화 F3020~F3022를 구현·검증했다. F3023은 로컬 구현체로 검증했고 실제 Google 계정 연동은 하지 않았다. F3022의 기존 2회차 DB 이식도 하지 않았다. 공식 셀프 체크리스트 점검 결과는 [SELF_CHECK_RESULT.md](validation/self-check/SELF_CHECK_RESULT.md)에 있다.
