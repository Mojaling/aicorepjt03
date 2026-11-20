import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from app.agent.llm import LLMFailure, LLMGateway
from app.config import get_settings
from app.domain import Conditions, PlanDraft
from app.reporting import build_report, comparison_tolerance_seconds
from app.agent.messages import Task, TaskList, KnowledgeAnswer
from app.agent.planner import PlannerAgent
from app.agent.worker import WorkerAgent


class State(TypedDict, total=False):
    run_id: str
    session_id: str
    request: dict
    conditions: dict
    intent: str
    tools: list
    results: dict
    cache: dict
    checks: list
    replan_count: int
    candidate_index: int
    interval: int
    interval_attempts: list
    need_replan: bool
    change: dict
    stop_reason: str
    missing: list
    error: dict
    llm_calls: int
    result: dict
    status: str
    pool: dict
    task_list: dict
    work_results: list
    worker_requests: list
    audit: dict
    handled_findings: list
    repair_pending: bool
    worker_llm_calls: int
    logger_llm_calls: int
    excluded_candidates: list


def merge_conditions(previous: dict, updates: dict) -> dict:
    merged = {**previous, **{key: value for key, value in updates.items() if key != "criteria"}}
    if "criteria" in updates:
        merged["criteria"] = {**previous.get("criteria", {}), **updates["criteria"]}
    return Conditions.model_validate(merged).model_dump(mode="json")


class ObservationAgent:
    def __init__(self, store, bus, registry, llm=None, max_replans=None, *, settings=None, logger=None):
        self.store, self.bus, self.registry = store, bus, registry
        self.llm = llm or LLMGateway()
        self.settings=settings or get_settings()
        self.logger=logger
        self.max_replans = get_settings().max_replans if max_replans is None else max_replans
        builder = StateGraph(State)
        for name, function in (("analyze", self.analyze), ("plan", self.plan), ("execute", self.execute),
                               ("verify",self.verify),("evaluate", self.evaluate), ("replan", self.replan), ("respond", self.respond)):
            builder.add_node(name, self.wrap(name, function))
        builder.add_edge(START, "analyze")
        builder.add_conditional_edges("analyze", lambda s: "respond" if s.get("error") or s.get("missing") or s["intent"] == "help" else "plan")
        builder.add_conditional_edges("plan", lambda s: "respond" if s.get("error") else "execute")
        builder.add_conditional_edges("execute",lambda s: "verify" if self.settings.agent_architecture=="planner_worker" else "evaluate")
        builder.add_edge("verify","evaluate")
        builder.add_conditional_edges("evaluate", lambda s: "replan" if s.get("need_replan") else "respond")
        builder.add_conditional_edges("replan", lambda s: "respond" if s.get("stop_reason") else "plan")
        builder.add_edge("respond", END)
        self.graph = builder.compile()

    def event(self, state, kind: str, stage: str, **payload):
        self.bus.publish(state["run_id"], state["session_id"], kind, stage, payload)

    def wrap(self, name, function):
        def node(state):
            state = dict(state)
            self.event(state, "stage_enter", name)
            started = time.perf_counter()
            try:
                return function(state)
            finally:
                self.event(state, "stage_exit", name, duration_ms=round((time.perf_counter() - started) * 1000))
        return node

    def run(self, run_id: str, session_id: str, request: dict):
        self.store.finish_run(run_id, "running")
        initial = State(run_id=run_id, session_id=session_id, request=request, results={}, cache={}, checks=[],
                        replan_count=0, candidate_index=0, interval_attempts=[], llm_calls=0,worker_llm_calls=0,logger_llm_calls=0,
                        handled_findings=[],repair_pending=False,excluded_candidates=[],worker_requests=[],work_results=[])
        try:
            state = self.graph.invoke(initial, {"recursion_limit": 50})
            self.audit(state)
            state["result"]["execution_audit"]=state.get("audit")
            state["result"]["llm_calls"]=state["llm_calls"]
            state["result"]["agent_llm_calls"]={"Planner":state["llm_calls"]-state["worker_llm_calls"]-state["logger_llm_calls"],"Worker":state["worker_llm_calls"],"LoggingAgent":state["logger_llm_calls"]}
            self.store.finish_run(run_id, state["status"], state["result"])
        except Exception:
            self.event(initial, "run_failed", "runtime", code="INTERNAL_ERROR", reason="실행을 완료하지 못했습니다. 기존 계획과 로그는 유지됩니다.")
            self.store.finish_run(run_id, "failed", {"answer": "실행 중 오류가 발생했습니다. 실행 로그를 확인하세요.", "error": {"code": "INTERNAL_ERROR"}})

    def analyze(self, state):
        request = state["request"]
        session = self.store.get_session(state["session_id"])
        previous = session["conditions"]
        try:
            if request["mode"] == "structured":
                updates = request.get("conditions") or {}
                state["intent"] = request.get("intent", "plan")
                reason = "사용자가 입력한 구조화된 조건을 적용했습니다. 이 모드는 LLM을 호출하지 않습니다."
            else:
                state["llm_calls"] += 1
                parsed = self.llm.parse(request["message"], previous, session["messages"])
                updates, state["intent"], reason = parsed["updates"], parsed["intent"], parsed["reason"]
                mentioned = {value.lower() for value in re.findall(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])", request["message"])}
                parsed_token = updates.get("token_address")
                if parsed_token and parsed_token.lower() not in mentioned and parsed_token.lower() != previous.get("token_address"):
                    raise LLMFailure("LLM_INVALID_OUTPUT", "사용자 입력이나 이전 대화에서 확인할 수 없는 토큰 주소가 반환되었습니다.")
                if state["intent"] in {"plan","inspect"} and len(mentioned) == 1 and (parsed_token or previous.get("token_address")) not in mentioned:
                    raise LLMFailure("LLM_INVALID_OUTPUT", "명시한 토큰 주소와 분석된 주소가 일치하지 않습니다.")
            state["conditions"] = merge_conditions(previous, updates)
            self.event(state, "decision", "analyze", intent=state["intent"], reason=reason,
                       conditions=state["conditions"], llm_used=request["mode"] == "agent")
            conditions = Conditions.model_validate(state["conditions"])
            missing = []
            if state["intent"] in {"plan","inspect"} and not conditions.token_address:
                missing.append("토큰 컨트랙트 주소")
            if state["intent"] == "plan":
                for name, label in (("starts_at", "관찰 시작 날짜·시각"), ("ends_at", "관찰 종료 날짜·시각"), ("interval_minutes", "희망 점검 주기")):
                    if getattr(conditions, name) is None:
                        missing.append(label)
                if conditions.starts_at and conditions.ends_at:
                    duration = (conditions.ends_at - conditions.starts_at).total_seconds()
                    if duration <= 0 or duration > 7 * 86400:
                        missing.append("0초 초과, 7일 이하의 올바른 관찰 기간")
            if state["intent"]=="calendar_list":
                if not conditions.starts_at or not conditions.ends_at: missing.append("일정을 조회할 시작·종료 시각")
            if state["intent"]=="calendar_register":
                if not conditions.saved_plan_id: missing.append("저장된 계획 식별자")
                elif conditions.saved_plan_id not in request["message"]:
                    missing.append("등록할 계획 식별자의 명시적 확인")
            state["missing"] = missing
            state["interval"] = conditions.interval_minutes or 10
        except LLMFailure as exc:
            state["error"] = {"code": exc.code, "message": exc.message}
            self.event(state, "decision", "analyze", reason=exc.message, code=exc.code)
        except ValidationError:
            state["error"] = {"code": "INVALID_CONDITIONS", "message": "조건의 주소·시각·수량 형식을 확인하세요. 누락 조건은 추정하지 않습니다."}
        return state

    def plan(self, state):
        if state.get("tools"):
            self.event(state, "decision", "plan", reason="재계획에서는 이미 확보한 Tool 결과를 재사용합니다.", tools=[tool["name"] for tool in state["tools"]])
            self.build_tasks(state)
            return state
        selected = None
        try:
            if state["request"]["mode"] == "structured":
                names = ["find_token_pools", "get_token_security", "get_token_transfers", "get_contract_source"]
                tools = [{"name": name, "arguments": {"token_address": state["conditions"]["token_address"]}} for name in names]
                if state["intent"]=="knowledge": tools=[{"name":"search_documents","arguments":{"query":state["request"]["message"]}}]
                if state["intent"]=="calendar_list": tools=[]
                if state["intent"]=="calendar_register": tools=[{"name":"register_calendar_plan","arguments":{"plan_id":state["conditions"]["saved_plan_id"]}}]
                if state["intent"]=="calendar_list" or (state["intent"]=="plan" and state["conditions"].get("check_calendar")):
                    tools.append({"name":"get_calendar_events","arguments":{key:state["conditions"][key] for key in ("starts_at","ends_at")}})
            else:
                state["llm_calls"] += 1
                context=state["request"]["message"]
                if state.get("worker_requests"):
                    context+="\nWorker의 계획 변경 요청: "+" / ".join(item["reason"] for item in state["worker_requests"])
                tools = self.llm.choose_tools(state["intent"], state["conditions"], self.registry.specifications(), context)
                selected = [tool.get("name") if isinstance(tool, dict) else None for tool in tools]
            unique = []
            for tool in tools:
                if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
                    raise LLMFailure("INVALID_TOOL_PLAN", "도구 계획의 형식이 명세와 일치하지 않습니다.")
                name = tool["name"]
                if name not in self.registry.tools:
                    raise LLMFailure("INVALID_TOOL_PLAN", "등록되지 않은 도구가 선택되었습니다.")
                try:
                    arguments = self.registry.tools[name][0].model_validate(tool.get("arguments")).model_dump(mode="json")
                except ValidationError:
                    raise LLMFailure("INVALID_TOOL_PLAN", "도구 입력이 등록된 스키마와 일치하지 않습니다.") from None
                if "token_address" in arguments and arguments["token_address"] != state["conditions"]["token_address"]:
                    raise LLMFailure("INVALID_TOOL_PLAN", "도구 계획이 확정된 토큰 주소 또는 등록 도구와 일치하지 않습니다.")
                if name == "get_token_transfers" and arguments.get("hours", 24) != 24:
                    raise LLMFailure("INVALID_TOOL_PLAN", "전송 조회 기간은 최근 24시간으로 고정되어 있습니다.")
                if name=="register_calendar_plan" and (state["intent"]!="calendar_register" or arguments["plan_id"]!=state["conditions"].get("saved_plan_id")):
                    raise LLMFailure("INVALID_TOOL_PLAN","사용자가 명시한 저장 계획만 캘린더에 등록할 수 있습니다.")
                if name=="get_calendar_events":
                    if any(not state["conditions"].get(key) for key in ("starts_at","ends_at")) or any(datetime.fromisoformat(arguments[key])!=datetime.fromisoformat(state["conditions"][key]) for key in ("starts_at","ends_at")):
                        raise LLMFailure("INVALID_TOOL_PLAN","일정 조회 기간은 확정된 사용자 조건과 같아야 합니다.")
                if name not in {item["name"] for item in unique}:
                    unique.append({"name": name, "arguments": arguments})
            supplemented = []
            if state["intent"] == "plan":
                # 계획 생성의 필수 조회는 요청 의도로 이미 정해진다. 모델이 일부를 빠뜨려도 실행 전체를 실패시키지 않고,
                # 확정 조건(고정 주소·24시간·일정 기간)만으로 규칙에 따라 보충하며 보충 사실을 이벤트에 남긴다.
                token = state["conditions"]["token_address"]
                required = [("find_token_pools", {"token_address": token}), ("get_token_security", {"token_address": token}),
                            ("get_token_transfers", {"token_address": token, "hours": 24})]
                if state["conditions"].get("check_calendar"):
                    required.append(("get_calendar_events", {key: state["conditions"][key] for key in ("starts_at", "ends_at")}))
                for name, arguments in required:
                    if name in self.registry.tools and name not in {item["name"] for item in unique}:
                        unique.append({"name": name, "arguments": self.registry.tools[name][0].model_validate(arguments).model_dump(mode="json")})
                        supplemented.append(name)
            required={"knowledge":"search_documents","calendar_list":"get_calendar_events","calendar_register":"register_calendar_plan"}.get(state["intent"])
            if required and {item["name"] for item in unique}!={required}:
                raise LLMFailure("INVALID_TOOL_PLAN","요청 범위에 맞지 않는 도구 계획입니다.")
            unique.sort(key=lambda tool: tool["name"] != "find_token_pools")
            state["tools"] = unique
            reason = "요청에 필요한 도구와 호출 순서를 확정했습니다."
            if supplemented:
                reason += " 계획 생성에 필수인 " + ", ".join(supplemented) + "을(를) 모델이 선택하지 않아 확정 조건으로 규칙에 따라 추가했습니다."
            self.event(state, "decision", "plan", reason=reason, tools=[tool["name"] for tool in unique], llm_used=state["request"]["mode"] == "agent",
                       llm_selected=selected, supplemented=supplemented)
            self.build_tasks(state)
        except LLMFailure as exc:
            state["error"] = {"code": exc.code, "message": exc.message}
            # 거절한 도구 계획도 판단 근거로 남긴다. 인자 원문 대신 도구 이름만 기록한다.
            self.event(state, "decision", "plan", code=exc.code, reason=exc.message, llm_selected=selected, llm_used=state["request"]["mode"] == "agent")
        return state

    def build_tasks(self,state):
        tasks=PlannerAgent.tasks(state["tools"],state["replan_count"])
        state["task_list"]=tasks.model_dump(mode="json")
        if self.settings.agent_architecture=="planner_worker":
            self.event(state,"agent_message","plan",sender="Planner",recipient="Worker",message_type="task_list",message=state["task_list"])

    def invoke_tool(self,state,task,arguments,attempt,source):
        name=task.tool
        self.event(state,"tool_request","execute",tool=name,arguments=arguments,argument_source=source,task_id=task.id,attempt=attempt)
        started=time.perf_counter()
        result=self.registry.call(name,arguments).model_dump(mode="json")
        data=result.get("data",{})
        summary={"provider":self.registry.tools[name][3],"ok":result["ok"]}
        if result["ok"]:
            for field in ("pools","holders","transfers","passages","events"):
                if isinstance(data.get(field),list): summary[field+"_count"]=len(data[field])
            for field in ("complete","source_verified","holders_complete"):
                if field in data: summary[field]=data[field]
        else: summary["error"]=result["error"]
        self.event(state,"tool_response","execute",tool=name,task_id=task.id,attempt=attempt,
                   duration_ms=round((time.perf_counter()-started)*1000),summary=summary,response=result)
        return result

    def execute(self, state):
        state["worker_requests"]=[]
        for original in TaskList.model_validate(state["task_list"]).tasks:
            name, arguments = original.tool, dict(original.arguments)
            pools = state["results"].get("find_token_pools")
            source = "user_conditions"
            if name != "find_token_pools" and "token_address" in arguments and pools and pools["ok"]:
                # 후보 조회 출력의 식별자를 후속 조회 입력으로 실제 전달한다.
                arguments["token_address"] = pools["data"]["token_address"]
                source = "find_token_pools.data.token_address"
            key = name + ":" + json.dumps(arguments, sort_keys=True)
            if key in state["cache"]:
                state["results"][name] = state["cache"][key]
                self.event(state, "tool_cached", "execute", tool=name, reason="동일 입력의 기존 결과 재사용")
                continue
            task=original.model_copy(update={"arguments":arguments})
            invoke=lambda task,args,attempt: self.invoke_tool(state,task,args,attempt,source)
            if self.settings.agent_architecture=="planner_worker":
                worker=WorkerAgent(self.registry,self.llm,self.settings.worker_max_retries,
                                   self.settings.worker_llm_enabled and state["request"]["mode"]=="agent")
                work=worker.perform(task,invoke,lambda kind,payload:self.event(state,kind,"execute",**payload))
                result=work.response
                state["work_results"].append(work.model_dump(mode="json"))
                state["worker_llm_calls"]+=work.llm_calls
                state["llm_calls"]+=work.llm_calls
                if work.request_replan: state["worker_requests"].append(work.model_dump(mode="json"))
                self.event(state,"agent_message","execute",sender="Worker",recipient="Planner",message_type="work_result",
                           message={**work.model_dump(mode="json"),"response":{"ok":result["ok"],"error":result.get("error")}})
            else:
                result=invoke(task,arguments,0)
            state["results"][name] = result
            state["cache"][key] = result
        return state

    def audit(self,state):
        try:
            value=self.logger.evaluate(state["run_id"],diagnose=state["request"]["mode"]=="agent") if self.logger else None
        except Exception:
            value=None
        state["audit"]=value or {"status":"판정 불가","findings":[],"diagnosis":None,"llm_calls":0}
        state["logger_llm_calls"]+=state["audit"].get("llm_calls",0)
        state["llm_calls"]+=state["audit"].get("llm_calls",0)

    def verify(self,state):
        self.audit(state)
        findings=[json.dumps(finding,sort_keys=True) for finding in state["audit"].get("findings",[])]
        state["repair_pending"]=any(finding not in state["handled_findings"] for finding in findings)
        state["handled_findings"]+= [finding for finding in findings if finding not in state["handled_findings"]]
        self.event(state,"agent_message","verify",sender="LoggingAgent",recipient="Planner",message_type="verification",message=state["audit"])
        return state

    def evaluate(self, state):
        state["need_replan"] = False
        state["change"] = {}
        state["checks"] = []
        if state.get("repair_pending"):
            state["change"]={"repair_pending":False}
            state["need_replan"]=True
            self.event(state,"decision","evaluate",reason="로깅 Agent의 새 이상 근거를 반영해 고정 인자를 유지한 작업 목록을 재구성합니다.")
            return state
        if state.get("worker_requests"):
            state["change"]={"tools":[]}
            state["need_replan"]=True
            self.event(state,"decision","evaluate",worker_requests=[{"tool":item["tool"],"reason":item["reason"]} for item in state["worker_requests"]],
                       reason="Worker가 해결하지 못한 실패를 Planner의 다음 도구 계획에 반영합니다. 고정 조건은 유지합니다.")
            return state
        conditions = Conditions.model_validate(state["conditions"])
        result = state["results"].get("find_token_pools")
        pools = result["data"]["pools"] if result and result["ok"] else []
        if conditions.preferred_pool:
            pools = [pool for pool in pools if pool["pool_address"] == conditions.preferred_pool]
        index = state["candidate_index"]
        pool = pools[index] if index < len(pools) else None
        state["pool"] = pool
        if state["intent"] != "plan":
            return state
        available = pool is not None and pool.get("liquidity_usd") is not None and (not conditions.require_volume or pool.get("volume_h24") is not None)
        state["checks"].append({"name": "풀 데이터", "passed": available, "actual": pool["pool_address"] if pool else None,
                                "reason": "유동성과 요청한 거래량 정보의 존재 여부. 값 0과 누락을 구분합니다."})
        if not available:
            excluded={"pool_address":pool["pool_address"] if pool else conditions.preferred_pool,
                      "reason":"유동성 또는 요청한 거래량 정보를 확인하지 못했습니다."}
            if excluded not in state["excluded_candidates"]: state["excluded_candidates"].append(excluded)
            if not conditions.preferred_pool and index + 1 < len(pools):
                state["change"]["candidate_index"] = index + 1
            else:
                state["stop_reason"] = "필수 데이터를 확인할 수 있는 풀 후보가 없습니다. 토큰 주소나 고정 풀은 자동 변경하지 않습니다."
        interval = state["interval"]
        count = int((conditions.ends_at - conditions.starts_at).total_seconds() // (interval * 60)) + 1
        maximum = min(conditions.max_liquidity_calls or 1440, 1440)
        within_budget = count <= maximum
        state["checks"].append({"name": "유동성 조회 횟수", "passed": within_budget, "actual": count, "maximum": maximum,
                                "interval_minutes": interval,"minimum_interval_minutes":int((conditions.ends_at-conditions.starts_at).total_seconds()//(60*maximum))+1,
                                "reason": "floor((종료-시작)/주기)+1. 상한 N회에 필요한 정수 분 주기는 floor(관찰 초/(60*N))+1 이상입니다."})
        if interval not in state["interval_attempts"]:
            state["interval_attempts"].append(interval)
        if not within_budget:
            alternatives = [value for value in conditions.allowed_intervals if value not in state["interval_attempts"]]
            if alternatives:
                state["change"]["interval"] = alternatives[0]
            else:
                state["stop_reason"] = "조회 횟수 상한을 만족하는 허용 주기가 없습니다. 더 긴 주기나 다른 관찰 기간을 허용해 주세요."
        if conditions.check_calendar:
            calendar=state["results"].get("get_calendar_events")
            events=calendar["data"]["events"] if calendar and calendar["ok"] else None
            conflict=bool(events) if events is not None else None
            state["checks"].append({"name":"기존 캘린더 일정","passed":conflict is False,"actual":len(events) if events is not None else None,
                                    "reason":"조회한 일정과 고정된 관찰 시간의 겹침을 검사합니다. 조회 실패를 빈 일정으로 취급하지 않습니다."})
            if conflict is not False: state["stop_reason"]="기존 일정과 시간이 겹치거나 일정을 확인하지 못했습니다. 시작·종료 시각을 바꿀 수 있는지 알려주세요."
        if state.get("worker_requests"):
            self.event(state,"decision","evaluate",worker_requests=state["worker_requests"],reason="Worker의 계획 변경 요청을 검토했습니다. 다음 풀 등 허용 대안만 적용하고, 대안이 없으면 사유를 반환합니다.")
        state["need_replan"] = bool(state["change"]) and not state.get("stop_reason")
        self.event(state, "decision", "evaluate", checks=state["checks"], reason=state.get("stop_reason") or ("사용자가 허용한 대안을 검토합니다." if state["need_replan"] else "관찰 계획의 데이터·횟수 조건을 충족했습니다."))
        return state

    def replan(self, state):
        if state["replan_count"] >= self.max_replans:
            state["stop_reason"] = f"재계획 상한 {self.max_replans}회에 도달했습니다. 고정 조건을 바꾸지 않고 중단합니다."
            self.event(state, "replan_limit", "replan", reason=state["stop_reason"])
            return state
        state["replan_count"] += 1
        state.update(state["change"])
        self.event(state, "replan", "replan", attempt=state["replan_count"], changes=state["change"],
                   reason="명시적으로 허용한 주기 또는 동일 토큰의 다른 풀로 관찰 계획을 다시 구성합니다.")
        return state

    def respond(self, state):
        conditions_dict = state.get("conditions") or self.store.get_session(state["session_id"])["conditions"]
        result = {"agent_mode": state["request"]["mode"], "intent": state.get("intent"), "conditions": conditions_dict,
                  "replans": state["replan_count"], "llm_calls": state["llm_calls"], "checks": state["checks"],
                  "tools": [tool["name"] for tool in state.get("tools", [])], "plan_draft": None, "report": None,
                  "notice": "공개 데이터 기반 참고 정보이며 투자 조언이나 범죄·사기 판단이 아닙니다."}
        result["architecture"]=self.settings.agent_architecture
        result["excluded_candidates"]=state.get("excluded_candidates",[])
        result["worker_requests"]=state.get("worker_requests",[])
        if state.get("error"):
            result["error"] = state["error"]
            result["answer"] = state["error"]["message"]
            state["status"] = "needs_configuration" if state["error"]["code"] == "LLM_NOT_CONFIGURED" else "failed"
        elif state.get("missing"):
            result["answer"] = "다음 조건을 알려주세요: " + ", ".join(state["missing"]) + ". 입력하지 않은 조건은 추정하지 않습니다."
            result["missing"] = state["missing"]
            state["status"] = "needs_input"
        elif state["intent"] == "help":
            result["answer"] = "Ethereum 토큰 주소와 관찰 시작·종료 시각, 희망 주기를 알려주세요. 허용 대안 주기와 유동성 조회 상한도 정할 수 있습니다. 지금 상태만 확인하려면 '이 토큰을 분석해줘'라고 요청하세요. 관찰 계획은 저장 후 수정·삭제하거나 '지금 점검'으로 실행할 수 있습니다."
            state["status"] = "completed"
        elif state["intent"]=="knowledge":
            response=state["results"].get("search_documents")
            state["status"]="completed"
            result["answer"]="판정 불가: "+(response["error"]["message"] if response and not response["ok"] else "근거 문서를 확인하지 못했습니다.")
            if response and response["ok"]:
                passages=response["data"]["passages"]
                result["citations"]=passages
                if state["request"]["mode"]=="agent":
                    try:
                        state["llm_calls"]+=1
                        answer=KnowledgeAnswer.model_validate(self.llm.answer_knowledge(state["request"]["message"],passages))
                        if not set(answer.citation_ids).issubset({p["id"] for p in passages}):
                            raise LLMFailure("LLM_INVALID_OUTPUT","문서에 없는 출처가 반환됐습니다.")
                        result["answer"]=answer.answer
                        result["citations"]=[p for p in passages if p["id"] in answer.citation_ids]
                    except (LLMFailure,ValidationError):
                        result["answer"]="검색 문서는 확보했지만 설명을 검증하지 못했습니다. 근거 문서 원문을 확인하세요."
                else: result["answer"]="관련 문서 근거를 찾았습니다. 구조화 모드는 LLM 없이 검색 구절을 표시합니다."
                result["knowledge_notice"]=response["data"]["notice"]
        elif state["intent"] in {"calendar_list","calendar_register"}:
            name="get_calendar_events" if state["intent"]=="calendar_list" else "register_calendar_plan"
            response=state["results"].get(name)
            result["calendar"]=response["data"] if response and response["ok"] else None
            result["answer"]=("일정을 조회했습니다." if state["intent"]=="calendar_list" else "저장된 계획의 제목·시각으로 캘린더에 등록했습니다.") if result["calendar"] else "판정 불가: "+(response["error"]["message"] if response else "캘린더 응답이 없습니다.")
            state["status"]="completed" if result["calendar"] else "needs_configuration"
        else:
            conditions = Conditions.model_validate(conditions_dict)
            at = datetime.now(timezone.utc)
            pool = state.get("pool")
            baseline = self.store.snapshot_before(
                conditions.token_address, pool["pool_address"], at - timedelta(hours=conditions.criteria.comparison_hours),
                tolerance_seconds=comparison_tolerance_seconds(conditions.criteria.comparison_hours),
            ) if pool else None
            result["report"] = build_report(conditions, state["results"], pool, baseline, at)
            if pool:
                self.store.add_snapshot(conditions.token_address, pool, at)
            if state.get("stop_reason"):
                result["answer"] = state["stop_reason"]
                state["status"] = "unsatisfied"
            elif state["intent"] == "plan":
                draft = PlanDraft(
                    title=f"{pool.get('token_symbol') or '토큰'} 관찰 계획",
                    token_address=conditions.token_address, token_symbol=pool.get("token_symbol"),
                    starts_at=conditions.starts_at, ends_at=conditions.ends_at,
                    interval_minutes=state["interval"], max_liquidity_calls=conditions.max_liquidity_calls,
                    pool_address=pool["pool_address"], pool_name=f"{pool['dex']} · {pool['base_symbol']}/{pool['quote_symbol']}",
                    criteria=conditions.criteria, require_volume=conditions.require_volume, source_run_id=state["run_id"],
                )
                result["plan_draft"] = {**draft.model_dump(mode="json"), "sample_count": draft.sample_count}
                result["answer"] = f"관찰 계획의 데이터·조회 횟수 조건을 충족했습니다. {draft.interval_minutes}분 간격으로 {draft.sample_count}회 점검하는 계획입니다. 재계획 {state['replan_count']}회. 토큰 관찰 상태는 '{result['report']['status']}'입니다. 계획을 저장하면 직접 점검을 실행할 수 있습니다."
                result["execution_scope"] = "저장된 계획은 수동 점검용입니다. 자동 감시·알림이 실행 중이라는 의미가 아닙니다."
                state["status"] = "completed"
            else:
                result["answer"] = f"공개 데이터 조회 결과를 정리했습니다. 전체 관찰 상태는 '{result['report']['status']}'이며, 확인한 신호 {len(result['report']['observed_signals'])}건과 데이터 한계를 함께 확인하세요."
                state["status"] = "completed"
        result["tool_failures"] = [{"tool": name, **response["error"]} for name, response in state["results"].items() if not response["ok"]]
        result["llm_calls"]=state["llm_calls"]
        self.store.update_session(state["session_id"], conditions_dict, state["request"]["message"], result["answer"])
        state["result"] = result
        self.event(state, "run_completed", "respond", status=state["status"], replans=state["replan_count"], llm_calls=state["llm_calls"])
        return state
