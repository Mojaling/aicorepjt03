"""실제 CEX 상장 주간 급등락 표본을 같은 모니터 코드로 평가한다. LLM 호출 없음."""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import PROJECT_ROOT, get_settings
from app.monitoring.service import MonitoringService
from app.storage import Store
from app.tools.etherscan import EtherscanClient
from app.tools.market import MarketClient


COHORT = [
    {"id": "czr-token", "symbol": "CZR", "group": "상승군", "exchange": "WEEX", "pair": "CZRUSDT",
     "endpoint": "https://api-spot.weex.com/api/v3/exchangeInfo", "params": {"symbol": "CZRUSDT"},
     "market_url": "https://www.weex.com/spot/CZR-USDT"},
    {"id": "janction", "symbol": "JCT", "group": "하락군", "exchange": "MEXC", "pair": "JCTUSDT",
     "endpoint": "https://api.mexc.com/api/v3/exchangeInfo", "params": {"symbol": "JCTUSDT"},
     "market_url": "https://www.mexc.com/exchange/JCT_USDT"},
    {"id": "kyo", "symbol": "KYO", "group": "하락군", "exchange": "Gate", "pair": "KYO_USDT",
     "endpoint": "https://api.gateio.ws/api/v4/spot/currency_pairs/KYO_USDT", "params": {},
     "market_url": "https://www.gate.com/trade/KYO_USDT"},
]
ROOT = "https://api.coingecko.com/api/v3"


def now():return datetime.now(timezone.utc)


def numeric(value):
    if isinstance(value, bool) or value is None:return None
    try:
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError):return None


def eligibility(quote, address, group, checked_at):
    """7일 시작점 대비 현재 수익률. 주중 최대 상승·최대 낙폭과 구분한다."""
    reasons=[]
    cap=numeric(quote.get("market_cap"))
    change=numeric(quote.get("price_change_percentage_7d_in_currency"))
    if cap is None or cap < 1000000:reasons.append("유통 시가총액 100만 USD 이상 미확인")
    if change is None or not (change >= 100 if group == "상승군" else change <= -50):
        reasons.append("최근 7일 수익률 기준 미충족 또는 미확인")
    try:
        timestamp=quote["last_updated"]
        if not isinstance(timestamp, str):raise ValueError("timestamp")
        updated=datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        age=(checked_at-updated).total_seconds()
        if not -300 <= age <= 86400:reasons.append("가격 갱신 시각이 허용 범위(24시간) 밖")
    except (KeyError, ValueError, TypeError):reasons.append("가격 갱신 시각 미확인")
    import re
    if not isinstance(address, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address):
        reasons.append("Ethereum 컨트랙트 미확인")
    return reasons


def market_evidence(spec, body):
    """티커뿐 아니라 거래 가능 상태를 직접 검사한다. 정지·선물 시장을 채우지 않는다."""
    if spec["exchange"] == "Gate":
        row=body if isinstance(body, dict) else {}
        valid=row.get("id") == spec["pair"] and row.get("base") == spec["symbol"] and row.get("quote") == "USDT" and row.get("trade_status") == "tradable" and row.get("base_name") == "Kyo Finance"
    else:
        rows=body.get("symbols", []) if isinstance(body, dict) else []
        row=next((r for r in rows if isinstance(r, dict) and r.get("symbol") == spec["pair"]), {})
        valid=row.get("baseAsset") == spec["symbol"] and row.get("quoteAsset") == "USDT"
        if spec["exchange"] == "WEEX":valid=valid and row.get("status") == "TRADING" and row.get("enableTrade") is True
        else:valid=valid and str(row.get("status")) == "1" and row.get("isSpotTradingAllowed") is True and row.get("fullName") == "Janction"
    return {"confirmed":bool(valid), "response_row":row, "endpoint":spec["endpoint"], "params":spec["params"], "checked_at":now().isoformat(), "market_url":spec["market_url"]}


def get_json(url, params=None):
    # API 오류 본문은 연결 정보가 포함될 수 있어 로그에 출력하지 않는다.
    response=requests.get(url, params=params, timeout=(3.05, 20), allow_redirects=False)
    response.raise_for_status()
    return response.json()


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=4, choices=range(1, 9))
    args=parser.parse_args()
    checked=now()
    output=PROJECT_ROOT / "docs/validation/weekly-movers-live.json"
    report={"started_at":checked.isoformat(), "screening":{"chain_id":1, "window_days":7, "return_definition":"최근 7일 시작점 대비 현재 가격의 수익률; 주중 고점/저점 등락과 구분", "min_circulating_market_cap_usd":1000000, "gainer_min_percent":100, "loser_max_percent":-50, "requires_active_cex_spot":True},
            "selection_scope":"무료 공개 데이터의 유한한 후보를 검증한 테스트 표본. 전체 적격 토큰의 목록이나 탐지 정확도 평가가 아니다.",
            "price_endpoint":ROOT+"/coins/markets", "price_params":{"vs_currency":"usd", "ids":",".join(c["id"] for c in COHORT), "price_change_percentage":"7d"},
            "platform_endpoint":ROOT+"/coins/list?include_platform=true", "candidates":[], "checks":{},
            "limitations":["시총·수익률은 자산 전체의 집계 값이며 Ethereum 분량이나 특정 CEX의 수익률을 뜻하지 않습니다.",
                            "상장 현물 자산과 Ethereum 표현 주소를 연결한 것으로, 해당 거래소의 Ethereum 입출금 지원을 증명하지 않습니다.",
                            "주간 가격 조건으로 표본을 정하며 온체인 모니터 지표는 확정 블록의 최근 24시간입니다.",
                            "첫 관측에 없는 유동성 과거 값을 생성하지 않습니다. 전체 권한·범죄 여부는 판정하지 않습니다."],
            "production_db_modified":False, "llm_calls":0}
    try:
        quotes={r["id"]:r for r in get_json(report["price_endpoint"], report["price_params"])}
        platforms={r["id"]:r for r in get_json(ROOT+"/coins/list", {"include_platform":"true"})}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        report.update(status="판정 불가", error="선정용 가격·플랫폼 조회 실패. 외부 호출 오류를 추정 값으로 대체하지 않았습니다.")
        write_report(output, report)
        return 2
    for spec in COHORT:
        quote=quotes.get(spec["id"], {})
        address=platforms.get(spec["id"], {}).get("platforms", {}).get("ethereum")
        row={**{k:spec[k] for k in ("id", "symbol", "group", "exchange", "pair")}, "name":quote.get("name"),
             "market_cap_usd":quote.get("market_cap"), "fdv_usd":quote.get("fully_diluted_valuation"),
             "circulating_supply":quote.get("circulating_supply"), "price_usd":quote.get("current_price"),
             "return_7d_percent":quote.get("price_change_percentage_7d_in_currency"), "price_last_updated":quote.get("last_updated"),
             "token_address":address.lower() if isinstance(address, str) else None, "price_url":"https://www.coingecko.com/en/coins/"+spec["id"],
             "screening_reasons":eligibility(quote, address, spec["group"], checked)}
        try:row["exchange_evidence"]=market_evidence(spec, get_json(spec["endpoint"], spec["params"]))
        except (requests.RequestException, ValueError, KeyError, TypeError):row["exchange_evidence"]={"confirmed":False, "endpoint":spec["endpoint"], "error":"거래소 현물 상태 확인 실패"}
        if not row["exchange_evidence"]["confirmed"]:row["screening_reasons"].append("CEX 현물 거래 가능 상태 미확인")
        row["selected"]=not row["screening_reasons"]
        report["candidates"].append(row)
        print(json.dumps({"screened":spec["symbol"], "selected":row["selected"], "change_7d":row["return_7d_percent"], "cap":row["market_cap_usd"]}), flush=True)
    selected=[row for row in report["candidates"] if row["selected"]]
    report["checks"]["mixed_groups"]=len({row["group"] for row in selected})==2
    if not selected:
        report.update(status="판정 불가", error="현재 조건을 충족하며 상장이 확인된 표본이 없습니다.")
        write_report(output, report)
        return 2
    settings=get_settings().model_copy(update={"database_path":PROJECT_ROOT/"data/weekly-movers-test.db"})
    runtime=SimpleNamespace(settings=settings, store=Store(settings.database_path), etherscan=EtherscanClient(settings), market=MarketClient())
    service=MonitoringService(runtime)
    active_addresses={row["token_address"] for row in selected}
    for monitor in service.store.list():
        if monitor["token_address"] not in active_addresses:service.store.enable(monitor["id"], False, settings.monitor_max_tokens)
    for row in selected:row["monitor_id"]=service.add(row["token_address"])["id"]
    write_report(output, report)
    # 운영 15분 타이머를 기다리지 않고 같은 tick의 백필을 제한된 횟수만 실행한다.
    # 실제 관측 시각을 그대로 저장하며 과거 비교 이력은 생성하지 않는다.
    for round_index in range(args.rounds):
        pending=[]
        for row in selected:
            detail=service.detail(row["monitor_id"])
            latest=detail.get("latest") or {}
            if round_index == 0 or not (latest.get("coverage") or {}).get("complete"):
                service.store.request(row["monitor_id"])
                pending.append(row)
        if not pending:break
        for _ in pending:service.tick()
        for row in selected:
            detail=service.detail(row["monitor_id"])
            row["observation"]={k:detail.get(k) for k in ("latest", "history", "last_error", "state", "collecting")}
            latest=detail.get("latest") or {}
            print(json.dumps({"round":round_index+1, "symbol":row["symbol"], "coverage_percent":(latest.get("coverage") or {}).get("queried_block_percent"), "error":bool(detail.get("last_error"))}), flush=True)
        write_report(output, report)
        if round_index+1 < args.rounds:time.sleep(2)
    complete=[]
    invariant_checks=[]
    for row in selected:
        observation=row["observation"]
        latest=observation.get("latest") or {}
        metrics=latest.get("report", {}).get("rationale", [])
        coverage=latest.get("coverage") or {}
        complete.append(coverage.get("complete") is True)
        invariants=len(metrics)==4 and latest.get("report", {}).get("status") in {"정상", "관찰 필요", "판정 불가"}
        if len(metrics)==4 and not coverage.get("complete"):invariants=invariants and metrics[1]["status"]=="판정 불가"
        row["invariants_passed"]=invariants
        invariant_checks.append(invariants)
    report["checks"].update(all_requested_block_ranges_complete=all(complete), result_invariants=all(invariant_checks),
                            ethereum_contracts_readable=all((r["observation"].get("latest") or {}).get("rpc_observation", {}).get("block") is not None for r in selected))
    report["finished_at"]=now().isoformat()
    report["status"]="수집 검증 완료" if all(report["checks"].values()) else "일부 검증 미완료"
    write_report(output, report)
    print(json.dumps({"status":report["status"], "selected":len(selected), "checks":report["checks"], "output":str(output)}, ensure_ascii=True), flush=True)
    return 0 if all(report["checks"].values()) else 2


if __name__=="__main__":raise SystemExit(main())
