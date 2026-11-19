"""동일한 모의 데이터로 실제 그래프의 구조 전환·Worker LLM on/off를 비교한다."""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import PROJECT_ROOT,Settings
from app.domain import ChatRequest
from app.runtime import Runtime
from app.schemas import Success,failure
from app.tools.knowledge import SearchDocuments
from tests.test_planner import TOKEN,conditions,make_registry


def simulate(architecture,worker_enabled,scenario):
    with tempfile.TemporaryDirectory() as directory:
        registry,market,_=make_registry()
        llm=Mock()
        updates=conditions(interval_minutes=5).model_dump(mode="json",exclude_unset=True)
        intent="plan"
        if scenario in {"document_recovery","fatal_failure"}:
            intent="knowledge"
            updates={}
            search=Mock(side_effect=[failure("NO_RESULT","검색 결과 없음"),Success(data={"passages":[{"id":"doc1","text":"프록시 개념 근거","title":"프록시","document":"test.md","source":"https://docs.openzeppelin.com/"}],"notice":"테스트 문서"})])
            if scenario=="fatal_failure":search.side_effect=None;search.return_value=failure("NO_INDEX","색인 없음")
            registry.register_local("search_documents",SearchDocuments,search,"test","Chroma","knowledge")
            llm.choose_tools.return_value=[{"name":"search_documents","arguments":{"query":"최초 용어"}}]
            llm.recover.return_value={"action":"retry","arguments":{"query":"프록시 권한"},"reason":"고정 인자 없이 검색 용어만 확장"}
            llm.answer_knowledge.return_value={"answer":"모의 문서 근거 설명","citation_ids":["doc1"]}
        else:
            llm.choose_tools.return_value=[{"name":name,"arguments":{"token_address":TOKEN}} for name in ("find_token_pools","get_token_security","get_token_transfers")]
        llm.parse.return_value={"intent":intent,"updates":updates,"reason":"모의 구조 비교 요청"}
        service=Runtime(Settings(database_path=Path(directory)/"compare.db",agent_architecture=architecture,worker_llm_enabled=worker_enabled),registry=registry,llm=llm)
        session=service.store.get_session()
        request=ChatRequest(message=f"구조 비교 테스트 {TOKEN}").model_dump(mode="json")
        run_id=service.store.create_run(session["id"],request)
        started=time.perf_counter()
        service.agent.run(run_id,session["id"],request)
        elapsed=round((time.perf_counter()-started)*1000,3)
        run=service.store.get_run(run_id)
        events=service.store.get_events(run_id)
        result=run["result"]
        calls=sum(getattr(llm,name).call_count for name in ("parse","choose_tools","recover","diagnose","answer_knowledge"))
        assert result["llm_calls"]==calls
        assert run["status"]=="completed",result
        if scenario=="document_recovery": assert bool(result.get("citations"))==(architecture=="planner_worker" and worker_enabled)
        if scenario=="fatal_failure": assert result["agent_llm_calls"]["Worker"]==0
        summary={"scenario":scenario,"architecture":architecture,"worker_llm_enabled":worker_enabled,"status":run["status"],
                 "replans":result["replans"],"llm_calls":calls,"agent_llm_calls":result["agent_llm_calls"],"duration_ms":elapsed,
                 "tool_requests":sum(e["kind"]=="tool_request" for e in events),"cache_hits":sum(e["kind"]=="tool_cached" for e in events),
                 "worker_recovered":scenario=="document_recovery" and bool(result.get("citations")),
                 "stage_path":[e["stage"] for e in events if e["kind"]=="stage_enter"]}
        service.executor.shutdown(wait=True)
        return {"summary":summary,"run":run,"events":events}


def main():
    rows=[simulate(architecture,enabled,scenario) for scenario in ("normal_replan","document_recovery","fatal_failure")
          for architecture,enabled in (("baseline",False),("planner_worker",False),("planner_worker",True))]
    destination=PROJECT_ROOT/"docs"/"validation"
    destination.mkdir(parents=True,exist_ok=True)
    (destination/"architecture-comparison.json").write_text(json.dumps({"data_kind":"mock APIs and LLM; actual graph/storage; timings exclude network", "runs":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps([row["summary"] for row in rows],ensure_ascii=False,indent=2))


if __name__=="__main__": main()
