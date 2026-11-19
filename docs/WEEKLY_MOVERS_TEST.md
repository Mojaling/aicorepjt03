# CEX 상장 주간 급등락 표본의 실제 테스트

검증 완료: **2026-11-19 16:53 KST**. 기존 운영 DB와 분리한 `data/weekly-movers-test.db`에서 실제 공개 API와 동일한 모니터 수집 코드를 실행했다. LLM 호출은 0회다.

## 선정 기준

- CoinGecko가 제공하는 **최근 7일 전 대비 현재 가격 수익률**로 상승군 ≥+100%, 하락군 ≤-50%를 섞었다. 주중 고점/저점 사이의 최대 등락이나 같은 토큰이 두 조건을 모두 거친 경우와 구분한다.
- **유통 시가총액 ≥1,000,000 USD**. FDV로 대체하지 않았다. 가격 갱신이 24시간보다 오래됐거나 Ethereum 컨트랙트가 없으면 제외했다.
- Ethereum 주소는 CoinGecko 플랫폼 매핑으로 연결하고 RPC의 체인·코드·발행량·decimals 읽기로 확인했다.
- 상장은 집계 목록에만 의존하지 않고 거래소 자체의 **현재 현물 거래 가능 상태**를 검사했다. WEEX는 `TRADING + enableTrade`, MEXC는 `status=1 + isSpotTradingAllowed + Janction 자산명`, Gate는 `tradable + Kyo Finance 자산명`을 확인했다.
- 시총·주간 수익률은 자산 전체의 집계 값이며 Ethereum에 존재하는 분량이나 특정 CEX의 수익률을 뜻하지 않는다. CEX 상장 확인은 해당 거래소의 Ethereum 입출금 지원을 증명하지 않는다.

CoinPaprika 2,000개 시세와 CoinGecko 시총 순 12페이지 및 플랫폼 매핑을 탐색한 뒤 다음 **3개를 테스트 표본으로 선정**했다. 전수 적격 목록이나 무작위 표본이 아니다. 탐색 중 CoinGecko의 429 응답에서는 추가 요청을 중단했고 재개 뒤 나머지 범위를 확인했다. API 정책상 무료 조회 범위의 제한이 있다.

| 토큰 | 구분 | 7일 수익률 | 유통 시총 USD | 직접 확인한 CEX 현물 |
|---|---|---:|---:|---|
| CZR | 상승군 | +117.2648% | 1,154,160 | WEEX CZRUSDT · 거래 가능 |
| JCT (Janction) | 하락군 | -52.4134% | 23,278,057 | MEXC JCTUSDT · 거래 가능 |
| KYO | 하락군 | -78.3631% | 1,784,073 | Gate KYO_USDT · 거래 가능 |

Ethereum 주소:

- CZR: `0xfed863b6a995be69c2bbc5089bcda5414793ce24`
- JCT: `0xc477b6dfd26ec2460b3b92de18837fd476ea7549`
- KYO: `0xb8f28c60dd8240141185a192fa4156a23e189305`

## 수집 결과

선정에 쓰는 가격 기간은 7일이고, 모니터의 온체인 전송 창은 **확정 블록 기준 최근 24시간**이다. 각 창은 7,186개 블록이며 최신 12블록은 확정 대기로 제외했다. 완료율 100%는 요청 블록의 조회 완료를 뜻한다. 제공자가 숨긴 로그까지 독립 검증했다는 의미는 아니다.

| 토큰 | 전송 이벤트 | 발행량 1% 이상 개별 전송 | 조회 완료 블록 | GoPlus 상위 주소 비중 | 선택 풀 유동성 USD | 종합 상태 |
|---|---:|---:|---:|---|---:|---|
| CZR | 160 | 0 | 7,186 / 7,186 | 100% · 관찰 필요 | 49,377.15 | 판정 불가 |
| JCT | 464 | 0 | 7,186 / 7,186 | 약 99.84% · 관찰 필요 | 22,066.87 | 판정 불가 |
| KYO | 5 | 0 | 7,186 / 7,186 | **자료 불일치 · 판정 불가** | 미확인 | 판정 불가 |

주소 비중에는 계약·잠금·브리지·LP 등 여러 성격의 주소가 들어갈 수 있다. 실제 운영 주체 수나 단독 통제를 증명하지 않는다. 개별 대량 전송 0건은 기본 발행량 1% 기준 미해당이며 거래나 변화 자체가 없다는 뜻이 아니다. 전송 수는 트랜잭션 수와 구분한다.

현재 관측에는 과거 1시간·24시간 유동성 비교 이력이 없다. KYO의 Ethereum 풀은 제공자에서 확보하지 못했다. 전체 권한도 전수 검증하지 않아 세 토큰 모두 종합 상태는 판정 불가다. 과거 사례의 풀 관련 순서는 bytes32 풀 ID와 개별 전송 주소의 관계를 확인하지 못해 판정 불가로 남겼다. 가격 급등락·CEX 상장 자체를 범죄 신호로 간주하지 않는다.

## 테스트로 발견하고 수정한 문제

1. **bytes32 풀 ID 누락:** CZR·JCT는 DEX Screener가 실제 풀·유동성을 반환했지만 기존의 20바이트 주소 검증에서 제외됐다. 자동 모니터는 32바이트 풀 ID도 허용하도록 수정했다. 화면은 풀 ID를 DEX Screener 링크로 연결한다. 지갑 주소로 취급하거나 PoolManager를 특정 개별 풀로 단정하지 않는다. 기존 Agent의 주소형 풀 계약은 유지했다.
2. **보유 잔액·공급량 충돌:** KYO의 GoPlus 잔액 합계는 `199,999,998.5`, 확정 블록 RPC 총공급량은 `163,264,298.660855`였다. 시점·인덱싱·단위 등 원인을 확정하지 못하므로 비중 100%를 집중도 확정 판정에 사용하지 않고 **자료 불일치 / 판정 불가**로 바꿨다. 합계가 공급량 이하라는 사실만으로 모든 잔액·순위가 검증됐다고 주장하지 않는다.
3. **후보 데이터 혼동:** CoinPaprika의 ANT 급락·BiFi 급등 후보는 갱신한 CoinGecko 조건을 충족하지 않았다. 같은 BIFI 티커의 서로 다른 자산도 확인돼 티커만으로 연결하지 않았다. NOW는 확인된 시장이 DEX뿐이었고, 오래된 가격·Ethereum 주소 없는 후보도 주 표본에서 제외했다. 이 내용은 제공자 자료의 불일치·선정 범위에 관한 것으로 해당 자산의 범죄 판단이 아니다.

## 재현과 검증

```powershell
cd C:\AI_Core03\aicorepjt03
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_weekly_movers.py
```

같은 3개 후보의 최신 조건과 상장 상태를 다시 검증하고, 현재 조건을 통과한 후보만 별도 DB에서 수집한다. 미래 실행에서 기준을 벗어나면 선정 제외·판정 불가를 표시하므로 표본과 수치는 달라질 수 있다. 운영 자동 후보 피드의 선정 정책을 이 고정 테스트 표본으로 바꾸지는 않는다.

- [실제 선정·상장 근거·모니터 응답 원본](validation/weekly-movers-live.json)
- [전체 105개 테스트 통과 기록](validation/weekly-movers-tests.txt): 기존 97 + 선별 5 + 풀 ID/자료 일관성 3. `market_cap`/FDV 구분, 경계값, 오래된 시세, 정지 현물, 동명 자산, 풀 ID 비교·주소 구분, 공급량 충돌의 미판정을 포함한다.
- 화면에서 [CZR 풀 ID·유동성](screenshots/weekly-czr-pool-id.jpg), [KYO 자료 불일치](screenshots/weekly-kyo-conflict.jpg)를 확인했다. 32바이트 풀 ID의 잘못된 Etherscan 주소 링크 0개, 콘솔 경고·오류 0개였다.

## 공개 출처

- [CoinGecko 시세 필드](https://docs.coingecko.com/reference/coins-markets), [실제 가격·시총 API](https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=czr-token%2Cjanction%2Ckyo&price_change_percentage=7d), [플랫폼 주소 매핑](https://api.coingecko.com/api/v3/coins/list?include_platform=true)
- [WEEX CZR 상태](https://api-spot.weex.com/api/v3/exchangeInfo?symbol=CZRUSDT), [MEXC JCT 상태](https://api.mexc.com/api/v3/exchangeInfo?symbol=JCTUSDT), [Gate KYO 상태](https://api.gateio.ws/api/v4/spot/currency_pairs/KYO_USDT)
- [DEX Screener API](https://docs.dexscreener.com/api/reference), [Uniswap PoolManager·Pool ID 구조](https://developers.uniswap.org/docs/protocols/v4/concepts/poolmanager)
- [CoinPaprika 시세 API](https://docs.coinpaprika.com/api-reference/tickers/get-tickers-for-all-active-coins)

투자 권유나 범죄·사기 판정을 위한 테스트가 아니다. 소수의 실제 표본으로 수집·데이터 품질·미판정 처리를 점검했으며 탐지 정확도·재현율·수익성을 측정하지 않았다.
