# ONCHAIN ANALYST

**공개 온체인 데이터로 이더리움 토큰 관찰 계획을 세우는 LangGraph Agent**

AI 코어 프로젝트 3회차 · 광주4반 · 이원희

사용자가 자연어로 "이 토큰을 내일 14~16시에 5분 간격으로, 조회는 20회 이내로 관찰하고 싶어"라고 요청하면, Agent가 조건을 추출하고 필요한 Tool을 골라 DEX Screener·GoPlus·Etherscan을 조회합니다. 조회 횟수와 데이터 조건을 계산해 제약과 비교하고, 맞지 않으면 사용자가 허용한 대안(예: 10분 간격) 안에서 계획을 다시 세웁니다. 모든 단계와 Tool 호출은 별도의 로깅 Agent가 원본 그대로 기록합니다.

결과는 공개 데이터를 정리한 참고 정보입니다. 투자 조언이나 범죄·사기 판단을 하지 않으며, 확인하지 못한 값은 지어내지 않고 **판정 불가**로 남깁니다.

![관찰 플래너 결과 화면](docs/screenshots/planner-result.jpg)

## 산출물

| # | 산출물 | 위치 |
|---|---|---|
| 1 | 요구사항 정의서 | [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md): 도메인·대표 요청, 기능별 요구사항 표(F3001~F3023), **기획 검증 결과** |
| 2 | Agent 설계 문서 | [docs/AGENT_DESIGN.md](docs/AGENT_DESIGN.md): 실행 단계·단계별 입출력, 재계획 조건, 로깅 Agent·이벤트, Memory · [docs/ADVANCED.md](docs/ADVANCED.md): Planner·Worker 역할과 LLM 호출 조건 |
| 3 | Tool 정의서 | [docs/TOOLS.md](docs/TOOLS.md): Tool별 이름·설명·입력·출력·실패 코드, 등록·확장 방법, 출처·한도·약관 |
| 4 | API 명세서 | [docs/API.md](docs/API.md): 대화·계획·실행 로그 API. 실행 중에는 `/docs`(Swagger) |
| 5 | 검증 결과 | [docs/VERIFICATION.md](docs/VERIFICATION.md): 대표 시나리오 기록·처리 시간·차이와 수정 · [대표 요청 전체 실행 로그(재계획 포함)](docs/validation/live-run.json) · [항목별 실행 결과 화면·로그](docs/validation/self-check/) |
| 6 | 셀프 체크리스트 | [셀프체크리스트_결과.xlsx](docs/validation/self-check/셀프체크리스트_결과.xlsx) · [점검 결과 정리](docs/validation/self-check/SELF_CHECK_RESULT.md): 32개 중 통과 31, 미확인 1 |
| 7 | 구현 소스코드 | `app/`(FastAPI 백엔드), `app/agent/`(Agent), `app/tools/`(Tool), `frontend/`(화면), `tests/`(테스트 167개) |
| 8 | README.md | 이 문서 |

## 실행

Windows PowerShell, Python 3.12 기준입니다. 프론트엔드 빌드는 필요 없습니다.

```powershell
cd C:\AI_Core03\aicorepjt03
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # 아래 절차대로 키 입력
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

| 화면 | 주소 |
|---|---|
| Agent 관찰 플래너·저장한 계획·실행 기록·문서·일정 | http://127.0.0.1:8001/legacy.html |
| 확장 기능: ONCHAIN ANALYST 레이더 | http://127.0.0.1:8001/ |
| API 문서(Swagger) | http://127.0.0.1:8001/docs |

API와 화면을 같은 서버에서 제공합니다(단일 프로세스 기준). 서버를 끄려면 `Ctrl+C`를 누릅니다.

## API 키 발급과 설정

키는 `.env`에만 넣고 서버를 다시 시작합니다. 키는 채팅·브라우저 코드·로그·Git에 넣지 않으며, 서버는 키를 `SecretStr`로 읽고 응답·실행 로그에서 제거합니다.

1. Etherscan 계정의 [API Keys](https://etherscan.io/myapikey)에서 키를 만들어 `ETHERSCAN_API_KEY`에 넣습니다. V2 키를 사용하며 Ethereum(`chainid=1`)을 조회합니다.
2. 과정에서 받은 SSAFY GMS 키를 `LLM_API_KEY`에 넣습니다.
3. GoPlus·DEX Screener는 키가 필요 없습니다.

```dotenv
ETHERSCAN_API_KEY=
LLM_BASE_URL=https://gms.ssafy.io/gmsapi/api.openai.com/v1
LLM_MODEL=gpt-4.1-mini
LLM_API_KEY=
```

선택 키: `COINGECKO_DEMO_API_KEY`(레이더 후보 탐색 안정화), `GRAPH_API_KEY`(레이더의 Uniswap v4 과거 TVL). Agent 과제 기능에는 필요 없습니다. Google 캘린더를 쓰려면 [연결 절차](docs/GOOGLE_CALENDAR_SETUP.md)를 따르며, OAuth 파일은 `data/`에만 두고 Git에 넣지 않습니다.

## 사용한 외부 API의 출처와 이용 조건

| 제공자 | 용도(Tool) | 무료 범위·호출 제한 | 이용 조건 |
|---|---|---|---|
| DEX Screener | 관찰 후보 풀·유동성·거래량 (`find_token_pools`) | 풀 조회 문서상 300회/분. 프로젝트는 0.25초 간격 | [API 이용 조건](https://docs.dexscreener.com/api/api-terms-and-conditions), [규격](https://docs.dexscreener.com/api/reference) |
| GoPlus Security | 상위 보유자 비중·권한 플래그 (`get_token_security`) | 공식 무료 한도 30회/분. 프로젝트는 2.05초 간격 | [무료 이용 안내](https://docs.gopluslabs.io/reference/support), [개인정보 정책](https://app.gopluslabs.io/privacy-policy) |
| Etherscan V2 | 최근 24시간 전송·소스 검증 (`get_token_transfers`, `get_contract_source`) | Ethereum Free 지원, 문서상 3회/초·10만 회/일. 프로젝트는 1초 간격·페이지 상한 | [한도](https://docs.etherscan.io/rate-limits), [API 약관](https://etherscan.io/apiterms) |
| SSAFY GMS `gpt-4.1-mini` | 조건 추출·Tool 선택·문서 근거 설명·이상 원인 분석 | 과제 크레딧·모델 권한 범위. 무제한 무료가 아님 | [모델 가이드](https://gms.ssafy.io/web/public/guide/gpt-4.1-mini) |

확인일·응답 규격·실패 코드는 [Tool 정의서](docs/TOOLS.md)에 있습니다. GoPlus의 별도 일반 이용 약관은 확인하지 못해 공개 한도와 개인정보 정책만 기록했습니다. 유료 API로 자동 전환하지 않으며, 결제·거래·주문 API는 사용하지 않습니다.

## 기능

### 필수 기능 (F3001~F3019)

| 요구사항 | 구현 |
|---|---|
| F3001~F3004 Tool | 외부 API Tool 4개와 공통 응답 `{ok, data}` / `{ok:false, error:{code, message}}`. 잘못된 입력·키 누락·제공자 오류는 예외 대신 실패 응답으로 반환 |
| F3005 요청 분석 | LLM이 기간·주기·허용 대안·조회 상한·관찰 기준을 추출. 말하지 않은 조건은 채우지 않고 되묻기 |
| F3006 계획 | Tool 명세를 LLM에 넘겨 Tool·호출 순서를 선택. 계획 생성에 필수인 조회를 모델이 빠뜨리면 확정 조건으로 보충하고 기록 |
| F3007 실행 | 후보 조회 결과의 토큰 식별자를 후속 Tool 입력으로 전달. Tool 하나가 실패해도 사유를 남기고 진행 |
| F3008 판단 | `floor((종료-시작)/주기)+1`로 조회 횟수를 계산해 상한과 비교, 풀의 필수 데이터 확인. 확인할 수 없는 값은 판정 불가 |
| F3009 재계획 | 허용한 다른 주기나 같은 토큰의 다음 풀로 재계획, 확보한 결과 재사용, 재계획 상한(기본 3회) |
| F3010 Memory | 세션별 조건과 최근 6왕복 보관. 후속 요청은 바뀐 조건만 갱신 |
| F3011 응답 | 관찰 계획 초안, 지표별 기준·근거·출처, 계산 근거, 제외한 후보와 사유, 투자 조언이 아니라는 안내 |
| F3012~F3014 로깅 | 단계 진입·종료, Tool 요청·응답·소요 시간, LLM 판단 이유를 이벤트로 발행. LLM을 쓰지 않는 로깅 Agent가 세션별로 원본 저장. 실행 로그 목록·상세·삭제(수정 API 없음) |
| F3015~F3016 계획 관리 | 계획 저장(시간 겹침 안내)·목록·상세·수정·삭제 |
| F3017~F3019 서비스·화면 | FastAPI와 별도 HTML/JS 화면. 처리 중 상태, 실행 단계·Tool 이력·재계획 지점, Tool 실패·키 누락 안내 |

### 심화 기능 적용 요약 (F3020~F3023)

| 요구사항 | 적용 내용 | 상태 |
|---|---|---|
| F3020 실행 검증 | 반복 호출·과도한 재계획·계획에 없던 Tool을 규칙으로 판정. 근거 이벤트가 없으면 판정 불가. 경고가 난 실행에만 LLM 원인 분석을 판정과 분리해 첨부 | 구현·검증 |
| F3021 Planner·Worker | Planner가 작업 목록과 고정 인자를 Worker에 전달, Worker는 수정 가능한 실패에서만 LLM으로 같은 Tool 재시도, 로깅 Agent의 이상 판정이나 Worker 요청이 오면 Planner가 재계획. 구조 변경 전후 비교에서 정상 경로의 LLM 호출 수는 그대로(2회) | 구현·검증 |
| F3022 RAG | Chroma 문서 검색 Tool, 근거 문서 id·출처를 붙인 답변, 색인이 없으면 `NO_INDEX` | 구현·검증 (2회차 DB 이식은 범위 밖) |
| F3023 캘린더 | 로컬 캘린더 조회, 계획 ID만 받는 등록, 일정 충돌을 제약 판단에 반영. Google 어댑터는 같은 입출력 형식 | 로컬 검증. 실제 Google OAuth 연결은 미확인 |

## 대표 요청으로 써 보기

`/legacy.html`의 **자연어 Agent** 탭에서 순서대로 요청합니다. 예시 주소는 USDC 공개 주소이며 투자 추천이 아닙니다.

| 요청 | 기대 동작 |
|---|---|
| `이더리움 토큰 0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48를 내일 14시부터 16시까지 관찰하는 계획을 만들어줘. 5분 간격을 선호하지만 유동성 조회는 최대 20회로 하고, 부족하면 10분 간격도 허용할게.` | 5분은 25회로 상한 초과 → 10분·13회로 재계획 1회, 조회 결과 재사용 |
| `같은 조건에서 종료 시각만 내일 오후 5시로 바꿔줘.` | 종료 시각만 갱신, 10분·19회 계획 |
| `이 토큰 최근 전송만 확인해줘.` | 필요한 Tool만 선택 |
| `안녕, 사용법 알려줘.` | Tool 호출 없이 응답 |
| `이 토큰 관찰 계획 만들어줘.` | 시각·주기를 지어내지 않고 되묻기 |

**조건 입력** 탭은 LLM 없이 같은 그래프를 실행합니다. 결과에서 **계획 저장** 후 **저장한 계획**에서 수정·삭제·지금 점검·캘린더 등록을, **실행 기록**에서 실행 순서와 재계획 지점을 확인합니다. 3분 시연 순서는 [docs/DEMO.md](docs/DEMO.md)에 있습니다.

## 동작 구조

```mermaid
flowchart LR
    A[analyze<br>조건 추출] --> P[plan<br>Tool 선택]
    A -->|조건 누락·사용법| R[respond]
    P --> E[execute<br>Worker 호출]
    E --> V[verify<br>로깅 규칙 검증]
    V --> J[evaluate<br>제약 비교]
    J -->|허용 대안 있음| RP[replan<br>상한 검사]
    RP --> P
    J -->|충족·대안 없음| R
    E -. 이벤트 .-> L[(로깅 Agent<br>SQLite)]
```

- 백엔드: FastAPI(`app/main.py`), LangGraph 그래프(`app/agent/graph.py`), Planner·Worker(`app/agent/planner.py`, `worker.py`), 실행 검증(`app/agent/audit.py`), 이벤트·로깅 Agent(`app/events.py`), SQLite 저장(`app/storage.py`)
- Tool: 등록·공통 응답(`app/tools/registry.py`), 외부 API(`market.py`, `etherscan.py`), 로컬 서버 API(`knowledge.py`, `calendar.py`)
- 화면: `frontend/legacy.html`·`app.js`(Agent), `frontend/index.html`(레이더)

## 검증 결과

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

- 단위·통합 테스트 **167개 통과**(2026-11-20).
- 실제 DEX Screener·GoPlus·Etherscan과 GMS로 대표 시나리오 5개 유형과 조건 누락을 실행했습니다. 처리 시간은 1.0~15.0초입니다.

| 시나리오 | 결과 | 처리 시간 |
|---|---|---|
| 한 번에 충족 (10분·상한 20) | completed, 재계획 0, 13회 | 10.2초 |
| 재계획 필요 (자연어, 5분 선호·10분 허용) | completed, 재계획 1, 13회 | 15.0초 |
| 상한 도달 (1분 선호·상한 5) | unsatisfied, 재계획 3회 후 사유 응답 | 10.5초 |
| Tool 하나 실패 (GoPlus 장애 주입) | completed, 실패 사유 기록 | 10.6초 |
| Tool 불필요 (사용법) | completed, Tool 0회 | 1.0초 |
| 조건 누락 | needs_input, Tool 0회 | 1.6초 |

- 점검 중 발견한 문제: GMS가 계획 생성에 필수인 전송 조회를 빠뜨리면 실행 전체가 실패했습니다. 필수 조회를 규칙으로 보충하고 그 사실을 로그에 남기도록 고친 뒤, 같은 요청을 8회 실행해 모두 완료했습니다(3회 보충). 원인·수정 내용은 [검증 결과](docs/VERIFICATION.md)에 있습니다.
- 공식 셀프 체크리스트 32개 항목: 통과 31, 미확인 1(F3023 실제 Google 캘린더 연동). [점검 결과](docs/validation/self-check/SELF_CHECK_RESULT.md)

## 보안 점검

- `.env`, Google 캘린더 인증 파일(`credentials.json`, `token.json`, `data/google-client.json`, `data/google-token.json`), 실행 DB(`data/`)는 `.gitignore`로 제외합니다.
- 2026-11-20 확인: Git 추적 파일과 전체 커밋 이력, 제출 압축본 안에 위 파일과 실제 키 값이 없습니다. 증빙 캡처는 모두 앱 화면이며 키·인증 정보가 보이지 않습니다. 잘못된 키로 오류를 일으켜도 화면과 API 응답에는 일반화된 안내만 나오고 키·원문 오류·요청 URL은 나오지 않습니다. 근거: [보안 점검 기록](docs/validation/self-check/25-secrets-and-error-exposure.json)

## 제출

| 제출처 | 파일 |
|---|---|
| 개인 GitLab 프로젝트 | [AI 코어프로젝트3_ONCHAIN ANALYST_광주_4반_이원희.zip](<AI 코어프로젝트3_ONCHAIN ANALYST_광주_4반_이원희.zip>): 산출물 8종과 증빙을 포함한 제출 압축본 |

제공받은 최종 체크리스트를 내용 변경 없이 포함했습니다(통과 31, 미확인 1). 압축본에는 `.env`, 캘린더 인증 파일, 실행 DB, 가상환경과 임시 파일을 넣지 않습니다. [제출 기록·체크리스트 원본 해시·재압축 방법](docs/SUBMISSION.md). 압축본은 자기 자신이나 이전 압축본을 포함하지 않습니다.

## 확장 기능: ONCHAIN ANALYST 레이더

과제 Agent와 별도로, 메인 화면(`/`)에서 **자동 탐색 시작** 한 번으로 CEX 상장 후보를 찾고 현물·선물·Ethereum/BSC 온체인 근거가 겹치는 흐름을 관찰하는 레이더를 제공합니다. 기본 후보는 시총 USD 1M 이상·24h 거래량 $100K 이상·ETH/BSC 주소 매핑·CEX 활성 현물이 확인된 자산이며, 시총 순 최대 3,000개에서 최대 30개를 골라 6개씩 순환합니다. 기본 탐지·가설 재생은 LLM을 쓰지 않습니다.

- 활성 CEX 현물 1시간 캔들, 실제 거래량 VWAP, Bybit 선물 OI·펀딩·청산
- ETH/BSC 전송 로그 분할·재개·중복 제거, 보유 집중, owner·프록시·멀티시그·타임락 읽기 범위
- 동일 풀 유동성 이력, 선택적 Graph 과거 TVL, Uniswap v4 Swap·하락/반등
- 수치 가설·버전 보존, 미래 자료를 쓰지 않는 시간순 재생

과거 사례 비교: 실제 공개 CEX 자료 28개 자산·105,730시간에서 급등 후 급락 사건 37건과 비교 구간 293개를 확보했습니다. 최근 30일 자산 분리·시간순 평가에서 사건 4/14건 탐지, 비교 구간 오탐 3/50개(6%)입니다. 반복 개발 검증이며 범죄 확률·수익률이 아닙니다.

`관찰 필요`는 조건 일치이며 범죄 증거가 아닙니다. `정상`은 확보한 관찰 범위에서 기준에 해당하지 않는다는 뜻이며 안전 인증이 아닙니다. CoinGecko 로컬 월 8,000회·Graph 80,000회·RPC 체인별 일일 예산을 적용합니다. 자세한 내용: [레이더 설계·운영 기준](docs/DETECTOR.md) · [사례·유사도·실제 평가](docs/PATTERNS.md) · [레이더 검증](docs/DETECTOR_VERIFICATION.md) · [이전 기능 설명](LEGACY_README.md)

## 한계

- F3023은 로컬 캘린더로 검증했고, 실제 Google 계정 연동은 하지 않았습니다. F3022의 2회차 Vector DB 이식도 하지 않았습니다.
- 관찰 기준을 정하지 않은 지표, 비교할 과거 스냅샷이 없는 지표, 실권한 전체를 확인하지 못한 권한 집중은 판정 불가입니다.
- 클라우드 배포는 하지 않았으며, 로컬 단일 서버 실행을 기준으로 합니다.

Data provided by DEX Screener · GoPlus · Etherscan · [CoinGecko](https://www.coingecko.com/) · Bybit · 공개 CEX API · PublicNode · The Graph
