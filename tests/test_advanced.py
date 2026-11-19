import json
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
from pydantic import Field,ValidationError

from app.agent.audit import ExecutionEvaluator,assess_events
from app.agent.llm import LLMFailure
from app.agent.messages import Task
from app.agent.worker import WorkerAgent
from app.config import Settings
from app.domain import ChatRequest,Conditions,PlanDraft
from app.main import app,get_runtime
from app.runtime import Runtime
from app.schemas import Success,failure
from app.tools.calendar import CalendarService,RegisterPlan
from app.tools.knowledge import KnowledgeService,SearchDocuments
from app.tools.registry import TokenInput
from tests.test_planner import TOKEN,POOL,conditions,make_registry


def event(index,kind,payload=None,stage="execute"):
    return {"id":index,"kind":kind,"payload":payload or {},"stage":stage}


class AuditRulesTests(unittest.TestCase):
    def test_missing_evidence_is_unknown(self):
        self.assertEqual(assess_events([])["status"],"판정 불가")

    def test_repeated_input_unplanned_tool_and_excessive_replans(self):
        events=[event(1,"decision",{"tools":["find_token_pools"]},"plan"),
                event(2,"tool_request",{"tool":"find_token_pools","arguments":{"token_address":TOKEN}}),
                event(3,"tool_request",{"tool":"find_token_pools","arguments":{"token_address":TOKEN}}),
                event(4,"tool_request",{"tool":"unplanned","arguments":{}})]
        events += [event(i,"replan") for i in range(5,9)]
        value=assess_events(events)
        self.assertEqual(value["status"],"이상 징후")
        self.assertEqual({finding["code"] for finding in value["findings"]},{"REPEATED_INPUT","UNPLANNED_TOOL","EXCESSIVE_REPLAN"})
        self.assertEqual(value["findings"][0]["event_ids"],[2,3])

    def test_cached_results_and_permitted_replan_are_not_repeated_calls(self):
        events=[event(1,"decision",{"tools":["x"]},"plan"),event(2,"tool_request",{"tool":"x","arguments":{}}),event(3,"tool_cached",{"tool":"x"}),event(4,"replan")]
        self.assertEqual(assess_events(events)["status"],"이상 없음")

    def test_fixed_arguments_and_latest_task_list_are_checked(self):
        events=[event(1,"agent_message",{"message_type":"task_list","message":{"tasks":[{"id":"a","tool":"x","fixed_arguments":{"token_address":TOKEN}}]}}),
                event(2,"tool_request",{"task_id":"a","tool":"x","arguments":{"token_address":POOL}}),
                event(3,"agent_message",{"message_type":"task_list","message":{"tasks":[{"id":"b","tool":"y"}]}}),
                event(4,"tool_request",{"task_id":"b","tool":"x","arguments":{}})]
        codes={finding["code"] for finding in assess_events(events)["findings"]}
        self.assertIn("FIXED_ARGUMENT_CHANGED",codes)
        self.assertIn("UNPLANNED_TOOL",codes)

    def test_normal_does_not_call_llm_and_diagnosis_failure_preserves_findings(self):
        store,llm=Mock(),Mock()
        store.get_events.return_value=[event(1,"decision",{"tools":["x"]},"plan"),event(2,"tool_request",{"tool":"x","arguments":{}})]
        evaluator=ExecutionEvaluator(store,llm)
        self.assertEqual(evaluator.evaluate("run")["status"],"이상 없음")
        llm.diagnose.assert_not_called()
        store.get_events.return_value.append(event(3,"tool_request",{"tool":"x","arguments":{}}))
        store.latest_evaluation.return_value=None
        llm.diagnose.side_effect=LLMFailure("LLM_UNAVAILABLE","failure")
        value=evaluator.evaluate("run")
        self.assertEqual(value["status"],"이상 징후")
        self.assertTrue(value["diagnosis_error"])
        self.assertIsNone(value["diagnosis"])
        self.assertEqual(value["llm_calls"],1)
        self.assertEqual(len(value["findings"]),1)


class QueryInput(TokenInput):
    query: str=Field(min_length=1)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.registry,_,_=make_registry()
        self.function=Mock()
        self.registry.register_local("lookup",QueryInput,self.function,"test","test","test")
        self.llm=Mock()
        self.worker=WorkerAgent(self.registry,self.llm,max_retries=1)
        self.task=Task(id="task",tool="lookup",arguments={"token_address":TOKEN,"query":"first"},fixed_arguments={"token_address":TOKEN})
        self.events=[]

    def perform(self,task=None):
        return self.worker.perform(task or self.task,lambda task,args,attempt:self.registry.call(task.tool,args).model_dump(mode="json"),lambda kind,payload:self.events.append((kind,payload)))

    def test_success_has_zero_worker_llm_calls(self):
        self.function.return_value=Success(data={"found":True})
        result=self.perform()
        self.assertEqual(result.llm_calls,0)
        self.llm.recover.assert_not_called()

    def test_only_recoverable_failure_can_change_unfixed_argument(self):
        self.function.side_effect=[failure("NO_RESULT","none"),Success(data={"found":True})]
        self.llm.recover.return_value={"action":"retry","arguments":{"token_address":TOKEN,"query":"expanded"},"reason":"문서 검색어 확장"}
        result=self.perform()
        self.assertTrue(result.response["ok"])
        self.assertEqual(result.attempts,2)
        self.assertEqual(result.llm_calls,1)
        self.assertEqual(self.function.call_args_list[1].kwargs,{"token_address":TOKEN,"query":"expanded"})
        self.assertEqual(self.events[0][0],"worker_decision")

    def test_fatal_failures_and_ambiguity_never_call_worker_llm(self):
        for code in ("MISSING_API_KEY","INVALID_API_KEY","PLAN_REQUIRED","RATE_LIMITED","UPSTREAM_TIMEOUT","AMBIGUOUS","NO_INDEX"):
            self.function.return_value=failure(code,"failure")
            with self.subTest(code=code):
                self.assertEqual(self.perform().llm_calls,0)
        self.llm.recover.assert_not_called()

    def test_missing_required_argument_is_not_sent_to_llm(self):
        result=self.perform(self.task.model_copy(update={"arguments":{"query":"first"}}))
        self.assertEqual(result.attempts,0)
        self.function.assert_not_called()
        self.llm.recover.assert_not_called()

    def test_fixed_argument_change_and_identical_retry_are_blocked(self):
        self.function.return_value=failure("NO_RESULT","none")
        for args in ({"token_address":POOL,"query":"other"},self.task.arguments):
            self.function.reset_mock()
            self.llm.recover.return_value={"action":"retry","arguments":args,"reason":"retry"}
            value=self.perform()
            self.assertTrue(value.request_replan)
            self.function.assert_called_once()

    def test_retry_is_bounded_and_uses_same_tool(self):
        self.function.return_value=failure("NO_RESULT","none")
        self.llm.recover.return_value={"action":"retry","arguments":{"token_address":TOKEN,"query":"expanded"},"reason":"retry"}
        result=self.perform()
        self.assertEqual(result.attempts,2)
        self.assertEqual(result.llm_calls,1)
        self.assertEqual(self.function.call_count,2)

    def test_fully_fixed_failure_requests_planner_without_worker_llm(self):
        task=Task(id="fixed",tool="get_token_security",arguments={"token_address":TOKEN},fixed_arguments={"token_address":TOKEN})
        self.registry.tools["get_token_security"][1].return_value=failure("NO_SECURITY_DATA","none")
        value=self.perform(task)
        self.assertTrue(value.request_replan)
        self.assertEqual(value.llm_calls,0)
        self.llm.recover.assert_not_called()


class AdvancedIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.registry,self.market,self.eth=make_registry()
        self.llm=Mock()
        self.llm.parse.return_value={"intent":"plan","updates":conditions().model_dump(mode="json",exclude_unset=True),"reason":"plan"}
        self.llm.choose_tools.return_value=[{"name":name,"arguments":{"token_address":TOKEN}} for name in ("find_token_pools","get_token_security","get_token_transfers")]
        self.service=Runtime(Settings(database_path=Path(self.tmp.name)/"db.sqlite"),registry=self.registry,llm=self.llm)

    def tearDown(self):
        self.service.executor.shutdown(wait=True)
        self.tmp.cleanup()

    def run_request(self,request):
        session=self.service.store.get_session()
        payload=request.model_dump(mode="json")
        run=self.service.store.create_run(session["id"],payload)
        self.service.agent.run(run,session["id"],payload)
        return self.service.store.get_run(run),self.service.store.get_events(run)

    def test_typed_messages_and_rule_verification_without_extra_llm(self):
        run,events=self.run_request(ChatRequest(message=f"토큰 {TOKEN} 계획"))
        self.assertEqual(run["status"],"completed")
        self.assertEqual(run["result"]["agent_llm_calls"],{"Planner":2,"Worker":0,"LoggingAgent":0})
        messages=[e["payload"]["message_type"] for e in events if e["kind"]=="agent_message"]
        self.assertIn("task_list",messages)
        self.assertIn("work_result",messages)
        self.assertIn("verification",messages)
        self.assertEqual(run["result"]["execution_audit"]["status"],"이상 없음")
        self.llm.recover.assert_not_called()
        self.llm.diagnose.assert_not_called()

    def test_worker_plan_change_request_is_reflected_by_planner(self):
        self.market.get_security.return_value=failure("NO_SECURITY_DATA","none")
        self.llm.recover.return_value={"action":"replan","arguments":{},"reason":"해당 토큰 자료가 없어 다른 허용 근거로 계획 재구성 요청"}
        run,events=self.run_request(ChatRequest(message=f"토큰 {TOKEN} 계획"))
        self.assertEqual(run["status"],"completed")
        self.assertEqual(run["result"]["replans"],1)
        self.assertEqual(self.llm.choose_tools.call_count,2)
        self.market.get_security.assert_called_once()
        self.assertTrue(any(e["kind"]=="decision" and e["payload"].get("worker_requests") for e in events))

    def test_logging_anomaly_causes_planner_task_reconstruction(self):
        injected=False
        def inject(event_value):
            nonlocal injected
            if not injected and event_value["kind"]=="stage_enter" and event_value["stage"]=="verify":
                injected=True
                self.service.store.append_event({**event_value,"kind":"tool_request","payload":{"tool":"unplanned_fixture","arguments":{}}})
        self.service.bus.subscribe(inject)
        self.llm.diagnose.return_value={"agent":"Worker","cause":"테스트에서 계획 외 호출 이벤트 주입","correction":"작업 목록 재구성"}
        run,events=self.run_request(ChatRequest(message=f"토큰 {TOKEN} 계획"))
        self.assertEqual(run["result"]["replans"],1)
        self.assertEqual(run["result"]["execution_audit"]["status"],"이상 징후")
        self.assertEqual(len([e for e in events if e["kind"]=="agent_message" and e["payload"]["message_type"]=="task_list"]),2)
        self.llm.diagnose.assert_called_once()

    def test_calendar_conflict_blocks_fixed_window_without_fabricating_time(self):
        self.registry.register_local("get_calendar_events",__import__('app.tools.calendar',fromlist=['CalendarWindow']).CalendarWindow,
            lambda **kwargs: Success(data={"events":[{"title":"busy"}],"complete":True}),"calendar","Local Calendar","calendar")
        request=ChatRequest(mode="structured",conditions=conditions(check_calendar=True))
        run,_=self.run_request(request)
        self.assertEqual(run["status"],"unsatisfied")
        self.assertIsNone(run["result"]["plan_draft"])
        self.assertFalse(run["result"]["checks"][-1]["passed"])

    def test_knowledge_with_token_mention_does_not_require_token_extraction(self):
        self.registry.register_local("search_documents",SearchDocuments,lambda **kwargs:Success(data={"passages":[{"id":"doc1","title":"규격","text":"개념 근거","document":"test.md","source":"https://eips.ethereum.org/"}],"notice":"문서 참고"}),"docs","Chroma","knowledge")
        self.llm.parse.return_value={"intent":"knowledge","updates":{},"reason":"개념 설명"}
        self.llm.choose_tools.return_value=[{"name":"search_documents","arguments":{"query":"프록시 관리자"}}]
        self.llm.answer_knowledge.return_value={"answer":"근거 문서의 개념 설명","citation_ids":["doc1"]}
        run,_=self.run_request(ChatRequest(message=f"{TOKEN}의 프록시라는 개념을 문서로 설명해줘"))
        self.assertEqual(run["status"],"completed")
        self.assertEqual(run["result"]["citations"][0]["id"],"doc1")
        self.market.get_pools.assert_not_called()

    def test_nonexistent_citation_is_not_presented_as_document_fact(self):
        self.registry.register_local("search_documents",SearchDocuments,lambda **kwargs:Success(data={"passages":[{"id":"doc1","title":"규격","text":"근거","document":"test.md","source":"https://eips.ethereum.org/"}],"notice":"문서 참고"}),"docs","Chroma","knowledge")
        self.llm.parse.return_value={"intent":"knowledge","updates":{},"reason":"개념 설명"}
        self.llm.choose_tools.return_value=[{"name":"search_documents","arguments":{"query":"프록시 관리자"}}]
        self.llm.answer_knowledge.return_value={"answer":"모델이 지어낸 설명","citation_ids":["invented"]}
        run,_=self.run_request(ChatRequest(message="프록시 관리자 권한을 설명해줘"))
        self.assertNotIn("모델이 지어낸 설명",run["result"]["answer"])
        self.assertEqual([p["id"] for p in run["result"]["citations"]],["doc1"])

    def test_calendar_tool_cannot_query_unconfirmed_period(self):
        from app.tools.calendar import CalendarWindow
        calendar=Mock()
        self.registry.register_local("get_calendar_events",CalendarWindow,calendar,"calendar","Calendar","calendar")
        self.llm.parse.return_value={"intent":"inspect","updates":{"token_address":TOKEN},"reason":"inspect"}
        self.llm.choose_tools.return_value=[{"name":"get_calendar_events","arguments":{"starts_at":"2026-11-20T00:00:00+09:00","ends_at":"2026-11-21T00:00:00+09:00"}}]
        run,_=self.run_request(ChatRequest(message=f"{TOKEN} 현재 상태 조회"))
        self.assertEqual(run["result"]["error"]["code"],"INVALID_TOOL_PLAN")
        calendar.assert_not_called()


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.service=Runtime(Settings(database_path=Path(self.tmp.name)/"calendar.db"),registry=make_registry()[0])
        self.draft=PlanDraft(title="관찰 검증",token_address=TOKEN,pool_address=POOL,pool_name="test",
                             starts_at="2026-11-20T14:00:00+09:00",ends_at="2026-11-20T16:00:00+09:00",interval_minutes=10)
        self.plan=self.service.store.save_plan(self.draft)["plan"]

    def tearDown(self):
        self.service.executor.shutdown(wait=True)
        self.tmp.cleanup()

    def test_register_only_plan_id_and_idempotent_local_event(self):
        calendar=self.service.calendar
        first=calendar.register_plan(self.plan["id"]).model_dump(mode="json")
        second=calendar.register_plan(self.plan["id"]).model_dump(mode="json")
        self.assertEqual(first,second)
        events=calendar.get_events(self.draft.starts_at,self.draft.ends_at).data["events"]
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["title"],self.draft.title)
        with self.assertRaises(ValidationError): RegisterPlan(plan_id=self.plan["id"],title="invented")
        self.assertFalse(calendar.register_plan("unknown").ok)

    def test_google_adapter_has_same_schema_and_reads_saved_values(self):
        google=Mock()
        google.events.return_value.insert.return_value.execute.return_value={"htmlLink":"https://calendar.google.com/event"}
        google.calendars.return_value.get.return_value.execute.return_value={"timeZone":"Asia/Seoul"}
        google.events.return_value.list.return_value.execute.return_value={"items":[]}
        adapter=CalendarService(self.service.store,Settings(calendar_backend="google"),google)
        value=adapter.register_plan(self.plan["id"]).data
        local=self.service.calendar.register_plan(self.plan["id"]).data
        self.assertEqual(set(value),set(local))
        self.assertEqual(set(value["event"]),set(local["event"]))
        body=google.events.return_value.insert.call_args.kwargs["body"]
        self.assertEqual(body["summary"],self.draft.title)
        self.assertEqual(body["start"]["dateTime"],"2026-11-20T05:00:00+00:00")
        self.assertTrue(adapter.get_events(self.draft.starts_at,self.draft.ends_at).data["complete"])

    def test_google_all_day_events_timezone_and_pagination(self):
        google=Mock()
        google.calendars.return_value.get.return_value.execute.return_value={"timeZone":"Asia/Seoul"}
        google.events.return_value.list.return_value.execute.side_effect=[
            {"items":[{"id":"a","start":{"date":"2026-11-20"},"end":{"date":"2026-11-21"}}],"nextPageToken":"next"},
            {"items":[{"id":"ignored","status":"cancelled"}]},
        ]
        adapter=CalendarService(self.service.store,Settings(calendar_backend="google"),google)
        value=adapter.get_events(self.draft.starts_at,self.draft.ends_at).data
        self.assertEqual(len(value["events"]),1)
        self.assertEqual(value["events"][0]["starts_at"],"2026-11-19T15:00:00+00:00")
        self.assertTrue(value["events"][0]["all_day"])
        self.assertEqual(google.events.return_value.list.call_count,2)

    def test_unconfigured_google_never_claims_empty_calendar(self):
        adapter=CalendarService(self.service.store,Settings(calendar_backend="google",google_token_path=Path(self.tmp.name)/"missing"))
        value=adapter.get_events(self.draft.starts_at,self.draft.ends_at)
        self.assertFalse(value.ok)
        self.assertEqual(value.error.code,"CALENDAR_NOT_CONFIGURED")

    def test_changed_plan_cannot_silently_duplicate_or_overwrite_event(self):
        self.service.calendar.register_plan(self.plan["id"])
        self.service.store.save_plan(self.draft.model_copy(update={"title":"changed"}),self.plan["id"])
        value=self.service.calendar.register_plan(self.plan["id"])
        self.assertEqual(value.error.code,"CALENDAR_PLAN_CHANGED")


class KnowledgeTests(unittest.TestCase):
    def test_no_index_is_explicit_and_has_no_network_embedding_call(self):
        with tempfile.TemporaryDirectory() as directory:
            service=KnowledgeService(Settings(rag_index_path=Path(directory)/"missing"))
            self.assertEqual(service.search("프록시 권한").error.code,"NO_INDEX")

    def test_real_chroma_index_query_and_source(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            service=KnowledgeService(Settings(rag_index_path=Path(directory)/"index"))
            service.index_documents([{"document":"proxy.md","title":"프록시 권한","source":"https://docs.openzeppelin.com/",
                                      "text":"프록시 관리자 권한과 구현체 업그레이드를 확인합니다. 민팅 기능의 존재와 호출 권한은 다릅니다."}])
            value=service.search("프록시 관리자 권한").model_dump(mode="json")
            self.assertTrue(value["ok"])
            self.assertEqual(value["data"]["passages"][0]["document"],"proxy.md")
            self.assertTrue(value["data"]["passages"][0]["source"].startswith("https://"))
            changed=KnowledgeService(Settings(rag_index_path=Path(directory)/"index",rag_embedding_model="other-model"))
            self.assertEqual(changed.search("프록시 권한").error.code,"EMBEDDING_MISMATCH")


class AdvancedApiTests(unittest.TestCase):
    def test_integration_state_calendar_validation_and_missing_index_envelopes(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Runtime(Settings(database_path=Path(directory)/"api.db",rag_index_path=Path(directory)/"missing"),registry=make_registry()[0])
            app.dependency_overrides[get_runtime]=lambda:service
            try:
                with TestClient(app) as api:
                    self.assertEqual(api.get("/api/integrations").json()["data"]["calendar"]["backend"],"local")
                    response=api.post("/api/knowledge/search",json={"query":"민팅 권한"})
                    self.assertEqual(response.status_code,404)
                    self.assertEqual(response.json()["error"]["code"],"NO_INDEX")
                    self.assertEqual(api.post("/api/calendar/registrations",json={"plan_id":"id","title":"invented","api_key":"private"}).status_code,422)
                    self.assertEqual(api.get("/api/calendar/events",params={"starts_at":"2026-11-20T00:00:00","ends_at":"2026-11-21T00:00:00"}).status_code,422)
                    self.assertEqual(api.put("/api/runs/id/audit",json={}).status_code,405)
            finally:
                app.dependency_overrides.clear()
                service.executor.shutdown(wait=True)


if __name__=="__main__": unittest.main()
