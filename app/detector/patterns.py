import hashlib
import gzip
import json
import time
from pathlib import Path
from threading import Event,Thread,Lock
from app.storage import dump
from app.detector.corpus import PatternStore,research_universe,collect_tape
from app.detector.cases import POLICY,extract_cases,feature_frames,sequence
from app.detector.similarity import MODEL_POLICY,CausalMatcher,evaluate_holdout
from app.detector.providers import SourceError


class PatternService:
    def __init__(self,settings,base,providers,radar):
        self.settings,self.providers,self.radar=settings,providers,radar
        self.store=PatternStore(base);self.stopped=Event();self.requested=Event();self.thread=None;self.lock=Lock();self._version=None;self._matcher=None;self._cache={}

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stopped.clear();self.thread=Thread(target=self._loop,name='case-library',daemon=True);self.thread.start()

    def stop(self):
        self.stopped.set()
        if self.thread:self.thread.join(timeout=20)

    def request(self):self.store.request();self.requested.set()

    def _loop(self):
        try:self.bootstrap()
        except (OSError,ValueError,KeyError):self.store.finish({'error':'CASE_SEED_UNAVAILABLE','progress':'동봉 사례를 읽지 못해 공개 API 수집으로 준비합니다.'},0)
        while not self.stopped.is_set():
            if (self.radar.control()['enabled'] or self.requested.is_set()) and self.store.claim():
                self.requested.clear()
                try:self.build()
                except Exception:self.store.finish({'progress':'사례 갱신을 끝내지 못했습니다. 확보한 원본은 보존하며 재시도합니다.','error':'CASE_BUILD_UNAVAILABLE'},300)
            self.stopped.wait(2)

    def bootstrap(self):
        """Restore the shipped public dataset without copying any runtime DB/secrets."""
        if self.store.latest():return False
        path=Path(__file__).resolve().parents[2]/'references/pattern-library-v1.json.gz'
        if not path.exists():return False
        expected=path.with_suffix(path.suffix+'.sha256').read_text(encoding='ascii').strip()
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('seed checksum mismatch')
        with gzip.open(path,'rb') as handle:raw=handle.read(40_000_001)
        if len(raw)>40_000_000:raise ValueError('seed exceeds size limit')
        seed=json.loads(raw)
        for tape in seed['tapes']:self.store.put_tape(tape)
        self.store.save(seed['version'],seed['cases'])
        self.store.finish({'progress':'동봉한 공개 시장 사례를 복원했습니다. 새 관측부터 비교합니다.','version_id':seed['version']['id']},0)
        return True

    def build(self,refresh=True):
        errors=[]
        if refresh:
            self.store.progress('과거 비교 자산·출처 확인 중')
            # First run has no market cache yet. Populate it before choosing the corpus.
            with self.radar.base.connection() as db:
                have_markets=db.execute("SELECT 1 FROM radar_cache WHERE key LIKE 'https://api.coingecko.com/api/v3/coins/markets%' LIMIT 1").fetchone()
            if not have_markets:self.providers.discover(self.store.progress)
            assets=research_universe(self.providers,self.radar,maximum=30)
            if not assets:raise SourceError('case library','NO_VERIFIED_UNIVERSE')
            for i,asset in enumerate(assets):
                if self.stopped.is_set():raise SourceError('case library','STOPPED')
                self.store.progress(f"과거 180일 자료 수집 {i+1}/{len(assets)} · {asset['symbol']}")
                cached=self.store.tape(asset['id'])
                if cached and cached.get('requested_hours',0)>=180*24:continue
                try:self.store.put_tape(collect_tape(self.providers,asset,days=180,stopped=self.stopped.is_set))
                except SourceError as exc:errors.append({'asset':asset['id'],'source':exc.source,'code':exc.code})
        tapes=self.store.tapes();cases=[]
        for i,tape in enumerate(tapes):
            if self.stopped.is_set():raise SourceError('case library','STOPPED')
            self.store.progress(f"사례·비교 구간 표준화 {i+1}/{len(tapes)} · {tape['asset']['symbol']}")
            cases.extend(extract_cases(tape))
        material={'policy':POLICY,'model_policy':MODEL_POLICY,'tapes':[(t['asset']['id'],t['sha256']) for t in tapes]}
        material['implementation']={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ('cases.py','similarity.py')}
        identifier='library-'+hashlib.sha256(dump(material).encode()).hexdigest()[:20]
        self.store.progress('자산 분리·시간순 홀드아웃 평가 중. 테스트 대상은 기준 보정에 사용하지 않습니다.')
        evaluation_start=max((t['observed_end'] for t in tapes),default=time.time())-30*86400
        evaluation=evaluate_holdout(cases,evaluation_start)
        events=[c for c in cases if c['label']=='market_episode'];controls=[c for c in cases if c['label']=='comparison_window']
        version={'id':identifier,'created_at':time.time(),'case_policy':POLICY,'model_policy':MODEL_POLICY,'selection_scope':'현재 시총·상장·조회 가능 자산 30개까지의 명시적 표본. 전체 과거 시장이 아닙니다.',
                 'summary':{'assets':len(tapes),'hours':sum(len(t['candles']) for t in tapes),'market_episodes':len(events),'event_assets':len({c['asset_id'] for c in events}),
                            'comparison_windows':len(controls),'reference_pool_episodes':len(events),'holdout_episodes':evaluation['summary']['holdout_events'],'evaluation_start':evaluation_start},
                 'manifest':[{'asset_id':t['asset']['id'],'symbol':t['asset']['symbol'],'source':t['source'],'pair':t['symbol'],'hours':len(t['candles']),
                              'sha256':t['sha256'],'requested_start':t['requested_start'],'requested_end':t['requested_end'],'observed_start':t['observed_start'],'observed_end':t['observed_end'],
                              'selection_reason':t['asset'].get('selection_reason'),'source_url':t['source_url']} for t in tapes],
                 'evaluation':evaluation,'errors':errors,'notice':'시장 사건 정의에 따른 시계열 유사도 연구입니다. 범죄·조작 정답으로 학습하거나 범죄 확률을 계산한 것이 아닙니다.'}
        version=self.store.save(version,cases)
        self.store.finish({'progress':'사례 라이브러리와 시간순 홀드아웃 결과를 저장했습니다.','version_id':identifier,'summary':version['summary'],'finished_at':time.time(),'error':None})
        with self.lock:self._version=None;self._matcher=None;self._cache={}
        return version

    def status(self):
        latest=self.store.latest()
        return {**self.store.status(),'version_id':latest['id'] if latest else None,'summary':latest['summary'] if latest else None,
                'evaluation':latest['evaluation']['summary'] if latest else None,'case_policy':POLICY,'model_policy':MODEL_POLICY}

    def score(self,value):
        if not 0<=time.time()-value['as_of']<=7200:return {'state':'판정 불가','matched':False,'score':None,'reason':'현재 시계열이 오래되어 과거 관측과 현재 상태를 섞지 않습니다.'}
        bars=value.get('spot',{}).get('candles',[])
        if not bars or not 0<=time.time()-(bars[-1]['time']+3600)<=7200:
            return {'state':'판정 불가','matched':False,'score':None,'reason':'완료한 최신 현물 캔들이 2시간 이상 지났거나 미래 시각입니다.'}
        latest=self.store.latest()
        if not latest:return {'state':'판정 불가','matched':False,'score':None,'reason':'사례 라이브러리 구축 전입니다. 자동 수집 시작 후 과거 자료를 준비합니다.'}
        if latest['case_policy']['version']!=POLICY['version'] or latest['model_policy']['version']!=MODEL_POLICY['version']:
            self.store.request()
            return {'state':'판정 불가','matched':False,'score':None,'reason':'현재 알고리즘에 맞는 사례 버전을 갱신해야 합니다. 자동 탐색을 시작하면 갱신합니다.'}
        cache_key=(latest['id'],value['asset']['id'],value['as_of'])
        with self.lock:
            if cache_key in self._cache:return self._cache[cache_key]
            if self._version!=latest['id']:
                self._matcher=CausalMatcher(self.store.cases(latest['id'],include_frames=True));self._version=latest['id'];self._cache={}
            frames=feature_frames(value['spot']['candles'],value['derivatives']);seq=sequence(frames,len(frames)-1)
            cutoff=frames[-1]['time'] if frames else value['as_of']
            result=self._matcher.match(seq,value['asset']['id'],cutoff)
            result.update(library_version=latest['id'],data_cutoff=cutoff,decision_at=time.time(),validation=latest['evaluation']['summary'])
            self._cache[cache_key]=result
            if len(self._cache)>200:self._cache.pop(next(iter(self._cache)))
            return result
