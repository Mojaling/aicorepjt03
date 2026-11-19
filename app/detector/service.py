import time
import re
from threading import Event,Thread

from app.detector.store import RadarStore
from app.detector.providers import PublicGateway,MarketProviders,SourceError
from app.detector.onchain import ChainInspector
from app.detector.liquidations import LiquidationStream
from app.detector.engine import analyze_market,replay
from app.detector.models import FEATURES,Hypothesis
from app.agent.llm import LLMGateway
from app.agent.llm import LLMFailure


class DetectorService:
    def __init__(self,runtime):
        self.runtime=runtime;self.settings=runtime.settings
        self.store=RadarStore(runtime.store)
        self.providers=MarketProviders(PublicGateway(self.settings,self.store))
        self.onchain=ChainInspector(runtime,self.store)
        self.stream=LiquidationStream(self.store)
        self.stopped=Event();self.changed=Event();self.thread=None

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stopped.clear();self.thread=Thread(target=self._loop,name="crime-radar",daemon=True);self.thread.start()

    def stop(self):
        self.stopped.set();self.changed.set();self.stream.stop()
        if self.thread:self.thread.join(timeout=20)

    def control(self,enabled):
        self.store.control(enabled)
        if not enabled:self.stream.stop()
        self.changed.set()
        return self.status()

    def status(self):
        return {**self.store.control(),"stream":self.stream.status(),"interval_seconds":self.settings.detector_interval_seconds,
                "chains":[1,56],"max_assets":self.settings.detector_max_assets,"llm_configured":self.settings.llm_configured,
                "notice":"CRIME는 서비스 이름입니다. 공개 데이터 기반 패턴 관찰이며 범죄 판단·투자 조언이 아닙니다."}

    def _loop(self):
        while not self.stopped.is_set():
            if self.store.claim():
                try:self.cycle()
                except SourceError as exc:self.store.finish({"error":{"source":exc.source,"code":exc.code},"progress":"탐색 제공자 응답을 확인하지 못했습니다. 기존 결과의 조회 시각을 확인하세요.","finished_at":time.time()},self.settings.detector_interval_seconds)
                except Exception:self.store.finish({"error":{"code":"COLLECTION_ERROR"},"progress":"수집 오류. 기존 이력을 보존하고 다음 주기에 재시도합니다.","finished_at":time.time()},self.settings.detector_interval_seconds)
            self.changed.wait(2);self.changed.clear()

    def cycle(self):
        progress=self.store.progress
        discovery=self.providers.discover(progress)
        errors=list(discovery["errors"]);selected=[];inspected=0
        eligible={a["id"] for a in discovery["assets"]}
        for old in self.store.assets():
            if old["id"] not in eligible:self.store.save_asset({**old,"eligible":False})
        for asset in discovery["assets"]:
            if self.stopped.is_set() or not self.store.control()["enabled"]:break
            progress(f"{asset['symbol']} 현물·선물 이력 확인 중 · 확보 {len(selected)}/{self.settings.detector_max_assets}")
            inspected+=1
            try:venues=self.providers.venues(asset)
            except SourceError as exc:errors.append({"asset":asset["id"],"source":exc.source,"code":exc.code});continue
            if not venues:continue
            spot=None;source_errors=[]
            for venue in venues[:3]:
                try:spot=self.providers.candles(venue);break
                except SourceError as exc:source_errors.append({"source":exc.source,"code":exc.code})
            # A cached aggregator ticker alone is never represented as verified CEX listing.
            if not spot:errors.append({"asset":asset["id"],"code":"NO_VERIFIED_SPOT_HISTORY","sources":source_errors});continue
            derivatives={"oi":[],"funding":[]}
            try:derivatives=self.providers.derivatives(asset)
            except SourceError as exc:source_errors.append({"source":exc.source,"code":exc.code})
            asset={**asset,"venues":venues,"verified_venue":spot["source"],"eligible":True,"discovered_at":discovery["as_of"]}
            self.store.save_asset(asset)
            at=time.time();stream=self.stream.status();liq=None
            if derivatives.get("symbol") and stream["connected"] and stream["since"] is not None and stream["since"]<=spot["to"]-3600:
                liq=self.store.liquidations(derivatives["symbol"],spot["to"]-3600)
            analysis=analyze_market(spot["candles"],derivatives,self.store.rules(),at,liq)
            value={"asset":asset,"as_of":at,"spot":spot,"derivatives":derivatives,"analysis":analysis,"onchain":[],"source_errors":source_errors}
            previous=self.store.latest(asset["id"])
            if previous:value["onchain"]=previous.get("onchain",[])
            # Publish usable market history before the slower, independently bounded chain scan.
            self.store.observe(asset["id"],value);selected.append(value)
            if len(selected)>=self.settings.detector_max_assets:break
        if not self.stopped.is_set() and self.store.control()["enabled"]:
            self.stream.configure([v["derivatives"]["symbol"] for v in selected if v["derivatives"].get("symbol")])
            for value in selected:
                if self.stopped.is_set() or not self.store.control()["enabled"]:break
                progress(f"{value['asset']['symbol']} Ethereum/BSC 온체인 근거 보강 중 · 현물 결과는 조회 가능")
                try:value["onchain"]=self.onchain.inspect(value["asset"],lambda:self.stopped.is_set() or not self.store.control()["enabled"])
                except Exception:value["source_errors"].append({"source":"onchain","code":"CHAIN_COLLECTION_ERROR"})
                signals=[]
                for chain in value["onchain"]:
                    concentration=chain.get("concentration",{}).get("top10_pct")
                    if concentration is not None and concentration>=50:signals.append({"chain_id":chain["chain_id"],"signal":"상위 주소 집중도","value":concentration,"criterion":">=50%","source":"GoPlus"})
                    transfer=chain.get("transfers",{})
                    if transfer.get("large_count",0):signals.append({"chain_id":chain["chain_id"],"signal":"1% 공급량 이상 전송 관측","value":transfer["large_count"],"coverage_complete":bool((transfer.get("coverage") or {}).get("complete")),"source":"JSON-RPC"})
                    for comparison in chain.get("liquidity_comparisons",[]):
                        if comparison["change_pct"]<=-20:signals.append({"chain_id":chain["chain_id"],"signal":"동일 풀 유동성 감소","value":comparison["change_pct"],"criterion":"<=-20%","source":"DEX Screener 저장 이력"})
                    for case in chain.get("case_comparisons",[]):
                        if case["status"]=="순서 일치":signals.append({"chain_id":chain["chain_id"],"signal":"참조 사건의 일부 이벤트 구조 순서 일치","case_id":case["id"],"source":case["source"]})
                value["analysis"]["onchain_signals"]=signals
                if signals:
                    value["analysis"]["status"]="관찰 필요"
                    value["analysis"]["reason"]="관측한 온체인 기준 초과가 있습니다. 현재 현물 가설과 개별 근거·반대 설명을 함께 확인하세요."
                self.store.observe(value["asset"]["id"],value)
        self.store.finish({"discovery":{k:v for k,v in discovery.items() if k!="assets"},"eligible_count":len(discovery["assets"]),"inspected_candidates":inspected,"selected_count":len(selected),"errors":errors,
                           "finished_at":time.time(),"progress":"수집 완료 · 다음 주기 대기","error":None},self.settings.detector_interval_seconds)

    def candidates(self):
        values=[]
        for asset in self.store.assets():
            latest=self.store.latest(asset["id"])
            if not latest:continue
            age=time.time()-latest["as_of"]
            values.append({**asset,"as_of":latest["as_of"],"stale":age>7200,"status":latest["analysis"]["status"] if age<=7200 else "판정 불가",
                           "feature":latest["analysis"]["feature"],"event_count":len(latest["analysis"]["events"]),"onchain_count":len(latest["onchain"]),"source_errors":latest["source_errors"]})
        return sorted(values,key=lambda r:(not r.get("eligible",False),r["status"]!="관찰 필요",-r["event_count"],-abs(r["weekly_change_pct"])))

    def compile(self,narrative):
        if not re.search(r"\d",narrative):raise LLMFailure("HYPOTHESIS_NEEDS_THRESHOLD","가설의 측정 지표와 숫자 기준을 적어주세요. 수치 없는 생각을 임의 조건으로 저장하지 않습니다.")
        return LLMGateway().structured("compile_radar_hypothesis",Hypothesis,
            "사용자가 제안한 관찰 가설을 허용 feature의 AND 조건으로 변환한다. 매매·범죄·가격 예측을 하지 않는다. "
            "사용자 수치와 부등호를 보존한다. 제공되지 않은 지갑·입금·청산 사실을 만들지 않는다. "
            "허용 feature 범위 밖 가설을 구현된 것처럼 표현하지 않는다. counter_evidence에 가설의 다른 설명과 필요한 추가 자료를 쓴다. "
            "숫자 기준은 가설의 운영 기준이며 검증된 수법의 기준이라고 부르지 않는다.",
            {"narrative":narrative,"allowed_features":FEATURES,"output":"저장 전 검토할 초안"})

    def backtest(self,asset_id,rule_id):
        latest=self.store.latest(asset_id)
        rule=next((r for r in self.store.rules() if r["id"]==rule_id),None)
        if not latest or not rule:return None
        result=replay(latest["spot"]["candles"],latest["derivatives"].get("oi",[]),latest["derivatives"].get("funding",[]),rule)
        result.update(asset_id=asset_id,source=latest["spot"]["source"],symbol=latest["spot"]["symbol"],data_as_of=latest["as_of"],created_at=time.time())
        return self.store.save_backtest(asset_id,rule_id,result)
