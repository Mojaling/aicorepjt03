"""원본 이벤트에 대한 규칙 평가. LLM 진단은 별도 필드로만 추가한다."""
import json
from datetime import datetime, timezone

from pydantic import ValidationError

from app.agent.llm import LLMFailure
from app.agent.messages import Diagnosis


def assess_events(events: list[dict], replan_threshold: int = 3) -> dict:
    findings=[]
    planned=set()
    fixed={}
    seen={}
    replans=[]
    evidence=[]
    for event in events:
        kind,payload=event["kind"],event["payload"]
        event_id=event.get("id")
        if kind=="agent_message" and payload.get("message_type")=="task_list":
            planned=set()
            fixed={}
            for task in payload["message"]["tasks"]:
                planned.add(task["tool"])
                fixed[task["id"]]=task.get("fixed_arguments",{})
            evidence.append(event_id)
        if kind=="decision" and event.get("stage")=="plan":
            planned.update(payload.get("tools",[]))
            evidence.append(event_id)
        if kind=="tool_request":
            tool,args=payload.get("tool"),payload.get("arguments",{})
            evidence.append(event_id)
            if not planned:
                findings.append({"code":"MISSING_PLAN","message":"도구 요청 앞에 작업 계획 근거가 없습니다.","event_ids":[event_id]})
            elif tool not in planned:
                findings.append({"code":"UNPLANNED_TOOL","message":"계획에 없던 도구가 호출됐습니다.","event_ids":[event_id]})
            key=(tool,json.dumps(args,sort_keys=True,ensure_ascii=False))
            if key in seen:
                findings.append({"code":"REPEATED_INPUT","message":"동일 도구·동일 입력이 실제로 반복 호출됐습니다.","event_ids":[seen[key],event_id]})
            seen[key]=event_id
            if any(args.get(key)!=value for key,value in fixed.get(payload.get("task_id"),{}).items()):
                findings.append({"code":"FIXED_ARGUMENT_CHANGED","message":"Worker가 Planner의 고정 인자를 바꿨습니다.","event_ids":[event_id]})
        if kind=="replan": replans.append(event_id)
    if len(replans)>replan_threshold:
        findings.append({"code":"EXCESSIVE_REPLAN","message":f"재계획 {len(replans)}회가 관찰 기준 {replan_threshold}회를 초과했습니다.","event_ids":replans})
    # Help/needs-input도 실제 분석 근거와 완료 이벤트가 있으면 도구 없는 정상 실행이다.
    no_tools_expected=any(e["kind"]=="run_completed" for e in events) and any(e["kind"]=="decision" and e.get("stage")=="analyze" for e in events)
    status="이상 징후" if findings else "이상 없음" if evidence or no_tools_expected else "판정 불가"
    return {"status":status,"findings":findings,"replan_count":len(replans),"replan_threshold":replan_threshold,
            "evidence_event_ids":evidence,"diagnosis":None,"diagnosis_error":None,"llm_calls":0,
            "checked_at":datetime.now(timezone.utc).isoformat()}


class ExecutionEvaluator:
    def __init__(self, store, llm, replan_threshold=3):
        self.store,self.llm,self.replan_threshold=store,llm,replan_threshold

    def evaluate(self, run_id, *, diagnose=True):
        assessment=assess_events(self.store.get_events(run_id),self.replan_threshold)
        if assessment["status"]=="이상 징후" and diagnose:
            try:
                previous=self.store.latest_evaluation(run_id)
                if previous and previous["findings"]==assessment["findings"] and previous.get("diagnosis"):
                    assessment["diagnosis"]=previous["diagnosis"]
                    assessment["diagnosis_cached"]=True
                else:
                    assessment["llm_calls"]=1
                    assessment["diagnosis"]=Diagnosis.model_validate(self.llm.diagnose(assessment)).model_dump(mode="json")
            except Exception:
                assessment["diagnosis_error"]="진단을 완료하지 못했습니다. 규칙 판정과 원본 근거는 유지됩니다."
        self.store.save_evaluation(run_id,assessment)
        return assessment
