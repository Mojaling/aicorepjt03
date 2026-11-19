import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from threading import Event
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, get_runtime
from app.monitoring.analysis import build_monitor_sample
from app.monitoring.collector import TOPICS, TransferCollector, decode_log
from app.monitoring.patterns import compare_patterns, references
from app.monitoring.policy import ZERO
from app.monitoring.rpc import EthereumRPC
from app.monitoring.service import MonitoringService
from app.monitoring.store import MonitorStore
from app.schemas import Success, failure
from app.storage import Store
from app.tools.market import MarketClient

TOKEN="0x"+"a"*40
ACTOR="0x"+"b"*40
POOL="0x"+"c"*40
HASH="0x"+"1"*64
BLOCK_HASH="0x"+"2"*64
NOW=datetime(2026,11,19,6,tzinfo=timezone.utc)


def word(value):return "0x"+value[2:].rjust(64,"0")


def log(index=0,block=102,value=10,**changes):
    topic=next(topic for topic,kind in TOPICS.items() if kind=="transfer")
    return {"address":TOKEN,"transactionHash":HASH,"blockHash":BLOCK_HASH,"blockNumber":hex(block),
            "transactionIndex":"0x0","logIndex":hex(index),"removed":False,
            "topics":[topic,word(ACTOR),word(POOL)],"data":"0x"+format(value,"064x"),**changes}


def observation(end=103):
    return {"block":{"number":end,"timestamp":100000,"hash":BLOCK_HASH},"confirmations":12,
            "total_supply_raw":"1000","decimals":0,"authorities":{"owner":ACTOR,"admin":ZERO,"implementation":ZERO,"beacon":ZERO},
            "controller_kinds":{ACTOR:"코드 없음"},"limitations":["전체 권한은 전수 검증하지 않습니다."]}


def market_pool(**changes):
    return {"pool_address":POOL,"liquidity_usd":"80","volume_h24":"60",**changes}


def sample(baselines=None,collection=None,pool=None,previous=None,security=None):
    return build_monitor_sample({"token_address":TOKEN},observation(),security,pool or market_pool(),[market_pool()],
        collection or {"coverage":{"complete":True},"events":[]},baselines or {1:None,24:None},previous,NOW)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Store(Path(self.tmp.name)/"test.db")
        self.store=MonitorStore(self.base)
        self.monitor=self.store.add(TOKEN,1)
        self.mid=self.monitor["id"]

    def tearDown(self):self.tmp.cleanup()

    def test_address_is_idempotent_pause_keeps_history_and_registration_resumes(self):
        self.store.sample(self.mid,{"as_of":NOW.isoformat()},NOW)
        self.assertEqual(self.store.add(TOKEN,1)["id"],self.mid)
        with self.assertRaises(ValueError):self.store.add(ACTOR,1)
        self.store.enable(self.mid,False,1)
        resumed=self.store.add(TOKEN,1)
        self.assertTrue(resumed["enabled"])
        self.assertEqual(len(self.store.history(self.mid)),1)

    def test_lease_prevents_duplicate_collection_and_survives_restart(self):
        now=time.time()
        self.assertIsNotNone(self.store.claim(now))
        restarted=MonitorStore(Store(self.base.path))
        self.assertIsNone(restarted.claim(now+1))
        self.assertEqual(restarted.claim(now+601)["id"],self.mid)

    def test_resume_cannot_exceed_concurrent_token_limit(self):
        self.store.enable(self.mid,False,1)
        self.store.add(ACTOR,1)
        with self.assertRaises(ValueError):self.store.enable(self.mid,True,1)
        self.assertFalse(self.store.get(self.mid)["enabled"])

    def test_replayed_ranges_do_not_duplicate_or_hide_gaps(self):
        self.store.add_ranges(self.mid,100,109,span=3)
        job=self.store.pending(self.mid,100)
        self.store.complete(job,[])
        self.store.add_ranges(self.mid,100,111,span=3)
        coverage=self.store.coverage(self.mid,100,111)
        self.assertEqual(coverage["covered_blocks"],1)
        self.assertFalse(coverage["complete"])
        while job:=self.store.pending(self.mid,100):self.store.complete(job,[])
        self.assertEqual(self.store.coverage(self.mid,100,111)["covered_blocks"],12)

    def test_same_transaction_has_multiple_independent_log_events(self):
        self.store.add_ranges(self.mid,102,102)
        job=self.store.pending(self.mid,102)
        events=[decode_log(log(i),TOKEN,102,102) for i in (0,1)]
        self.store.complete(job,events)
        self.store.complete(job,events)
        self.assertEqual(len(self.store.transfers(self.mid,102,102)),2)

    def test_baseline_requires_actual_time_window_and_daily_budget_is_atomic(self):
        self.store.sample(self.mid,{"as_of":NOW.isoformat()},NOW)
        self.assertIsNone(self.store.before(self.mid,NOW-timedelta(hours=1),300))
        self.assertIsNone(self.store.before(self.mid,NOW+timedelta(hours=1),300))
        self.assertIsNotNone(self.store.before(self.mid,NOW+timedelta(seconds=100),300))
        self.assertTrue(self.store.reserve("test",3,5))
        self.assertFalse(self.store.reserve("test",3,5))
        self.assertTrue(self.store.reserve("test",2,5))

    def collector(self):
        rpc=Mock()
        rpc.block.return_value=Success(data=observation()["block"])
        result=TransferCollector(self.store,rpc,Mock())
        result.start_block=Mock(return_value=Success(data=100))
        return result,rpc

    def test_range_limit_splits_and_network_failure_resumes_without_losing_events(self):
        collector,rpc=self.collector()
        rpc.call.side_effect=[failure("RPC_RANGE_LIMIT","limit"),Success(data=[log()]),failure("RPC_UNAVAILABLE","offline")]
        first=collector.collect(self.monitor,observation(),3)
        self.assertFalse(first["coverage"]["complete"])
        self.assertEqual(first["coverage"]["covered_blocks"],2)
        self.assertEqual(len(first["events"]),1)
        rpc.call.side_effect=None
        rpc.call.return_value=Success(data=[])
        second=collector.collect({**self.monitor,"state":first["state"]},observation(),3)
        self.assertTrue(second["coverage"]["complete"])
        self.assertEqual(len(second["events"]),1)
        self.assertEqual(rpc.call.call_args.args[1][0]["fromBlock"],"0x64")

    def test_invalid_or_duplicate_provider_logs_do_not_mark_range_complete(self):
        for rows in ([log(),log()], [log(removed=True)], [log(block=99)], [None]):
            collector,rpc=self.collector()
            rpc.call.return_value=Success(data=rows)
            result=collector.collect(self.monitor,observation(),1)
            self.assertEqual(result["error"]["code"],"INVALID_LOG_RESPONSE")
            self.assertFalse(result["coverage"]["complete"])

    def test_controller_scope_includes_permissions_but_excludes_its_own_token_transfers(self):
        collector,rpc=self.collector()
        ownership=next(t for t,k in TOPICS.items() if k=="ownership_change")
        rpc.call.return_value=Success(data=[log(address=ACTOR),log(1,address=ACTOR,topics=[ownership,word(TOKEN),word(ACTOR)],data="0x")])
        observed=observation()
        observed["controller_kinds"]={ACTOR:"컨트랙트 또는 위임 코드"}
        result=collector.collect(self.monitor,observed,1)
        self.assertEqual(len(result["events"]),1)
        self.assertEqual(result["events"][0]["type"],"ownership_change")
        self.assertIn(ACTOR,result["coverage"]["scope_addresses"])

    def test_reorg_discards_cached_events_before_rebuilding_range(self):
        self.store.add_ranges(self.mid,100,103)
        self.store.complete(self.store.pending(self.mid,100),[decode_log(log(),TOKEN,100,103)])
        collector,rpc=self.collector()
        rpc.call.return_value=Success(data=[])
        state={"known_end_block":103,"chain_anchor":{"number":103,"hash":"0x"+"f"*64}}
        result=collector.collect({**self.monitor,"state":state},observation(),1)
        self.assertEqual(result["events"],[])
        self.assertTrue(result["coverage"]["complete"])
        self.assertTrue(result["state"]["chain_reorg_detected"])


class EvidenceTests(unittest.TestCase):
    def test_conflicting_provider_balances_do_not_produce_concentration_verdict(self):
        holders=Success(data={"holders":[{"share":"1","balance":"2000"}],"holders_complete":True})
        result=sample(security=holders)
        metric=result["report"]["rationale"][0]
        self.assertEqual(metric["status"],"판정 불가")
        self.assertEqual(metric["value"]["balance_supply_check"]["status"],"자료 불일치")
        self.assertEqual(metric["value"]["observed_percent"],"100")

    def test_pool_id_supports_liquidity_comparison_but_is_not_a_transfer_address(self):
        identifier="0x"+"d"*64
        pools=[market_pool(pool_address=identifier,pool_identifier_type="pool_id")]
        baselines={h:{"as_of":(NOW-timedelta(hours=h)).isoformat(),"pool":{**pools[0],"liquidity_usd":"100","volume_h24":"100"}} for h in (1,24)}
        result=build_monitor_sample({"token_address":TOKEN},observation(),None,pools[0],pools,{"coverage":{"complete":True},"events":[]},baselines,None,NOW)
        self.assertEqual(result["report"]["rationale"][2]["status"],"관찰 필요")
        self.assertTrue(all(p["status"]=="판정 불가" for p in result["patterns"]))
        self.assertTrue(any("Pool ID" in text for text in result["patterns"][0]["limitations"]))
    def test_first_read_never_invents_comparison_history_or_permission_certainty(self):
        result=sample()
        self.assertEqual(result["report"]["status"],"판정 불가")
        self.assertEqual(result["report"]["rationale"][2]["status"],"판정 불가")
        self.assertIsNone(result["report"]["rationale"][2]["value"]["comparisons"][0]["liquidity_drop_percent"])
        self.assertEqual(result["report"]["rationale"][3]["value"]["full_authority_verification"],"판정 불가")

    def test_same_pool_actual_baselines_compute_both_windows(self):
        baselines={h:{"as_of":(NOW-timedelta(hours=h)).isoformat(),"pool":market_pool(liquidity_usd="100",volume_h24="100")} for h in (1,24)}
        result=sample(baselines)
        value=result["report"]["rationale"][2]
        self.assertEqual(value["status"],"관찰 필요")
        self.assertEqual(value["value"]["comparisons"][1]["actual_seconds"],86400)
        self.assertEqual(value["value"]["comparisons"][0]["liquidity_drop_percent"],"20.0000")
        baselines[1]["pool"]["pool_address"]=ACTOR
        self.assertEqual(sample(baselines)["report"]["rationale"][2]["status"],"판정 불가")

    def test_partial_coverage_keeps_positive_signals_and_exact_large_quantities(self):
        amount=10**50+123
        event=decode_log(log(value=amount),TOKEN,102,102)
        result=sample(collection={"events":[event],"coverage":{"complete":False}})
        metric=result["report"]["rationale"][1]
        self.assertEqual(metric["status"],"판정 불가")
        self.assertEqual(metric["value"]["observed_large_transfer_event_count"],1)
        self.assertEqual(metric["value"]["observed_large_transfer_total_amount"],str(amount))
        self.assertTrue(result["report"]["observed_signals"])

    def test_historical_receipts_reproduce_sourced_order_without_claiming_model_accuracy(self):
        case=references()[0]
        evidence=case["reference_evidence"]
        self.assertEqual(evidence["receipt_count"],5)
        # This replay tests ordering only; threshold=1 does not calibrate the production 1% policy.
        result=compare_patterns(evidence["events"],set(case["reference_pool_addresses"]),set(),{"complete":False},1)[0]
        self.assertEqual(result["status"],"순서 일치")
        self.assertEqual(result["matched_count"],3)
        self.assertIn("학습",result["limitations"][0])
        shuffled=[{**e,"block_number":-e["block_number"]} for e in evidence["events"]]
        self.assertNotEqual(compare_patterns(shuffled,set(case["reference_pool_addresses"]),set(),{"complete":True},1)[0]["status"],"순서 일치")

    def test_initial_owner_assignment_and_missing_supply_are_not_complete_matches(self):
        events=[{**e} for e in references()[0]["reference_evidence"]["events"]]
        for e in events:
            if e["type"]=="ownership_change":e["previous"]=ZERO
        self.assertEqual(compare_patterns(events,{POOL},set(),{"complete":True},1)[0]["matched_count"],0)
        self.assertEqual(compare_patterns([],set(),set(),{"complete":True},None)[0]["status"],"판정 불가")


class RPCTests(unittest.TestCase):
    def test_bytes32_pool_ids_are_opt_in_and_do_not_change_legacy_agent_address_contract(self):
        client=MarketClient()
        row={"chainId":"ethereum","pairAddress":"0x"+"d"*64,"baseToken":{"address":TOKEN,"symbol":"T"},"quoteToken":{"address":ACTOR,"symbol":"Q"},"liquidity":{"usd":100},"volume":{"h24":50}}
        client._get=Mock(return_value=Success(data=[row]))
        self.assertFalse(client.get_pools(TOKEN).ok)
        result=client.get_pools(TOKEN,include_pool_ids=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.data["pools"][0]["pool_identifier_type"],"pool_id")
        self.assertIn("dexscreener.com/ethereum/",result.data["pools"][0]["url"])
    def test_candidate_feed_filters_chain_address_and_duplicates_without_inventing_candidates(self):
        client=MarketClient()
        client._get=Mock(return_value=Success(data=[{"chainId":"ethereum","tokenAddress":TOKEN},{"chainId":"ethereum","tokenAddress":TOKEN},
            {"chainId":"bsc","tokenAddress":ACTOR},{"chainId":"ethereum","tokenAddress":"invalid"},None]))
        self.assertEqual(client.get_candidates().data["addresses"],[TOKEN])
        client._get.return_value=Success(data=[])
        self.assertEqual(client.get_candidates().data["addresses"],[])
        client._get.return_value=failure("RATE_LIMITED","offline")
        self.assertEqual(client.get_candidates().error.code,"RATE_LIMITED")
        client._get.side_effect=[failure("RATE_LIMITED","offline"),Success(data=[{"chainId":"ethereum","tokenAddress":TOKEN}])]
        partial=client.get_candidates()
        self.assertTrue(partial.ok)
        self.assertEqual(partial.data["addresses"],[TOKEN])
        self.assertEqual(len(partial.data["errors"]),1)

    def test_read_only_allowlist_and_malformed_code_do_not_create_authority_certainty(self):
        rpc=EthereumRPC(Settings(),Mock())
        with self.assertRaises(ValueError):rpc.call("eth_sendRawTransaction",["0x"])
        rpc.block=Mock(return_value=Success(data=observation()["block"]))
        rpc.many=Mock(side_effect=[[Success(data="0x1"),Success(data="0x80")],
            [Success(data="garbage")]+[Success(data="0x"+"0"*64) for _ in range(6)]])
        self.assertEqual(rpc.observe(TOKEN).error.code,"INVALID_RESPONSE")

    def test_empty_owner_result_is_unknown_while_zero_slots_are_preserved(self):
        rpc=EthereumRPC(Settings(),Mock())
        rpc.block=Mock(return_value=Success(data=observation()["block"]))
        rpc.many=Mock(side_effect=[[Success(data="0x1"),Success(data="0x80")],
            [Success(data=v) for v in ["0x6000",word("0x12"),word("0x1000"),"0x",word(ZERO),word(ZERO),word(ZERO)]]])
        result=rpc.observe(TOKEN)
        self.assertTrue(result.ok)
        self.assertIsNone(result.data["authorities"]["owner"])
        self.assertEqual(result.data["authorities"]["admin"],ZERO)
        self.assertEqual(result.data["unavailable_calls"]["owner"],"NONSTANDARD_RESULT")


class SchedulerApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.settings=Settings(database_path=Path(self.tmp.name)/"monitor.db")
        self.runtime=SimpleNamespace(settings=self.settings,store=Store(self.settings.database_path),etherscan=Mock(),market=Mock())
        self.service=MonitoringService(self.runtime)
        self.runtime.monitoring=self.service

    def tearDown(self):
        self.service.stop()
        app.dependency_overrides.clear()
        self.tmp.cleanup()

    def test_due_collects_automatically_repeatedly_and_pause_prevents_further_collection(self):
        monitor=self.service.add(TOKEN)
        self.service.collect=Mock(return_value=({"backfill_pending":True},None))
        self.assertTrue(self.service.tick())
        self.assertFalse(self.service.tick())
        next_due=self.service.store.get(monitor["id"])["next_due"]
        self.assertLess(next_due-time.time(),31)
        with patch("app.monitoring.service.time.time",return_value=next_due+1):self.assertTrue(self.service.tick())
        self.assertEqual(self.service.collect.call_count,2)
        self.service.store.enable(monitor["id"],False,5)
        with patch("app.monitoring.service.time.time",return_value=next_due+900):self.assertFalse(self.service.tick())

    def test_automatic_discovery_obeys_limit_pause_and_persists_across_restart(self):
        paused=self.service.add(TOKEN)
        self.service.store.enable(paused["id"],False,5)
        self.runtime.market.get_candidates.return_value=Success(data={"addresses":[TOKEN,ACTOR,POOL],"feed_rows":3})
        self.service.store.discovery(True)
        self.service.discover()
        state=self.service.store.discovery()
        self.assertEqual(state["added_addresses"],[ACTOR,POOL])
        self.assertFalse(self.service.store.get(paused["id"])["enabled"])
        self.service.discover()
        self.runtime.market.get_candidates.assert_called_once()
        restarted=MonitorStore(Store(self.settings.database_path))
        self.assertTrue(restarted.discovery()["enabled"])
        self.assertEqual(len(restarted.list()),3)

    def test_discovery_does_not_fetch_or_replace_when_all_slots_occupied(self):
        self.service.settings=self.settings.model_copy(update={"monitor_max_tokens":1})
        self.service.add(TOKEN)
        self.service.store.discovery(True)
        self.service.discover()
        self.runtime.market.get_candidates.assert_not_called()
        self.assertEqual(len(self.service.store.list()),1)

    def test_background_thread_repeats_without_ui_or_manual_requests(self):
        self.service.settings=self.settings.model_copy(update={"monitor_interval_seconds":0.01})
        self.service.add(TOKEN)
        twice=Event()
        calls=[]
        def collect(monitor):
            calls.append(monitor["id"])
            if len(calls)>=2:twice.set()
            return {},None
        self.service.collect=collect
        self.service.start()
        self.assertTrue(twice.wait(5))
        self.service.stop()
        self.assertFalse(self.service.thread.is_alive())

    def test_long_collection_interval_does_not_use_stale_history_for_one_hour_comparison(self):
        self.service.settings=self.settings.model_copy(update={"monitor_interval_seconds":86400})
        monitor=self.service.add(TOKEN)
        old_at=datetime.now(timezone.utc)-timedelta(hours=8)
        self.service.store.sample(monitor["id"],{**sample(),"as_of":old_at.isoformat()},old_at)
        self.service.rpc.observe=Mock(return_value=Success(data=observation()))
        self.service.collector.collect=Mock(return_value={"state":{},"coverage":None,"events":[]})
        self.runtime.market.get_security.return_value=failure("NO_SECURITY_DATA","unavailable")
        self.runtime.market.get_pools.return_value=Success(data={"pools":[market_pool()]})
        self.service.collect(monitor)
        metric=self.service.store.get(monitor["id"])["latest"]["report"]["rationale"][2]
        self.assertIsNone(metric["value"]["comparisons"][0]["baseline_at"])

    def test_scheduler_error_releases_lease_and_preserves_safe_failure(self):
        monitor=self.service.add(TOKEN)
        self.service.collect=Mock(side_effect=RuntimeError("sensitive-test-string"))
        self.service.tick()
        value=self.service.store.get(monitor["id"])
        self.assertFalse(value["collecting"])
        self.assertNotIn("sensitive-test-string",value["last_error"])
        self.assertGreater(value["next_due"]-time.time(),890)

    def test_only_address_is_required_lifecycle_and_no_llm_or_external_call_on_registration(self):
        app.dependency_overrides[get_runtime]=lambda:self.runtime
        with patch.object(self.service,"start"),TestClient(app) as client:
            result=client.post("/api/monitors",json={"token_address":TOKEN})
            self.assertEqual(result.status_code,202)
            mid=result.json()["data"]["id"]
            self.assertIsNone(client.get("/api/monitors/"+mid).json()["data"]["latest"])
            self.assertEqual(client.post("/api/monitors",json={"token_address":TOKEN,"threshold":99}).status_code,422)
            self.assertEqual(client.post("/api/monitors",json={"token_address":"0xbad"}).status_code,422)
            client.post(f"/api/monitors/{mid}/pause")
            self.assertEqual(client.post(f"/api/monitors/{mid}/collect").status_code,409)
            self.assertEqual(client.post(f"/api/monitors/{mid}/resume").status_code,202)
            self.assertEqual(client.get("/api/reference-cases").json()["data"]["cases"][0]["reference_evidence"]["receipt_count"],5)
            self.assertEqual(client.get("/api/monitors/missing").status_code,404)
        self.runtime.market.get_security.assert_not_called()
        self.runtime.etherscan._block_at.assert_not_called()


if __name__=="__main__":unittest.main()
