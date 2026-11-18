# BSC 토큰 이상 징후 모니터링 API

FastAPI → BSC 조회 도구 → 환경변수의 API 키 → Etherscan V2 API → 공통 응답의 최소 실행 프로젝트입니다.

첫 단계는 **API 호출 검증**입니다. Agent·LLM·지갑 연결은 사용하지 않습니다. 분석 API는 조회한 사실과 데이터 한계를 조합하며, 범죄·사기를 단정하거나 투자 행동을 추천하지 않습니다.

## 실행

Python 3.12 이상, PowerShell 기준입니다.

```powershell
cd C:\AI_Core03\aicorepjt03
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# .env가 없을 때만 복사합니다.
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env`의 `ETHERSCAN_API_KEY=` 오른쪽에 본인 키를 입력하고 실행합니다. 키가 없어도 서버·Swagger·판정 불가 응답을 확인할 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- API 문서 및 실행: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 서버 상태: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
- `requests.http`: 에디터에서 실행할 수 있는 요청 예시

기존 BscScan V1 대신 [BSC 공식 API 안내](https://bscscan.com/api)에 맞춰 `https://api.etherscan.io/v2/api`, `chainid=56`을 사용합니다. **Etherscan V2 키**가 필요하며, 구 BscScan 키는 대체할 수 없습니다. 체인·엔드포인트의 요금제 지원은 [공식 지원 체인](https://docs.etherscan.io/supported-chains)과 계정에서 확인하세요. 접근 제한 응답은 `PLAN_REQUIRED`로 반환합니다.

## API

| 메서드 | 경로 | 기능 |
|---|---|---|
| GET | `/health` | 서버와 키 설정 여부 확인. 외부 연결 성공을 의미하지 않음 |
| GET | `/api/bsc/tokens/{token_address}/transfers?hours=24` | 최근 전송 이벤트와 원본 데이터 조회. 1~168시간 |
| GET | `/api/bsc/tokens/{token_address}/contract` | 소스 검증·프록시 메타데이터 조회 |
| POST | `/api/analyze` | 네 가지 지표의 값·기준·한계를 포함한 응답 생성 |

```powershell
$payload = @{
    token_address = "0x55d398326f99059ff775485246999027b3197955"
    user_query = "최근 24시간 대량 전송 등 관찰 신호를 확인해줘."
    large_transfer_min_amount = "1000000"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
    -Uri http://127.0.0.1:8000/api/analyze `
    -ContentType 'application/json; charset=utf-8' `
    -Body ([System.Text.Encoding]::UTF8.GetBytes($payload))
```

주소와 수량은 호출 형식 예시입니다. `large_transfer_min_amount`는 **사용자가 정한 토큰 수량 기준**이며 검증된 위험 임계값이 아닙니다. 생략하면 대량 여부를 평가하지 않습니다. `user_query`는 향후 Agent 연결용 문맥으로, 현재는 구조화된 주소·기간·기준을 바꾸거나 실행 명령으로 사용하지 않습니다. 분석은 항상 최근 24시간입니다.

성공/실패 응답:

```json
{"ok": true, "data": {}}
```

```json
{"ok": false, "error": {"code": "MISSING_API_KEY", "message": ".env의 ETHERSCAN_API_KEY를 설정하세요."}}
```

조회 API는 입력 오류 422, 외부 응답 오류 502, 키·요금제·호출 제한 503, 시간 초과 504를 반환합니다. 오류 응답에 API 키·공급자 원문·요청 URL을 노출하지 않습니다. 존재하지 않는 경로·메서드도 공통 오류 형식을 사용합니다.

`/api/analyze`는 조회에 실패해도 **판정 불가 보고서를 정상적으로 생성하면 HTTP 200, `ok: true`**입니다. 분석 성공과 온체인 조회 성공은 별개이며, 조회 오류 코드는 `data_limitations`에 남깁니다. 입력이 잘못되면 HTTP 422입니다.

## 현재 분석 범위

| 지표 | 1차 구현 |
|---|---|
| 상위 보유자 집중도 | 상위 보유자·동일 시점 총공급량 도구 미연결 → 판정 불가 |
| 최근 24시간 대량 전송 | 시간→블록 조회, 페이지 순회, 시각 재필터링, 정확한 정수 수량 합산. 수량 기준 지정 시 관찰 이벤트 수·해당 트랜잭션 수·합계 제공 |
| 거래량·유동성 급감 | DEX 풀 시계열 미연결 → 판정 불가 |
| 컨트랙트 권한 집중 | 소스 검증·프록시 정보만 조회. 실권한·역할 보유자·구현체 미분석 → 판정 불가 |

따라서 **현재 전체 분석 상태는 항상 `판정 불가`**입니다. 이는 미연결 필수 지표를 정상으로 오인하지 않기 위한 동작입니다. 확인된 전송 신호는 별도로 기록합니다. 이후 네 지표 모두 평가 가능할 때에만 `정상` 또는 `관찰 필요`를 반환할 수 있습니다.

분석 응답 필드:

- `status`: 상태
- `observed_signals`: 관찰된 사실
- `rationale`: 지표별 값·단위·기준·상태·한계
- `data_limitations`: 누락값, 조회 오류, 인덱싱 및 시점 한계
- `notice`: 투자 조언·범죄 판단이 아니라는 안내

### 집계 해석

- `complete`는 고정한 블록 범위에서 제공자의 페이지 끝을 확인했는지 나타냅니다. 최신 온체인 데이터의 완전성·확정성을 보장하지 않습니다.
- 최대 페이지 수에 도달하면 `complete: false`이며 이벤트 수·합계는 확인된 범위의 **하한**입니다. 조회된 값으로 최근 24시간 전체 수치를 확정하지 않습니다.
- 같은 트랜잭션에 전송 이벤트가 여러 개 있을 수 있어 이벤트 수와 트랜잭션 수를 구분합니다.
- 빈 전송 목록은 조회 실패와 구분합니다. 빈 목록으로 토큰의 존재·유효성 또는 안전을 증명하지 않습니다.
- 전송량은 DEX 거래량이 아니며, 소스 검증은 실권한 분산 또는 안전을 뜻하지 않습니다.
- 수량은 원본 정수와 소수 자릿수로 처리하고 JSON에는 문자열로 반환합니다.
- 모든 시각은 UTC이며, 프록시 메타데이터와 전송 집계는 동일 블록의 스냅샷이 아닙니다.

## 설정

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `ETHERSCAN_API_KEY` | 빈 값 | 서버에서만 읽는 Etherscan V2 키 |
| `BSCSCAN_TIMEOUT_SECONDS` | `10` | 요청별 읽기 제한 시간, 최대 30초 |
| `BSCSCAN_PAGE_SIZE` | `1000` | 페이지당 최대 레코드, 1~1000 |
| `BSCSCAN_MAX_PAGES` | `5` | 조회당 최대 페이지, 1~10 |
| `BSCSCAN_REQUEST_INTERVAL_SECONDS` | `1` | 한 프로세스 내 외부 요청 시작 간격 |

운영체제 환경변수가 `.env`보다 우선합니다. 설정 변경 후 서버를 재시작하세요. `.env`는 Git에서 제외됩니다. 한 전송 조회에는 블록 조회 2회와 페이지 조회가 필요하며 분석은 컨트랙트 조회 1회를 추가합니다. 호출 제한은 프로세스 내에서만 공유하므로 1차 검증은 단일 worker로 실행하세요.

## 테스트

외부 API 호출·키·과금 없이 표준 라이브러리 `unittest`와 HTTP 모의 응답으로 검사합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

빈 결과/실패 구분, 인증·요금제·호출 제한·타임아웃, 키 노출 방지, 24시간 경계, 페이지 제한·반복, 정밀 수량 처리, 필수 데이터 누락 시 판정 불가, FastAPI 요청 검증을 확인합니다. 실제 키의 권한과 실서버 데이터는 별도로 `/docs`에서 검증해야 합니다.

## 파일 구조

```text
app/
  main.py              # FastAPI 라우트·공통 오류 응답
  config.py            # 환경변수 로딩·설정 검증
  schemas.py           # 요청·응답 모델
  analysis.py          # 관찰 사실·판정 불가 응답 조합
  tools/bscscan.py     # requests.get 기반 BSC 조회 도구
prompts/monitor.md     # 향후 Agent 연결용 분석 프롬프트
tests/test_project.py  # 모의 API·분석 정책·엔드포인트 검증
.env.example           # 키 없이 공유하는 설정 예시
requirements.txt
requirements-dev.txt
requests.http
```

참고 규격: [토큰 전송](https://docs.etherscan.io/api-reference/endpoint/tokentx), [시각별 블록](https://docs.etherscan.io/api-reference/endpoint/getblocknobytime), [컨트랙트 소스](https://docs.etherscan.io/api-reference/endpoint/getsourcecode), [공통 오류](https://docs.etherscan.io/common-error-messages).

Powered by Etherscan.io APIs
