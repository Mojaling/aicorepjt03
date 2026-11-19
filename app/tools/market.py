"""GoPlus와 DEX Screener의 공개 조회. 제공자 분석 결과는 온체인 확정 사실과 구분한다."""
import time
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from threading import Lock

import requests

from app.schemas import Failure, Success, failure
from app.tools.etherscan import ADDRESS


class RateGate:
    def __init__(self, interval: float):
        self.interval = interval
        self.last = 0.0
        self.lock = Lock()

    def wait(self):
        with self.lock:
            delay = self.interval - (time.monotonic() - self.last)
            if delay > 0:
                time.sleep(delay)
            self.last = time.monotonic()


def number(value, *, maximum: Decimal | None = None) -> str | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result < 0 or result > Decimal("1e100") or (maximum is not None and result > maximum):
            return None
        return format(result, "f")
    except (ValueError, InvalidOperation):
        return None


class MarketClient:
    _goplus_gate = RateGate(2.05)
    _dex_gate = RateGate(0.25)

    def __init__(self, timeout: float = 10):
        self.timeout = timeout

    def _get(self, url: str, gate: RateGate, params=None):
        gate.wait()
        try:
            response = requests.get(url, params=params, timeout=(3.05, self.timeout), allow_redirects=False)
            if response.status_code == 429:
                return failure("RATE_LIMITED", "데이터 제공자의 호출 한도에 도달했습니다.")
            if response.status_code != 200:
                return failure("UPSTREAM_HTTP_ERROR", "데이터 제공자의 응답 상태가 올바르지 않습니다.")
            return Success(data=response.json(parse_float=Decimal))
        except requests.Timeout:
            return failure("UPSTREAM_TIMEOUT", "공개 데이터 조회 시간이 초과되었습니다.")
        except requests.RequestException:
            return failure("UPSTREAM_UNAVAILABLE", "공개 데이터 제공자에 연결할 수 없습니다.")
        except ValueError:
            return failure("INVALID_RESPONSE", "공개 데이터 제공자의 JSON 응답이 유효하지 않습니다.")

    def get_pools(self, token_address: str, *, include_pool_ids: bool = False, chain_id: int = 1):
        """해당 Ethereum 토큰을 포함하는 관찰 후보 풀을 찾을 때 사용한다."""
        token_address = token_address.strip().lower()
        if not ADDRESS.fullmatch(token_address):
            return failure("INVALID_ARGUMENT", "올바른 Ethereum 토큰 주소가 필요합니다.")
        chain="bsc" if chain_id==56 else "ethereum"
        result = self._get(f"https://api.dexscreener.com/token-pairs/v1/{chain}/{token_address}", self._dex_gate)
        if isinstance(result, Failure):
            return result
        if not isinstance(result.data, list):
            return failure("INVALID_RESPONSE", "풀 목록 형식이 올바르지 않습니다.")
        pools = []
        seen = set()
        for row in result.data[:200]:
            if not isinstance(row, dict):
                continue
            base, quote = row.get("baseToken") or {}, row.get("quoteToken") or {}
            if not isinstance(base, dict) or not isinstance(quote, dict):
                continue
            addresses = [str(base.get("address", "")).lower(), str(quote.get("address", "")).lower()]
            pool_address = str(row.get("pairAddress", "")).lower()
            is_address=bool(ADDRESS.fullmatch(pool_address))
            is_pool_id=include_pool_ids and bool(re.fullmatch(r"0x[0-9a-f]{64}",pool_address))
            if row.get("chainId") != chain or token_address not in addresses or not (is_address or is_pool_id) or pool_address in seen:
                continue
            seen.add(pool_address)
            liquidity, volume = row.get("liquidity"), row.get("volume")
            liquidity = liquidity if isinstance(liquidity, dict) else {}
            volume = volume if isinstance(volume, dict) else {}
            target = base if addresses[0] == token_address else quote
            pools.append({
                "pool_address": pool_address, "token_address": token_address,
                "pool_identifier_type":"address" if is_address else "pool_id",
                "token_symbol": str(target.get("symbol", ""))[:50] or None,
                "base_symbol": str(base.get("symbol", ""))[:50],
                "quote_symbol": str(quote.get("symbol", ""))[:50],
                "base_address": addresses[0], "quote_address": addresses[1],
                "labels": row.get("labels",[]), "created_at": row.get("pairCreatedAt"),
                "dex": str(row.get("dexId", ""))[:60],
                "liquidity_usd": number(liquidity.get("usd")),
                "volume_h24": number(volume.get("h24")), "volume_h1": number(volume.get("h1")),
                "url": f"https://dexscreener.com/{chain}/{pool_address}",
                "source": "DEX Screener",
            })
        # 자료가 풍부한 풀부터 확인하되 투자 우선순위로 해석하지 않는다.
        pools.sort(key=lambda pool: Decimal(pool["liquidity_usd"] or "0"), reverse=True)
        if not pools:
            return failure("NO_POOLS", "제공자가 반환한 목록에서 해당 토큰의 Ethereum 풀을 확인하지 못했습니다.")
        return Success(data={
            "token_address": token_address, "chain_id": chain_id, "pools": pools,
            "queried_at": datetime.now(timezone.utc).isoformat(),
            "coverage": "제공자가 반환한 풀 목록만 포함하며 전체 DEX 풀의 완전한 목록은 아닙니다.",
            "source": "DEX Screener",
        })

    def get_candidates(self):
        """최신 프로필 피드에서 Ethereum 주소만 선별한다. 위험 순위나 체인 전체 목록이 아니다."""
        addresses=[]
        errors=[]
        feed_rows=0
        available=0
        for feed in ("latest","recent-updates"):
            result=self._get(f"https://api.dexscreener.com/token-profiles/{feed}/v1",self._dex_gate)
            if result.ok and not isinstance(result.data,list):result=failure("INVALID_RESPONSE","후보 목록 형식을 확인하지 못했습니다.")
            if not result.ok:
                errors.append({"feed":feed,**result.error.model_dump()})
                continue
            available+=1
            feed_rows+=len(result.data)
            for row in result.data[:200]:
                if not isinstance(row,dict) or row.get("chainId")!="ethereum":continue
                address=str(row.get("tokenAddress","")).lower()
                if ADDRESS.fullmatch(address) and address not in addresses:addresses.append(address)
        if not available:return failure(errors[0]["code"],"후보 피드를 조회하지 못했습니다.")
        return Success(data={"addresses":addresses,"feed_rows":feed_rows,"errors":errors,"source":"DEX Screener 최신·수정 프로필"})

    def get_security(self, token_address: str, *, chain_id: int = 1):
        """상위 10개 주소 보유 비율과 컨트랙트 권한 관련 제공자 정보를 확인할 때 사용한다."""
        token_address = token_address.strip().lower()
        if not ADDRESS.fullmatch(token_address):
            return failure("INVALID_ARGUMENT", "올바른 Ethereum 토큰 주소가 필요합니다.")
        result = self._get(f"https://api.gopluslabs.io/api/v1/token_security/{chain_id}", self._goplus_gate,
                           {"contract_addresses": token_address})
        if isinstance(result, Failure):
            return result
        body = result.data
        if not isinstance(body, dict) or str(body.get("code")) != "1" or not isinstance(body.get("result"), dict):
            return failure("UPSTREAM_ERROR", "GoPlus가 토큰 정보 조회 실패를 반환했습니다.")
        row = body["result"].get(token_address)
        if not isinstance(row, dict) or not row:
            return failure("NO_SECURITY_DATA", "해당 주소의 보유자·권한 정보를 확인하지 못했습니다.")
        holders = []
        limits = ["GoPlus의 분석·인덱싱 결과이며 동일 블록의 직접 검증 결과가 아닙니다."]
        raw_holders = row.get("holders")
        if isinstance(raw_holders, list):
            for item in raw_holders[:10]:
                if not isinstance(item, dict):
                    continue
                address = str(item.get("address", "")).lower()
                percent = number(item.get("percent"), maximum=Decimal(1))
                if ADDRESS.fullmatch(address) and percent is not None:
                    holders.append({
                        "address": address, "share": percent, "balance": number(item.get("balance")),
                        "tag": str(item.get("tag") or "")[:100],
                        "is_contract": {"0": False, "1": True}.get(str(item.get("is_contract"))),
                    })
        unique = len({holder["address"] for holder in holders}) == len(holders)
        complete = isinstance(raw_holders, list) and len(raw_holders) > 0 and len(holders) == min(10, len(raw_holders)) and unique
        if len(holders) < 10:
            try:
                complete = complete and int(row.get("holder_count", "-1")) == len(holders)
            except (TypeError, ValueError):
                complete = False
        with localcontext() as context:
            context.prec = 200
            if sum(Decimal(holder["share"]) for holder in holders) > 1:
                complete = False
        if not complete:
            limits.append("상위 10개 또는 전체 보유자 목록의 완전성을 확인하지 못했습니다.")
        permissions = {}
        for key in ("is_open_source", "is_proxy", "is_mintable", "transfer_pausable", "owner_change_balance", "can_take_back_ownership"):
            permissions[key] = {"0": False, "1": True}.get(str(row.get(key)))
        owner = row.get("owner_address")
        owner_known = isinstance(owner, str) and (owner == "" or bool(ADDRESS.fullmatch(owner)))
        return Success(data={
            "token_address": token_address, "chain_id": chain_id,
            "token_name": str(row.get("token_name") or "")[:100],
            "token_symbol": str(row.get("token_symbol") or "")[:50],
            "total_supply": number(row.get("total_supply")), "holders": holders,
            "holders_complete": complete, "holder_count": str(row.get("holder_count") or "")[:30] or None,
            "permissions": permissions, "owner_address": owner.lower() if owner_known else None,
            "owner_address_known": owner_known,
            "queried_at": datetime.now(timezone.utc).isoformat(),
            "source": "GoPlus", "limitations": limits,
        })
