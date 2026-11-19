from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas import TokenAddress, failure


class TokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token_address: TokenAddress


class TransferInput(TokenInput):
    hours: int = Field(default=24, ge=1, le=168)


class ToolRegistry:
    def __init__(self, etherscan, market):
        self.tools = {
            "find_token_pools": (TokenInput, market.get_pools, "관찰할 Ethereum DEX 풀 후보, 풀 주소, 거래량·유동성이 필요할 때 사용한다. 풀 후보 주소는 이후 관찰 범위에 쓴다.", "DEX Screener", "candidate"),
            "get_token_security": (TokenInput, market.get_security, "토큰의 상위 보유자 비중이나 owner·민팅·일시정지·프록시 정보가 필요할 때 사용한다. 누락값은 확인 불가다.", "GoPlus", "detail"),
            "get_token_transfers": (TransferInput, etherscan.get_recent_transfers, "Ethereum 토큰의 최근 전송 이벤트를 확인해야 할 때 사용한다. DEX 거래량이나 거래 의도를 의미하지 않는다.", "Etherscan", "support"),
            "get_contract_source": (TokenInput, etherscan.get_contract_source, "컨트랙트 소스 검증 여부와 프록시 메타데이터를 직접 확인해야 할 때 사용한다. 실제 모든 관리자 권한을 증명하지 않는다.", "Etherscan", "support"),
        }

    def specifications(self):
        return [{"type": "function", "function": {"name": name, "description": info[2], "parameters": info[0].model_json_schema()}} for name, info in self.tools.items()]

    def catalogue(self):
        return [{"name": name, "description": info[2], "input_schema": info[0].model_json_schema(), "provider": info[3], "role": info[4], "type": info[5] if len(info)>5 else "external_api", "success": {"ok": True, "data": {}}, "failure": {"ok": False, "error": {"code": "CODE", "message": "설명"}}} for name, info in self.tools.items()]

    def register_local(self, name, schema, function, description, provider, role):
        self.tools[name]=(schema,function,description,provider,role,"local_server_api")

    def call(self, name: str, arguments: dict):
        if name not in self.tools:
            return failure("UNKNOWN_TOOL", "등록되지 않은 도구입니다.")
        schema, function, *_ = self.tools[name]
        try:
            args = schema.model_validate(arguments).model_dump()
        except ValidationError:
            return failure("INVALID_ARGUMENT", "도구 입력이 명세와 일치하지 않습니다.")
        try:
            return function(**args)
        except Exception:
            return failure("TOOL_INTERNAL_ERROR", "도구 실행 중 오류가 발생했습니다.")
