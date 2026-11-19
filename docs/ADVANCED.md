# 심화 설계·검증

## 범위와 남은 자료

F3020·F3021은 구현·검증했다. F3022는 실제 Chroma 검색과 GMS 근거 답변까지 확인했지만 **2회차 프로젝트의 기존 색인을 받지 못해 재사용 여부는 미확인**이다. F3023은 로컬 구현체 실제 검증과 Google 어댑터의 모의 검증을 완료했으며 **OAuth 클라이언트와 사용자 계정 연결 후 실제 Google 조회·등록 검증이 남았다**. 이 둘을 완료로 표시하지 않는다.

## 역할과 메시지

```mermaid
flowchart LR
  P[Planner: 분석·Tool 계획] -->|TaskList: 작업·고정 인자| W[Worker: 호출·제한적 복구]
  W -->|WorkResult: 응답·시도·계획 변경 요청| P
  W -->|원본 실행 이벤트| L[LoggingAgent: 수집·규칙 검증]
  L -->|판정·근거·별도 진단| P
  P -->|새 이상/Worker 요청: 상한 내 재계획| P
```

`TaskList`는 revision과 tasks를, `Task`는 id/tool/arguments/fixed_arguments/depends_on을 가진다. `WorkResult`는 task_id/tool/response/arguments/attempts/llm_calls/request_replan/reason을 가진다. 원본 도구 응답은 별도 이벤트에 저장하며 역할 사이 메시지에는 요약과 실패 사유를 남긴다.

Planner는 사용자 조건으로 결정된 토큰 주소·24시간 전송 범위·캘린더 기간·계획 ID를 고정한다. Worker는 후보 조회 출력의 주소를 후속 입력으로 전달하고 동일 실행 캐시를 재사용한다. Worker의 계획 변경 요청이 있으면 Planner가 사유를 반영해 작업 목록을 다시 구성한다. 로깅 Agent가 새 이상을 발견한 경우도 작업 목록을 재구성하며 같은 근거로 무한 반복하지 않는다. 전체 재계획 상한은 유지한다.

## LLM 호출 정책

| 역할 | 호출하는 경우 | 호출하지 않는 경우 |
|---|---|---|
| Planner | 자연어 요청 분석·필요 Tool 선택, Worker 요청 반영 시 새 선택, 검색 근거 설명 | 구조화 입력, 숫자·제약 계산, 단순 허용 주기/풀 변경, 캐시 |
| Worker | `NO_RESULT`, `NO_POOLS`, `NO_SECURITY_DATA`, `NOT_FOUND`, `INVALID_ARGUMENT` 중 수정 가능한 인자가 있을 때 retry/skip/replan 판단 | 정상, 인증·요금·한도·시간 초과, 필수 인자 누락, AMBIGUOUS, NO_INDEX, 모든 인자가 고정된 실패 |
| LoggingAgent | 규칙이 이상으로 판정한 실행의 원인 진단 | 이벤트 수집·원본 저장·규칙 판정·정상·근거 없음. 같은 경고의 성공한 진단은 재사용 |

구조화 모드에서는 세 역할 모두 LLM을 사용하지 않는다. 호출 수는 실패 시도도 센다. Worker 재시도는 같은 Tool에서 기본 2회까지이며 고정 인자 변경·동일 입력 재호출은 실행 전에 차단한다. 복구할 수 없는 실패는 Planner에 사유를 전달한다.

## 로그 규칙

- `REPEATED_INPUT`: 동일 Tool·동일 정규화 입력의 실제 요청 반복. 캐시 재사용 이벤트는 제외한다.
- `EXCESSIVE_REPLAN`: 재계획 수가 관찰 기준(기본 3회)을 초과.
- `UNPLANNED_TOOL`, `MISSING_PLAN`: 현재 작업 목록에 없거나 앞선 계획 근거가 없는 호출.
- `FIXED_ARGUMENT_CHANGED`: Planner의 고정 인자와 다른 실제 호출.

근거가 없으면 판정 불가다. 판정은 findings와 event ID로, LLM의 추정 원인은 diagnosis로 구분한다. 진단 오류가 나도 규칙 판정·원본 로그는 유지한다. 평가는 append-only 테이블에 저장하며 수정 API가 없다. 조회는 `/api/runs/{id}/audit`와 최종 결과를 사용한다. 실행 로그를 삭제하면 평가도 함께 삭제한다.

## 구조 변경 전후 비교

명령: `python -X utf8 scripts/compare_architectures.py`.

동일한 **모의 API·모의 LLM**을 주입하고 실제 LangGraph/Worker/로깅/SQLite를 실행했다. 시간은 네트워크를 제외한 로컬 처리 시간으로 외부 호출 성능을 의미하지 않는다. 실제 측정값·전체 이벤트: [architecture-comparison.json](validation/architecture-comparison.json).

| 시나리오 | 기존 구조 | 분리·Worker LLM 끔 | 분리·Worker LLM 켬 |
|---|---|---|---|
| 정상 5분→10분 | 재계획 1·LLM 2 | 재계획 1·LLM 2 | 재계획 1·LLM 2, Worker 0 |
| 수정 가능한 문서 검색 실패 | 복구 안 함·LLM 2 | 복구 안 함·LLM 2 | 같은 Tool 검색어 변경으로 성공·LLM 4(Planner 3, Worker 1), 재계획 0 |
| NO_INDEX | 재계획 0·LLM 2 | 재계획 0·LLM 2 | 재계획 0·LLM 2, Worker 0 |

구조 전환은 정상 경로의 호출 수를 늘리지 않았다. 검색 복구는 응답 품질과 추가 호출 비용의 교환이며 항상 비용·시간을 줄인다고 주장하지 않는다. Worker의 replan 요청과 로깅 이상에 따른 작업 목록 재구성은 별도 통합 테스트로 확인했다.

실제 GMS 검증은 [정상 계획](validation/live-summary.json), [문서 답변](validation/advanced-live-summary.json), [복구·진단 fixture](validation/agent-llm-fixture.json)를 구분한다. fixture는 첫 도구 실패와 반복 요청 이벤트를 의도적으로 주입한 자료다. 실제 GMS Worker는 재계획 요청을 선택했고, 로깅 Agent는 규칙 경고에 별도 원인 진단을 붙였다. 모의 복구 성공을 실제 모델의 성공으로 바꾸어 쓰지 않는다.

## RAG 색인

Chroma 1.5.9와 명세의 text splitter를 사용한다. 기본 색인은 프로젝트가 작성한 규격 설명 문서 2개이며 공식 출처를 메타데이터에 기록한다. 기본 임베딩은 512차원 문자 n-gram 해시 벡터로 유사 문자열을 검색하며, 의미 임베딩 모델이라고 주장하지 않는다. 결과 문서 id·본문·출처를 모델에 전달하고 모델이 실제 검색 id만 인용하는지 검증한다. 없는 색인/문서는 `NO_INDEX`/`NO_RESULT`로 구분한다.

기존 2회차 Chroma는 `RAG_INDEX_PATH`, `RAG_COLLECTION`, 기존 임베딩 모델에 맞는 `RAG_EMBEDDING_MODEL`을 설정한다. 임베딩 모델 서명이 다르면 `EMBEDDING_MISMATCH`다. 모델·차원·컬렉션·문서 출처를 확인하고 실제 질문을 재현하기 전에는 2회차 이식 완료로 표시하지 않는다.

## 캘린더

`CALENDAR_BACKEND=local|google`만 바꾸며 Tool 스키마와 공통 이벤트 형식은 같다. 조회한 일정은 `check_calendar=true` 계획의 제약 판단에 반영한다. 고정 기간이 겹치거나 조회에 실패하면 새 시간을 지어내지 않고 조건 변경을 요청한다. 계획 저장은 자동 등록이 아니며 등록 요청은 계획 ID만 받는다.

Google 인증·동의는 사용자가 직접 진행한다. 종일 일정은 해당 캘린더 시간대로 변환하고 반복 일정은 singleEvents로 조회한다. 페이지가 반복되거나 상한을 넘으면 실패이며 빈 일정으로 판단하지 않는다. 등록 중복과 등록 후 변경된 계획을 구분하고 기존 일정을 조용히 덮어쓰지 않는다. [연결 절차](GOOGLE_CALENDAR_SETUP.md).
