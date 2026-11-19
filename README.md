# CHAINNOTE - 이더리움 토큰 관찰 플래너

공개 온체인 데이터로 **관찰 계획을 만들고 실행 근거를 남기는** Agent 기반 도메인 플래너입니다. 사용자 지정 토큰·시간·점검 주기·조회 상한을 분석하고, 세 제공자의 데이터로 관찰 가능한 풀을 확인합니다. 제약을 충족하지 못하면 사용자가 허용한 대안 안에서 재계획합니다.

투자 권유, 매수·매도 추천, 범죄·사기 판단을 하지 않습니다. 필수 데이터나 관찰 기준이 없으면 토큰 상태는 **판정 불가**입니다. 관찰 계획의 조건 충족 여부와 토큰의 관찰 상태는 별개입니다.

![관찰 계획 및 결과](docs/screenshots/planner-result.jpg)

## 실행

Python 3.12 이상, Windows PowerShell 기준입니다. 별도 프론트 빌드나 Node 패키지 설치가 필요 없습니다.

```powershell
cd C:\AI_Core03\aicorepjt03
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`의 `ETHERSCAN_API_KEY`와 `LLM_API_KEY`에 본인 키를 입력합니다. GMS 키는 개인 OpenAI 키와 다릅니다.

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

1. 화면의 **Agent 설정됨 · 연결 확인**으로 GMS 연결과 Tool 선택을 확인합니다. 이 확인은 LLM 1회를 호출하며 외부 데이터 도구를 실행하지 않습니다.
2. **예시 조건 넣기**를 누릅니다. 예시 토큰 주소는 조회 형식을 보여주기 위한 것이며 투자 추천이 아닙니다.
3. **자연어 Agent** 탭에서 예시 문장을 실행합니다. 분석과 Tool 선택에 LLM을 사용합니다.
4. 2시간 동안 5분 간격은 25회이므로 20회 상한을 넘습니다. 허용한 10분 간격으로 재계획하면 13회입니다. 이미 확보한 API 결과는 재사용합니다.
5. 결과의 **계획 저장**을 누르고, 저장한 계획 화면에서 수정하거나 **지금 점검**을 실행합니다.
6. 실행 기록에서 세션별 로그, LLM 판단의 업무상 이유, Tool 호출·소요 시간·재계획 지점을 확인합니다.

**조건 입력**은 LLM 없이 같은 데이터 도구와 조건 계산을 실행하는 별도 모드입니다. LLM 연결 실패를 숨기기 위한 자동 대체 모드가 아닙니다. 자연어 요청에서 LLM 설정이 없으면 `LLM_NOT_CONFIGURED`로 명시합니다.

## 구현 범위

- LangGraph: 요청 분석 → 작업 계획 → 실행 → 조건 판단 → 재계획/응답
- 외부 Tool 4개 / 데이터 제공자 3종: 풀 후보, 보유자·권한 상세, 전송 내역, 소스 검증
- 사용자 고정 주소·24시간 전송 조회를 검증하며 모델이 임의 변경하면 실행하지 않음
- 허용 주기·동일 토큰의 다른 풀 안에서 최대 3회 재계획, 동일 입력 결과 재사용
- 대화별 조건·최근 요약 기억, 후속 요청의 명시적 변경분만 갱신
- 독립 이벤트 버스와 비LLM 로깅 Agent, 세션별 실행 로그 조회·삭제, 수정 API 없음
- 날짜·시각이 있는 관찰 계획 CRUD, 중복 시간대는 저장 후 안내
- 현재 풀 스냅샷을 SQLite에 저장하고 동일 풀의 비교 시점 데이터가 있을 때만 감소율 계산
- 반응형 화면: 조건/자연어 입력, 관찰 결과, 계획 관리, 실행 로그

관찰 계획은 **수동 점검용**입니다. 계획 저장과 캘린더 등록은 별도 동작이며 자동 감시·알림을 시작하지 않습니다.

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

## 데이터 해석

| 지표 | 값과 한계 |
|---|---|
| 상위 주소 집중도 | GoPlus 상위 10개 주소의 `share` 합계 × 100. LP·소각·거래소를 임의 제외하지 않음. 주소 수와 운영 주체 수는 다름 |
| 최근 24시간 대량 전송 | 원본 정수 수량을 정확히 합산. 사용자 기준 미지정은 판정 불가. 페이지 상한에 도달하면 관찰된 수·합계는 하한 |
| 거래량·유동성 감소 | 동일 토큰·풀의 과거 값만 사용. 목표 비교 시점보다 이전 자료 중 오차가 요청 기간의 5%·최대 1시간 이내일 때 계산하며 실제 간격도 표시. 첫 조회와 과거 값 0은 판정 불가 |
| 컨트랙트 권한 | 소스·프록시·GoPlus 기능 플래그를 사실 범위 안에서 표시. 역할 보유자·멀티시그·구현체 전체 권한을 검증하지 않아 집중 여부는 판정 불가 |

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

72개 자동 테스트가 통과했습니다. API와 LLM은 모의 응답을 사용하며 Chroma 색인·검색은 실제 로컬 엔진도 검증합니다. 필수 기능 45개는 새 `.venv` 설치 환경에서 먼저 통과했습니다. 실제 통합 검증은 별도 명령이며 API 호출·GMS 크레딧이 사용됩니다.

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
