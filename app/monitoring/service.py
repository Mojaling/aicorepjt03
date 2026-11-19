import time
from datetime import datetime,timedelta,timezone
from threading import Event,Thread

from app.monitoring.store import MonitorStore
from app.monitoring.rpc import EthereumRPC
from app.monitoring.collector import TransferCollector
from app.monitoring.analysis import build_monitor_sample


class MonitoringService:
    def __init__(self,runtime):
        self.runtime=runtime
        self.settings=runtime.settings
        self.store=MonitorStore(runtime.store)
        self.rpc=EthereumRPC(self.settings,self.store)
        self.collector=TransferCollector(self.store,self.rpc,runtime.etherscan)
        self.stopped=Event()
        self.changed=Event()
        self.thread=None

    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stopped.clear()
        self.thread=Thread(target=self._loop,name="onchain-monitor",daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.changed.set()
        if self.thread:self.thread.join(timeout=20)

    def _loop(self):
        while not self.stopped.is_set():
            try:self.discover()
            except Exception:
                self.store.finish_discovery({"error":"후보 탐색 중 오류가 발생했습니다. 다음 주기에 재시도합니다."})
            if self.tick():continue
            self.changed.wait(2)
            self.changed.clear()

    def add(self,address):
        value=self.store.add(address,self.settings.monitor_max_tokens)
        self.changed.set()
        return value

    def discover(self):
        if not self.store.claim_discovery(time.time()):return
        monitors=self.store.list()
        free=self.settings.monitor_max_tokens-sum(m["enabled"] for m in monitors)
        body={"checked_at":datetime.now(timezone.utc).isoformat(),"added_addresses":[],"candidate_count":None,"error":None}
        if free<=0:
            body["message"]="동시 관찰 상한에 도달해 새 후보 조회를 보류했습니다. 기존 대상의 이력은 계속 수집합니다."
        else:
            result=self.runtime.market.get_candidates()
            if not result.ok:body["error"]=result.error.message
            else:
                body["candidate_count"]=len(result.data["addresses"])
                body["feed_rows"]=result.data["feed_rows"]
                body["feed_errors"]=result.data.get("errors",[])
                if body["feed_errors"]:body["error"]="일부 후보 피드를 조회하지 못해 확인된 목록만 사용했습니다."
                existing={m["token_address"] for m in monitors}
                for address in result.data["addresses"]:
                    if address in existing:continue  # 사용자가 멈춘 대상은 자동 재개하지 않는다.
                    try:self.store.add(address,self.settings.monitor_max_tokens)
                    except ValueError:break
                    body["added_addresses"].append(address)
                    if len(body["added_addresses"])>=free:break
                body["message"]="관찰 후보를 자동 등록했습니다." if body["added_addresses"] else "이번 피드에 새로 등록할 Ethereum 후보가 없습니다."
        self.store.finish_discovery(body)

    def tick(self):
        monitor=self.store.claim(time.time())
        if not monitor:return False
        state=monitor["state"]
        error=None
        try:
            state,error=self.collect(monitor)
        except Exception:
            error="수집 중 오류가 발생했습니다. 기존 이력과 완료 블록은 유지되며 다음 주기에 다시 시도합니다."
        finally:
            # 초기 24시간 백필은 사용자 재입력 없이 짧은 휴지 뒤 이어간다.
            interval=30 if state.get("backfill_pending") and not error else self.settings.monitor_interval_seconds
            self.store.finish(monitor["id"],state,interval,error)
        return True

    def collect(self,monitor):
        address=monitor["token_address"]
        state=dict(monitor["state"])
        observation=self.rpc.observe(address)
        security=self.runtime.market.get_security(address)
        markets=self.runtime.market.get_pools(address,include_pool_ids=True)
        pools=markets.data["pools"] if markets.ok else []
        if not state.get("pool_address") and pools:
            state["pool_address"]=pools[0]["pool_address"]
        # 선택 풀이 목록에서 빠져도 다른 풀로 조용히 바꾸어 감소율을 만들지 않는다.
        pool=next((row for row in pools if row["pool_address"]==state.get("pool_address")),None)
        previous_samples=self.store.history(monitor["id"],1)
        previous=previous_samples[-1] if previous_samples else None
        at=datetime.now(timezone.utc)
        errors=[]
        if observation.ok:
            collected=self.collector.collect({**monitor,"state":state},observation.data,self.settings.monitor_log_calls_per_cycle,self.stopped.is_set)
            state=collected["state"]
            observation_data=observation.data
            if collected.get("error"):errors.append(collected["error"])
            if collected.get("coverage"):
                self.store.prune(monitor["id"],collected["coverage"]["start_block"],at)
        else:
            observation_data={"unavailable_calls":{"rpc":observation.error.code},"limitations":[observation.error.message]}
            collected={"events":[],"coverage":None,"error":observation.error.model_dump()}
            errors.append(observation.error.model_dump())
            if observation.error.code in {"NOT_CONTRACT","WRONG_CHAIN"}:
                self.store.enable(monitor["id"],False,self.settings.monitor_max_tokens)
        for response in (security,markets):
            if not response.ok:errors.append(response.error.model_dump())
        # 원본 타임스탬프를 유지한다. 첫 조회에 존재하지 않는 과거 값을 만들지 않는다.
        tolerance=min(300,max(60,self.settings.monitor_interval_seconds//3))
        baselines={hours:self.store.before(monitor["id"],at-timedelta(hours=hours),tolerance) for hours in (1,24)}
        sample=build_monitor_sample(monitor,observation_data,security,pool,pools,collected,baselines,previous,at)
        sample["errors"]=errors
        sample["interval_seconds"]=self.settings.monitor_interval_seconds
        self.store.sample(monitor["id"],sample,at)
        if pool:self.runtime.store.add_snapshot(address,pool,at)
        state["sample_count"]=state.get("sample_count",0)+1
        state["backfill_pending"]=bool(collected.get("coverage") and not collected["coverage"]["complete"])
        state["last_collected_at"]=at.isoformat()
        return state," / ".join(error["message"] for error in errors) if errors else None

    def detail(self,identifier):
        value=self.store.get(identifier)
        if not value:return None
        value["history"]=[{"as_of":sample["as_of"],"liquidity_usd":(sample.get("pool") or {}).get("liquidity_usd"),
                           "volume_h24":(sample.get("pool") or {}).get("volume_h24"),
                           "top10_percent":sample["report"]["rationale"][0]["value"].get("observed_percent"),
                           "transfer_count":sample["report"]["rationale"][1]["value"].get("observed_transfer_event_count"),
                           "coverage_complete":(sample.get("coverage") or {}).get("complete",False),
                           "signal_count":len(sample["report"]["observed_signals"])} for sample in self.store.history(identifier)]
        value["collector_running"]=bool(self.thread and self.thread.is_alive())
        return value
