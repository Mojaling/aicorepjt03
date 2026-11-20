# CRIME COIN DETECTOR

**입력 없이 CEX 상장 후보를 찾고, 현물·선물·Ethereum/BSC 온체인 근거가 겹치는 흐름을 관찰하는 서비스**입니다. 특정 토큰을 범죄·사기로 단정하거나 매수·매도를 추천하지 않습니다. 자료가 없는 항목은 확인 불가로 남기며, 현재 확인한 신호와 자료 충족도를 구분합니다.

메인 화면의 **자동 탐색 시작** 한 번으로 시작합니다. 기본 후보는 시총 USD 1M 이상·24h 거래량 $100K 이상·ETH/BSC 주소 매핑·CEX 활성 현물이 확인된 자산입니다. 시총 순 최대 3,000개에서 최대 30개를 선정하고 6개씩 순환합니다. 주간 +100%·−50%는 선택 필터입니다. 이미 급등한 코인만 기다리지 않습니다.

![사례와 검증](docs/screenshots/pattern-evaluation.jpg)

## 실행

Python 3.12, Windows PowerShell 기준입니다. 프론트 빌드는 필요 없습니다.

```powershell
cd C:\AI_Core03\aicorepjt03
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

- [메인 레이더](http://127.0.0.1:8001/)
- [기존 Agent 플래너·계획·실행 로그](http://127.0.0.1:8001/legacy.html)
- [Swagger 명세](http://127.0.0.1:8001/docs)

단일 서버 프로세스/worker 기준입니다. API와 프론트를 동일 origin으로 제공합니다. 별도 정적 서버로 레이더만 열면 같은 origin의 API가 없으므로 동작하지 않습니다. 브라우저를 닫아도 서버가 켜져 있으면 수집하며, PC·서버 종료 중에는 수집하지 않습니다.

## 키와 무료 데이터 범위

`.env`에서 설정하고 서버를 다시 시작합니다. 키는 채팅·브라우저 코드·로그·Git에 넣지 않습니다.

| 변수 | 용도 |
|---|---|
| `COINGECKO_DEMO_API_KEY` | 무료 Demo 키. 후보 탐색 안정화. 키 없이도 보수적인 호출 간격과 재시도 지원 |
| `GRAPH_API_KEY` | 선택. Ethereum Uniswap v4의 실제 과거 TVL 조회. 로컬 월 예산 80,000회 |
| `GRAPH_V4_SUBGRAPH_ID` | 검증한 공개 Ethereum 배포 기본값 제공. 인덱서 오류·지연·체인 해시를 검사 |
| `GRAPH_BSC_V4_SUBGRAPH_ID` | 선택. 검증된 기본 BSC 과거 배포는 없음. BSC 자체 수집·저장 비교는 동작 |
| `ETHEREUM_RPC_URL`, `BSC_RPC_URL` | 기본 PublicNode. 온체인 읽기 전용 |
| `ETHERSCAN_API_KEY` | 기존 Agent 전송·소스 도구용. 새 BSC RPC 수집에 유료 BscScan은 필요 없음 |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | 자연어 가설 초안과 기존 Agent. GMS 과제 크레딧 사용 |

```dotenv
LLM_BASE_URL=https://gms.ssafy.io/gmsapi/api.openai.com/v1
LLM_MODEL=gpt-4.1-mini
LLM_API_KEY=
```

기본 탐지·가설 재생은 LLM 0회입니다. GMS는 무제한 무료 서비스라는 뜻이 아닙니다. CoinGecko 로컬 월 8,000회·Graph 80,000회·RPC 체인별 일일 예산을 적용하며, 제공자의 계정 한도와 외부 사용량은 별도입니다. 결제·거래·주문 API는 사용하지 않습니다. [공식 무료 플랜과 상세 출처](docs/DETECTOR.md).

### Agent 과제용 외부 API·키 발급·이용 조건

| 제공자 | 키 | 발급·설정 | 무료 범위·호출 제한 | 이용 조건 |
|---|---|---|---|---|
| Etherscan V2 | `ETHERSCAN_API_KEY` | etherscan.io 계정의 [API Keys](https://etherscan.io/myapikey)에서 만든 키를 `.env`에 입력 | Ethereum Free 지원, 문서상 3회/초·10만 회/일. 프로젝트는 요청 1초 간격·페이지 상한 | [한도](https://docs.etherscan.io/rate-limits), [API 약관](https://etherscan.io/apiterms) |
| GoPlus Security | 필요 없음 | 공개 API | 공식 무료 한도 30회/분. 프로젝트는 2.05초 간격 | [무료 이용 안내](https://docs.gopluslabs.io/reference/support), [개인정보 정책](https://app.gopluslabs.io/privacy-policy) |
| DEX Screener | 필요 없음 | 공개 API | 풀 조회 문서상 300회/분. 프로젝트는 0.25초 간격 | [API 이용 조건](https://docs.dexscreener.com/api/api-terms-and-conditions) |
| SSAFY GMS `gpt-4.1-mini` | `LLM_API_KEY` | 과정에서 받은 GMS 키를 `.env`에 입력. `LLM_BASE_URL`·`LLM_MODEL`은 위 예시 | 과제 크레딧·모델 권한 범위. 무제한 무료가 아님 | [모델 가이드](https://gms.ssafy.io/web/public/guide/gpt-4.1-mini) |

확인일·규격·실패 코드는 [Tool 정의서](docs/TOOLS.md)에 있습니다. GoPlus의 별도 일반 이용 약관은 확인하지 못해 공개 한도와 개인정보 정책만 기록했습니다.

## 과거 사례 비교와 실제 평가

실제 공개 CEX 자료 28개 자산·105,730시간에서 급등 후 급락 사건 37건과 비교 구간 293개를 확보했습니다. 가격·거래량·VWAP, 확보되는 경우 OI·펀딩의 12시간 진행 구간을 비교합니다. 출처·페어·시각·데이터 해시와 원본 자료를 동봉했습니다.

최근 30일 자산 분리·시간순 평가: 사건 **4/14건 탐지**, 미탐 10건, 비교 구간 오탐 **3/50개(6%)**, 탐지 사건의 관측 고점 전 중앙값 12h입니다. 반복 개발 검증이며 독립 최종 성능·범죄 확률·실시간 수익률이 아닙니다. 아직 미탐이 많습니다. [사례·알고리즘·분모와 한계](docs/PATTERNS.md).

## 주요 기능

- 활성 CEX 현물 1시간 완료 캔들, 실제 거래량 VWAP, 종가 기반 TWAP 근사, 거래소 티커 거래량 스냅샷
- Bybit 동일 선물의 OI·펀딩, 연결 이후 청산과 연속 연결 범위
- ETH/BSC 전송 로그 분할·재개·중복 제거·수집률, 보유 집중·공급량 충돌 확인
- owner/EIP-1967·멀티시그 임계값·타임락 지연의 구체적인 읽기 범위
- 동일 풀 저장 유동성 이력 및 선택 Graph 과거 TVL. 현재 검증한 Ethereum 과거 배포는 일별 스냅샷 간격으로 관찰되어 실제 22~26시간 간격을 표시해 비교
- Uniswap v4 PoolKey·확정 Swap·하락/반등·관련 거래 발신주소, 출처 있는 사건의 일부 이벤트 순서 비교
- 수치 가설 기본 4개, GMS 초안 검토, 가설 버전 보존, 미래 자료를 입력에 쓰지 않는 시간순 재생·저장 이력
- 현물/온체인 독립 작업, SQLite 저장, 390px 모바일 화면

`관찰 필요`는 조건 일치이며 범죄 증거가 아닙니다. `정상`은 확보한 관찰 범위의 기준 미해당이며 안전 인증이 아닙니다. 핵심 자료·시각이 부족하면 `판정 불가`입니다. LP·브리지·거래소 주소 집중, USD 가격 변동 등 다른 설명을 함께 표시합니다. [지표·상태·누락·운영 계약](docs/DETECTOR.md).

## Agent 과제 기능 (필수·심화)

[기존 Agent 플래너·계획·실행 로그 화면](http://127.0.0.1:8001/legacy.html)에서 사용합니다.

| 구분 | 기능 | 상태 |
|---|---|---|
| 필수 F3001~F3004 | 외부 API Tool 4개(DEX Screener 풀 후보, GoPlus 보유자·권한, Etherscan 전송·소스 검증)와 공통 성공·실패 응답 | 구현·검증 |
| 필수 F3005~F3011 | LLM 조건 추출, Tool 선택·호출 순서 계획(필수 조회 누락 시 규칙 보충), 결과 전달, 조회 횟수 계산·제약 비교, 허용 대안 재계획·상한, 대화 Memory, 근거·제외 사유 응답 | 구현·검증 |
| 필수 F3012~F3014 | 단계·Tool 이벤트 발행, LLM을 쓰지 않는 로깅 Agent, 실행 로그 목록·상세·삭제(수정 API 없음) | 구현·검증 |
| 필수 F3015~F3019 | 계획 저장·겹침 안내·수정·삭제, FastAPI와 별도 프론트, 실행 과정·재계획·실패 안내 화면 | 구현·검증 |
| 심화 F3020 | 실행 로그 규칙 검증(반복 호출·과도한 재계획·계획 외 Tool), 경고에만 LLM 원인 분석 | 구현·검증 |
| 심화 F3021 | Planner·Worker·로깅 Agent 분리, Worker 제한 복구, 구조 변경 전후 비교 | 구현·검증 |
| 심화 F3022 | Chroma 문서 검색 Tool, 근거·출처 답변, 색인 없음(`NO_INDEX`) | 구현·검증. 2회차 DB 이식은 범위 밖 |
| 심화 F3023 | 로컬 캘린더 조회·계획 ID 등록·일정 충돌 반영, Google 어댑터 | 로컬 검증. 실제 Google OAuth 연결은 미확인 |

공식 셀프 체크리스트 결과: [점검 결과](docs/validation/self-check/SELF_CHECK_RESULT.md) · [체크리스트 파일](docs/validation/self-check/셀프체크리스트_결과.xlsx).

## 시연 순서

1. 메인에서 **자동 탐색 시작**. 주소·지표 수치 입력 없이 최대 30개 후보의 순환 수집 상태 확인. **사례·검증**에서 사건·비교 구간과 미탐·오탐 확인.
2. 행 선택 후 **현물·레버리지 / 온체인·DEX / 가설·타임라인**의 값·기준·출처·공백 확인.
3. **가설 워크벤치**에서 자산과 가설을 선택해 **과거 구간 재생**. 최초 일치와 이후 4h 가격 변화를 별도 기록.
4. **가설 수정** 후 저장하면 버전 증가. **저장한 재생 이력 → 기록 열기**는 당시 버전을 유지.
5. 자연어 Agent·허용 대안 재계획·계획 CRUD·실행 로그는 **Agent 도구 · 기존 관찰 계획**에서 시연.

## 검증

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
node --check frontend/radar.js
node --check frontend/patterns.js
```

167개 테스트 통과(2026-11-20). 기존 필수 Agent·계획·로그 테스트를 유지하고, 미래 자료 차단·결측 분리·독립 수집·스트림 공백·PoolKey·TVL 체인 해시·버전 불변성을 추가 검증했습니다. 실제 제공자 검증과 모의 테스트는 [검증 기록](docs/DETECTOR_VERIFICATION.md)에서 구분합니다.

실제 API 검증(네트워크 호출, 자동 수집기와 단독 실행):

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/verify_detector_live.py
.\.venv\Scripts\python.exe -X utf8 scripts/verify_history_live.py
```

## 제출 문서·남은 범위

[요구사항 대응표](docs/REQUIREMENTS.md), [자체 점검표](docs/SELF_CHECKLIST.md), [기존 Agent 설계](docs/AGENT_DESIGN.md), [레이더 설계·운영 기준](docs/DETECTOR.md), [사례·유사도·실제 평가](docs/PATTERNS.md), [API 명세](docs/API.md), [Tool 정의서·외부 API 이용 조건](docs/TOOLS.md), [심화 설계](docs/ADVANCED.md), [Agent 검증 결과](docs/VERIFICATION.md), [공식 셀프 체크리스트 결과](docs/validation/self-check/SELF_CHECK_RESULT.md), [이전 기능 설명](LEGACY_README.md).

필수 Agent 기능은 유지했습니다. 공식 셀프 체크리스트 32개 항목은 통과 31·미확인 1입니다. 미확인은 F3023의 실제 Google 캘린더 연동입니다. 사용자가 범위에서 제외한 실제 Google OAuth·2회차 DB 이식은 진행하지 않았고 완료로 표시하지 않습니다.

BSC 과거 Graph 예제 배포는 인덱싱 오류/할당 부재가 있어 기본 미설정입니다. BSC는 자체 저장 이력으로 비교합니다. 전체 권한 전수 검증, 전체 거래소 청산·입금 지갑 라벨, Hyperliquid 진행 TWAP 주문, v2/v3 DEX 덤프 분석, 범죄 정답 기반 예측 성능은 확인하지 않았습니다. 시장 사건 사례 유사도와 반복 개발 검증은 구현했습니다. 기능 동작 검증을 범죄 탐지 정확도로 보고하지 않습니다.

## 구조

`app/detector/`는 제공자·수집·시점별 지표·가설·TVL·DEX·스트림·SQLite 작업을 분리합니다. `app/agent/`, `app/tools/`, `app/monitoring/`에는 기존 Agent와 모니터를 보존했습니다. `frontend/index.html`이 레이더, `frontend/legacy.html`이 기존 화면입니다. `.env`, `data/`, `.venv/`, `tmp/`는 Git 제외입니다. 클라우드 배포는 하지 않았습니다.

Data provided by [CoinGecko](https://www.coingecko.com/) · Bybit · 공개 CEX API · PublicNode · GoPlus · DEX Screener · The Graph
