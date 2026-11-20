import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from eth_hash.auto import keccak

from app.config import Settings
from app.storage import Store
from app.detector.store import RadarStore
from app.detector.models import Hypothesis,DEFAULT_RULES
from app.detector.engine import features_at,evaluate,replay,analyze_market
from app.detector.providers import normalize_candles,MarketProviders,PublicGateway,SourceError
from app.detector.liquidations import decode_liquidations
from app.detector.dex import decode_swap,dump_rebounds,SWAP
from app.detector.onchain import ChainInspector
from app.main import app,get_runtime


def bars(n=80):
    return [{"time":3600*i,"open":100.,"high":101.,"low":99.,"close":100.,"base_volume":10.,"quote_volume":1000.} for i in range(n)]


class EngineTests(unittest.TestCase):
    def test_market_core_is_useful_without_derivatives(self):
        data=bars();r=analyze_market(data,{},DEFAULT_RULES,80*3600)
        self.assertEqual(r["status"],"정상")
        self.assertTrue(r["core_ready"])
        self.assertIsNone(r["feature"]["values"]["oi_change_4h_pct"])
        self.assertEqual(r["evaluations"][1]["state"],"미충족")

    def test_known_signal_not_erased_by_independent_missing_data(self):
        data=bars()
        for row in data[-4:]:row.update(open=150,close=150,high=151,low=149,quote_volume=10000,base_volume=10000/150)
        result=analyze_market(data,{},DEFAULT_RULES,80*3600)
        self.assertEqual(result["status"],"관찰 필요")
        self.assertEqual(result["events"][0]["rule_id"],"price_volume")

    def test_stale_missing_or_future_core_not_normal(self):
        for data,at in [(bars(),100*3600),([],3600),(bars(),0)]:
            self.assertEqual(analyze_market(data,{},DEFAULT_RULES,at)["status"],"판정 불가")

    def test_gap_is_not_synthetic_zero_volume(self):
        data=bars();data.pop(-10)
        feature=features_at(data,[],[],len(data)-1)
        self.assertIsNone(feature["values"]["volume_ratio_4h"])
        self.assertIsNone(feature["vwap_24h"])

    def test_weighted_vwap_and_close_twap_are_different(self):
        data=bars();data[-1].update(close=200,high=200,quote_volume=20000,base_volume=100)
        feature=features_at(data,[],[],len(data)-1)
        self.assertAlmostEqual(feature["vwap_24h"],43000/330)
        self.assertAlmostEqual(feature["twap_close_24h"],2500/24)

    def test_future_oi_and_funding_cannot_change_past_features(self):
        data=bars();oi=[{"time":i*3600,"value":100+i} for i in range(100)]
        funding=[{"time":i*4*3600,"rate":.001,"interval_hours":4} for i in range(25)]
        a=features_at(data,oi,funding,40)
        b=features_at(data,oi+[{'time':999999,'value':1e10}],funding+[{'time':999999,'rate':.5,'interval_hours':1}],40)
        self.assertEqual(a,b)
        self.assertEqual(a["values"]["funding_8h_bps"],20)

    def test_liquidations_unobserved_not_zero(self):
        self.assertIsNone(features_at(bars(),[],[],79)["values"]["short_liquidation_1h_usdt"])
        self.assertEqual(features_at(bars(),[],[],79,[])["values"]["short_liquidation_1h_usdt"],0)

    def test_unknown_and_false_are_distinguished(self):
        rule={"id":"x","version":1,**Hypothesis(name="test",narrative="a test rule",clauses=[{"feature":"oi_change_4h_pct","operator":">=","threshold":5}]).model_dump()}
        feature=features_at(bars(),[],[],79)
        self.assertEqual(evaluate(rule,feature)["state"],"자료 부족")
        feature["values"]["oi_change_4h_pct"]=0
        self.assertEqual(evaluate(rule,feature)["state"],"미충족")

    def test_replay_records_rising_edge_and_future_only_as_outcome(self):
        data=bars()
        for i in range(50,80):data[i].update(close=150,open=150,high=151,low=149,quote_volume=10000,base_volume=10000/150)
        result=replay(data,[],[],DEFAULT_RULES[0])
        self.assertEqual(result["summary"]["trigger_count"],1)
        event=result["events"][0]
        self.assertEqual(event["bar_index"],50)
        self.assertEqual(event["forward_4h_pct"],0)
        shortened=replay(data[:51],[],[],DEFAULT_RULES[0])
        self.assertEqual(event["checks"],shortened["events"][0]["checks"])
        self.assertIsNone(shortened["events"][0]["forward_4h_pct"])


class ProviderTests(unittest.TestCase):
    def test_actual_exchange_formats_and_incomplete_bar(self):
        mexc=[[0,'1','2','.5','1.5','10',3599999,'15'],[3600000,'2','3','1','2.5','10',7199999,'25']]
        gate=[['0','15','1.5','2','.5','1','10','true']]
        self.assertEqual(normalize_candles(mexc,'standard',now=4000),normalize_candles(gate,'gate',now=4000))

    def test_conflicting_and_nonfinite_candles_rejected(self):
        row=[0,'1','2','.5','1.5','10',3599999,'15']
        for rows in ([row,[0,'1','2','.5','1.6','10',3599999,'15']],[[0,'1','2','.5','NaN','10',3599999,'15']]):
            with self.assertRaises(ValueError):normalize_candles(rows,'standard',now=4000)

    def test_inactive_or_same_ticker_wrong_instrument_not_accepted(self):
        gateway=Mock();gateway.get.return_value={"symbols":[{"symbol":"JCTUSDT","baseAsset":"OTHER","quoteAsset":"USDT","status":"TRADING"}]}
        with self.assertRaises(SourceError):MarketProviders(gateway).candles({"venue":"MEXC","base":"JCT"})

    def test_funding_interval_inferred_causally_and_oi_basis_consistent(self):
        gateway=Mock();gateway.get.side_effect=[{"result":{"list":[{"symbol":"JCTUSDT","baseCoin":"JCT","quoteCoin":"USDT","status":"Trading","contractType":"LinearPerpetual"}]}},
            {"retCode":0,"result":{"list":[{"timestamp":str(i*3600000),"openInterest":"200","singleOpenInterest":"100"} for i in range(10)]}},
            {"retCode":0,"result":{"list":[{"fundingRateTimestamp":str(i*14400000),"fundingRate":"0.001"} for i in range(6)]}}]
        data=MarketProviders(gateway).derivatives({"symbol":"JCT"})
        self.assertEqual(data["oi_basis"],"singleOpenInterest")
        self.assertEqual(data["oi"][0]["value"],100)
        self.assertIsNone(data["funding"][2]["interval_hours"])
        self.assertEqual(data["funding"][3]["interval_hours"],4)

    def test_no_perpetual_does_not_become_zero_oi(self):
        gateway=Mock();gateway.get.return_value={"result":{"list":[]}}
        with self.assertRaises(SourceError) as raised:MarketProviders(gateway).derivatives({"symbol":"JCT"})
        self.assertEqual(raised.exception.code,"NO_MATCHING_LINEAR_PERPETUAL")

    def test_liquidation_side_is_position_not_execution_side(self):
        stamp=int(time.time()*1000)
        events=decode_liquidations({"topic":"allLiquidation.JCTUSDT","data":[{"T":stamp,"s":"JCTUSDT","S":"Buy","v":"10","p":"2"},{"T":stamp,"s":"JCTUSDT","S":"Sell","v":"10","p":"3"}]})
        self.assertEqual([e["side"] for e in events],["long","short"])
        self.assertEqual(events[1]["notional"],30)

    def test_bsc_timestamp_boundary_uses_actual_blocks(self):
        rpc=Mock();rpc.block.side_effect=lambda n:Mock(ok=True,data={"timestamp":n*3})
        self.assertEqual(ChainInspector.boundary(rpc,100,1000).data,34)

    def test_v4_swap_signed_delta_and_target_price_direction(self):
        words=[(-100)%(1<<256),200,1<<96,1000,0,3000]
        log={"topics":[SWAP,'0x'+'a'*64,'0x'+'0'*24+'b'*40],"data":"0x"+''.join(f'{w:064x}' for w in words),"blockNumber":"0x1","logIndex":"0x0","transactionHash":"0x"+'c'*64,"blockHash":"0x"+'d'*64}
        result=decode_swap(log,'0x'+'a'*64,0,18,18)
        self.assertEqual(result["side"],"sell")
        self.assertEqual(result["price_quote"],1)
        self.assertEqual(decode_swap(log,'0x'+'a'*64,1,18,18)["side"],"buy")

    def test_dump_rebound_requires_order_and_time_window(self):
        data=[{"time":0,"price_quote":100,"side":"sell","tx":"a"},{"time":120,"price_quote":80,"side":"sell","tx":"b"},{"time":240,"price_quote":85,"side":"buy","tx":"c"}]
        self.assertEqual(dump_rebounds(data)[0]["buy_transactions"],["c"])
        data[-1]["time"]=5000
        self.assertEqual(dump_rebounds(data),[])


class StoreAndAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=RadarStore(Store(Path(self.tmp.name)/"test.db"))
    def tearDown(self):app.dependency_overrides.clear();self.tmp.cleanup()

    def test_claim_lease_budget_and_immutable_rules(self):
        self.assertFalse(self.store.claim());self.store.control(True);self.assertTrue(self.store.claim());self.assertFalse(self.store.claim())
        self.assertTrue(self.store.reserve("cg",9,10,monthly=True));self.assertFalse(self.store.reserve("cg",2,10,monthly=True))
        old=self.store.rules()[0];updated=self.store.save_rule({**old,"name":"changed"})
        self.assertEqual(updated["version"],2)
        with self.store.base.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM radar_rules WHERE id=?",(old["id"],)).fetchone()[0],2)

    def test_unsafe_hypothesis_schema_rejected(self):
        for feature in ('execute_python','wallet_profit'):
            with self.assertRaises(ValidationError):Hypothesis(name="bad",narrative="bad feature",clauses=[{"feature":feature,"operator":">","threshold":1}])

    def test_key_is_only_sent_to_its_provider_and_never_error_text(self):
        gateway=PublicGateway(Settings(coingecko_demo_key="unit-test-secret"),self.store)
        with patch('app.detector.providers.requests.get',return_value=Mock(status_code=403)) as get:
            with self.assertRaises(SourceError) as raised:gateway.get("CoinGecko","https://api.coingecko.com/api/v3/ping")
        self.assertNotIn("unit-test-secret",str(raised.exception))
        self.assertFalse(get.call_args.kwargs['allow_redirects'])
        with self.assertRaises(ValueError):gateway.get("CoinGecko","https://example.com/private")

    def test_new_landing_legacy_and_strict_rules_api(self):
        service=Mock();service.detector.store=self.store
        service.detector.asset.side_effect=self.store.latest
        app.dependency_overrides[get_runtime]=lambda:service
        with TestClient(app) as client:
            self.assertIn("ONCHAIN ANALYST",client.get('/').text)
            self.assertIn("ONCHAIN ANALYST",client.get('/legacy.html').text)
            self.assertEqual(len(client.get('/api/detector/rules').json()['data']['rules']),4)
            self.assertEqual(client.post('/api/detector/rules',json={"name":"invalid"}).status_code,422)
            self.assertEqual(client.get('/api/detector/assets/unknown').status_code,404)
            saved=client.post('/api/detector/rules',json=Hypothesis(name='custom',narrative='custom rule',clauses=[{'feature':'price_return_4h_pct','operator':'>=','threshold':25}]).model_dump()).json()['data']
            body=json.loads(json.dumps({key:saved[key] for key in ('name','narrative','clauses','counter_evidence')}));body['clauses'][0]['threshold']=30
            updated=client.put('/api/detector/rules/'+saved['id'],json=body).json()['data']
            self.assertEqual(updated['version'],2)
            replay=self.store.save_backtest('sample',saved['id'],{'rule':saved,'summary':{'trigger_count':1}})
            stored=client.get('/api/detector/backtests/'+replay['id']).json()['data']
            self.assertEqual(stored['rule']['version'],1)
            self.assertEqual(stored['rule']['clauses'][0]['threshold'],25)


if __name__=='__main__':unittest.main()
