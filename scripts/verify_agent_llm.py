"""실제 GMS의 Worker 복구/이상 진단 검증. 실패·이상 이벤트는 명시적 테스트 주입이다."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.agent.messages import Task
from app.agent.worker import WorkerAgent
from app.config import PROJECT_ROOT,get_settings
from app.runtime import Runtime
from app.schemas import failure


def main():
    with tempfile.TemporaryDirectory() as directory:
        settings=get_settings().model_copy(update={"database_path":Path(directory)/"diagnosis.db"})
        runtime=Runtime(settings)
        session=runtime.store.get_session()
        run_id=runtime.store.create_run(session["id"],{"message":"공개 문서 기반 GMS 검증용 테스트 이벤트","mode":"test_fixture"})
        runtime.store.finish_run(run_id,"running")
        task=Task(id="fixture-task",tool="search_documents",arguments={"query":"ProxyAdmin 권한"})
        def emit(kind,payload): runtime.bus.publish(run_id,session["id"],kind,"execute",payload)
        emit("agent_message",{"sender":"Planner","recipient":"Worker","message_type":"task_list","message":{"revision":0,"tasks":[task.model_dump(mode="json")]}})
        def invoke(task,args,attempt):
            emit("tool_request",{"tool":task.tool,"task_id":task.id,"arguments":args,"attempt":attempt})
            value=failure("NO_RESULT","테스트에서 첫 응답을 결과 없음으로 주입했습니다. 검색 대상은 프록시 관리자 권한에 대한 한국어 문서이며 검색어를 바꿀 수 있습니다.") if attempt==0 else runtime.registry.call(task.tool,args)
            result=value.model_dump(mode="json")
            emit("tool_response",{"tool":task.tool,"task_id":task.id,"response":result,"summary":{"ok":result["ok"]}})
            return result
        work=WorkerAgent(runtime.registry,runtime.agent.llm,max_retries=1).perform(task,invoke,emit)
        assert work.llm_calls==1
        assert any(e["kind"]=="worker_decision" for e in runtime.store.get_events(run_id))
        # 의도적으로 같은 인자의 실제 요청 이벤트를 한 번 더 넣어 규칙 경고를 발생시킨다.
        original_args=runtime.registry.tools[task.tool][0].model_validate(task.arguments).model_dump(mode="json")
        emit("tool_request",{"tool":task.tool,"task_id":task.id,"arguments":original_args,"attempt":99,"fixture":True})
        assessment=runtime.logger.evaluate(run_id)
        assert assessment["status"]=="이상 징후"
        assert assessment["diagnosis"],assessment
        assert assessment["llm_calls"]==1
        output={"data_kind":"injected failure/anomaly fixture; real GMS recovery/diagnosis; real Chroma on retry",
                "worker":work.model_dump(mode="json"),"assessment":assessment,"events":runtime.store.get_events(run_id)}
        destination=PROJECT_ROOT/"docs"/"validation"/"agent-llm-fixture.json"
        destination.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({"worker_llm_calls":work.llm_calls,"worker_attempts":work.attempts,"worker_succeeded":work.response["ok"],
                          "audit":assessment["status"],"diagnosis_llm_calls":assessment["llm_calls"],"diagnosis_agent":assessment["diagnosis"]["agent"]},ensure_ascii=False))
        runtime.executor.shutdown(wait=True)


if __name__=="__main__": main()
