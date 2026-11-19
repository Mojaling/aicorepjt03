from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

TokenAddress = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^0x[0-9a-fA-F]{40}$"),
    AfterValidator(str.lower),
]
Status = Literal["정상", "관찰 필요", "판정 불가"]
T = TypeVar("T")
ATTRIBUTION = "Powered by Etherscan.io APIs"


class ToolError(BaseModel):
    code: str
    message: str


class Success(BaseModel, Generic[T]):
    ok: Literal[True] = True
    data: T


class Failure(BaseModel):
    ok: Literal[False] = False
    error: ToolError


def failure(code: str, message: str) -> Failure:
    return Failure(error=ToolError(code=code, message=message))


class Transfer(BaseModel):
    transaction_hash: str
    block_number: int
    timestamp: int
    from_address: str
    to_address: str
    raw_value: str
    token_decimals: int
    amount: str
    raw: dict[str, Any]
    explorer_url: str | None = None


class TransferData(BaseModel):
    chain_id: Literal[1] = 1
    token_address: str
    window_start: datetime
    window_end: datetime
    start_block: int
    end_block: int
    transfers: list[Transfer]
    pages_fetched: int
    complete: bool
    limitations: list[str]
    source: str = ATTRIBUTION


class ContractData(BaseModel):
    chain_id: Literal[1] = 1
    token_address: str
    queried_at: datetime
    source_verified: bool
    contract_name: str | None
    is_proxy: bool | None
    implementation_address: str | None
    raw: dict[str, Any]
    source: str = ATTRIBUTION
    explorer_url: str | None = None


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token_address: TokenAddress
    user_query: str | None = Field(default=None, max_length=2000)
    large_transfer_min_amount: Decimal | None = Field(
        default=None,
        ge=Decimal("1e-255"),
        le=Decimal("1e78"),
        allow_inf_nan=False,
        description="토큰 수량 단위의 사용자 지정 관찰 기준. 생략 시 대량 여부는 판정 불가.",
    )


class Metric(BaseModel):
    name: str
    status: Status
    value: dict[str, Any] | None
    criterion: str
    limitations: list[str]


class AnalysisData(BaseModel):
    token_address: str
    chain_id: Literal[1] = 1
    as_of: datetime
    status: Status
    observed_signals: list[str]
    rationale: list[Metric]
    data_limitations: list[str]
    notice: str
    source: str = ATTRIBUTION

