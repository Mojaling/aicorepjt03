import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

from app.storage import Store
from app.detector.corpus import PatternStore,collect_tape
from app.detector.cases import available,extract_cases,feature_frames,sequence
from app.detector.similarity import CausalMatcher,SequenceModel,MODEL_POLICY,quantile,evaluate_holdout
from app.detector.providers import MarketProviders
from app.config import Settings
from app.detector.service import DetectorService
from app.detector.store import RadarStore
from app.detector.patterns import PatternService


def frames(level=15,start=0):
    return [{'time':start+i*3600,'price':100+i,'values':{'price_return_4h_pct':level+i*.1,'volume_ratio_4h':2+level/10,'distance_vwap_pct':level/2}} for i in range(12)]


def library():
    cases=[]
    for i in range(4):
        cases.append({'id':f'e{i}','label':'market_episode','asset_id':f'event{i%2}','symbol':f'E{i}','split':'reference','known_at':70000+i,
                      'source':'public','pair':'EUSDT','peak_time':60000,'rise_pct':80,'fall_pct':-50,
                      'phases':[{'cutoff':39600,'hours_to_observed_peak':4,'frames':frames(20+i)}]})
    for i in range(18):
        cases.append({'id':f'c{i}','label':'comparison_window','asset_id':f'control{i%3}','symbol':f'C{i}','split':'reference','known_at':70000+i,'cutoff':39600,'frames':frames(i/20)})
    return cases


def bars(n=200):
    result=[]
    for i in range(n):
        price=100 if i<60 or i>115 else 100+(i-60)*5 if i<=80 else 200-(i-80)*3
        result.append({'time':i*3600,'open':price,'high':price+1,'low':price-1,'close':price,'base_volume':100,'quote_volume':100*price})
    return result


class PatternCausalityTests(unittest.TestCase):
    def test_twelve_contiguous_hours_required(self):
        data=frames();self.assertTrue(available(data,'market'))
        self.assertFalse(available(data[:11],'market'))
        data[5]['time']+=1;self.assertFalse(available(data,'market'));self.assertIsNone(sequence(data,11))

    def test_future_label_is_excluded_and_initial_model_abstains(self):
        model=SequenceModel(library(),60000)
        self.assertFalse(model.ready);self.assertIsNone(model.match(frames(),'new')['score'])
        self.assertEqual(model.support['reference_events'],0)

    def test_target_asset_entirely_excluded_from_fit(self):
        cases=library();target=copy.deepcopy(cases[0]);target.update(id='target',asset_id='target',known_at=1)
        matcher=CausalMatcher(cases+[target]);model=matcher.model(86400,'market','target')
        self.assertNotIn('target',[r['case']['asset_id'] for r in model.references+model.controls])
        target['phases'][0]['frames'][0]['values']['price_return_4h_pct']=1e12
        self.assertEqual(model.scales,CausalMatcher(cases+[target]).model(86400,'market','target').scales)

    def test_calibration_uses_contrast_and_excludes_calibration_asset(self):
        model=SequenceModel(library(),86400);self.assertTrue(model.ready)
        margins=[]
        for row in model.controls:
            pos=model.best(row['vector'],model.references,row['case']['asset_id'])
            neg=model.best(row['vector'],model.controls,row['case']['asset_id'])
            self.assertNotEqual(neg[1]['case']['asset_id'],row['case']['asset_id'])
            margins.append(pos[0]-neg[0])
        self.assertAlmostEqual(model.margin_threshold,quantile(margins,.95)+.01)
        self.assertFalse(model.match(frames(0),'new')['matched'])
        self.assertTrue(model.match(frames(21),'new')['matched'])
        found=model.best(model.encode(frames(21)),model.references,'new')
        scalar=model.score(model.encode(frames(21)),found[1]['vector'])
        self.assertAlmostEqual(found[0],scalar[0],places=12)

    def test_absent_derivatives_fall_back_to_explicit_market_profile(self):
        result=CausalMatcher(library()).match(frames(21),'new',86400)
        self.assertEqual(result['profile'],'market');self.assertIsNotNone(result['score'])
        self.assertEqual(len(result['overlay']),12)
        self.assertEqual(result['overlay'][0]['current'],100)

    def test_future_and_nonfinite_features_cannot_match(self):
        matcher=CausalMatcher(library());self.assertIsNone(matcher.match(frames(),'new',100)['score'])
        bad=frames();bad[0]['values']['price_return_4h_pct']=float('nan')
        self.assertIsNone(matcher.match(bad,'new',86400)['score'])

    def test_event_labels_require_complete_future_and_record_availability(self):
        tape={'asset':{'id':'x','symbol':'X','name':'X'},'candles':bars(300),'derivatives':{},'source':'Test','symbol':'XUSDT','quote':'USDT','source_url':'https://example.com','sha256':'abc'}
        events=[c for c in extract_cases(tape) if c['label']=='market_episode']
        self.assertEqual(len(events),1);e=events[0]
        self.assertEqual(e['known_at'],e['peak_time']+48*3600)
        self.assertIn('범죄',e['legal_classification'])
        tape['candles']=bars(1000)
        controls=[c for c in extract_cases(tape) if c['label']=='comparison_window']
        self.assertTrue(controls);self.assertTrue(all(c['known_at']-c['cutoff']==84*3600 for c in controls))
        earlier={c['id']:(c['known_at'],c['frames']) for c in controls if c['known_at']<=600*3600}
        tape['candles']=bars(600)
        self.assertEqual(earlier,{c['id']:(c['known_at'],c['frames']) for c in extract_cases(tape) if c['label']=='comparison_window'})
        tape['candles']=bars()[:100]
        self.assertFalse(any(c['label']=='market_episode' for c in extract_cases(tape)))

    def test_future_price_changes_do_not_change_past_features(self):
        rows=bars();prior=feature_frames(rows[:80],{})
        for b in rows[80:]:b['close']*=5;b['quote_volume']*=5
        self.assertEqual(prior,feature_frames(rows,{})[:80])

    def test_unknown_events_stay_in_miss_denominator(self):
        case=library()[0];case['phases']=[]
        result=evaluate_holdout([case])['summary']
        self.assertEqual(result['holdout_events'],1);self.assertEqual(result['missed_events'],1)
        self.assertEqual(result['unassessable_events'],1);self.assertIsNone(result['false_alert_rate'])


class PatternStorageTests(unittest.TestCase):
    def test_versions_are_immutable_and_frame_lists_are_not_in_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            store=PatternStore(Store(Path(folder)/'test.db'));version={'id':'v1','summary':{'assets':1}}
            store.save(version,library());saved=store.save({'id':'v1','summary':{'assets':999}},[])
            self.assertEqual(saved['summary']['assets'],1)
            self.assertEqual(store.latest()['summary']['assets'],1)
            self.assertTrue(all('frames' not in c for c in store.cases()))
            self.assertTrue(all('frames' not in p for c in store.cases() for p in c.get('phases',[])))
            self.assertEqual(len(store.cases(include_frames=True)),22)

    def test_fresh_request_cannot_relabel_old_prices_as_current(self):
        with tempfile.TemporaryDirectory() as folder:
            service=PatternService(Settings(),Store(Path(folder)/'old.db'),Mock(),Mock())
            with patch('app.detector.patterns.time.time',return_value=100000):
                result=service.score({'as_of':100000,'spot':{'candles':bars(12)}})
            self.assertIsNone(result['score']);self.assertEqual(result['state'],'판정 불가')

    def test_history_uses_single_venue_and_respects_mexc_page_limit(self):
        provider=Mock();provider.venues.return_value=[{'venue':'MEXC'},{'venue':'Binance'}]
        rows=bars(120);provider.candles.return_value={'candles':rows,'source':'MEXC','symbol':'XUSDT','quote':'USDT','url':'https://api.mexc.com/api/v3/klines'}
        provider.derivatives.return_value={'oi':[],'funding':[]}
        with patch('app.detector.corpus.time.time',return_value=200*3600):tape=collect_tape(provider,{'id':'x'},days=60)
        self.assertEqual(tape['source'],'MEXC')
        for call in provider.candles.call_args_list:self.assertLessEqual(call.kwargs['end']-call.kwargs['start'],480*3600)
        self.assertTrue(all(c.args[0]['venue']=='MEXC' for c in provider.candles.call_args_list))

    def test_gate_history_range_omits_limit_and_filters_closed_bars(self):
        gateway=Mock();gateway.get.side_effect=[{'trade_status':'tradable','base':'X','quote':'USDT'},[['0','100','10','11','9','10','10','true'],['3600','100','10','11','9','10','10','true']]]
        provider=MarketProviders(gateway)
        with patch('app.detector.providers.time.time',return_value=10800):
            data=provider.candles({'venue':'Gate','symbol':'X_USDT','base':'X','quote':'USDT'},start=0,end=3600)
        params=gateway.get.call_args.args[2]
        self.assertNotIn('limit',params);self.assertEqual(params['from'],0);self.assertEqual(params['to'],3599)
        self.assertEqual(len(data['candles']),1)

    def test_rotation_keeps_prior_assets_and_retains_observed_stream_hour(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=Settings(database_path=Path(folder)/'rotation.db',detector_max_assets=1)
            service=DetectorService(SimpleNamespace(store=Store(settings.database_path),settings=settings))
            service.store.control(True);provider=Mock();service.providers=provider
            cohort=[{'id':name,'symbol':name.upper(),'name':name,'contracts':{'56':'0x'+'a'*40},'weekly_change_pct':5} for name in ('alpha','beta')]
            provider.discover.return_value={'assets':[],'screening_assets':cohort,'errors':[],'as_of':200*3600}
            provider.venues.return_value=[{'venue':'Gate'}];provider.candles.return_value={'candles':bars(),'source':'Gate','to':200*3600}
            provider.derivatives.return_value={'oi':[],'funding':[]}
            service.stream=Mock(connected=True,since=199*3600+1800,symbols=['OLDUSDT']);service.stream.window.return_value=None
            with patch('app.detector.service.time.time',return_value=200*3600):
                service.cycle(include_chain=False);service.cycle(include_chain=False)
            self.assertEqual({a['id'] for a in service.store.assets() if a['active']},{'alpha','beta'})
            service.stream.configure.assert_called_with(['OLDUSDT'])

    def test_cases_evaluation_and_missing_record_api(self):
        from fastapi.testclient import TestClient
        from app.main import app,get_runtime
        with tempfile.TemporaryDirectory() as folder:
            base=Store(Path(folder)/'api.db');radar=RadarStore(base)
            patterns=PatternService(Settings(),base,Mock(),radar)
            version={'id':'version','summary':{'assets':1},'evaluation':{'summary':{'holdout_events':1}}}
            patterns.store.save(version,library())
            runtime=Mock();runtime.detector.patterns=patterns
            app.dependency_overrides[get_runtime]=lambda:runtime
            try:
                with TestClient(app) as client:
                    payload=client.get('/api/patterns/cases').json()['data']
                    self.assertEqual(len(payload['cases']),22);self.assertNotIn('frames',payload['cases'][0])
                    self.assertEqual(client.get('/api/patterns/evaluation').json()['data']['id'],'version')
                    self.assertEqual(client.get('/api/patterns/cases/missing').status_code,404)
                    self.assertEqual(client.get('/api/patterns/cases/e0').json()['data']['phases'][0]['frames'][0]['price'],100)
            finally:app.dependency_overrides.clear()


if __name__=='__main__':unittest.main()
