from datetime import datetime, timezone
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.analysis import build_analysis
from app.config import get_settings
from app.schemas import AnalysisData, AnalyzeRequest, ContractData, Failure, Success, TokenAddress, TransferData, failure
from app.tools.bscscan import BscScanClient

app = FastAPI(
    title="BSC 토큰 이상 징후 모니터링 API",
    description="공개 데이터 조회를 검증하는 1차 최소 구성입니다. 데이터가 부족하면 판정 불가로 응답합니다.",
    version="0.1.0",
)


@lru_cache
def get_client() -> BscScanClient:
    return BscScanClient(get_settings())


Client = Annotated[BscScanClient, Depends(get_client)]
ERROR_RESPONSES = {code: {"model": Failure} for code in (422, 502, 503, 504)}


def tool_response(result: Success[Any] | Failure) -> Success[Any] | JSONResponse:
    if isinstance(result, Success):
        return result
    code = result.error.code
    status = 502
    if code in {"INVALID_ARGUMENT", "VALIDATION_ERROR"}:
        status = 422
    elif code in {"MISSING_API_KEY", "INVALID_API_KEY", "PLAN_REQUIRED", "RATE_LIMITED"}:
        status = 503
    elif code == "UPSTREAM_TIMEOUT":
        status = 504
    return JSONResponse(status_code=status, content=result.model_dump(mode="json"))


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    result = failure("VALIDATION_ERROR", "입력 형식·필수 필드·허용 범위를 확인하세요. /docs에서 요청 형식을 확인할 수 있습니다.")
    return JSONResponse(status_code=422, content=result.model_dump())


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    result = failure("HTTP_ERROR", "요청 경로 또는 HTTP 메서드를 확인하세요.")
    return JSONResponse(status_code=exc.status_code, content=result.model_dump(), headers=exc.headers)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/docs")


@app.get("/health", response_model=Success[dict[str, Any]], summary="서버 상태 확인")
def health() -> Success[dict[str, Any]]:
    return Success(data={
        "status": "ok", "chain_id": 56,
        "api_key_configured": bool(get_settings().api_key.get_secret_value()),
        "upstream_checked": False,
    })


@app.get(
    "/api/bsc/tokens/{token_address}/transfers",
    response_model=Success[TransferData] | Failure, responses=ERROR_RESPONSES,
    summary="BSC 토큰 최근 전송 내역 조회",
)
def transfers(
    token_address: TokenAddress, client: Client,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
):
    return tool_response(client.get_recent_transfers(token_address, hours))


@app.get(
    "/api/bsc/tokens/{token_address}/contract",
    response_model=Success[ContractData] | Failure, responses=ERROR_RESPONSES,
    summary="컨트랙트 소스 검증·프록시 정보 조회",
)
def contract(token_address: TokenAddress, client: Client):
    return tool_response(client.get_contract_source(token_address))


@app.post(
    "/api/analyze", response_model=Success[AnalysisData],
    responses={422: {"model": Failure}}, summary="조회 사실과 데이터 한계로 분석 응답 생성",
)
def analyze(request: AnalyzeRequest, client: Client) -> Success[AnalysisData]:
    """조회 실패도 데이터 한계에 기록하며, 필수 지표 부족 시 전체 상태는 판정 불가.

    user_query는 향후 Agent 연결용 문맥입니다. 현재는 주소·기간·판정 기준을 변경하지 않습니다.
    """
    as_of = datetime.now(timezone.utc).replace(microsecond=0)
    transfer_result = client.get_recent_transfers(request.token_address, 24, now=as_of)
    contract_result = client.get_contract_source(request.token_address)
    return Success(data=build_analysis(request, transfer_result, contract_result, as_of))

