"""Ethereum 조회 전용 도구. 전송이나 서명, 투자·범죄 판단을 수행하지 않는다."""

import re
import time
from datetime import datetime, timezone
from threading import Lock
from typing import Any

import requests

from app.config import Settings
from app.schemas import ContractData, Failure, Success, Transfer, TransferData, failure

API_URL = "https://api.etherscan.io/v2/api"
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
TX_HASH = re.compile(r"0x[0-9a-fA-F]{64}")


def unsigned_integer(value: Any, max_digits: int = 78) -> int:
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) > max_digits:
        raise ValueError("Invalid unsigned integer")
    return int(value)


def token_amount(raw_value: int, decimals: int) -> str:
    """정수 원본을 부동소수점/Decimal 반올림 없이 토큰 단위 문자열로 변환."""
    digits = str(raw_value).rjust(decimals + 1, "0")
    if decimals == 0:
        return digits
    return (digits[:-decimals] + "." + digits[-decimals:]).rstrip("0").rstrip(".")


class EtherscanClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = Lock()
        self._last_request = 0.0

    def _request(self, module: str, action: str, **params: Any) -> Success[Any] | Failure:
        key = self.settings.api_key.get_secret_value()
        if not key:
            return failure("MISSING_API_KEY", ".env의 ETHERSCAN_API_KEY를 설정하세요.")

        # 한 프로세스 내 요청 간격을 공유한다. 다중 worker 전역 제한은 별도 구현이 필요하다.
        with self._lock:
            delay = self.settings.request_interval_seconds - (time.monotonic() - self._last_request)
            if delay > 0:
                time.sleep(delay)
            self._last_request = time.monotonic()
        try:
            response = requests.get(
                API_URL,
                params={"chainid": 1, "module": module, "action": action, **params, "apikey": key},
                timeout=(3.05, self.settings.timeout_seconds),
                allow_redirects=False,
            )
        except requests.Timeout:
            return failure("UPSTREAM_TIMEOUT", "온체인 데이터 제공자 응답 시간이 초과되었습니다.")
        except requests.RequestException:
            # 예외 문자열에는 API 키가 포함된 URL이 있을 수 있어 반환하지 않는다.
            return failure("UPSTREAM_UNAVAILABLE", "온체인 데이터 제공자에 연결하지 못했습니다.")

        if response.status_code == 429:
            return failure("RATE_LIMITED", "데이터 제공자의 호출 한도를 초과했습니다.")
        if 300 <= response.status_code < 400:
            return failure("UPSTREAM_REDIRECT", "데이터 제공자가 API 요청을 리디렉션했습니다.")
        if response.status_code != 200:
            return failure("UPSTREAM_HTTP_ERROR", "데이터 제공자가 HTTP 오류를 반환했습니다.")
        try:
            body = response.json()
        except ValueError:
            return failure("INVALID_RESPONSE", "데이터 제공자의 응답이 JSON 형식이 아닙니다.")
        if not isinstance(body, dict) or "result" not in body:
            return failure("INVALID_RESPONSE", "데이터 제공자의 응답 형식이 올바르지 않습니다.")
        if module=="proxy" and body.get("jsonrpc")=="2.0" and "error" not in body:
            return Success(data=body["result"])
        if body.get("status") == "1":
            return Success(data=body["result"])

        # 빈 전송 목록과 인증/요금제/호출 제한 실패를 구분한다.
        if (
            action == "tokentx"
            and body.get("status") == "0"
            and str(body.get("message", "")).lower() == "no transactions found"
            and body["result"] == []
        ):
            return Success(data=[])
        detail = (str(body.get("message", "")) + " " + str(body["result"])).lower()
        if "invalid api key" in detail or "missing api key" in detail:
            return failure("INVALID_API_KEY", "Etherscan V2 API 키가 유효하지 않습니다.")
        if "rate limit" in detail or "limit reached" in detail:
            return failure("RATE_LIMITED", "데이터 제공자의 호출 한도를 초과했습니다.")
        if any(term in detail for term in ("upgrade", "paid", "pro endpoint", "subscription")):
            return failure("PLAN_REQUIRED", "현재 API 요금제에서 이 체인 또는 조회 기능을 사용할 수 없습니다.")
        if "timeout" in detail or "time out" in detail:
            return failure("UPSTREAM_TIMEOUT", "데이터 제공자의 조회 시간이 초과되었습니다.")
        # 공급자 원문은 키나 내부 요청 정보가 있을 수 있어 외부에 노출하지 않는다.
        return failure("UPSTREAM_ERROR", "데이터 제공자가 조회 실패를 반환했습니다.")

    def _block_at(self, timestamp: int) -> Success[int] | Failure:
        result = self._request("block", "getblocknobytime", timestamp=timestamp, closest="before")
        if isinstance(result, Failure):
            return result
        try:
            block_number = unsigned_integer(result.data, 20)
        except ValueError:
            return failure("INVALID_RESPONSE", "블록 번호를 확인할 수 없습니다.")
        return Success(data=block_number)

    def get_recent_transfers(
        self, token_address: str, hours: int = 24, *, now: datetime | None = None
    ) -> Success[TransferData] | Failure:
        """토큰 주소와 기간으로 전송 이벤트 조회. 원본, 수량, 조회 범위·완전성을 반환.

        조회 실패는 오류 코드로 반환한다. 전송량을 DEX 거래량으로 해석하지 않는다.
        """
        token_address = token_address.strip().lower()
        if not ADDRESS.fullmatch(token_address) or not 1 <= hours <= 168:
            return failure("INVALID_ARGUMENT", "토큰 주소와 조회 기간(1~168시간)을 확인하세요.")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            return failure("INVALID_ARGUMENT", "조회 시각에는 시간대가 필요합니다.")
        end = int(now.timestamp())
        start = end - hours * 3600
        start_block = self._block_at(start)
        if isinstance(start_block, Failure):
            return start_block
        end_block = self._block_at(end)
        if isinstance(end_block, Failure):
            return end_block
        if start_block.data > end_block.data:
            return failure("INVALID_RESPONSE", "조회 시작·종료 블록 범위가 올바르지 않습니다.")

        transfers: list[Transfer] = []
        complete = False
        previous_rows = None
        for page in range(1, self.settings.max_pages + 1):
            result = self._request(
                "account", "tokentx", contractaddress=token_address,
                startblock=start_block.data, endblock=end_block.data,
                page=page, offset=self.settings.page_size, sort="asc",
            )
            if isinstance(result, Failure):
                return result
            rows = result.data
            if not isinstance(rows, list) or len(rows) > self.settings.page_size:
                return failure("INVALID_RESPONSE", "전송 내역 응답 형식이 올바르지 않습니다.")
            if rows and rows == previous_rows:
                return failure("INVALID_RESPONSE", "페이지가 반복되어 전송 횟수를 확정할 수 없습니다.")
            previous_rows = rows
            try:
                for row in rows:
                    timestamp = unsigned_integer(row["timeStamp"], 20)
                    block = unsigned_integer(row["blockNumber"], 20)
                    value = unsigned_integer(row["value"])
                    decimals = unsigned_integer(row["tokenDecimal"], 3)
                    if (
                        row["contractAddress"].lower() != token_address
                        or not ADDRESS.fullmatch(row["from"])
                        or not ADDRESS.fullmatch(row["to"])
                        or not TX_HASH.fullmatch(row["hash"])
                        or not start_block.data <= block <= end_block.data
                        or not 0 <= value < 2**256
                        or not 0 <= decimals <= 255
                        or timestamp < 0
                    ):
                        raise ValueError("Invalid transfer")
                    # closest=before로 포함된 시작 경계 블록은 타임스탬프로 재필터링한다.
                    if start <= timestamp <= end:
                        transfers.append(Transfer(
                            transaction_hash=row["hash"], block_number=block, timestamp=timestamp,
                            from_address=row["from"].lower(), to_address=row["to"].lower(),
                            raw_value=str(value), token_decimals=decimals,
                            amount=token_amount(value, decimals), raw=row,
                            explorer_url=f"https://etherscan.io/tx/{row['hash']}",
                        ))
            except (KeyError, TypeError, ValueError, AttributeError):
                return failure("INVALID_RESPONSE", "전송 내역의 필수 값이 누락되었거나 유효하지 않습니다.")
            if len(rows) < self.settings.page_size:
                complete = True
                break
        if len({item.token_decimals for item in transfers}) > 1:
            return failure("INVALID_RESPONSE", "동일 토큰의 소수 자릿수가 일치하지 않습니다.")

        limitations = [
            "제공자가 인덱싱한 전송 이벤트 기준이며 최신 블록 지연·체인 재구성은 반영되지 않을 수 있습니다.",
            "주소의 실제 운영 주체, 전송 목적 및 DEX 거래량은 확인하지 않습니다.",
        ]
        if not complete:
            limitations.append("최대 페이지 수에 도달했습니다. 집계값은 확인된 범위의 하한입니다.")
        if not transfers:
            limitations.append("빈 전송 목록만으로 토큰 컨트랙트의 존재·유효성을 확인할 수 없습니다.")
        return Success(data=TransferData(
            token_address=token_address,
            window_start=datetime.fromtimestamp(start, timezone.utc),
            window_end=datetime.fromtimestamp(end, timezone.utc),
            start_block=start_block.data, end_block=end_block.data,
            transfers=transfers, pages_fetched=page, complete=complete, limitations=limitations,
        ))

    def get_contract_source(self, token_address: str) -> Success[ContractData] | Failure:
        """탐색기의 컨트랙트 소스 검증·프록시 메타데이터 조회. 실제 권한은 확정하지 않음."""
        token_address = token_address.strip().lower()
        if not ADDRESS.fullmatch(token_address):
            return failure("INVALID_ARGUMENT", "올바른 토큰 컨트랙트 주소를 입력하세요.")
        result = self._request("contract", "getsourcecode", address=token_address)
        if isinstance(result, Failure):
            return result
        if not isinstance(result.data, list) or len(result.data) != 1 or not isinstance(result.data[0], dict):
            return failure("INVALID_RESPONSE", "컨트랙트 메타데이터를 확인할 수 없습니다.")
        row = result.data[0]
        if not isinstance(row.get("SourceCode"), str):
            return failure("INVALID_RESPONSE", "컨트랙트 소스 검증 정보를 확인할 수 없습니다.")
        if not isinstance(row.get("ContractName", ""), str) or row.get("Proxy") not in (None, "", "0", "1"):
            return failure("INVALID_RESPONSE", "컨트랙트 이름 또는 프록시 정보 형식이 올바르지 않습니다.")
        implementation = row.get("Implementation") or None
        if implementation is not None and (not isinstance(implementation, str) or not ADDRESS.fullmatch(implementation)):
            return failure("INVALID_RESPONSE", "프록시 구현 주소 형식이 올바르지 않습니다.")
        return Success(data=ContractData(
            token_address=token_address, queried_at=datetime.now(timezone.utc),
            source_verified=bool(row["SourceCode"].strip()),
            contract_name=row.get("ContractName") or None,
            is_proxy={"0": False, "1": True}.get(row.get("Proxy")),
            implementation_address=implementation,
            explorer_url=f"https://etherscan.io/address/{token_address}#code",
            raw=row,
        ))
