# Tool 정의서 및 외부 데이터 이용 조건

확인일: 2026-11-18. 세 제공자의 Ethereum 공개 API 실호출을 확인했다. 원본 명세는 `GET /api/tools`에 등록된 JSON Schema로 확인한다.

## 공통 형식

```json
{"ok":true,"data":{}}
```

```json
{"ok":false,"error":{"code":"NO_POOLS","message":"관찰 후보를 확인하지 못했습니다."}}
```

기본 네 도구는 `external_api`, 아래 심화 세 도구는 `local_server_api`다. 모델의 판단이 필요 없는 계획 저장·조회 횟수 계산·캐시는 Tool로 등록하지 않는다. 외부 도구는 `ToolRegistry.tools`에 입력 모델·함수·사용 시점·제공자·역할을 추가하며, 로컬 도구는 `register_local(name,schema,function,description,provider,role)`로 등록한다. 추가한 함수는 `Success` 또는 `Failure`를 반환해야 하고 입력 모델은 추가 필드를 금지한다. 예외는 레지스트리에서 공통 실패 응답으로 바뀐다.

## 심화 로컬 도구

| Tool | 사용 시점·입력 | 출력·실패 |
|---|---|---|
| `search_documents` | 개념·문서 근거 설명. `query` 2~1000자, `limit` 1~5(기본 3) | passages: id/text/title/document/source/distance. `NO_INDEX`, `NO_RESULT`, `EMBEDDING_MISMATCH`, `RAG_UNAVAILABLE` |
| `get_calendar_events` | 기존 일정·충돌 조회. 시간대 포함 `starts_at`,`ends_at`, 31일 이하 | provider, starts_at, ends_at, events, complete. 인증 실패·미설정·불완전 수집은 실패이며 빈 일정으로 바꾸지 않음 |
| `register_calendar_plan` | 사용자가 저장한 계획의 등록을 명시했을 때. **`plan_id`만 입력** | provider, event. 제목·시간은 저장소에서 읽음. 없는 계획 `NOT_FOUND`, 수정된 기존 등록 `CALENDAR_PLAN_CHANGED` |

캘린더 event 공통 필드: id, plan_id, title, starts_at, ends_at, all_day, blocking, link. 로컬·Google 어댑터 모두 같은 형식이다. Google 등록은 결정적 event ID로 중복을 방지하고 참석자 이메일·초대 발송을 추가하지 않는다. 소스 코드가 같은 규격으로 동작하는지 모의 Google 클라이언트로 검증했으며 실제 인증 완료 여부와 구분한다.

Worker는 recoverable 오류에서만 LLM을 사용할 수 있다. 기본 두 번까지 같은 Tool로만 재시도하고 Planner의 token_address·hours·일정 기간·plan_id는 고정한다. 필수 인자 누락, AMBIGUOUS, 인증·한도·시간 초과·NO_INDEX는 모델 복구 대상이 아니다. 정상 경로는 Worker LLM 0회다.

## find_token_pools

- 사용 시점: 특정 Ethereum 토큰을 관찰할 풀 후보·거래량·유동성이 필요할 때.
- 입력: `token_address`, 0x + 40자리 hexadecimal. 공백 제거·소문자 정규화.
- 호출: `GET https://api.dexscreener.com/token-pairs/v1/ethereum/{token_address}`.
- 출력: 대상 토큰 주소, 현재 조회 시각, `pools[]`의 풀 주소·DEX·두 토큰 기호·대상 기호·유동성 USD·24시간/1시간 거래량·사용자가 확인할 링크.
- 범위: 제공자가 반환한 Ethereum 풀 중 EVM 주소 형식인 후보. 전체 DEX 풀 목록을 보장하지 않는다.
- 다음 입력: 출력의 `token_address`를 GoPlus/Etherscan 후속 Tool의 입력으로 전달. 풀 주소는 저장 관찰 범위로 전달.
- 실패: `NO_POOLS`, `INVALID_ARGUMENT`, `INVALID_RESPONSE`, `RATE_LIMITED`, `UPSTREAM_TIMEOUT`, `UPSTREAM_UNAVAILABLE`, `UPSTREAM_HTTP_ERROR`.

## get_token_security

- 사용 시점: 보유자 집중도 또는 owner·민팅·일시정지·프록시 관련 정보가 필요할 때.
- 입력: `token_address`.
- 호출: `GET https://api.gopluslabs.io/api/v1/token_security/1?contract_addresses={token_address}`.
- 출력: 상위 10개 주소·잔액·보유 비율·라벨, 공급량, 제공자 기능 플래그, owner 주소 확인 여부, 조회 시각·데이터 한계.
- `share=1`은 100%다. 목록·비율이 불완전하면 집중도 판정에 쓰지 않는다. 누락 플래그는 `null`이며 `false`로 대체하지 않는다.
- 제공자의 분석 결과를 온체인 직접 검증으로 표현하지 않는다. 사기/안전 같은 제공자 평가 라벨은 보고서에 사용하지 않는다.
- 실패: `NO_SECURITY_DATA` 및 공통 외부 요청 실패 코드.

## get_token_transfers

- 사용 시점: 특정 토큰의 최근 전송 내역·수량·횟수가 필요할 때.
- 입력: `token_address`, `hours` 기본 24(직접 API는 1~168, Agent는 24 고정).
- 호출: Etherscan V2 `chainid=1`, `getblocknobytime` 2회 후 `account/tokentx` 페이지 순회.
- 출력: 시간/블록 범위, 전송 이벤트 원본과 정규화 값, tx hash·탐색기 링크, 페이지 수, `complete`, 한계.
- 시작 경계 블록은 timestamp로 재필터링. 동일 트랜잭션의 여러 이벤트를 보존. 정수 수량을 부동소수점으로 변환하지 않는다.
- `complete=false`면 합계는 확인된 범위의 하한이다. 빈 전송 목록은 요청 실패와 구분하지만 토큰의 존재·유효성을 증명하지 않는다.
- 실패: `MISSING_API_KEY`, `INVALID_API_KEY`, `PLAN_REQUIRED`, `RATE_LIMITED`, `UPSTREAM_TIMEOUT`, `UPSTREAM_UNAVAILABLE`, `UPSTREAM_HTTP_ERROR`, `UPSTREAM_REDIRECT`, `INVALID_RESPONSE`, `UPSTREAM_ERROR`.

## get_contract_source

- 사용 시점: 컨트랙트 소스 검증 여부와 프록시 메타데이터가 필요할 때.
- 입력: `token_address`.
- 호출: Etherscan V2 `chainid=1`, `contract/getsourcecode`.
- 출력: 소스 검증 여부·이름·프록시 여부·구현 주소·원본 메타데이터·탐색기 링크·조회 시각.
- 소스 검증만으로 실권한이나 안전을 확정하지 않는다. 조회 실패를 미검증으로 바꾸지 않는다.

## 출처·한도·이용 조건

| 제공자 | 확인한 무료 범위와 클라이언트 제한 | 공식 출처 |
|---|---|---|
| Etherscan | Ethereum은 Free 지원. 문서상 3회/초·10만회/일, PRO 제외. 프로젝트는 요청 시작을 1초 간격으로 제한하며 페이지 상한 적용 | [지원 체인](https://docs.etherscan.io/supported-chains.md), [한도](https://docs.etherscan.io/rate-limits), [API 약관](https://etherscan.io/apiterms) |
| GoPlus | 공식 무료 한도 30회/분. 프로젝트는 호출 시작 간격 2.05초. 토큰별 미지원·누락은 확인 불가 처리 | [무료 이용 안내](https://docs.gopluslabs.io/reference/support), [응답 규격](https://docs.gopluslabs.io/reference/response-details), [개인정보 정책](https://app.gopluslabs.io/privacy-policy) |
| DEX Screener | 공식 무료 API. 풀 조회 문서상 300회/분, 프로젝트는 0.25초 간격. 서비스 제공·지원 범위는 공급자 조건 적용 | [무료 API](https://docs.dexscreener.com/), [규격](https://docs.dexscreener.com/api/reference), [API 이용 조건](https://docs.dexscreener.com/api/api-terms-and-conditions) |
| SSAFY GMS | 과제 키의 크레딧·모델 권한 적용. 무제한 무료가 아님. 실패 시 다른 유료 서비스로 전환하지 않음 | [모델 가이드](https://gms.ssafy.io/web/public/guide/gpt-4.1-mini) |

각 제공자의 문서와 약관을 함께 참조한다. DEX Screener 약관은 API를 직접 경쟁 서비스 구축 등에 사용하는 범위를 제한한다. 본 구현은 로컬 교육용 관찰 계획 검증이며 API 데이터 재판매·무제한 이용 허가를 주장하지 않는다. GoPlus Security API의 별도 일반 이용 약관은 이번 조사에서 확인하지 못해 개인정보 정책과 공개 사용 한도만 기록했다. 이는 상업적 재배포 권한 확인을 뜻하지 않는다.

화면과 보고서에 제공자 출처를 표시한다. API 키는 각 공식 제공자의 서버로만 전송하고 공급자 오류 원문·요청 URL은 오류 응답에 노출하지 않는다. 위 호출 간격은 프로세스 내 공유이므로 단일 worker 로컬 실행을 기준으로 한다.
