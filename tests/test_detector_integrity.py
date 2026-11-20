import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock,patch
from eth_hash.auto import keccak

from app.config import Settings
from app.storage import Store
from app.detector.store import RadarStore
from app.detector.service import DetectorService
from app.detector.liquidations import LiquidationStream,decode_liquidations
from app.detector.evidence import combine
from app.detector.engine import analyze_market,features_at
from app.detector.models import DEFAULT_RULES
from app.detector.providers import MarketProviders,SourceError,normalize_candles
from app.detector.dex import decode_initialize,dump_rebounds,verify_pool_key,INITIALIZE
from app.detector.history import parse_history,parse_snapshots,GraphHistory
from app.schemas import failure
from tests.test_detector import bars


def observation(at):
    return {'asset':{'id':'sample'},'as_of':at,'spot':{'candles':bars()},'derivatives':{},'source_errors':[],
            'analysis':analyze_market(bars(),{},DEFAULT_RULES,80*3600),'onchain':[]}


class EvidenceTests(unittest.TestCase):
    def test_stale_chain_cannot_raise_new_warning(self):
        v=observation(10000)
        v['onchain']=[{'chain_id':56,'as_of':1,'concentration':{'top10_pct':99}}]
        self.assertEqual(combine(v,now=10000)['analysis']['status'],'정상')
        self.assertTrue(v['onchain'][0]['stale'])

    def test_partial_actual_signal_survives_missing_other_fields(self):
        v=observation(10000)
        v['onchain']=[{'chain_id':56,'as_of':10000,'transfers':{'large_count':2,'coverage':{'complete':False}}}]
        self.assertEqual(combine(v,now=10000)['analysis']['status'],'관찰 필요')
        self.assertFalse(v['analysis']['onchain_signals'][0]['coverage_complete'])
        self.assertEqual(combine(v,now=20000)['analysis']['status'],'판정 불가')

    def test_latest_liquidation_condition_is_reported_without_fake_history(self):
        rule={'id':'shorts','version':1,'name':'short event','clauses':[{'feature':'short_liquidation_1h_usdt','operator':'>=','threshold':100}],'counter_evidence':'single venue'}
        result=analyze_market(bars(),{},[rule],80*3600,[{'time':79*3600+1,'notional':150,'side':'short'}])
        self.assertEqual(result['status'],'관찰 필요')
        self.assertEqual(result['events'],[])
        self.assertEqual(len(result['current_matches']),1)

    def test_oi_gap_not_presented_as_complete_24h_recovery(self):
        points=[{'time':i*3600,'value':100+i} for i in range(50,81) if i!=65]
        self.assertIsNone(features_at(bars(),points,[],79)['values']['oi_rebound_24h_pct'])

    def test_bybit_malformed_response_is_typed_not_global_failure(self):
        gateway=Mock();gateway.get.return_value=[]
        with self.assertRaises(SourceError):MarketProviders(gateway).derivatives({'symbol':'X'})

    def test_funding_failure_preserves_real_oi(self):
        gateway=Mock();gateway.get.side_effect=[{'result':{'list':[{'symbol':'XUSDT','baseCoin':'X','quoteCoin':'USDT','status':'Trading','contractType':'LinearPerpetual'}]}},
            {'retCode':0,'result':{'list':[{'timestamp':'3600000','openInterest':'100'}]}},SourceError('Bybit','HTTP_500')]
        result=MarketProviders(gateway).derivatives({'symbol':'X'})
        self.assertEqual(result['oi'][0]['value'],100)
        self.assertEqual(result['funding'],[])
        self.assertEqual(result['errors'][0]['code'],'FUNDING_UNAVAILABLE')

    def test_upbit_utc_and_krw_volume(self):
        row={'candle_date_time_utc':'2026-11-19T00:00:00','opening_price':100,'high_price':120,'low_price':90,'trade_price':110,'candle_acc_trade_volume':5,'candle_acc_trade_price':550}
        result=normalize_candles([row],'upbit',now=1800000000)
        self.assertEqual(result[0]['quote_volume']/result[0]['base_volume'],110)
        self.assertEqual(result[0]['time']%3600,0)

    def test_initialization_pool_key_verified_not_just_ticker(self):
        addresses=['0x'+'1'*40,'0x'+'2'*40];fee=3000;spacing=60;hooks='0x'+'0'*40
        words=[f'{fee:064x}',f'{spacing:064x}',hooks[2:].rjust(64,'0'),f'{1<<96:064x}',f'{0:064x}']
        pid='0x'+keccak(bytes.fromhex(''.join(a[2:].rjust(64,'0') for a in addresses)+''.join(words[:3]))).hex()
        row={'topics':[INITIALIZE,pid,*['0x'+a[2:].rjust(64,'0') for a in addresses]],'data':'0x'+''.join(words)}
        self.assertEqual(decode_initialize(row,pid),addresses)
        self.assertEqual(verify_pool_key({'currency0':addresses[0],'currency1':addresses[1],'fee':fee,'tick_spacing':spacing,'hooks':hooks},pid),addresses)
        with self.assertRaises(ValueError):decode_initialize(row,'0x'+'f'*64)

    def test_same_block_buyers_after_rebound_not_included(self):
        rows=[{'time':100,'price_quote':p,'side':s,'tx':str(i)} for i,(p,s) in enumerate([(100,'sell'),(80,'sell'),(85,'buy'),(90,'buy')])]
        self.assertEqual(dump_rebounds(rows)[0]['buy_transactions'],['2'])


class DurableCollectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Store(Path(self.tmp.name)/'radar.db');self.store=RadarStore(self.base)
    def tearDown(self):self.tmp.cleanup()

    def test_stream_gap_is_unknown_and_continuity_survives_restart(self):
        base=time.time()-500
        self.store.touch_stream('a',['JCTUSDT'],base+100,base+200)
        self.store.touch_stream('b',['JCTUSDT'],base+210,base+400)
        stream=LiquidationStream(RadarStore(self.base))
        self.assertIsNone(stream.window('JCTUSDT',base+100,base+400))
        self.assertEqual(stream.window('JCTUSDT',base+220,base+390),[])
        self.assertIsNone(stream.window('OTHERUSDT',base+220,base+390))

    def test_duplicate_identical_rows_within_batch_not_collapsed(self):
        now=int(time.time()*1000);row={'T':now,'s':'XUSDT','S':'Buy','v':'2','p':'3'}
        message={'topic':'allLiquidation.XUSDT','ts':now,'data':[row,row]}
        events=decode_liquidations(message)
        self.assertNotEqual(events[0]['id'],events[1]['id'])
        for event in events:self.store.liquidation(event);self.store.liquidation(event)
        self.assertEqual(len(self.store.liquidations('XUSDT',0)),2)

    def test_chain_job_claim_is_exclusive_and_refresh_independent(self):
        self.store.sync_chain_jobs(['a','b']);other=RadarStore(self.base)
        self.assertEqual(self.store.claim_chain(),'a')
        self.assertEqual(other.claim_chain(),'b')
        self.assertIsNone(other.claim_chain())
        self.store.control(True)
        self.assertTrue(self.store.claim())

    def test_enrichment_preserves_latest_market_time(self):
        self.store.observe('sample',observation(10000));self.store.observe('sample',observation(10100))
        chains=[{'chain_id':56,'as_of':time.time(),'concentration':{'top10_pct':60}}]
        merged=self.store.enrich('sample',chains,lambda value:value)
        self.assertEqual(merged['as_of'],10100)
        self.assertEqual(self.store.latest('sample')['onchain'],chains)

    def test_market_cycle_does_not_call_slow_chain_inspector(self):
        runtime=SimpleNamespace(store=self.base,settings=Settings(database_path=Path(self.tmp.name)/'radar.db'))
        service=DetectorService(runtime);service.store.control(True)
        asset={'id':'sample','symbol':'X','name':'Sample','contracts':{'56':'0x'+'a'*40},'weekly_change_pct':120}
        service.providers=Mock();service.providers.discover.return_value={'assets':[asset],'errors':[],'as_of':time.time()}
        service.providers.venues.return_value=[{'venue':'Gate','base':'X'}]
        service.providers.candles.return_value={'candles':bars(),'source':'Gate','to':80*3600}
        service.providers.derivatives.return_value={'oi':[],'funding':[]}
        service.onchain=Mock();service.stream=Mock();service.stream.connected=False;service.stream.window.return_value=None
        service.cycle(include_chain=False)
        service.onchain.inspect.assert_not_called()
        self.assertEqual(service.store.chain_jobs()[0]['asset_id'],'sample')

    def test_optional_history_without_key_never_calls_provider(self):
        history=GraphHistory(Settings(),self.store)
        with patch('app.detector.history.requests.post') as post:
            self.assertEqual(history.fetch(1,'0x'+'1'*40,[],Mock(),{})['state'],'GRAPH_NOT_CONFIGURED')
            post.assert_not_called()

    def test_changed_rpc_or_history_configuration_does_not_reuse_old_evidence(self):
        runtime=SimpleNamespace(store=self.base,settings=Settings(database_path=Path(self.tmp.name)/'radar.db'),market=Mock())
        inspector=DetectorService(runtime).onchain;rpc=Mock();rpc.observe.return_value=failure('TEST_UNAVAILABLE','test')
        inspector.chains[56]=(Mock(),rpc)
        runtime.market.get_security.return_value=failure('TEST_UNAVAILABLE','test')
        runtime.market.get_pools.return_value=failure('TEST_UNAVAILABLE','test')
        address='0x'+'a'*40
        self.store.put_cache('chain:56:'+address,{'config_tag':'old-provider-config','as_of':time.time(),'marker':'old observations'})
        result=inspector.inspect({'contracts':{'56':address}})
        rpc.observe.assert_called_once_with(address)
        self.assertNotIn('marker',result[0])


class HistoricalTVLTests(unittest.TestCase):
    def fixture(self):
        now=time.time();end=int(now)//3600*3600;pid='0x'+'a'*64;token='0x'+'1'*40
        block={'number':100,'hash':'0x'+'b'*64,'timestamp':int(now)-120}
        if block['timestamp']<end:end-=3600
        data={'_meta':{'block':{'number':100,'hash':block['hash']},'hasIndexingErrors':False},'poolManager':{'id':'0x000000000004444c5dc75cb358380d2e3de08a90'},
              'pool':{'id':pid,'createdAtBlockNumber':'1','token0':{'id':token},'token1':{'id':'0x'+'2'*40},'poolHourData':[
                  {'periodStartUnix':end-3600,'tvlUSD':'70','volumeUSD':'10'},
                  {'periodStartUnix':end-3600-86400,'tvlUSD':'100','volumeUSD':'15'}]}}
        return data,1,token,pid,block,now

    def test_tvl_comparison_uses_same_source_and_exact_24h(self):
        result=parse_history(*self.fixture())
        self.assertEqual(result['comparisons'][0]['change_pct'],-30)
        self.assertEqual(result['comparisons'][0]['current_time']-result['comparisons'][0]['previous_time'],86400)

    def test_other_chain_hash_lag_and_incomplete_hour_rejected(self):
        for kind in ('hash','lag','future','identity'):
            args=list(self.fixture());data=args[0]
            if kind=='hash':data['_meta']['block']['hash']='0x'+'f'*64
            if kind=='lag':args[-2]['timestamp']-=3600
            if kind=='future':data['pool']['poolHourData'][0]['periodStartUnix']=int(time.time())//3600*3600
            if kind=='identity':data['poolManager']['id']='0x'+'f'*40
            with self.assertRaises(ValueError):parse_history(*args)

    def test_historical_null_hash_only_accepted_with_explicit_rpc_hash_pin(self):
        args=list(self.fixture());args[0]['_meta']['block']['hash']=None
        with self.assertRaises(ValueError):parse_history(*args)
        args[0]['_queried_block_hash']=args[-2]['hash']
        self.assertEqual(parse_history(*args)['indexed_block']['hash'],args[-2]['hash'])

    def test_actual_snapshot_times_and_resolution_are_preserved(self):
        args=list(self.fixture());data=args[0];now=args[-1];last=int(now)-3*3600
        data['pool'].update(fee='3000',tickSpacing='60',hooks='0x'+'0'*40)
        data['points']=[{'timestamp':str(last),'blockNumber':'99','tvlUSD':'70','volumeUSD':'10'}]
        data['reference']=[{'timestamp':str(last-23*3600),'blockNumber':'50','tvlUSD':'100','volumeUSD':'15'}]
        result=parse_snapshots(*args)
        self.assertEqual(result['hours'],[])
        self.assertEqual(result['points'][0]['time'],last)
        self.assertEqual(result['comparisons'][0]['elapsed_seconds'],23*3600)
        self.assertEqual(result['comparisons'][0]['change_pct'],-30)
        data['reference'][0]['timestamp']=str(last-27*3600)
        self.assertEqual(parse_snapshots(*args)['comparisons'],[])


if __name__=='__main__':unittest.main()
