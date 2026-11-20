> 기존 ONCHAIN ANALYST/Agent 기능 설명의 2026-11-19 기록입니다. 현재 메인 서비스는 README.md를 따릅니다.

> **v2 작업 저장(2026-11-19):** 메인 화면을 ONCHAIN ANALYST로 개편 중입니다. 아래 설명은 기존 ONCHAIN ANALYST 기능 기준이며, 기존 화면은 `/legacy.html`에 보존했습니다. 현재 구현·실제 검증 결과·남은 작업은 [작업 저장 기록](docs/DETECTOR_CHECKPOINT.md)을 확인하세요. 최종 검증 전입니다.

# ONCHAIN ANALYST - 이더리움 토큰 흐름 모니터링

공개 데이터에서 **후보를 찾아 주기적으로 수집하고, 과거 사례와 공통된 이벤트 순서를 근거 거래와 함께 보여주는** 서비스입니다. 메인 화면의 **후보 자동 탐색 시작**을 누르면 주소 입력 없이 최신·수정 공개 프로필의 Ethereum 후보를 관찰합니다. 특정 토큰을 직접 등록할 때는 주소 하나만 입력합니다. 주기·기준·비교 구간은 기본값을 자동 적용합니다.

주요 기능은 15분 자동 수집, 동일 풀의 1시간·24시간 이력 비교, 블록 범위별 전송 백필·재개, 표준 권한 읽기, 주소 간 흐름 시각화입니다. 실제 PAID 사건 거래 영수증 5개를 확보해 공통 순서를 재현했습니다. SafeMoon 자료는 법무부 발표에 기술된 일부 구조만 참조하며 원본 전체 그래프는 확보하지 못했습니다. [구현 범위·운영 기준·한계](docs/MONITORING.md)를 확인하세요.

기존 Agent 플래너·계획 관리·실행 로그는 별도 메뉴에서 계속 사용할 수 있습니다. 자연어 제약 분석과 허용 대안 안의 재계획은 과제용 Agent 기능으로 유지합니다.

투자 권유, 매수·매도 추천, 범죄·사기 판단을 하지 않습니다. 필수 데이터나 관찰 기준이 없으면 토큰 상태는 **판정 불가**입니다. 관찰 계획의 조건 충족 여부와 토큰의 관찰 상태는 별개입니다.

![자동 모니터링 화면](docs/screenshots/monitoring-overview.jpg)

## 실행

Python 3.12 이상, Windows PowerShell 기준입니다. 별도 프론트 빌드나 Node 패키지 설치가 필요 없습니다.

```powershell
cd C:\AI_Core03\aicorepjt03
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`의 `ETHERSCAN_API_KEY`에 본인 키를 입력합니다. 자동 모니터링은 LLM을 호출하지 않습니다. 자연어 Agent 플래너를 사용할 때는 `LLM_API_KEY`도 입력합니다. GMS 키는 개인 OpenAI 키와 다릅니다. 공개 RPC·GoPlus·DEX Screener용 새 키는 필요 없습니다.

```dotenv
LLM_BASE_URL=https://gms.ssafy.io/gmsapi/api.openai.com/v1
LLM_MODEL=gpt-4.1-mini
LLM_API_KEY=
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 화면: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
- API 문서: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 상태: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

프론트엔드는 `frontend/`, 백엔드는 `app/`에 분리되어 HTTP API로 통신합니다. 프론트를 별도 프로세스로 실행할 수도 있습니다.

```powershell
python -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

이 경우 [http://127.0.0.1:5173](http://127.0.0.1:5173)을 사용하며 API는 8000번 서버에 연결합니다. 두 localhost origin만 CORS 허용 대상입니다.

## 시연 순서

메인 모니터링은 **후보 자동 탐색 시작 → 자동 후보 등록 → 수집률·지표·원본 거래·사례 흐름 확인** 순서입니다. 또는 주소 하나로 직접 등록할 수 있습니다. 브라우저를 닫아도 서버 프로세스가 살아 있으면 수집하며, 서버·PC가 꺼진 동안의 DEX 유동성 과거 값은 복구할 수 없습니다. 첫 기록에는 1시간·24시간 비교 이력이 없어 판정 불가입니다. 불완전한 전송 범위는 30초 휴지 후 자동으로 이어받습니다. 수집 중단·예산 초과·제공자 실패는 표시합니다.

아래는 기존 Agent 플래너 시연 순서입니다.

1. 화면의 **Agent 설정됨 · 연결 확인**으로 GMS 연결과 Tool 선택을 확인합니다. 이 확인은 LLM 1회를 호출하며 외부 데이터 도구를 실행하지 않습니다.
2. **예시 조건 넣기**를 누릅니다. 예시 토큰 주소는 조회 형식을 보여주기 위한 것이며 투자 추천이 아닙니다.
3. **자연어 Agent** 탭에서 예시 문장을 실행합니다. 분석과 Tool 선택에 LLM을 사용합니다.
4. 2시간 동안 5분 간격은 25회이므로 20회 상한을 넘습니다. 허용한 10분 간격으로 재계획하면 13회입니다. 이미 확보한 API 결과는 재사용합니다.
5. 결과의 **계획 저장**을 누르고, 저장한 계획 화면에서 수정하거나 **지금 점검**을 실행합니다.
6. 실행 기록에서 세션별 로그, LLM 판단의 업무상 이유, Tool 호출·소요 시간·재계획 지점을 확인합니다.

**조건 입력**은 LLM 없이 같은 데이터 도구와 조건 계산을 실행하는 별도 모드입니다. LLM 연결 실패를 숨기기 위한 자동 대체 모드가 아닙니다. 자연어 요청에서 LLM 설정이 없으면 `LLM_NOT_CONFIGURED`로 명시합니다.

## Agent 플래너 구현 범위

- LangGraph: 요청 분석 → 작업 계획 → 실행 → 조건 판단 → 재계획/응답
- 외부 Tool 4개 / 데이터 제공자 3종: 풀 후보, 보유자·권한 상세, 전송 내역, 소스 검증
- 사용자 고정 주소·24시간 전송 조회를 검증하며 모델이 임의 변경하면 실행하지 않음
- 허용 주기·동일 토큰의 다른 풀 안에서 최대 3회 재계획, 동일 입력 결과 재사용
- 대화별 조건·최근 요약 기억, 후속 요청의 명시적 변경분만 갱신
- 독립 이벤트 버스와 비LLM 로깅 Agent, 세션별 실행 로그 조회·삭제, 수정 API 없음
- 날짜·시각이 있는 관찰 계획 CRUD, 중복 시간대는 저장 후 안내
- 현재 풀 스냅샷을 SQLite에 저장하고 동일 풀의 비교 시점 데이터가 있을 때만 감소율 계산
- 반응형 화면: 조건/자연어 입력, 관찰 결과, 계획 관리, 실행 로그

플래너 메뉴의 관찰 계획은 **수동 점검용**입니다. 메인 **토큰 모니터링**의 주기 수집과 별개이며, 계획 저장·캘린더 등록만으로 자동 모니터에 추가하지 않습니다.

## 심화 기능과 실제 검증 상태

| 항목 | 구현·검증 |
|---|---|
| F3020 로그 이상 평가 | 반복 입력·과다 재계획·계획 외 호출·고정 인자 변경을 규칙으로 판정. 이상 실행에만 GMS 원인 진단, 정상은 추가 LLM 0회 |
| F3021 Planner·Worker | 타입이 있는 작업 목록·고정 인자·수행 결과·계획 변경 요청. 정상 Worker LLM 0회, 복구 가능한 실패만 제한적으로 판단. 로깅 검증을 Planner에 전달 |
| F3022 RAG | Chroma 검색·문서 출처·색인 없음 처리·실제 GMS 근거 답변 확인. **2회차 기존 DB 경로가 없어 이식 검증은 대기** |
| F3023 캘린더 | 로컬/Google 동일 규격, 저장된 계획 ID만으로 등록, 기존 일정 제약 반영. 로컬 실제 검증·Google 모의 어댑터 검증 완료. **실제 Google OAuth 연결은 대기** |

기본 공개 참고 문서 색인:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/index_knowledge.py
```

이 색인은 프로젝트가 작성한 참고 문서를 사용하며 2회차 DB를 재사용했다고 주장하지 않습니다. 기본 임베딩은 로컬 문자 n-gram 해시 벡터로, 모델 다운로드·외부 임베딩 비용이 없습니다. 기존 DB는 같은 임베딩 모델로 검색해야 합니다. [심화 설계·검증·구조 비교](docs/ADVANCED.md), [Google 연결 준비](docs/GOOGLE_CALENDAR_SETUP.md)를 참고하세요.

## CEX 주간 표본 테스트

시총 100만 USD 이상·최근 7일 +100% 상승군/-50% 하락군·CEX 현물 거래 가능·Ethereum 주소 조건으로 CZR/JCT/KYO를 실제 수집했습니다. [선정 근거와 결과](docs/WEEKLY_MOVERS_TEST.md). 테스트에서 발견한 풀 ID 누락과 보유 잔액·공급량 불일치 처리를 수정했습니다. 운영 후보 자동 탐색의 정책은 별도로 유지합니다.

## 데이터 해석

| 지표 | 값과 한계 |
|---|---|
| 상위 주소 집중도 | GoPlus 상위 10개 주소의 `share` 합계 × 100. LP·소각·거래소를 임의 제외하지 않음. 주소 수와 운영 주체 수는 다름 |
| 최근 24시간 대량 전송 | 자동 모니터는 기준 발행량의 1% 이상을 기본 관찰값으로 적용. RPC의 실제 logIndex로 여러 이벤트를 구분하고 블록 분할·재개. 미완료이면 건수·규모는 하한이고 판정 불가. 기존 플래너는 사용자 조건·Etherscan 페이지 조회를 유지 |
| 거래량·유동성 감소 | 자동 모니터는 같은 풀의 실제 저장 값으로 1시간·24시간 비교. 기준 시점 이전 최대 5분 오차, 실제 간격 표시. 첫 조회·기준 값 0·다른 풀은 판정 불가. 기존 플래너의 요청별 허용 오차 정책과 구분 |
| 컨트랙트 권한 | 확정 블록에서 owner(), ERC-1967 세 슬롯, 관리 주소 코드와 표준 변경 이벤트 확인. 0 슬롯을 권한 없음으로 간주하지 않음. 역할·멀티시그·타임락·비표준 프록시 전체는 미검증으로 판정 불가 |

`정상`은 관찰 범위의 기준 미해당을 뜻하며 안전을 보장하지 않습니다. 필수 지표 중 하나라도 판정 불가면 전체 상태도 판정 불가입니다. 따라서 현 범위에서는 권한 전체 검증이 없어 전체 토큰 상태가 판정 불가일 수 있습니다.

출처별 인덱싱 시점은 다릅니다. 토큰 전송량을 DEX 거래량으로 대체하지 않으며, 달러 표시 유동성 감소를 실제 자금 인출로 단정하지 않습니다. 관찰 풀은 DEX Screener가 반환한 Ethereum EVM 주소 형식의 풀 후보에 한정됩니다.

## 설정과 비용

| 변수 | 기본값/설명 |
|---|---|
| `ETHERSCAN_API_KEY` | Etherscan V2 키, 서버에서만 사용 |
| `ETHERSCAN_TIMEOUT_SECONDS` | 10초, 최대 30초 |
| `ETHERSCAN_PAGE_SIZE` | 1000, 최대 1000 |
| `ETHERSCAN_MAX_PAGES` | 5, 최대 10 |
| `ETHERSCAN_REQUEST_INTERVAL_SECONDS` | 1초, 단일 프로세스 내 공유 |
| `LLM_BASE_URL` | GMS 공식 OpenAI 호환 주소 |
| `LLM_MODEL` | GMS `gpt-4.1-mini` |
| `LLM_API_KEY` | 과제용 GMS 키 |
| `LLM_TIMEOUT_SECONDS` | 30초, 최대 90초 |
| `MAX_REPLANS` | 3회, 최대 5회 |

기존 `.env`의 `BSCSCAN_TIMEOUT_SECONDS`, `BSCSCAN_PAGE_SIZE`, `BSCSCAN_MAX_PAGES`, `BSCSCAN_REQUEST_INTERVAL_SECONDS`도 새 `ETHERSCAN_*` 호출 설정이 없으면 읽습니다. API 키는 `ETHERSCAN_API_KEY`를 사용합니다. 네트워크는 Ethereum(`chainid=1`)입니다. GMS 설정은 요청마다 읽으며 키·접속 주소를 반환하거나 로그에 기록하지 않습니다(모델명은 설정 확인용 상태 응답에만 표시).

데이터 API는 확인한 무료 한도 안에서 사용합니다. **LLM은 GMS의 과제 크레딧을 소비하므로 무제한 무료를 뜻하지 않습니다.** 자연어 계획의 정상 경로는 분석 1회 + Tool 선택 1회이며 Worker·로깅 진단은 0회입니다. 복구 가능한 실패, Worker 요청을 반영하는 새 도구 계획, 이상 원인 진단, 문서 설명에는 추가 호출이 생길 수 있습니다. 구조화 모드는 모든 역할에서 LLM을 호출하지 않습니다.

## 테스트 및 검증

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

105개 자동 테스트가 통과했습니다. API와 LLM은 모의 응답을 사용하며 Chroma 색인·검색은 실제 로컬 엔진도 검증합니다. 필수 기능 45개는 새 `.venv` 설치 환경에서 먼저 통과했습니다. 실제 통합 검증은 별도 명령이며 API 호출·GMS 크레딧이 사용됩니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/verify_live.py --agent
```

실제 GMS와 세 데이터 API를 사용한 확장 구조 검증에서 재계획 1회, 13회 관찰 계획, LLM 2회, 실행 이벤트 45개를 확인했습니다. [검증 기록](docs/VERIFICATION.md)과 [실행 로그 샘플](docs/validation/live-run.json)에 근거를 남겼습니다. 이 샘플의 전송은 페이지 제한으로 불완전하며 전체 토큰 상태는 판정 불가입니다. 실제 문서 RAG는 LLM 3회·출처 1개·Worker/로깅 추가 호출 0회였습니다.

## 제출 문서

- [요구사항 정의서 및 대응표](docs/REQUIREMENTS.md)
- [Agent 설계](docs/AGENT_DESIGN.md)
- [Tool 정의서·데이터 출처·이용 조건](docs/TOOLS.md)
- [백엔드 API 명세](docs/API.md), [요청 예시](requests.http)
- [검증 결과·셀프 점검](docs/VERIFICATION.md)
- [강사 보고 문구·3분 시연 순서](docs/DEMO.md)
- [명세 원문 대조표·남은 확인](docs/SELF_CHECKLIST.md)
- [스크린샷](docs/screenshots/), [실행 로그 샘플](docs/validation/live-run.json)

## 구조

```text
app/
  main.py                 # FastAPI 및 화면 제공
  config.py               # .env 설정, SecretStr
  domain.py               # 요청·관찰 조건·저장 계획
  schemas.py              # 공통 응답·온체인 데이터
  agent/graph.py          # LangGraph 실행 루프
  agent/llm.py            # GMS/OpenAI 호환 LLM, 요청 분석·Tool 선택
  tools/registry.py       # 도구 스키마 등록·검증
  tools/etherscan.py      # Ethereum 전송·소스
  tools/market.py         # GoPlus·DEX Screener
  events.py               # 이벤트 버스·독립 로깅 Agent
  storage.py              # SQLite 계획·대화·로그·스냅샷
  reporting.py            # 네 지표의 근거·한계 조합
frontend/                 # HTML/CSS/JS, 서버 API로만 데이터 조회
tests/                    # 제공자 오류·조건·Agent·저장·API 테스트
scripts/verify_live.py     # 선택적 실서버 통합 검증
docs/                     # 제출 문서·증거
data/                     # 로컬 실행 데이터, Git 제외
```

`.env`와 `data/`는 Git에서 제외합니다. 기존 키와 실행 데이터는 저장소에 포함하지 않습니다. 클라우드 게시나 배포는 하지 않았으며 로컬 검증을 위한 프로젝트입니다.

Powered by Etherscan.io APIs · GoPlus · DEX Screener
