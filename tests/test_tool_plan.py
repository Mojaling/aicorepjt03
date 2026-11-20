"""LLM이 계획 생성의 필수 조회 도구를 빠뜨려도 실행이 실패하지 않고, 보충·거절 근거가 이벤트에 남는지 확인한다."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from app.config import Settings
from app.domain import ChatRequest
from app.runtime import Runtime
from app.schemas import Success
from app.tools.calendar import CalendarWindow
from tests.test_planner import TOKEN, POOL, conditions, make_registry


class RequiredToolPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry, self.market, self.etherscan = make_registry()
        self.llm = Mock()
        self.llm.parse.return_value = {"intent": "plan", "updates": conditions().model_dump(mode="json", exclude_unset=True), "reason": "계획 요청"}
        self.service = Runtime(Settings(database_path=Path(self.tmp.name) / "plan.db"), registry=self.registry, llm=self.llm)

    def tearDown(self):
        self.service.executor.shutdown(wait=True)
        self.tmp.cleanup()

    def run_request(self, message=f"토큰 {TOKEN} 계획"):
        session = self.service.store.get_session()
        payload = ChatRequest(message=message).model_dump(mode="json")
        run_id = self.service.store.create_run(session["id"], payload)
        self.service.agent.run(run_id, session["id"], payload)
        return self.service.store.get_run(run_id), self.service.store.get_events(run_id)

    def test_omitted_required_tool_is_supplemented_and_logged(self):
        # 실제 GMS에서 관찰한 응답 형태: 소스 검증을 고르면서 전송 조회를 빠뜨림
        self.llm.choose_tools.return_value = [{"name": name, "arguments": {"token_address": TOKEN}}
                                              for name in ("find_token_pools", "get_token_security", "get_contract_source")]
        run, events = self.run_request()
        self.assertEqual(run["status"], "completed")
        self.assertEqual(self.llm.choose_tools.call_count, 1)
        decision = [e for e in events if e["kind"] == "decision" and e["stage"] == "plan"][0]["payload"]
        self.assertEqual(decision["llm_selected"], ["find_token_pools", "get_token_security", "get_contract_source"])
        self.assertEqual(decision["supplemented"], ["get_token_transfers"])
        self.assertIn("get_token_transfers", decision["reason"])
        request = [e["payload"] for e in events if e["kind"] == "tool_request" and e["payload"]["tool"] == "get_token_transfers"][0]
        self.assertEqual(request["arguments"], {"token_address": TOKEN, "hours": 24})
        self.etherscan.get_recent_transfers.assert_called_once()
        self.assertEqual(run["result"]["execution_audit"]["status"], "이상 없음")

    def test_requested_calendar_check_is_supplemented_with_fixed_window(self):
        self.llm.parse.return_value["updates"]["check_calendar"] = True
        self.registry.register_local("get_calendar_events", CalendarWindow, lambda **kwargs: Success(data={"events": [], "complete": True}),
                                     "calendar", "Local Calendar", "calendar")
        self.llm.choose_tools.return_value = [{"name": name, "arguments": {"token_address": TOKEN}}
                                              for name in ("find_token_pools", "get_token_security", "get_token_transfers")]
        run, events = self.run_request()
        decision = [e for e in events if e["kind"] == "decision" and e["stage"] == "plan"][0]["payload"]
        self.assertEqual(decision["supplemented"], ["get_calendar_events"])
        request = [e["payload"] for e in events if e["kind"] == "tool_request" and e["payload"]["tool"] == "get_calendar_events"][0]
        self.assertEqual(request["arguments"], {"starts_at": "2026-11-19T14:00:00+09:00", "ends_at": "2026-11-19T16:00:00+09:00"})
        self.assertEqual(run["status"], "completed")
        self.assertTrue([c for c in run["result"]["checks"] if c["name"] == "기존 캘린더 일정"][0]["passed"])

    def test_rejected_tool_plan_is_logged_without_external_calls(self):
        self.llm.choose_tools.return_value = [{"name": "find_token_pools", "arguments": {"token_address": POOL}}]
        run, events = self.run_request()
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["result"]["error"]["code"], "INVALID_TOOL_PLAN")
        decision = [e for e in events if e["kind"] == "decision" and e["stage"] == "plan"][0]["payload"]
        self.assertEqual(decision["code"], "INVALID_TOOL_PLAN")
        self.assertEqual(decision["llm_selected"], ["find_token_pools"])
        self.assertNotIn(POOL, str(decision))
        self.assertFalse(any(e["kind"] == "tool_request" for e in events))
        self.market.get_pools.assert_not_called()

    def test_structured_plan_records_no_supplement(self):
        session = self.service.store.get_session()
        payload = ChatRequest(mode="structured", conditions=conditions()).model_dump(mode="json")
        payload["conditions"] = conditions().model_dump(mode="json", exclude_unset=True)
        run_id = self.service.store.create_run(session["id"], payload)
        self.service.agent.run(run_id, session["id"], payload)
        decision = [e for e in self.service.store.get_events(run_id) if e["kind"] == "decision" and e["stage"] == "plan"][0]["payload"]
        self.assertEqual(decision["supplemented"], [])
        self.assertIsNone(decision["llm_selected"])
        self.llm.choose_tools.assert_not_called()


if __name__ == "__main__":
    unittest.main()
