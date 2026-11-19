import re

from eth_hash.auto import keccak

from app.schemas import Failure,failure
from app.monitoring.policy import ZERO
from app.monitoring.rpc import word_address


SIGNATURES={
    "Transfer(address,address,uint256)":"transfer",
    "OwnershipTransferred(address,address)":"ownership_change",
    "Upgraded(address)":"implementation_change",
    "AdminChanged(address,address)":"admin_change",
    "BeaconUpgraded(address)":"beacon_change",
    "RoleGranted(bytes32,address,address)":"role_granted",
    "RoleRevoked(bytes32,address,address)":"role_revoked",
}
TOPICS={"0x"+keccak(signature.encode()).hex():kind for signature,kind in SIGNATURES.items()}


def decode_log(row,address,start,end):
    try:
        topics=row["topics"]
        if not isinstance(topics,list) or not topics or any(not isinstance(topic,str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}",topic) for topic in topics):raise ValueError("topic word")
        if row.get("removed") is True or row["address"].lower()!=address:raise ValueError("removed/wrong token")
        block=int(row["blockNumber"],16)
        index=int(row["logIndex"],16)
        transaction_index=int(row["transactionIndex"],16)
        if not start<=block<=end or min(index,transaction_index)<0:raise ValueError("block/index")
        if not re.fullmatch(r"0x[0-9a-fA-F]{64}",row["transactionHash"]) or not re.fullmatch(r"0x[0-9a-fA-F]{64}",row["blockHash"]):raise ValueError("hash")
        kind=TOPICS[topics[0].lower()]
        data=row["data"]
        base={"event_id":row["transactionHash"].lower()+":"+str(index),"type":kind,"transaction_hash":row["transactionHash"].lower(),
              "log_index":index,"transaction_index":transaction_index,"block_number":block,"block_hash":row["blockHash"].lower(),
              "token_address":address,"emitter_address":row["address"].lower(),"explorer_url":"https://etherscan.io/tx/"+row["transactionHash"].lower(),"raw_log":{"topics":topics,"data":data}}
        if kind=="transfer":
            if len(topics)!=3 or not re.fullmatch(r"0x[0-9a-fA-F]{64}",data):raise ValueError("not standard ERC20 Transfer")
            sender,recipient=word_address(topics[1]),word_address(topics[2])
            if sender is None or recipient is None:raise ValueError("address")
            base.update(from_address=sender,to_address=recipient,raw_value=str(int(data,16)))
            if sender==ZERO:base["type"]="mint"
            elif recipient==ZERO:base["type"]="burn"
        elif kind=="ownership_change":
            if len(topics)!=3:raise ValueError("ownership")
            base.update(previous=word_address(topics[1]),current=word_address(topics[2]))
        elif kind in ("implementation_change","beacon_change"):
            if len(topics)!=2:raise ValueError("upgrade")
            base["current"]=word_address(topics[1])
        elif kind=="admin_change":
            if len(topics)!=1 or not re.fullmatch(r"0x[0-9a-fA-F]{128}",data):raise ValueError("admin")
            base.update(previous=word_address("0x"+data[2:66]),current=word_address("0x"+data[66:]))
        elif kind in ("role_granted","role_revoked"):
            if len(topics)!=4:raise ValueError("role")
            base.update(role=topics[1].lower(),account=word_address(topics[2]),sender=word_address(topics[3]))
        if any(value is None for value in base.values()):raise ValueError("invalid address word")
        return base
    except (KeyError,TypeError,ValueError,AttributeError,IndexError):
        raise ValueError("표준 이벤트의 필수 필드를 검증하지 못했습니다.") from None


class TransferCollector:
    def __init__(self,store,rpc,etherscan,*,boundary_resolver=None,span=512):
        self.store,self.rpc,self.etherscan=store,rpc,etherscan
        self.boundary_resolver,self.span=boundary_resolver,span

    def start_block(self,timestamp):
        if self.boundary_resolver:return self.boundary_resolver(timestamp)
        if not self.store.reserve("etherscan",1,20000):return failure("DAILY_BUDGET","Etherscan의 서비스 일일 예산에 도달했습니다.")
        result=self.etherscan._block_at(timestamp)
        if not result.ok:return result
        block=self.rpc.block(result.data)
        if not block.ok:return block
        # closest=before의 경계가 24시간 밖이면 다음 블록부터 포함한다.
        result.data += int(block.data["timestamp"]<timestamp)
        return result

    def collect(self,monitor,observation,maximum,stopped=lambda:False):
        identifier=monitor["id"]
        state=dict(monitor["state"])
        addresses={monitor["token_address"]}
        addresses.update(address for address,kind in observation.get("controller_kinds",{}).items() if kind=="컨트랙트 또는 위임 코드")
        # 이전 주기에 직접 관측한 관리 컨트랙트도 창 안의 과거 이벤트 조회에 포함한다.
        addresses.update(state.get("observed_controller_contracts",[]))
        if len(addresses)>21:
            return {"error":{"code":"CONTROLLER_SCOPE_LIMIT","message":"관측된 관리 컨트랙트가 범위 상한을 초과했습니다."},"state":state,"coverage":None,"events":[]}
        state["observed_controller_contracts"]=sorted(addresses-{monitor["token_address"]})
        signature="|".join(sorted(addresses))
        if state.get("log_scope_signature") not in (None,signature):
            self.store.reset_ranges(identifier)
            state.pop("known_end_block",None)
        state["log_scope_signature"]=signature
        head=observation["block"]["number"]
        anchor=state.get("chain_anchor")
        if anchor:
            checked=self.rpc.block(anchor["number"])
            if not checked.ok:
                return {"error":checked.error.model_dump(),"state":state,"coverage":None,"events":[]}
            if checked.data["hash"]!=anchor["hash"]:
                self.store.reset_chain_cache(identifier)
                state.pop("known_end_block",None)
                state["chain_reorg_detected"]=True
        cutoff=observation["block"]["timestamp"]-86400
        start=self.start_block(cutoff)
        if isinstance(start,Failure):return {"error":start.error.model_dump(),"state":state,"coverage":None,"events":[]}
        previous=state.get("known_end_block")
        if previous is not None and head<previous:
            return {"error":{"code":"CHAIN_MOVED_BACK","message":"확정 체인 높이가 이전보다 낮아져 수집을 중단했습니다."},"state":state,"coverage":None,"events":[]}
        self.store.add_ranges(identifier,max(start.data,(previous+1) if previous is not None else start.data),head,span=self.span)
        state["known_end_block"]=head
        state["chain_anchor"]={"number":head,"hash":observation["block"]["hash"]}
        calls=0
        error=None
        while calls<maximum and not stopped():
            job=self.store.pending(identifier,start.data)
            if not job:break
            result=self.rpc.call("eth_getLogs",[{"address":sorted(addresses),"fromBlock":hex(job["start_block"]),"toBlock":hex(job["end_block"]),"topics":[list(TOPICS)]}])
            calls+=1
            large=result.ok and isinstance(result.data,list) and len(result.data)>=10000
            if large or (not result.ok and result.error.code=="RPC_RANGE_LIMIT"):
                if job["start_block"]<job["end_block"]:
                    self.store.split(job)
                    continue
                error={"code":"SINGLE_BLOCK_LIMIT","message":"단일 블록의 응답 상한으로 전체 범위를 확인할 수 없습니다."}
                break
            if not result.ok:
                error=result.error.model_dump()
                break
            try:
                if not isinstance(result.data,list):raise ValueError("list")
                events=[]
                for row in result.data:
                    if not isinstance(row,dict):raise ValueError("log object")
                    emitter=row.get("address","").lower()
                    if emitter not in addresses:raise ValueError("unrequested emitter")
                    event=decode_log(row,emitter,job["start_block"],job["end_block"])
                    if event["type"] in {"transfer","mint","burn"} and emitter!=monitor["token_address"]:continue
                    events.append(event)
                ids=[event["event_id"] for event in events]
                if len(set(ids))!=len(ids):raise ValueError("duplicate events")
            except ValueError:
                error={"code":"INVALID_LOG_RESPONSE","message":"이벤트 응답을 검증하지 못해 해당 블록 범위를 완료로 표시하지 않습니다."}
                break
            self.store.complete(job,events)
        coverage=self.store.coverage(identifier,start.data,head)
        coverage.update(window_start=cutoff,window_end=observation["block"]["timestamp"],confirmations=observation["confirmations"],source="Ethereum JSON-RPC eth_getLogs")
        coverage["scope_addresses"]=sorted(addresses)
        return {"state":state,"coverage":coverage,"events":self.store.transfers(identifier,start.data,head),"error":error,"rpc_log_calls":calls}
