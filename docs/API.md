# API 명세

Base URL: `http://127.0.0.1:8000`. 요청/응답은 JSON. Swagger `/docs`, 기계 명세 `/openapi.json`.

성공 `{"ok":true,"data":...}`, 실패 `{"ok":false,"error":{"code":"...","message":"..."}}`.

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
