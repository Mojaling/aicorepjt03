# ONCHAIN ANALYST · 구현 범위와 운영 기준

2026-11-20 기준. 공개 데이터의 행동 패턴을 관찰하며 범죄·사기 판정, 가격 예측, 매수·매도 추천을 하지 않습니다. ONCHAIN ANALYST는 프로젝트 이름입니다.

[v3 과거 사례 비교·실제 평가와 동봉 자료](PATTERNS.md).

## 사용 흐름

메인 화면에서 **자동 탐색 시작**을 누르면 주소 입력 없이 후보를 찾습니다. 기본 범위는 CoinGecko 시총 순 최대 3,000개 중 USD 시총 1M 이상, 7일 변화 +100% 이상 또는 -50% 이하, Ethereum/BSC 주소가 매핑된 자산입니다. 자산별 최근 CEX 티커와 거래소 활성 현물 상태를 대조합니다. 변동폭 순 15개와 거래량 순으로 최대 30개를 선정하고 6개씩 순환하며 전체 시장의 탐색·분석이 아닙니다. 이전 대상은 기본 목록에서 숨기고 **이전 관찰 포함**으로 조회합니다.

후보 행을 누르면 가격·평균선·OI·펀딩, 개별 체인의 근거, 가설 조건과 이벤트 시각을 봅니다. 가설 워크벤치에서는 기본 가설을 재생하거나 GMS로 자연어를 조건 초안으로 바꾼 뒤 검토해 저장합니다. 수정 시 새 버전이 생성되며 저장된 과거 재생은 당시 버전을 유지합니다.

## 자료·기준·한계

| 항목 | 구현 | 한계 |
|---|---|---|
| 후보 | CoinGecko 플랫폼·시총/7일 지표·자산별 티커 | 글로벌 자산 시총과 개별 체인의 토큰 표현을 구분. 동명 심볼만으로 동일 자산이라고 주장하지 않음 |
| 현물 | Gate/MEXC/WEEX/Bybit/Binance/KuCoin/OKX/Upbit 활성 시장과 완료한 1h 캔들 | 단일 거래소 최대 200개, WEEX 100개. KRW·USDT·USD를 구분. 누락 시간은 채우지 않음 |
| 평균선 | VWAP=24h 실제 quote 거래량 합/base 거래량 합, TWAP 근사=24개 종가 평균 | 진행 중 TWAP 주문을 관측하는 기능이 아님 |
| OI | 같은 Bybit USDT 무기한 선물의 코인 수량, 4h 변화·24h 저점 대비 회복 | 선물 미상장은 별도 미확인. 결측 펀딩이 정상 OI 이력을 지우지 않음 |
| 펀딩 | 과거 3회 동일 지급 간격일 때 8h bp로 환산 | 현재 지급 주기를 과거 전 구간에 대입하지 않음 |
| 청산 | Bybit 공개 스트림 연결 이후 수신 이벤트·연속 연결 범위 저장 | Buy=롱 청산, Sell=숏 청산. 파산가격×수량의 USDT 명목액. 과거/단절/타 거래소는 미확인. 전체 1h 관측 범위가 없으면 0으로 계산하지 않음 |
| 보유 집중 | GoPlus 상위 주소 합계 50% 이상 | 주소 단위. 브리지·LP·거래소·소각을 임의 제외하지 않음. 잔액 합계가 RPC 공급량을 넘으면 보류 |
| 대량 전송 | 확정 블록 기준 24h, 현재 총공급량의 1% 이상 전송 | logIndex 식별·블록 범위 재개·재조직 앵커. 미완료 범위의 건수와 규모는 하한. 전송량 합계는 순유출·매도량이 아님 |
| 권한 | owner, EIP-1967 슬롯, 관리 주소 코드, getOwners/getThreshold/getMinDelay | 인터페이스 응답과 실제 전체 권한 검증을 구분. 모듈·가드·역할·우회·비표준 프록시는 미검증 |
| 유동성 | DEX Screener 동일 풀의 실제 20~28h 전 저장값 비교, -20% 기준 | 첫 조회의 과거 값을 만들지 않음. 가격 하락도 USD 유동성에 영향을 줌 |
| Ethereum 과거 TVL | 선택 The Graph 연결. 정상 인덱서·메타 블록 해시·PoolManager·토큰 대조 후 동일 풀 스냅샷 비교 | 현재 검증한 배포는 관측상 일별 간격. 최근 점은 최대 26h 지연, 실제 22~26h 간격만 비교하며 두 시각 표시. 다른 제공자 TVL과 혼합하지 않음 |
| BSC 과거 TVL | 자체 저장 이력 비교 | 확인한 공개 Graph 예제 배포들은 인덱싱 오류/할당 부재. 검증된 기본 BSC 과거 배포는 미설정 |
| DEX 하락·반등 | 한 Uniswap v4 풀, 최근 확정 1h Swap, 15분 내 -15% 후 60분 내 +5% | Initialize 이벤트 또는 RPC 앵커를 대조한 PoolKey 해시로 풀 통화 검증. 공용 PoolManager를 개별 풀 지갑으로 간주하지 않음. 발신주소는 수익자·실소유자가 아님. v2/v3 미지원 |
| 참조 사례 | PAID·SafeMoon의 출처 있는 일부 이벤트 순서와 비교 | 전체 사건 그래프·학습 모델·범죄 확률·탐지 정확도가 아님. PAID 영수증 5개와 정성 자료의 증거 수준을 구분 |

## 상태 계약

- **관찰 필요:** 현재 가설 조건, 최근 24h 최초 일치, 또는 신선한 온체인 근거에서 운영 기준 초과가 있음. 반대 설명과 소스 범위를 함께 제시합니다.
- **정상:** 확보한 최신 현물 가격·거래량 범위에서 가설 미해당이고 확인된 온체인 경고가 없음. 다른 미확인 자료의 안전 인증이 아닙니다.
- **판정 불가:** 핵심 현물 이력·거래량·시각이 부족하거나 전체 관측이 2h 이상 경과. 독립 항목의 결측이 이미 관측한 양의 신호를 삭제하지 않도록 설계했습니다.

온체인 근거는 1h 이상 지나면 현재 종합 상태에서 제외하고 화면에 과거 근거임을 표시합니다. 현재의 조건 충족과 과거 최초 충족 시점을 구분합니다. 현재 관측이 없는 청산 조건을 과거 재생에서 0으로 만들지 않습니다.

## 실행·저장 구조

```mermaid
flowchart LR
  A[공개 후보·CEX 활성 확인] --> B[현물·OI·펀딩 수집 작업]
  B --> C[(SQLite 관측 이력)]
  A --> D[독립 온체인 작업 큐]
  D --> E[체인별 RPC·보유자·풀·TVL]
  E --> C
  F[청산 스트림·연속 연결 범위] --> C
  C --> G[시점별 지표·가설·반대 설명]
  G --> H[레이더·상세 근거]
  C --> I[동일 함수로 시간순 재생]
  J[GMS 자연어 가설 초안] --> K[검토·스키마 검증·버전 저장]
  K --> G
  K --> I
```

현물 작업은 180초 주기이며 온체인 작업이 이를 기다리게 하지 않습니다. 온체인은 체인별 90초 상한·12개 로그 요청 단위로 분할하고, 완료하면 30분/부분이면 3분 후 재개합니다. SQLite 임대로 중복 작업을 제한합니다. 느린 온체인 결과는 최신 현물 기록을 트랜잭션 안에서 읽어 보강하므로 새 현물 시각을 과거 값으로 덮지 않습니다. 단일 Uvicorn worker 사용을 기준으로 검증했습니다.

키 없는 CoinGecko는 보수적으로 13초 간격, Demo 키는 0.7초 간격입니다. 월 로컬 예산 8,000회, The Graph 80,000회, 공개 RPC 체인별 일일 설정 예산을 적용합니다. 외부 계정에서 별도로 사용한 호출은 로컬 예산에 포함되지 않습니다. GMS는 과제 크레딧을 소비합니다. 기본 탐지·재생은 LLM을 호출하지 않습니다.

서버/PC 종료 중 수집은 동작하지 않습니다. 스트림 공백은 기록상 공백으로 남깁니다. API 키는 `.env`, 실행 이력은 Git 제외된 `data/`에만 보관합니다. 설정 키를 변경하면 서버를 다시 시작합니다.

## 검증 자료

- [자동 수집·재생 원본](validation/detector-live.json)
- [전송 수집 재개](validation/collection-resume.json)
- [과거 TVL·PoolKey·DEX 실제 조회](validation/history-live.json)
- [배포별 능력·제약](validation/detector-capabilities.json)
- [검증 결과](DETECTOR_VERIFICATION.md)

## 추가되지 않은 기능

Hyperliquid 진행 중 TWAP 주문, Binance Alpha 전용 거래량, 전체 거래소 청산, 검증 없는 거래소 입금 지갑 라벨, 지갑 수익률, 범죄 정답 기반 예측 성능을 구현했다고 주장하지 않습니다. 시장 사건의 수치 유사도·반대 사례·시간순 자산 분리 평가는 [별도 구현 문서](PATTERNS.md)를 따릅니다.

## 제공자 공식 자료

[CoinGecko Demo](https://www.coingecko.com/ko/api/pricing), [Bybit OI](https://bybit-exchange.github.io/docs/v5/market/open-interest), [청산 스트림](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation), [Upbit 캔들](https://docs.upbit.com/kr/reference/list-candles-minutes), [OKX API](https://www.okx.com/docs-v5/en/), [The Graph 키·무료 구간](https://thegraph.com/docs/en/subgraphs/querying/introduction/), [검증한 Ethereum 배포](https://thegraph.com/explorer/subgraphs/8B2wKxnkciCTc5HSgsAojF6vhKn6wxQ1nVecYzMge1hA?chain=arbitrum-one), [Uniswap v4 이벤트](https://github.com/Uniswap/v4-core/blob/main/src/interfaces/IPoolManager.sol).
