from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.agent.llm import LLMFailure, LLMGateway
from app.config import get_settings
from app.domain import ChatRequest, Conditions, PlanDraft, PlanUpdate
from app.reporting import build_report
from app.runtime import Runtime, SessionBusy
from app.schemas import AnalysisData, AnalyzeRequest, ContractData, Failure, Success, TokenAddress, TransferData, failure
from app.tools.calendar import CalendarWindow, RegisterPlan
from app.tools.knowledge import SearchDocuments
from app.monitoring.policy import MonitorInput,POLICY
from app.monitoring.patterns import references
from app.detector.models import Hypothesis,CompileRequest,BacktestRequest,FEATURES


@asynccontextmanager
async def lifespan(application):
    # 테스트에서 다른 의존성을 대체하면 무관한 실제 수집기를 실행하지 않는다.
    factory=application.dependency_overrides.get(get_runtime)
    service=factory() if factory else get_runtime() if not application.dependency_overrides else None
    if service:
        service.monitoring.start()
        if hasattr(service,"detector"):service.detector.start()
    try:yield
    finally:
        if service:
            if hasattr(service,"detector"):service.detector.stop()
            service.monitoring.stop()
        if not factory:get_runtime.cache_clear()

app = FastAPI(title="CRIME COIN DETECTOR · 공개 데이터 행동 레이더", version="3.0.0",lifespan=lifespan,
              description="공개 데이터 기반 관찰 계획, 제약 판단·재계획, 실행 로그. 투자 조언이나 범죄 판단을 하지 않습니다.")
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type"])


@lru_cache
def get_runtime() -> Runtime:
    return Runtime()


def get_client():
    return get_runtime().etherscan


Service = Annotated[Runtime, Depends(get_runtime)]
Client = Annotated[Any, Depends(get_client)]
ERROR_RESPONSES = {code: {"model": Failure} for code in (422, 502, 503, 504)}


def tool_response(result):
    if isinstance(result, Success):
        return result
    code = result.error.code
    status = 502
    if code in {"INVALID_ARGUMENT", "VALIDATION_ERROR"}:
        status = 422
    elif code in {"MISSING_API_KEY", "INVALID_API_KEY", "PLAN_REQUIRED", "RATE_LIMITED","CALENDAR_NOT_CONFIGURED","CALENDAR_AUTH_ERROR","EMBEDDING_MISMATCH"}:
        status = 503
    elif code in {"NO_POOLS", "NO_SECURITY_DATA", "NOT_FOUND","NO_INDEX","NO_RESULT"}:
        status = 404
    elif code == "UPSTREAM_TIMEOUT":
        status = 504
    return JSONResponse(status_code=status, content=result.model_dump(mode="json"))


def api_error(status: int, code: str, message: str):
    return JSONResponse(status_code=status, content=failure(code, message).model_dump())


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _exc: RequestValidationError):
    return api_error(422, "VALIDATION_ERROR", "입력 형식·시각·수량·허용 범위를 확인하세요. /docs에서 요청 명세를 확인할 수 있습니다.")


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, exc: StarletteHTTPException):
    return api_error(exc.status_code, "HTTP_ERROR", "요청 경로 또는 HTTP 메서드를 확인하세요.")


@app.exception_handler(Exception)
async def internal_error(_request: Request, _exc: Exception):
    return api_error(500, "INTERNAL_ERROR", "요청을 처리하지 못했습니다. 기존 계획과 로그는 유지됩니다.")


@app.get("/health", response_model=Success[dict[str, Any]])
def health():
    settings = get_settings()
    return Success(data={"status": "ok", "service":"CRIME COIN DETECTOR","supported_chain_ids":[1,56],"chain_id": 1, "network": "ethereum",
                         "api_key_configured": bool(settings.api_key.get_secret_value()),
                         "llm_configured": settings.llm_configured, "llm_model": settings.llm_model or None,
                         "upstream_checked": False})


@app.get("/api/tools")
def tools(service: Service):
    return Success(data={"tools": service.registry.catalogue(), "graph": service.agent.graph.get_graph().draw_mermaid()})


@app.post("/api/llm/check")
def check_llm(service: Service):
    try:
        gateway = LLMGateway()
        calls = gateway.choose_tools("inspect", {"token_address": "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"},
                                     service.registry.specifications(), "이 토큰 컨트랙트의 소스 검증 여부만 확인해줘.")
        if any(call["name"] not in service.registry.tools for call in calls):
            raise LLMFailure("LLM_INVALID_OUTPUT", "등록되지 않은 Tool을 선택했습니다.")
        return Success(data={"connected": True, "tool_calling": True, "selected_tools": [call["name"] for call in calls],
                             "model": get_settings().llm_model, "external_tools_executed": False})
    except LLMFailure as exc:
        return api_error(503, exc.code, exc.message)


@app.get("/api/tokens/{token_address}/transfers", response_model=Success[TransferData] | Failure, responses=ERROR_RESPONSES)
def transfers(token_address: TokenAddress, client: Client, hours: Annotated[int, Query(ge=1, le=168)] = 24):
    return tool_response(client.get_recent_transfers(token_address, hours))


@app.get("/api/tokens/{token_address}/contract", response_model=Success[ContractData] | Failure, responses=ERROR_RESPONSES)
def contract(token_address: TokenAddress, client: Client):
    return tool_response(client.get_contract_source(token_address))


@app.get("/api/tokens/{token_address}/pools")
def pools(token_address: TokenAddress, service: Service):
    return tool_response(service.market.get_pools(token_address))


@app.get("/api/tokens/{token_address}/security")
def security(token_address: TokenAddress, service: Service):
    return tool_response(service.market.get_security(token_address))


@app.post("/api/analyze", response_model=Success[AnalysisData], responses={422: {"model": Failure}})
def analyze(request: AnalyzeRequest, service: Service):
    conditions = Conditions(token_address=request.token_address,
                            criteria={"large_transfer_amount": request.large_transfer_min_amount})
    results = {name: service.registry.call(name, {"token_address": request.token_address}).model_dump(mode="json") for name in (
        "find_token_pools","get_token_security","get_token_transfers","get_contract_source",
    )}
    pool_data = results.get("find_token_pools", {})
    pool = pool_data["data"]["pools"][0] if pool_data.get("ok") else None
    now = datetime.now(timezone.utc)
    baseline = service.store.snapshot_before(request.token_address, pool["pool_address"], now - timedelta(hours=24)) if pool else None
    report = build_report(conditions, results, pool, baseline, now)
    if pool:
        service.store.add_snapshot(request.token_address, pool, now)
    return Success(data=report)


@app.post("/api/chat", status_code=202)
def chat(request: ChatRequest, service: Service):
    try:
        return Success(data=service.submit(request))
    except SessionBusy:
        return api_error(409, "SESSION_BUSY", "같은 대화의 이전 실행이 진행 중입니다. 완료 후 요청하세요.")


@app.get("/api/sessions/{session_id}")
def session(session_id: str, service: Service):
    if not session_id.replace("_", "").replace("-", "").isalnum() or len(session_id) > 64:
        return api_error(422, "INVALID_ARGUMENT", "유효한 대화 식별자를 입력하세요.")
    return Success(data=service.store.get_session(session_id))


@app.get("/api/runs")
def runs(service: Service, session_id: str | None = None):
    return Success(data=service.store.list_runs(session_id))


@app.get("/api/runs/{run_id}")
def run(run_id: str, service: Service):
    value = service.store.get_run(run_id)
    if value is None:
        return api_error(404, "NOT_FOUND", "실행 기록을 찾을 수 없습니다.")
    return Success(data={"run": value, "events": service.store.get_events(run_id)})


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str, service: Service):
    value = service.store.get_run(run_id)
    if not value:
        return api_error(404, "NOT_FOUND", "실행 기록을 찾을 수 없습니다.")
    if value["status"] in {"pending", "running"}:
        return api_error(409, "RUN_ACTIVE", "진행 중인 실행은 완료 후 삭제할 수 있습니다.")
    service.store.delete_run(run_id)
    return Success(data={"deleted": True})


@app.get("/api/runs/{run_id}/outputs/{tool_name}")
def tool_output(run_id: str, tool_name: str, service: Service, event_id: int | None = Query(default=None,ge=1)):
    response = service.store.get_tool_response(run_id, tool_name, event_id)
    if response is None:
        return api_error(404, "NOT_FOUND", "저장된 도구 응답을 찾을 수 없습니다.")
    return Success(data={"run_id": run_id, "tool": tool_name, "response": response})


@app.get("/api/logs")
def log_sessions(service: Service):
    return Success(data=service.store.list_log_sessions())


@app.get("/api/logs/{session_id}")
def logs(session_id: str, service: Service):
    values = service.store.list_runs(session_id)
    return Success(data=[{"run": service.store.get_run(item["id"]), "events": service.store.get_events(item["id"])} for item in reversed(values)])


@app.delete("/api/logs/{session_id}")
def delete_logs(session_id: str, service: Service):
    if not service.store.delete_session_logs(session_id):
        return api_error(409, "RUN_ACTIVE", "진행 중인 실행이 있는 대화의 로그는 삭제할 수 없습니다.")
    return Success(data={"deleted": True})


@app.get("/api/plans")
def plans(service: Service):
    return Success(data=service.store.list_plans())


@app.post("/api/plans", status_code=201)
def create_plan(request: PlanDraft, service: Service):
    return Success(data=service.store.save_plan(request))


@app.get("/api/plans/{plan_id}")
def plan(plan_id: str, service: Service):
    value = service.store.get_plan(plan_id)
    return Success(data=value) if value else api_error(404, "NOT_FOUND", "관찰 계획을 찾을 수 없습니다.")


@app.put("/api/plans/{plan_id}")
def update_plan(plan_id: str, request: PlanUpdate, service: Service):
    if not service.store.get_plan(plan_id):
        return api_error(404, "NOT_FOUND", "관찰 계획을 찾을 수 없습니다.")
    return Success(data=service.store.save_plan(request, plan_id))


@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: str, service: Service):
    if not service.store.delete_plan(plan_id):
        return api_error(404, "NOT_FOUND", "관찰 계획을 찾을 수 없습니다.")
    return Success(data={"deleted": True})


@app.post("/api/plans/{plan_id}/check", status_code=202)
def check_plan(plan_id: str, service: Service):
    plan = service.store.get_plan(plan_id)
    if not plan:
        return api_error(404, "NOT_FOUND", "관찰 계획을 찾을 수 없습니다.")
    request = ChatRequest(mode="structured", intent="inspect", message="저장된 계획의 현재 상태 점검", conditions=Conditions(
        token_address=plan["token_address"], preferred_pool=plan["pool_address"], criteria=plan["criteria"], require_volume=plan["require_volume"],
    ))
    return Success(data=service.submit(request))


@app.get("/api/integrations")
def integrations(service: Service):
    return Success(data={"architecture":service.settings.agent_architecture,"worker_llm_enabled":service.settings.worker_llm_enabled,
                         "worker_max_retries":service.settings.worker_max_retries,"calendar":service.calendar.status(),"knowledge":service.knowledge.status()})


@app.get("/api/runs/{run_id}/audit")
def execution_audit(run_id: str,service: Service):
    if not service.store.get_run(run_id): return api_error(404,"NOT_FOUND","실행 기록을 찾을 수 없습니다.")
    return Success(data=service.store.latest_evaluation(run_id) or {"status":"판정 불가","findings":[],"diagnosis":None,"llm_calls":0})


@app.post("/api/knowledge/search")
def knowledge_search(request: SearchDocuments,service: Service):
    return tool_response(service.knowledge.search(**request.model_dump()))


@app.get("/api/calendar/events")
def calendar_events(service: Service,starts_at: datetime,ends_at: datetime):
    try:
        window=CalendarWindow(starts_at=starts_at,ends_at=ends_at)
    except ValueError:
        return api_error(422,"INVALID_ARGUMENT","시간대가 있는 31일 이하의 조회 기간을 입력하세요.")
    return tool_response(service.calendar.get_events(**window.model_dump()))


@app.post("/api/calendar/registrations",status_code=201)
def register_calendar(request: RegisterPlan,service: Service):
    return tool_response(service.calendar.register_plan(request.plan_id))


@app.get("/api/monitors")
def monitors(service: Service):
    values=service.monitoring.store.list()
    return Success(data={"monitors":values,"interval_seconds":service.settings.monitor_interval_seconds,
                         "max_tokens":service.settings.monitor_max_tokens,"policy":POLICY,
                         "discovery":service.monitoring.store.discovery(),
                         "collector_running":bool(service.monitoring.thread and service.monitoring.thread.is_alive())})


@app.post("/api/monitors",status_code=202)
def add_monitor(request: MonitorInput,service: Service):
    try:return Success(data=service.monitoring.add(request.token_address))
    except ValueError as exc:return api_error(409,"MONITOR_LIMIT",str(exc))


@app.get("/api/monitors/{identifier}")
def monitor_detail(identifier: str,service: Service):
    value=service.monitoring.detail(identifier)
    return Success(data=value) if value else api_error(404,"NOT_FOUND","관찰 대상을 찾을 수 없습니다.")


@app.post("/api/monitors/{identifier}/collect",status_code=202)
def collect_monitor(identifier: str,service: Service):
    value=service.monitoring.store.get(identifier)
    if not value:return api_error(404,"NOT_FOUND","관찰 대상을 찾을 수 없습니다.")
    if not value["enabled"]:return api_error(409,"MONITOR_PAUSED","관찰을 재개한 뒤 수집하세요.")
    service.monitoring.store.request(identifier)
    service.monitoring.changed.set()
    return Success(data={"queued":True})


@app.post("/api/monitors/{identifier}/pause")
def pause_monitor(identifier: str,service: Service):
    if not service.monitoring.store.get(identifier):return api_error(404,"NOT_FOUND","관찰 대상을 찾을 수 없습니다.")
    service.monitoring.store.enable(identifier,False,service.settings.monitor_max_tokens)
    return Success(data={"enabled":False})


@app.post("/api/monitors/{identifier}/resume",status_code=202)
def resume_monitor(identifier: str,service: Service):
    if not service.monitoring.store.get(identifier):return api_error(404,"NOT_FOUND","관찰 대상을 찾을 수 없습니다.")
    try:service.monitoring.store.enable(identifier,True,service.settings.monitor_max_tokens)
    except ValueError as exc:return api_error(409,"MONITOR_LIMIT",str(exc))
    service.monitoring.changed.set()
    return Success(data={"enabled":True})


@app.get("/api/reference-cases")
def reference_cases():return Success(data={"cases":references(),"notice":"사례의 공통 이벤트 구조를 비교합니다. 통계적 유사도·범죄 확률·새 토큰의 법적 판단이 아닙니다."})


@app.post("/api/discovery/{action}",status_code=202)
def toggle_discovery(action: str,service: Service):
    if action not in {"start","stop"}:return api_error(422,"INVALID_ARGUMENT","start 또는 stop을 지정하세요.")
    state=service.monitoring.store.discovery(action=="start")
    service.monitoring.changed.set()
    return Success(data=state)


@app.get("/api/detector/status")
def detector_status(service:Service):
    return Success(data=service.detector.status())


@app.post("/api/detector/start")
def detector_start(service:Service):
    return Success(data=service.detector.control(True))


@app.post("/api/detector/pause")
def detector_pause(service:Service):
    return Success(data=service.detector.control(False))


@app.get("/api/detector/candidates")
def detector_candidates(service:Service):
    return Success(data=service.detector.candidates())


@app.get("/api/detector/assets/{asset_id}")
def detector_asset(asset_id:str,service:Service):
    value=service.detector.asset(asset_id)
    if not value:return api_error(404,"NOT_FOUND","수집된 자산이 없습니다. 먼저 자동 탐색을 시작하세요.")
    return Success(data=value)


@app.get("/api/detector/rules")
def detector_rules(service:Service):
    return Success(data={"rules":service.detector.store.rules(),"features":FEATURES})


@app.post("/api/detector/rules")
def detector_save_rule(request:Hypothesis,service:Service):
    return Success(data=service.detector.store.save_rule(request.model_dump(mode="json")))


@app.post("/api/detector/compile")
def detector_compile(request:CompileRequest,service:Service):
    try:return Success(data=service.detector.compile(request.narrative))
    except LLMFailure as exc:return api_error(503,exc.code,exc.message)


@app.put("/api/detector/rules/{rule_id}")
def detector_update_rule(rule_id:str,request:Hypothesis,service:Service):
    if not any(r["id"]==rule_id for r in service.detector.store.rules()):return api_error(404,"NOT_FOUND","저장된 가설이 없습니다.")
    return Success(data=service.detector.store.save_rule({**request.model_dump(mode="json"),"id":rule_id}))


@app.post("/api/detector/backtest")
def detector_backtest(request:BacktestRequest,service:Service):
    value=service.detector.backtest(request.asset_id,request.rule_id)
    return Success(data=value) if value else api_error(404,"NOT_FOUND","자산 이력 또는 가설을 찾을 수 없습니다.")


@app.get("/api/detector/backtests")
def detector_backtests(service:Service):
    return Success(data=service.detector.store.backtests())


@app.get("/api/detector/backtests/{identifier}")
def detector_saved_backtest(identifier:str,service:Service):
    value=service.detector.store.backtest(identifier)
    return Success(data=value) if value else api_error(404,"NOT_FOUND","저장한 재생 결과가 없습니다.")


@app.get('/api/patterns/status')
def patterns_status(service:Service):return Success(data=service.detector.patterns.status())


@app.get('/api/patterns/cases')
def patterns_cases(service:Service):
    patterns=service.detector.patterns
    return Success(data={'cases':patterns.store.cases(),'status':patterns.status(),'documented_sources':references()})


@app.get('/api/patterns/cases/{identifier}')
def patterns_case(identifier:str,service:Service):
    case=next((c for c in service.detector.patterns.store.cases(include_frames=True) if c['id']==identifier),None)
    return Success(data=case) if case else api_error(404,'NOT_FOUND','저장된 사례가 없습니다.')


@app.get('/api/patterns/evaluation')
def patterns_evaluation(service:Service):
    latest=service.detector.patterns.store.latest()
    return Success(data=latest) if latest else api_error(404,'NOT_FOUND','평가 전입니다. 사례 라이브러리를 먼저 구축합니다.')


@app.post('/api/patterns/rebuild')
def patterns_rebuild(service:Service):
    service.detector.patterns.request()
    return Success(data=service.detector.patterns.status())


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True), name="frontend")
