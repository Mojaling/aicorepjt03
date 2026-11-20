"""Chain-scoped resumable evidence. Public RPC only, bounded reads, no archive promise."""
import time
import hashlib
from decimal import Decimal,localcontext
from datetime import datetime,timezone

from app.storage import Store
from app.monitoring.store import MonitorStore
from app.monitoring.rpc import EthereumRPC,word_number,word_address
from app.monitoring.collector import TransferCollector
from app.schemas import Success,failure
from app.detector.dex import inspect_v4
from app.monitoring.patterns import compare_patterns
from app.tools.etherscan import token_amount
from app.detector.history import GraphHistory


class ChainInspector:
    def __init__(self,runtime,radar_store):
        self.runtime,self.store=runtime,radar_store
        self.history=GraphHistory(runtime.settings,radar_store)
        settings=runtime.settings
        self.config_tag=hashlib.sha256(repr((settings.ethereum_rpc_url,settings.bsc_rpc_url,bool(settings.graph_api_key.get_secret_value()),settings.graph_v4_subgraph_id,settings.graph_bsc_v4_subgraph_id)).encode()).hexdigest()
        self.chains={}
        for cid in (1,56):
            base=Store(runtime.settings.database_path.parent/f"detector-chain-{cid}.db")
            scoped=MonitorStore(base)
            rpc=EthereumRPC(runtime.settings,scoped,chain_id=cid)
            self.chains[cid]=(scoped,rpc)

    @staticmethod
    def boundary(rpc,timestamp,head):
        # Bracket with recent headers first. Searching from genesis unnecessarily
        # asks a pruned node for ancient blocks even for a 24-hour window.
        latest=rpc.block(head)
        if not latest.ok:return latest
        if timestamp>latest.data['timestamp']:return failure('BOUNDARY_AFTER_HEAD','확정 블록 이후의 경계입니다.')
        probe=max(0,head-1024);sample=rpc.block(probe)
        if not sample.ok:return sample
        elapsed=latest.data['timestamp']-sample.data['timestamp']
        if elapsed<=0:return failure('INVALID_BLOCK_TIME','블록 시각 순서를 확인하지 못했습니다.')
        estimate=max(1,int((latest.data['timestamp']-timestamp)*(head-probe)/elapsed)+1)
        low=max(0,head-estimate*2);high=head
        while True:
            block=rpc.block(low)
            if not block.ok:return block
            if block.data['timestamp']<=timestamp or low==0:break
            low=max(0,head-(head-low)*2)
        while low<high:
            mid=(low+high)//2
            block=rpc.block(mid)
            if not block.ok:return block
            if block.data["timestamp"]<timestamp:low=mid+1
            else:high=mid
        return Success(data=low)

    @staticmethod
    def authority(rpc,observation):
        tag=hex(observation["block"]["number"]);profiles=[]
        for address,kind in observation["controller_kinds"].items():
            if kind!="컨트랙트 또는 위임 코드":
                profiles.append({"address":address,"kind":kind});continue
            owners,threshold,delay=rpc.many([("eth_call",[{"to":address,"data":selector},tag]) for selector in ("0xa0e67e2b","0xe75235b8","0xf27a0c92")])
            item={"address":address,"kind":kind,"owners":None,"threshold":None,"min_delay_seconds":None}
            try:
                if owners.ok:
                    raw=owners.data
                    offset=word_number("0x"+raw[2:66]);count=word_number("0x"+raw[66:130])
                    if offset==32 and count is not None and 0<count<=100 and len(raw)==130+64*count:
                        decoded=[word_address("0x"+raw[130+i*64:194+i*64]) for i in range(count)]
                        t=word_number(threshold.data) if threshold.ok else None
                        if all(decoded) and len(set(decoded))==count and t is not None and 1<=t<=count:item.update(owners=decoded,threshold=t,kind="멀티시그 인터페이스 관측")
                d=word_number(delay.data) if delay.ok else None
                if d is not None:item.update(min_delay_seconds=d,kind="타임락 인터페이스 관측")
            except (TypeError,ValueError,IndexError):pass
            profiles.append(item)
        return {"controllers":profiles,"authorities":observation["authorities"],"unavailable_calls":observation["unavailable_calls"],"block":observation["block"],
                "scope":["owner()","EIP-1967 3개 슬롯","관리 주소 코드","getOwners()/getThreshold()","getMinDelay()"],
                "limitations":["인터페이스 응답은 구현 코드·전체 권한의 검증이 아닙니다.","멀티시그 모듈·가드·우회 경로, 역할 전체, 비표준 프록시는 미확인입니다."]}

    def inspect(self,asset,stopped=lambda:False):
        results=[]
        for cid_text,address in asset["contracts"].items():
            cid=int(cid_text)
            if cid not in self.chains or stopped():continue
            key=f"chain:{cid}:{address}"
            cached=self.store.cache(key,1800)
            if cached and cached.get('config_tag')!=self.config_tag:cached=None
            if cached and not (cached.get("transfers",{}).get("coverage") or {}).get("complete") and time.time()-cached["as_of"]>180:cached=None
            if cached:results.append(cached);continue
            scoped,rpc=self.chains[cid]
            rpc.deadline=time.monotonic()+90
            result={"chain_id":cid,"address":address,"as_of":time.time(),"errors":[],"source":"Public JSON-RPC / GoPlus / DEX Screener",'config_tag':self.config_tag}
            security=self.runtime.market.get_security(address,chain_id=cid)
            pools=self.runtime.market.get_pools(address,chain_id=cid,include_pool_ids=True)
            result["security"]=security.data if security.ok else None
            result["pools"]=pools.data["pools"] if pools.ok else []
            for response in (security,pools):
                if not response.ok:result["errors"].append(response.error.model_dump())
            observation=rpc.observe(address)
            if not observation.ok:result["errors"].append(observation.error.model_dump());results.append(result);continue
            obs=observation.data;obs["source"]="Ethereum JSON-RPC" if cid==1 else "BSC JSON-RPC"
            result["authority"]=self.authority(rpc,obs)
            monitor=scoped.add(address,1000)
            collector=TransferCollector(scoped,rpc,None,boundary_resolver=lambda t:self.boundary(rpc,t,obs["block"]["number"]),span=4096 if cid==1 else 20000)
            collection=collector.collect(monitor,obs,12,stopped)
            if collection.get("coverage"):collection["coverage"]["source"]="Ethereum JSON-RPC eth_getLogs" if cid==1 else "BSC JSON-RPC eth_getLogs"
            scoped.finish(monitor["id"],collection["state"],1800)
            events=collection["events"];transfers=[e for e in events if e["type"] in ("transfer","mint","burn")]
            supply=int(obs["total_supply_raw"]) if obs["total_supply_raw"] is not None else None
            threshold=(supply+99)//100 if supply and supply>0 else None
            large=[e for e in transfers if threshold and int(e["raw_value"])>=threshold]
            observed=bool(collection.get("coverage") and collection["coverage"]["covered_blocks"]>0)
            explorer="https://etherscan.io" if cid==1 else "https://bscscan.com"
            for e in events:e["explorer_url"]=explorer+"/tx/"+e["transaction_hash"]
            result["transfers"]={"coverage":collection["coverage"],"observed_count":len(transfers) if observed else None,"large_count":len(large) if threshold and observed else None,
                                 "large_total_raw":str(sum(int(e["raw_value"]) for e in large)),"threshold_raw":str(threshold) if threshold else None,
                                 "large_total_amount":token_amount(sum(int(e["raw_value"]) for e in large),obs["decimals"]) if observed and obs["decimals"] is not None else None,
                                 "decimals":obs["decimals"],"events":sorted(events,key=lambda e:(e["block_number"],e["transaction_index"],e["log_index"]),reverse=True)[:60],
                                 "criterion":"확정 블록 현재 총공급량의 1% 이상. 미완료 범위는 관측 건수의 하한입니다."}
            known_pools={p["pool_address"] for p in result["pools"] if p["pool_identifier_type"]=="address"}
            # v4 manager is shared by pools: do not use it as an individual pool in case matching.
            known_pools={p for p in known_pools if p!="0x000000000004444c5dc75cb358380d2e3de08a90"}
            controllers={a for key,a in obs["authorities"].items() if key in ("owner","admin") and a and int(a,16)>0}
            result["case_comparisons"]=compare_patterns(events,known_pools,controllers,collection["coverage"],threshold)
            if collection.get("error"):result["errors"].append(collection["error"])
            if security.ok:
                data=security.data
                with localcontext() as context:
                    context.prec=360
                    total=sum(Decimal(h["share"]) for h in data["holders"])*100
                    balances=[h.get("balance") for h in data["holders"]]
                    conflict=bool(balances and all(b is not None for b in balances) and supply is not None and obs["decimals"] is not None and sum(Decimal(b) for b in balances)>Decimal(supply)/(10**obs["decimals"]))
                result["concentration"]={"top10_pct":float(total) if data["holders_complete"] and not conflict else None,"provider_top10_pct":float(total),"data_conflict":conflict,"criterion":50,"source":"GoPlus・주소 단위, LP/소각 임의 제외 없음"}
            history=self.store.cache(key+":history",30*86400) or []
            current={"time":result["as_of"],"pools":{p["pool_address"]:p["liquidity_usd"] for p in result["pools"]}}
            previous=next((h for h in reversed(history) if 20*3600<=current["time"]-h["time"]<=28*3600),None)
            comparisons=[]
            if previous:
                for pool,value in current["pools"].items():
                    old=previous["pools"].get(pool)
                    if value is not None and old is not None and float(old)>0:comparisons.append({"pool":pool,"previous":old,"current":value,"change_pct":(float(value)/float(old)-1)*100,"previous_time":previous["time"]})
            result["liquidity_comparisons"]=comparisons
            result["liquidity_limit"]="동일 제공자·동일 풀의 20~28시간 전 관측과 비교. 최초 수집의 과거 TVL은 확인 불가입니다."
            result['liquidity_history']=self.history.fetch(cid,address,result['pools'],rpc,obs)
            if result['liquidity_history'].get('initialization_block') is not None:
                for pool in result['pools']:
                    if pool['pool_address']==result['liquidity_history']['pool']:
                        pool['initialization_block']=result['liquidity_history']['initialization_block']
                        pool['verified_pool_key']=result['liquidity_history'].get('pool_key')
            try:result["dex"]=inspect_v4(rpc,cid,address,result["pools"],obs,self.boundary,self.store)
            except (ValueError,TypeError,KeyError,IndexError):result["dex"]={"state":"Swap 자료 확인 불가"}
            self.store.put_cache(key+":history",[h for h in history if current["time"]-h["time"]<30*86400]+[current])
            self.store.put_cache(key,result);results.append(result)
            if collection["coverage"]:scoped.prune(monitor["id"],collection["coverage"]["start_block"],datetime.now(timezone.utc))
        return results
