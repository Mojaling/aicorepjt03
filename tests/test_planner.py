import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.domain import ChatRequest, Conditions, PlanDraft
from app.main import app, get_runtime
from app.reporting import build_report
from app.runtime import Runtime
from app.schemas import ContractData, Success, TransferData, failure
from app.storage import Store
from app.tools.market import MarketClient, RateGate
from app.tools.registry import ToolRegistry

TOKEN = "0x" + "a" * 40
POOL = "0x" + "b" * 40
POOL2 = "0x" + "c" * 40
NOW = datetime(2026, 11, 18, 3, tzinfo=timezone.utc)


def pool(address=POOL, volume="1000"):
    return {"pool_address": address, "token_address": TOKEN, "token_symbol": "TEST", "base_symbol": "TEST", "quote_symbol": "ETH",
            "dex": "test-dex", "liquidity_usd": "500", "volume_h24": volume, "volume_h1": "100", "source": "DEX Screener"}


def make_registry(pools=None, security_failure=False):
    market, etherscan = Mock(), Mock()
    market.get_pools.return_value = Success(data={"token_address": TOKEN, "pools": pools or [pool()], "source": "DEX Screener"})
    security = {"token_address": TOKEN, "holders": [{"address": "0x" + f"{index:040x}", "share": "0.01", "balance": "1", "tag": "", "is_contract": False} for index in range(10)],
                "holders_complete": True, "permissions": {"is_mintable": None, "is_proxy": True}, "owner_address": None,
                "owner_address_known": False, "limitations": [], "queried_at": NOW.isoformat(), "source": "GoPlus"}
    market.get_security.return_value = failure("NO_SECURITY_DATA", "테스트 누락") if security_failure else Success(data=security)
    etherscan.get_recent_transfers.return_value = Success(data=TransferData(token_address=TOKEN, window_start=NOW-timedelta(hours=24), window_end=NOW,
                                                                          start_block=1,end_block=2,transfers=[],pages_fetched=1,complete=True,limitations=[]))
    etherscan.get_contract_source.return_value = Success(data=ContractData(token_address=TOKEN,queried_at=NOW,source_verified=True,contract_name="Test",
                                                                        is_proxy=True,implementation_address=POOL,raw={}))
    return ToolRegistry(etherscan, market), market, etherscan


def conditions(**updates):
    return Conditions(**{"token_address":TOKEN,"starts_at":"2026-11-19T14:00:00+09:00","ends_at":"2026-11-19T16:00:00+09:00",
                         "interval_minutes":10,"allowed_intervals":[10],"max_liquidity_calls":20, **updates})


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry,self.market,self.etherscan = make_registry()
        self.service = Runtime(Settings(database_path=Path(self.tmp.name)/"test.db"), registry=self.registry)

    def tearDown(self):
        self.service.executor.shutdown(wait=True)
        self.tmp.cleanup()

    def run_request(self, request, session_id=None):
        session = self.service.store.get_session(session_id)
        payload = request.model_dump(mode="json")
        if request.conditions:
            payload["conditions"] = request.conditions.model_dump(mode="json",exclude_unset=True)
        run_id = self.service.store.create_run(session["id"], payload)
        self.service.agent.run(run_id, session["id"], payload)
        return self.service.store.get_run(run_id)

    def test_normal_plan_and_unknown_token_report_are_separate(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions()))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["result"]["plan_draft"]["sample_count"], 13)
        self.assertEqual(run["result"]["report"]["status"], "판정 불가")
        self.assertEqual(run["result"]["llm_calls"], 0)

    def test_replan_uses_only_permitted_interval_and_reuses_tools(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions(interval_minutes=5)))
        self.assertEqual(run["result"]["replans"], 1)
        self.assertEqual(run["result"]["plan_draft"]["interval_minutes"], 10)
        self.market.get_pools.assert_called_once_with(token_address=TOKEN)
        self.market.get_security.assert_called_once_with(token_address=TOKEN)
        self.etherscan.get_recent_transfers.assert_called_once_with(token_address=TOKEN,hours=24)
        events = self.service.store.get_events(run["id"])
        self.assertTrue(any(event["kind"] == "tool_cached" for event in events))
        request = next(event for event in events if event["kind"] == "tool_request" and event["payload"]["tool"] == "get_token_security")
        self.assertEqual(request["payload"]["argument_source"], "find_token_pools.data.token_address")
        original = self.service.store.get_tool_response(run["id"], "get_token_security")
        self.assertTrue(original["ok"])
        self.assertEqual(len(original["data"]["holders"]), 10)
        self.assertTrue(any("response_url" in event["payload"] for event in events))

    def test_no_silent_relaxation_of_fixed_interval(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions(interval_minutes=5,allowed_intervals=[])))
        self.assertEqual(run["status"], "unsatisfied")
        self.assertIsNone(run["result"]["plan_draft"])
        self.assertEqual(run["result"]["conditions"]["interval_minutes"], 5)

    def test_pool_data_failure_uses_next_candidate(self):
        self.market.get_pools.return_value = Success(data={"token_address":TOKEN,"pools":[pool(volume=None),pool(POOL2)]})
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions()))
        self.assertEqual(run["result"]["replans"], 1)
        self.assertEqual(run["result"]["plan_draft"]["pool_address"], POOL2)
        self.market.get_pools.assert_called_once()

    def test_fixed_pool_is_not_changed(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions(preferred_pool=POOL2)))
        self.assertEqual(run["status"], "unsatisfied")
        self.assertIsNone(run["result"]["plan_draft"])

    def test_replan_cap_terminates(self):
        self.service.agent.max_replans = 2
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions(interval_minutes=1,allowed_intervals=[2,3,4,5],max_liquidity_calls=1)))
        self.assertEqual(run["status"], "unsatisfied")
        self.assertEqual(run["result"]["replans"], 2)
        self.assertIn("상한", run["result"]["answer"])
        self.assertTrue(any(event["kind"] == "replan_limit" for event in self.service.store.get_events(run["id"])))

    def test_missing_input_prevents_external_calls(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=Conditions(token_address=TOKEN)))
        self.assertEqual(run["status"], "needs_input")
        self.market.get_pools.assert_not_called()

    def test_help_requires_no_tools(self):
        run = self.run_request(ChatRequest(mode="structured",intent="help",message="사용법"))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["result"]["tools"], [])
        self.market.get_pools.assert_not_called()

    def test_one_provider_failure_does_not_abort_report(self):
        self.market.get_security.return_value = failure("NO_SECURITY_DATA", "자료 없음")
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions()))
        self.assertEqual(run["status"], "completed")
        self.assertIsNone(run["result"]["report"]["rationale"][0]["value"])
        self.assertEqual(run["result"]["tool_failures"][0]["code"], "NO_SECURITY_DATA")
        self.etherscan.get_recent_transfers.assert_called_once()

    def test_logger_can_be_disconnected_without_breaking_main_agent(self):
        self.service.bus._subscribers.clear()
        self.service.bus.subscribe(Mock(side_effect=RuntimeError("logger failure")))
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions()))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(self.service.store.get_events(run["id"]), [])
        self.assertGreater(self.service.bus.failures, 0)

    def test_memory_updates_only_explicit_fields(self):
        first = self.run_request(ChatRequest(mode="structured",conditions=conditions(criteria={"top10_percent":"50"})))
        second = self.run_request(ChatRequest(mode="structured",conditions=Conditions(ends_at="2026-11-19T17:00:00+09:00")),first["session_id"])
        current = second["result"]["conditions"]
        self.assertEqual(current["token_address"], TOKEN)
        self.assertEqual(current["interval_minutes"], 10)
        self.assertEqual(current["criteria"]["top10_percent"], "50")
        self.assertEqual(current["ends_at"], "2026-11-19T17:00:00+09:00")

    def test_llm_calls_are_real_branches_and_tool_plan_is_logged(self):
        fake = Mock()
        fake.parse.return_value = {"intent":"plan","updates":conditions().model_dump(mode="json",exclude_unset=True),"reason":"관찰 기간이 있는 계획 요청"}
        fake.choose_tools.return_value = [{"name":name,"arguments":{"token_address":TOKEN}} for name in ("find_token_pools","get_token_security","get_token_transfers")]
        self.service.agent.llm = fake
        run = self.run_request(ChatRequest(message=f"토큰 {TOKEN} 관찰 계획"))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["result"]["llm_calls"], 2)
        fake.parse.assert_called_once(); fake.choose_tools.assert_called_once()
        events = self.service.store.get_events(run["id"])
        self.assertTrue(any(event["kind"] == "decision" and event["payload"].get("llm_used") for event in events))

    def test_llm_cannot_switch_token_or_period(self):
        fake = Mock()
        fake.parse.return_value = {"intent":"plan","updates":conditions().model_dump(mode="json"),"reason":"plan"}
        fake.choose_tools.return_value = [{"name":"get_token_transfers","arguments":{"token_address":POOL,"hours":168}}]
        self.service.agent.llm = fake
        run = self.run_request(ChatRequest(message=f"토큰 {TOKEN} 테스트"))
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["result"]["error"]["code"], "INVALID_TOOL_PLAN")
        self.etherscan.get_recent_transfers.assert_not_called()

    def test_llm_cannot_invent_address_during_extraction(self):
        fake = Mock()
        fake.parse.return_value = {"intent":"plan","updates":conditions(token_address=POOL).model_dump(mode="json"),"reason":"plan"}
        self.service.agent.llm = fake
        run = self.run_request(ChatRequest(message=f"이 토큰 {TOKEN}을 관찰해줘"))
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["result"]["error"]["code"], "LLM_INVALID_OUTPUT")
        fake.choose_tools.assert_not_called()

    def test_malformed_llm_tool_arguments_fail_before_any_external_call(self):
        fake = Mock()
        fake.parse.return_value = {"intent":"plan","updates":conditions().model_dump(mode="json"),"reason":"plan"}
        self.service.agent.llm = fake
        for arguments in ({"token_address":123}, [TOKEN], None, {"token_address":TOKEN,"unexpected":True}):
            with self.subTest(arguments=arguments):
                fake.choose_tools.return_value = [{"name":"find_token_pools","arguments":arguments}]
                run = self.run_request(ChatRequest(message=f"토큰 {TOKEN} 계획"))
                self.assertEqual(run["result"]["error"]["code"], "INVALID_TOOL_PLAN")
        self.market.get_pools.assert_not_called()
        self.etherscan.get_recent_transfers.assert_not_called()

    def test_plan_crud_overlap_warning_and_log_delete(self):
        run = self.run_request(ChatRequest(mode="structured",conditions=conditions()))
        body = {key:value for key,value in run["result"]["plan_draft"].items() if key != "sample_count"}
        one = self.service.store.save_plan(PlanDraft.model_validate(body))
        two = self.service.store.save_plan(PlanDraft.model_validate(body))
        self.assertEqual(len(two["overlaps"]), 1)
        body["title"] = "수정한 계획"
        self.service.store.save_plan(PlanDraft.model_validate(body),one["plan"]["id"])
        self.assertEqual(self.service.store.get_plan(one["plan"]["id"])["title"], "수정한 계획")
        self.assertTrue(self.service.store.delete_run(run["id"]))
        self.assertEqual(self.service.store.get_events(run["id"]), [])
        self.assertIsNotNone(self.service.store.get_plan(one["plan"]["id"]))
        self.assertTrue(self.service.store.delete_plan(two["plan"]["id"]))

    def test_plan_model_rejects_naive_time_and_budget_violation(self):
        values = dict(title="x",token_address=TOKEN,pool_address=POOL,pool_name="test",starts_at="2026-11-19T14:00:00+09:00",ends_at="2026-11-19T16:00:00+09:00",interval_minutes=5,max_liquidity_calls=20)
        with self.assertRaises(ValidationError): PlanDraft(**values)
        values.update(interval_minutes=10,starts_at="2026-11-19T14:00:00")
        with self.assertRaises(ValidationError): PlanDraft(**values)

    def test_same_pool_history_is_required_for_decline(self):
        results = {name:self.registry.call(name,{"token_address":TOKEN}).model_dump(mode="json") for name in self.registry.tools}
        cond = conditions(criteria={"liquidity_drop_percent":"20","comparison_hours":1})
        report = build_report(cond,results,pool(),None,NOW)
        self.assertEqual(report["rationale"][2]["status"], "판정 불가")
        baseline = {**pool(),"liquidity_usd":"1000","observed_at":(NOW-timedelta(hours=1)).isoformat()}
        report = build_report(cond,results,pool(),baseline,NOW)
        self.assertEqual(report["rationale"][2]["value"]["liquidity_drop_percent"], "50.0000")
        self.assertEqual(report["rationale"][2]["status"], "관찰 필요")
        self.service.store.add_snapshot(TOKEN,baseline,NOW-timedelta(hours=1))
        self.assertIsNone(self.service.store.snapshot_before(TOKEN,POOL2,NOW))

    def test_stale_future_or_mismatched_history_cannot_produce_decline(self):
        cond = conditions(criteria={"liquidity_drop_percent":"20","comparison_hours":1})
        base = {**pool(),"liquidity_usd":"1000","observed_at":(NOW-timedelta(hours=1)).isoformat()}
        invalid = [
            {**base,"observed_at":(NOW-timedelta(hours=2)).isoformat()},
            {**base,"observed_at":(NOW-timedelta(minutes=59)).isoformat()},
            {**base,"observed_at":NOW.isoformat()},
            {**base,"pool_address":POOL2}, {**base,"token_address":POOL2},
            {**base,"observed_at":"invalid"}, {**base,"observed_at":"2026-11-18T02:00:00"},
        ]
        for baseline in invalid:
            with self.subTest(baseline=baseline):
                metric = build_report(cond,{},pool(),baseline,NOW)["rationale"][2]
                self.assertEqual(metric["status"], "판정 불가")
                self.assertIsNone(metric["value"]["liquidity_drop_percent"])
        valid = {**base,"observed_at":(NOW-timedelta(hours=1,minutes=3)).isoformat()}
        metric = build_report(cond,{},pool(),valid,NOW)["rationale"][2]
        self.assertEqual(metric["status"], "관찰 필요")
        self.assertEqual(metric["value"]["actual_comparison_seconds"], 3780)
        self.assertEqual(metric["value"]["baseline_tolerance_seconds"], 180)

    def test_snapshot_lookup_enforces_explicit_tolerance(self):
        cutoff = NOW-timedelta(hours=1)
        self.service.store.add_snapshot(TOKEN,pool(),cutoff-timedelta(minutes=4))
        self.service.store.add_snapshot(TOKEN,pool(),cutoff+timedelta(seconds=1))
        self.assertIsNone(self.service.store.snapshot_before(TOKEN,POOL,cutoff,tolerance_seconds=180))
        self.service.store.add_snapshot(TOKEN,pool(),cutoff-timedelta(minutes=3))
        baseline = self.service.store.snapshot_before(TOKEN,POOL,cutoff,tolerance_seconds=180)
        self.assertEqual(baseline["token_address"], TOKEN)
        self.assertEqual(baseline["observed_at"], (cutoff-timedelta(minutes=3)).isoformat())


class NewApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        registry,_,_=make_registry()
        self.service=Runtime(Settings(database_path=Path(self.tmp.name)/"api.db"),registry=registry)
        app.dependency_overrides[get_runtime]=lambda:self.service
        self.api=TestClient(app)

    def tearDown(self):
        self.api.close(); self.service.executor.shutdown(wait=True)
        app.dependency_overrides.clear(); self.tmp.cleanup()

    def test_frontend_registry_and_no_log_update_endpoint(self):
        self.assertEqual(self.api.get("/").status_code,200)
        registry=self.api.get("/api/tools").json()["data"]
        self.assertEqual(len(registry["tools"]),4)
        self.assertIn("replan",registry["graph"])
        self.assertEqual(self.api.put("/api/logs/test",json={}).status_code,405)
        self.assertEqual(self.api.put("/api/runs/test",json={}).status_code,405)

    def test_plan_api_lifecycle(self):
        draft=PlanDraft(title="API test",token_address=TOKEN,pool_address=POOL,pool_name="test",starts_at="2026-11-19T14:00:00+09:00",ends_at="2026-11-19T16:00:00+09:00",interval_minutes=10)
        response=self.api.post("/api/plans",json=draft.model_dump(mode="json"))
        self.assertEqual(response.status_code,201)
        plan_id=response.json()["data"]["plan"]["id"]
        self.assertEqual(self.api.get("/api/plans/"+plan_id).status_code,200)
        self.assertEqual(len(self.api.get("/api/plans").json()["data"]),1)
        self.assertEqual(self.api.delete("/api/plans/"+plan_id).status_code,200)
        self.assertEqual(self.api.get("/api/plans/"+plan_id).status_code,404)


class PublicApiTests(unittest.TestCase):
    @patch.object(RateGate,"wait")
    def test_goplus_missing_flags_stay_unknown_and_percent_units(self,_gate):
        response=Mock(status_code=200)
        response.json.return_value={"code":1,"result":{TOKEN:{"holder_count":"1","holders":[{"address":POOL,"percent":"0.25","balance":"25"}],"is_proxy":"1"}}}
        with patch("app.tools.market.requests.get",return_value=response):
            result=MarketClient().get_security(TOKEN)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["holders"][0]["share"],"0.25")
        self.assertIsNone(result.data["permissions"]["is_mintable"])
        self.assertFalse(result.data["owner_address_known"])

    @patch.object(RateGate,"wait")
    def test_dex_ignores_wrong_chain_and_missing_does_not_become_zero(self,_gate):
        response=Mock(status_code=200)
        row={"chainId":"ethereum","pairAddress":POOL,"baseToken":{"address":TOKEN,"symbol":"T"},"quoteToken":{"address":POOL2,"symbol":"ETH"},"liquidity":{"usd":0},"volume":{},"dexId":"test"}
        response.json.return_value=[{**row,"chainId":"bsc"},row]
        with patch("app.tools.market.requests.get",return_value=response):
            result=MarketClient().get_pools(TOKEN)
        self.assertEqual(len(result.data["pools"]),1)
        self.assertEqual(result.data["pools"][0]["liquidity_usd"],"0")
        self.assertIsNone(result.data["pools"][0]["volume_h24"])


if __name__ == "__main__":
    unittest.main()
