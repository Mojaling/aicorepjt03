import re
import time
from threading import Event,Thread

from app.detector.store import RadarStore
from app.detector.providers import PublicGateway,MarketProviders,SourceError
from app.detector.onchain import ChainInspector
from app.detector.liquidations import LiquidationStream
from app.detector.engine import analyze_market,replay
from app.detector.evidence import combine
from app.detector.models import FEATURES,Hypothesis
from app.agent.llm import LLMGateway,LLMFailure
from app.detector.patterns import PatternService


class DetectorService:
    def __init__(self,runtime):
        self.runtime=runtime;self.settings=runtime.settings
        self.store=RadarStore(runtime.store)
        self.providers=MarketProviders(PublicGateway(self.settings,self.store))
        self.onchain=ChainInspector(runtime,self.store)
        self.stream=LiquidationStream(self.store)
        self.patterns=PatternService(self.settings,runtime.store,self.providers,self.store)
        self.stopped=Event();self.changed=Event();self.thread=None;self.chain_thread=None

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stopped.clear()
        self.thread=Thread(target=self._loop,name="onchain-market",daemon=True)
        self.chain_thread=Thread(target=self._chain_loop,name="onchain-chain",daemon=True)
        self.thread.start();self.chain_thread.start()
        self.patterns.start()

    def stop(self):
        self.stopped.set();self.changed.set();self.stream.stop()
        self.patterns.stop()
        for thread in (self.thread,self.chain_thread):
            if thread:thread.join(timeout=20)

    def control(self,enabled):
        self.store.control(enabled)
        if not enabled:self.stream.stop()
        self.changed.set()
        return self.status()

    def status(self):
        return {**self.store.control(),"stream":self.stream.status(),"chain_jobs":self.store.chain_jobs(),
                "interval_seconds":self.settings.detector_interval_seconds,"chains":[1,56],"max_assets":self.settings.detector_max_assets,
                "llm_configured":self.settings.llm_configured,"coingecko_key_configured":bool(self.settings.coingecko_demo_key.get_secret_value()),
                'pattern_library':self.patterns.status(),'universe_limit':self.settings.pattern_universe_size,
                "notice":"ONCHAIN ANALYST는 공개 데이터 분석 서비스입니다. 공개 데이터 기반 패턴 관찰이며 범죄 판단·투자 조언이 아닙니다."}

    def cancelled(self):return self.stopped.is_set() or not self.store.control()["enabled"]

    def _loop(self):
        while not self.stopped.is_set():
            if self.store.claim():
                try:self.cycle(include_chain=False)
                except SourceError as exc:
                    self.store.finish({"error":{"source":exc.source,"code":exc.code},"progress":"탐색 제공자 응답을 확인하지 못했습니다. 기존 결과의 조회 시각을 확인하세요.","finished_at":time.time()},self.settings.detector_interval_seconds)
                except Exception:
                    self.store.finish({"error":{"code":"COLLECTION_ERROR"},"progress":"수집 오류. 기존 이력을 보존하고 다음 주기에 재시도합니다.","finished_at":time.time()},self.settings.detector_interval_seconds)
            self.changed.wait(2);self.changed.clear()

    def _chain_loop(self):
        while not self.stopped.is_set():
            if not self.cancelled() and self.collect_chain():continue
            self.stopped.wait(2)

    def collect_chain(self):
        identifier=self.store.claim_chain()
        if not identifier:return False
        error=None;interval=180
        try:
            asset=self.store.asset(identifier)
            if asset and not self.cancelled():
                chains=self.onchain.inspect(asset,self.cancelled)
                if chains:
                    self.store.enrich(identifier,chains,combine)
                    complete=all((c.get("transfers",{}).get("coverage") or {}).get("complete") for c in chains)
                    interval=1800 if complete else 180
                else:error="CHAIN_COLLECTION_EMPTY"
        except Exception:error="CHAIN_COLLECTION_ERROR"
        finally:self.store.finish_chain(identifier,interval,error)
        return True

    def run_once(self):
        self.store.control(True)
        if not self.store.claim():raise RuntimeError("이미 수집 중인 프로세스가 있습니다. 중복 실행하지 않습니다.")
        try:self.cycle(include_chain=True)
        except Exception:
            self.store.finish({"error":{"code":"VERIFICATION_INTERRUPTED"},"finished_at":time.time()},self.settings.detector_interval_seconds)
            raise

    def cycle(self,include_chain=True):
        discovery=self.providers.discover(self.store.progress)
        errors=list(discovery["errors"]);selected=[];inspected=0
        pool=discovery.get('screening_assets',discovery['assets']);eligible={a['id'] for a in pool}
        previous_control=self.store.control();cursor=int(previous_control.get('scan_cursor',0))%max(1,len(pool))
        for old in self.store.assets():self.store.save_asset({**old,"eligible":old["id"] in eligible,"active":old['id'] in eligible,'collecting_slot':False})
        ordered=pool[cursor:]+pool[:cursor]
        for asset in ordered:
            if self.cancelled():break
            self.store.progress(f"{asset['symbol']} 현물·선물 이력 확인 중 · 확보 {len(selected)}/{self.settings.detector_max_assets}")
            inspected+=1
            try:venues=self.providers.venues(asset)
            except SourceError as exc:errors.append({"asset":asset["id"],"source":exc.source,"code":exc.code});continue
            if not venues:continue
            spot=None;source_errors=[]
            for venue in venues[:3]:
                try:spot=self.providers.candles(venue);break
                except SourceError as exc:source_errors.append({"source":exc.source,"code":exc.code})
            if not spot:errors.append({"asset":asset["id"],"code":"NO_VERIFIED_SPOT_HISTORY","sources":source_errors});continue
            derivatives={"oi":[],"funding":[]}
            try:derivatives=self.providers.derivatives(asset)
            except SourceError as exc:source_errors.append({"source":exc.source,"code":exc.code})
            source_errors.extend(derivatives.get('errors',[]))
            asset={**asset,"venues":venues,"verified_venue":spot["source"],"eligible":True,"active":True,'collecting_slot':True,"discovered_at":discovery["as_of"]}
            self.store.save_asset(asset)
            at=time.time();liq=self.stream.window(derivatives.get("symbol"),spot["to"]-3600,spot["to"])
            analysis=analyze_market(spot["candles"],derivatives,self.store.rules(),at,liq)
            previous=self.store.latest(asset["id"])
            value=combine({"asset":asset,"as_of":at,"spot":spot,"derivatives":derivatives,"analysis":analysis,
                           "onchain":previous.get("onchain",[]) if previous else [],"source_errors":source_errors,"liquidations":liq})
            self.attach_pattern(value)
            self.store.observe(asset["id"],value);selected.append(value)
            if len(selected)>=self.settings.detector_max_assets:break
        if not self.cancelled():
            # Preserve subscriptions while rotating market batches, so a complete
            # observed hour can accumulate. Bound the stable stream cohort to six.
            symbols=[v["derivatives"]["symbol"] for v in selected if v["derivatives"].get("symbol")]
            if self.stream.connected and self.stream.since and time.time()-self.stream.since<3600:
                symbols=self.stream.symbols
            self.stream.configure(symbols)
            self.store.sync_chain_jobs([v["asset"]["id"] for v in selected])
        if include_chain:
            for _ in selected:
                if self.cancelled() or not self.collect_chain():break
        self.store.finish({"discovery":{k:v for k,v in discovery.items() if k not in ('assets','screening_assets')},"eligible_count":len(discovery["assets"]),'screening_count':len(pool),'scan_cursor':(cursor+inspected)%max(1,len(pool)),
                           "inspected_candidates":inspected,"selected_count":len(selected),"errors":errors,"finished_at":time.time(),
                           "progress":"현물 수집 완료 · 온체인은 별도 작업으로 수집합니다.","error":None},self.settings.detector_interval_seconds)

    def asset(self,identifier):
        value=self.store.latest(identifier)
        if not value:return None
        # Recalculate current rules on stored, timestamped input; never refresh the source time.
        value["analysis"]=analyze_market(value["spot"]["candles"],value["derivatives"],self.store.rules(),value["as_of"],value.get("liquidations"))
        combine(value);self.attach_pattern(value)
        return value

    def attach_pattern(self,value):
        value['pattern']=self.patterns.score(value)
        if value['pattern'].get('matched') and not value.get('stale'):
            value['analysis']['status']='관찰 필요';value['analysis']['reason']='과거 시장 사례의 진행 구간과 보정된 유사 기준을 충족했습니다. 범죄·미래 가격 판정은 아닙니다.'

    def candidates(self):
        values=[]
        for asset in self.store.assets():
            latest=self.asset(asset["id"])
            if not latest:continue
            values.append({**asset,"as_of":latest["as_of"],"stale":latest["stale"],"status":latest["analysis"]["status"],
                           "feature":latest["analysis"]["feature"],"event_count":len(latest["analysis"]["events"]),
                           "current_match_count":len(latest["analysis"].get("current_matches",[])),
                           "onchain_count":sum(not c["stale"] for c in latest["onchain"]),"source_errors":latest["source_errors"]})
            values[-1]['pattern']={k:v for k,v in latest['pattern'].items() if k in ('state','matched','score','threshold','profile','reference','reason','counter_score')}
        return sorted(values,key=lambda r:(not r.get("active",False),not r['pattern'].get('matched'),-(r['pattern'].get('score') or 0),r["status"]!="관찰 필요",-r["event_count"],-abs(r["weekly_change_pct"] or 0)))

    def compile(self,narrative):
        if not re.search(r"\d",narrative):raise LLMFailure("HYPOTHESIS_NEEDS_THRESHOLD","가설의 측정 지표와 숫자 기준을 적어주세요. 수치 없는 생각을 임의 조건으로 저장하지 않습니다.")
        return LLMGateway().structured("compile_radar_hypothesis",Hypothesis,
            "사용자가 제안한 관찰 가설을 허용 feature의 AND 조건으로 변환한다. 매매·범죄·가격 예측을 하지 않는다. "
            "사용자 수치와 부등호를 보존한다. 제공되지 않은 지갑·입금·청산 사실을 만들지 않는다. "
            "허용 feature 범위 밖 가설을 구현된 것처럼 표현하지 않는다. counter_evidence에 다른 설명과 추가 자료를 쓴다. "
            "숫자 기준은 운영 기준이며 검증된 수법의 기준이라고 부르지 않는다.",
            {"narrative":narrative,"allowed_features":FEATURES,"output":"저장 전 검토할 초안"})

    def backtest(self,asset_id,rule_id):
        latest=self.store.latest(asset_id)
        rule=next((r for r in self.store.rules() if r["id"]==rule_id),None)
        if not latest or not rule:return None
        result=replay(latest["spot"]["candles"],latest["derivatives"].get("oi",[]),latest["derivatives"].get("funding",[]),rule)
        result.update(asset_id=asset_id,source=latest["spot"]["source"],symbol=latest["spot"]["symbol"],data_as_of=latest["as_of"],created_at=time.time())
        return self.store.save_backtest(asset_id,rule_id,result)
