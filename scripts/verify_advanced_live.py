"""실제 GMS+Chroma RAG와 로컬 캘린더 API 검증. Google 일정은 자동 생성하지 않는다."""
import json
import time
from pathlib import Path

import requests


def main():
    base="http://127.0.0.1:8000"
    destination=Path(__file__).resolve().parents[1]/"docs"/"validation"
    integrations=requests.get(base+"/api/integrations",timeout=10).json()["data"]
    response=requests.post(base+"/api/chat",json={"mode":"agent","message":"프록시 관리자 권한과 민팅 기능이 무엇인지 참고 문서 근거로 설명해줘. 현재 토큰의 안전성은 추정하지 말아줘."},timeout=10)
    response.raise_for_status()
    run_id=response.json()["data"]["run_id"]
    print(json.dumps({"submitted":run_id}),flush=True)
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        data=requests.get(base+"/api/runs/"+run_id,timeout=10).json()["data"]
        if data["run"]["status"] not in {"pending","running"}: break
        time.sleep(0.8)
    else:raise RuntimeError("RAG run timeout")
    result=data["run"].get("result") or {}
    (destination/"advanced-live-knowledge.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    assert data["run"]["status"]=="completed",result
    assert result["tools"]==["search_documents"],result
    assert result.get("citations"),result
    assert result["agent_llm_calls"]["Worker"]==0
    assert result["agent_llm_calls"]["LoggingAgent"]==0
    calendar={"backend":integrations["calendar"]["backend"],"checked":False}
    if integrations["calendar"]["backend"]=="local":
        plans=requests.get(base+"/api/plans",timeout=10).json()["data"]
        if plans:
            plan=plans[0]
            one=requests.post(base+"/api/calendar/registrations",json={"plan_id":plan["id"]},timeout=10).json()
            two=requests.post(base+"/api/calendar/registrations",json={"plan_id":plan["id"]},timeout=10).json()
            assert one["ok"] and one==two,(one,two)
            events=requests.get(base+"/api/calendar/events",params={"starts_at":plan["starts_at"],"ends_at":plan["ends_at"]},timeout=10).json()["data"]
            assert any(event["plan_id"]==plan["id"] for event in events["events"])
            calendar={"backend":"local","checked":True,"idempotent_registration":True,"event_count":len(events["events"])}
            (destination/"advanced-live-calendar.json").write_text(json.dumps({"registration":one["data"],"list":events},ensure_ascii=False,indent=2),encoding="utf-8")
    summary={"run_id":run_id,"status":data["run"]["status"],"tools":result["tools"],"llm_calls":result["llm_calls"],"agent_llm_calls":result["agent_llm_calls"],
             "citation_count":len(result["citations"]),"execution_audit":result["execution_audit"]["status"],"calendar":calendar,
             "course2_index_verified":False,"google_live_verified":False}
    (destination/"advanced-live-summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=="__main__": main()
