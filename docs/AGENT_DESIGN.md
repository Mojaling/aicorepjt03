# Agent 설계

## 실행 그래프

```mermaid
flowchart TD
    start([요청 접수]) --> analyze[분석: 의도·조건 추출]
    analyze -->|조건 누락·설정 오류·사용법| respond[응답·Memory 갱신]
    analyze -->|조회 필요| plan[계획: Tool 선택]
    plan --> execute[실행: 입력 검증·조회·결과 보관]
    execute --> verify[로깅 검증: 작업 목록·실제 호출 대조]
    verify --> evaluate[판단: 풀 속성·조회 횟수·일정 비교]
    evaluate -->|충족·대안 없음·사실 조회| respond
    evaluate -->|허용 대안 있음| replan[재계획 횟수·고정 조건 검사]
    replan -->|상한 미도달| plan
    replan -->|상한 도달| respond
    respond --> finish([실행 결과 저장])
```

실제 그래프는 `GET /api/tools`의 `graph`에도 출력한다. 런타임 구현은 `app/agent/graph.py`다.

## 단계별 입출력

| 단계 | 입력 | 출력·주요 규칙 |
|---|---|---|
| analyze | 사용자 메시지, 이전 조건, 최근 대화, 현재 KST | 의도, 명시적 변경분, 업무상 분류 이유. 누락 조건은 추정하지 않음 |
| plan | 확정 조건, 등록된 Tool 설명·스키마 | Tool 이름·인자·순서. 호출 전에 입력 스키마, 사용자 주소·전송 24시간 고정 검증. 계획 생성의 필수 조회(세 제공자, 일정 확인을 요청하면 캘린더)를 모델이 빠뜨리면 확정 조건으로 보충하고 `llm_selected`·`supplemented`를 기록. 인자 위반은 실행 전 거절하고 거절 근거를 기록 |
| execute | Tool 계획, 캐시 | 제공자 결과 또는 실패 코드. 후보 출력의 주소를 후속 입력으로 전달 |
| verify | 원본 이벤트, 작업 목록 | 로깅 규칙 판정·근거·이상인 경우 별도 진단. 새 이상을 Planner에 전달 |
| evaluate | 후보 풀 속성, 기간·주기·조회 상한 | 조건별 actual/maximum/passed, 허용 대안 필요 여부 |
| replan | 실패 조건, 허용 주기·다음 풀, 횟수 | 변경 가능한 계획 변수만 갱신, 고정 토큰·기준 유지 |
| respond | 결과·제약 판단·한계 | 관찰 계획 초안, 네 지표 보고서, 사용한 도구·실패·LLM 횟수 |

## LLM 사용

- 자연어 모드의 분석: `extract_observation_request` 함수 스키마를 강제해 조건을 추출한다.
- 자연어 모드의 계획: 등록된 외부 API Tool 정의를 전달해 실제 Tool calling 결과를 받는다. 계획 생성(plan)은 세 제공자 조회가 필수이므로 모델이 일부를 빠뜨려도 실행을 실패시키지 않고, 고정 주소·24시간 조건으로 규칙 보충한다. 보충에는 LLM을 다시 호출하지 않으며 보충 사실을 plan `decision` 이벤트에 남긴다.
- 숫자 계산·캐시·단순 허용 주기/풀 변경·로그 수집·저장에는 LLM을 호출하지 않는다. Worker 복구, Worker 요청을 반영한 새 도구 선택, 이상 진단의 조건은 `ADVANCED.md`를 따른다.
- 최종 온체인 수치·상태·안내는 검증된 결과를 템플릿으로 조합한다. 문서 설명은 검색 근거에 제한한 LLM 답변과 실제 문서 id를 함께 사용한다. 내부 사고 과정은 수집하지 않으며 짧은 업무상 이유만 기록한다.
- `mode=structured`는 명시적으로 선택하는 별도 비LLM 입력 모드다. 자연어 Agent의 인증·응답 실패를 이 모드로 숨기지 않는다.
- GMS 연결 확인은 모델 1회, 자연어 계획은 보통 2회다. 인사/사용법은 분석 1회, 외부 Tool 0회다.

## 조건 계산과 재계획

유동성 조회 횟수:

```text
floor((ends_at - starts_at).total_seconds() / (interval_minutes * 60)) + 1
```

시작 시각을 포함하고 간격에 맞는 점검 시각을 센다. 14~16시 5분 간격은 25회, 10분 간격은 13회다. 상한은 **유동성 점검 요청**에만 적용한다. 초기 후보 검색·GoPlus·Etherscan의 페이지 요청까지 포함한 전체 네트워크 요청 수의 상한은 아니다.

데이터 제약은 선택 풀의 `liquidity_usd`와, 요청한 경우 `volume_h24`가 누락되지 않았는지 판단한다. 0은 유효한 관찰 값이며 누락과 구분한다. 풀 순서는 현재 유동성 값 기준의 자료 확인 순서이고 투자 추천 순위가 아니다.

재계획은 다음 두 경우에만 의미가 있다.

1. 조회 횟수가 상한을 넘고 명시적으로 허용한 미검토 주기가 남음.
2. 선택 풀의 필수 정보가 없고 사용자가 풀을 고정하지 않았으며 같은 토큰의 다음 후보가 남음.

이미 조회한 결과를 재호출하지 않고 같은 실행 내 캐시를 재사용한다. 키 오류·요금제 제한·동일 입력의 빈 결과 때문에 무조건 같은 Tool을 반복하지 않는다. 대안이 없거나 상한에 도달하면 사유와 함께 중단한다. 주기나 토큰 주소를 임의로 완화하지 않는다.

## Memory

SQLite `sessions`에 확정 조건과 최근 6왕복의 사용자 메시지·응답 요약을 보관한다. 후속 요청은 스키마에 명시된 변경분만 병합한다. 관찰 기준도 항목별로 병합한다. 원본 API 응답은 대화 Memory에 넣지 않는다.

동일 세션의 동시 실행은 409 `SESSION_BUSY`로 막는다. 다른 세션은 분리한다. 실행 로그를 삭제해도 저장된 계획과 대화 조건은 삭제하지 않는다.

## 로깅 Agent와 이벤트

```mermaid
flowchart LR
    Main[메인 Agent] -->|publish| Bus[EventBus]
    Bus -->|subscribe| Logger[LoggingAgent: LLM 미사용]
    Logger --> DB[(SQLite 실행 로그)]
    Main --> Result[응답 및 계획 초안]
```

공통 이벤트: `run_id`, `session_id`, `kind`, `stage`, `timestamp`, `payload`.

종류: `stage_enter`, `stage_exit`, `decision`, `tool_request`, `tool_response`, `tool_cached`, `replan`, `replan_limit`, `run_completed`, `run_failed`, `agent_message`, `worker_decision`.

Tool 요청은 검증된 인자·입력 출처를, 응답은 원본 공통 응답·관찰 요약·소요 시간을 포함한다. 로깅 Agent는 보안상 키를 제거한 이벤트를 그대로 저장한다. 큰 전송 응답을 매 polling마다 보내지 않도록 조회 API는 요약과 `response_url`을 제공하며 원본은 `/api/runs/{id}/outputs/{tool}`에서 확인한다. 데이터 자체를 LLM 요약으로 바꾸지는 않는다.

EventBus는 구독자 예외를 격리한다. 로깅 Agent를 해제하거나 저장 실패를 발생시켜도 메인 Agent 결과는 완료할 수 있음을 테스트했다. 로그 내용 수정 API는 없다.

## 저장 구조

| 테이블 | 용도 |
|---|---|
| sessions | 대화별 조건·최근 메시지 요약 |
| runs | 요청, 진행 상태, 최종 결과, 시각 |
| events | 실행 순서별 이벤트·Tool 응답 |
| plans | 대상·시간·주기·풀·관찰 기준·생성/수정 시각 |
| snapshots | 대상·풀·조회 시각별 유동성·거래량 |
| evaluations | 원본 로그의 규칙 평가·근거·별도 진단. 추가만 하며 수정 API 없음 |
| calendar_events | 로컬 캘린더의 독립 일정. 등록 당시 저장된 계획 제목·시각 사용 |

SQLite WAL과 매 작업의 트랜잭션을 사용한다. 로그 삭제는 해당 실행의 이벤트를 함께 삭제한다. 관찰 계획은 독립적으로 남는다. 계획 중복은 반개구간의 시간 겹침으로 검사하며 저장을 막지 않는다.

감소율은 같은 토큰·풀의 스냅샷만 비교한다. 목표 시점보다 이전이며 목표와의 차이가 요청 기간의 5%·최대 1시간 이내인 최신 자료를 선택한다. 예를 들어 1시간 비교는 1시간~1시간 3분 전 자료만 허용한다. 결과에는 목표 시각, 허용 오차, 과거 조회 시각, 실제 비교 간격을 기록한다. 미래·오래된·다른 풀의 자료는 판정에 사용하지 않는다. `volume_h24`는 각 조회 시점의 24시간 이동 합계여서 짧은 비교 간격에서는 집계 구간이 겹친다.

전체 역할 분담·LLM 정책·Worker 재시도 상한·구조 전환 비교는 [심화 설계](ADVANCED.md)에 정리했다. `AGENT_ARCHITECTURE=baseline`은 비교용 기존 실행 경로이며 execute 다음 verify를 건너뛴다. 기본값은 planner_worker다.
