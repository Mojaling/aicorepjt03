# API 명세

Base URL: `http://127.0.0.1:8000`. 요청/응답은 JSON. Swagger `/docs`, 기계 명세 `/openapi.json`.

성공 `{"ok":true,"data":...}`, 실패 `{"ok":false,"error":{"code":"...","message":"..."}}`.

## 자동 모니터링

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/monitors` | 대상·최신 측정·기준·주기·수집기·자동 후보 탐색 상태 |
| POST | `/api/monitors` | `{"token_address":"0x..."}`만 입력. HTTP 202, 자동 첫 수집. 중복 주소는 같은 ID·이력 유지, 정지 대상은 직접 재등록하면 재개 |
| GET | `/api/monitors/{id}` | 최신 네 지표·블록 수집률·원본 링크·흐름·사례 비교·최근 200개 이력 |
| POST | `/api/monitors/{id}/collect` | 다음 수집 예약을 앞당김. 정지 대상이면 409 |
| POST | `/api/monitors/{id}/pause` | 이후 수집 정지, 이력 보존. 진행 중 요청은 마무리될 수 있음 |
| POST | `/api/monitors/{id}/resume` | 수집 재개. 동시 대상 상한이면 409 |
| POST | `/api/discovery/start` | 추가 입력 없이 후보 탐색 시작, 설정 영속 저장 |
| POST | `/api/discovery/stop` | 후보 추가 중지. 이미 등록된 대상의 수집과 별개 |
| GET | `/api/reference-cases` | 출처·법적 맥락·사건 체인·비교 단계·확보한 참조 영수증 근거 |

일반 사용자에게 주기·수집 상한·대량 기준 입력을 요구하지 않는다. 기본값과 한계는 응답·화면에 공개한다. 백그라운드 수집은 서버 프로세스 실행 중 동작한다. 자동 수집은 LLM을 호출하지 않으며 기존 Agent Tool 실행 로그와 별도로 `monitor_*` 테이블에 범위·이벤트·측정을 보존한다. [세부 정책](MONITORING.md).

## 대화와 실행

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/health` | 설정 여부·서버 상태. 실제 외부 연결 성공과 별개 |
| GET | `/api/tools` | 등록 Tool의 스키마·출처·역할, 실제 LangGraph Mermaid |
| POST | `/api/llm/check` | GMS Tool 선택 호출 1회 검증, 데이터 Tool 실행 안 함 |
| POST | `/api/chat` | 실행 접수. HTTP 202와 run/session ID 반환 |
| GET | `/api/sessions/{id}` | 이전 조건·대화 요약 |
| GET | `/api/runs?session_id=...` | 실행 목록, 최근 100개 |
| GET | `/api/runs/{id}` | 진행 상태·최종 결과·이벤트. 큰 원본 응답은 링크로 제공 |
| GET | `/api/runs/{id}/outputs/{tool}` | 해당 Tool 공통 응답 원본, 로그가 있는 실행에 한함 |
| DELETE | `/api/runs/{id}` | 실행·연관 이벤트 삭제. 진행 중이면 409 |
| GET | `/api/logs` | 세션별 실행 횟수·최근 시각 |
| GET | `/api/logs/{session_id}` | 세션의 실행·이벤트를 실행 순서대로 조회 |
| DELETE | `/api/logs/{session_id}` | 세션 실행 로그 삭제, 계획·Memory 유지 |

### 자연어 요청

```json
{
  "mode":"agent",
  "message":"이더리움 토큰 0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48를 내일 14시부터 16시까지 관찰하고 싶어. 5분 간격을 선호하지만 조회는 20회 이내로 하고 10분도 허용할게."
}
```

후속 요청에 이전 `session_id`를 포함한다. 조회 횟수 상한은 유동성 점검에 한정하므로 자연어에서도 가능한 한 그 범위를 명시한다.

### 구조화된 요청

```json
{
  "mode":"structured",
  "intent":"plan",
  "conditions":{
    "token_address":"0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
    "starts_at":"2026-11-19T14:00:00+09:00",
    "ends_at":"2026-11-19T16:00:00+09:00",
    "interval_minutes":5,
    "allowed_intervals":[10],
    "max_liquidity_calls":20,
    "criteria":{"comparison_hours":24}
  }
}
```

`intent=inspect`는 날짜·주기 없이 현재 자료를 조회한다. `intent=help`는 Tool 없이 사용법 응답. `mode=agent`는 `intent` 입력 대신 메시지를 LLM으로 분석한다.

실행 상태: `pending`, `running`, `completed`, `needs_input`, `needs_configuration`, `unsatisfied`, `failed`. 완료된 요청도 토큰 상태는 판정 불가일 수 있다. 동일 세션 실행 중 추가 요청은 409 `SESSION_BUSY`.

완료 결과: `answer`, `agent_mode`, `intent`, `conditions`, `checks`, `replans`, `llm_calls`, `tools`, `tool_failures`, `plan_draft`, `report`, `notice`. `plan_draft`는 저장 전 초안이며 `sample_count` 계산값이 추가된다.

## 계획 관리

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/plans` | 계획 목록 |
| POST | `/api/plans` | 계획 저장, 201. 겹치는 계획은 `overlaps`로 안내 |
| GET | `/api/plans/{id}` | 상세 |
| PUT | `/api/plans/{id}` | 전체 핵심 값 수정, 상한·시각 재검증 |
| DELETE | `/api/plans/{id}` | 계획 삭제 |
| POST | `/api/plans/{id}/check` | 저장된 토큰·풀·기준의 현재 수동 점검, 202 |

저장/수정 본문은 `PlanDraft` 스키마: `title`, `token_address`, `token_symbol`, `starts_at`, `ends_at`, `interval_minutes`, `max_liquidity_calls`, `pool_address`, `pool_name`, `criteria`, `require_volume`, `source_run_id`.

초안의 계산값 `sample_count`는 입력에서 제외한다. 생성/수정 시각과 ID도 서버가 정한다. 시간대 없는 datetime, 종료≤시작, 7일 초과, 조회 상한 초과는 422다. 저장 결과는 `{"plan":{...},"overlaps":[{"id":"...","title":"..."}]}`.

## 직접 데이터 조회

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/tokens/{address}/pools` | DEX 풀 후보 |
| GET | `/api/tokens/{address}/security` | GoPlus 보유자·권한 정보 |
| GET | `/api/tokens/{address}/transfers?hours=24` | Etherscan 최근 전송 |
| GET | `/api/tokens/{address}/contract` | 소스 검증·프록시 |
| POST | `/api/analyze` | 기존 간단 분석 API, 네 지표의 사실·한계 보고서 |

간단 분석 입력: `token_address`, 선택 `large_transfer_min_amount`, 선택 `user_query`. 상세 관찰 기준·대화·실행 로그가 필요하면 `/api/chat`을 사용한다. 과거 BSC 경로는 제거했으며 네트워크는 Ethereum 1로 고정한다.

## 오류

- 422: 잘못된 요청 형식·주소·시각·범위
- 404: 계획·로그·데이터 후보 없음
- 409: 동일 세션 처리 중 또는 진행 중 로그 삭제 요청
- 502: 제공자 응답·연결 오류
- 503: 키 누락·권한·요금제·호출 제한, LLM 연결 오류
- 504: 온체인 제공자 시간 초과

Agent 실행 중 개별 Tool 실패는 실행 기록·보고서의 `tool_failures`와 데이터 한계에 기록한다. 로그·실행에 PUT/PATCH API는 없다.

## 심화 API

| 메서드 | 경로 | 요청·응답 |
|---|---|---|
| GET | `/api/integrations` | 구조·Worker 설정, 문서 색인 여부, 캘린더 구현체·설정 여부. 키·파일 내용 반환 안 함 |
| GET | `/api/runs/{id}/audit` | 최신 규칙 판정·근거 이벤트·별도 진단. 평가 없음은 판정 불가. 수정 API 없음 |
| POST | `/api/knowledge/search` | `{ "query":"프록시 관리자 권한", "limit":3 }`, 문서 구절과 출처 |
| GET | `/api/calendar/events?starts_at=...&ends_at=...` | 시간대가 있는 31일 이하 범위. provider/events/complete |
| POST | `/api/calendar/registrations` | `{ "plan_id":"저장된_ID" }`만 허용. 201, provider/event |

대화 의도에 `knowledge`, `calendar_list`, `calendar_register`를 추가했다. 구조화 `knowledge`는 메시지를 검색어로 사용하며 LLM 설명 없이 구절을 반환한다. 자연어 모드는 검색 문서 안에서만 GMS 설명을 생성하고 근거 id를 검증한다. 캘린더 등록 자연어 요청도 저장된 계획 ID를 명시해야 한다. `conditions.check_calendar=true`면 해당 관찰 기간의 일정 조회를 계획에 포함하고, 충돌이나 조회 실패를 계획 미충족으로 반영한다.

실행 결과 추가 필드: `architecture`, `agent_llm_calls`, `execution_audit`, `excluded_candidates`, `worker_requests`, 문서의 `citations`, 일정의 `calendar`. 역할별 호출 수는 실패한 호출 시도도 포함한다. 토큰 보고서의 관찰 상태와 실행 로그의 규칙 판정은 별개다.

원본 응답 조회에 `?event_id=N`을 주면 해당 이벤트의 응답을 반환한다. 생략하면 도구의 마지막 응답이다. 재시도 전후의 원본이 각각 보존된다. 로그 삭제는 해당 실행의 평가 기록도 함께 삭제한다.
# CRIME COIN DETECTOR v2 추가 API

2026-11-20. 아래 추가 API는 기존 Agent/계획/로그 API와 함께 제공됩니다. `/`는 새 레이더, `/legacy.html`은 기존 화면입니다. 공통 응답은 `{ok:true,data:...}` / `{ok:false,error:{code,message}}`입니다. 키는 응답하지 않습니다.

| 메서드 | 경로 | 내용 |
|---|---|---|
| GET | `/api/detector/status` | 자동 수집 상태·탐색 범위·별도 체인 작업·청산 연결 상태·설정 유무 |
| POST | `/api/detector/start` | 주소 입력 없이 자동 탐색/수집 시작, 본문 `{}` |
| POST | `/api/detector/pause` | 수집·스트림 정지, 기존 이력 보존 |
| GET | `/api/detector/candidates` | 현재 cohort/이전 대상, 상태·시점·개별 소스 오류 |
| GET | `/api/detector/assets/{asset_id}` | CoinGecko 자산 ID 기준 현물·파생상품·체인별 근거·가설·한계 |
| GET/POST | `/api/detector/rules` | 기본·사용자 가설 목록/새 가설 저장 |
| PUT | `/api/detector/rules/{rule_id}` | 기존 버전을 보존하며 새 버전 저장 |
| POST | `/api/detector/compile` | `{narrative:...}` 자연어를 허용 지표·부등호·수치의 검토용 초안으로 변환. 저장은 별도 |
| POST | `/api/detector/backtest` | `{asset_id,rule_id}` 저장한 실제 이력으로 시간순 재생·결과 저장 |
| GET | `/api/detector/backtests` | 최근 저장한 재생 결과 목록·당시 가설 버전 |
| GET | `/api/detector/backtests/{id}` | 당시 버전과 결과 재조회, 재실행하지 않음 |

가설은 AND 조건, feature allowlist, 유한한 수치, 허용 부등호로 검증합니다. 임의 코드·SQL 실행은 지원하지 않습니다. 상태의 의미와 실제 자료 범위는 [레이더 운영 계약](DETECTOR.md)을 따릅니다. 아래는 기존 Agent API 문서입니다.

## v3 과거 사례·평가 API

| 메서드 | 경로 | 내용 |
|---|---|---|
| GET | `/api/patterns/status` | 빌드 상태·버전·원본/사례 개수·평가 분모·정책 |
| GET | `/api/patterns/cases` | 사건/비교 구간의 출처·시각·라벨 정의. 시퀀스 배열은 목록에서 제외 |
| GET | `/api/patterns/cases/{id}` | 진행 단계별 실제 시점 입력을 포함한 사례 원본. 없으면 404 |
| GET | `/api/patterns/evaluation` | 버전별 고정 정책, 개별 사건/비교 구간 판정과 오탐·미탐·선행 시간 |
| POST | `/api/patterns/rebuild` | 본문 `{}`. 기존 버전을 보존하며 백그라운드 원본 갱신·재평가 |

`/api/detector/assets/{id}`의 `pattern`에 점수·대비 점수 차이·각 기준·반대 사례·지표별 값·12h 가격 비교를 추가했습니다. 후보 목록은 요약 점수와 참조 사례를 반환합니다. 범죄 확률이 아니며 최신 현물의 시각·연속 구간이 부족하면 판정 불가입니다. [정의와 실제 평가](PATTERNS.md).
