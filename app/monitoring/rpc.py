import re
import time
from datetime import datetime,timezone
from threading import Lock

import requests

from app.schemas import Success,Failure,failure


SLOTS={
    "implementation":"0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc",
    "admin":"0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103",
    "beacon":"0xa3f0ad74e5423aebfd80d3ef4346578335a9a72aeaee59ff6cb3582b35133d50",
}
HEX=re.compile(r"^0x[0-9a-fA-F]*$")
ALLOWED={"eth_chainId","eth_blockNumber","eth_getBlockByNumber","eth_getCode","eth_call","eth_getStorageAt","eth_getLogs","eth_getTransactionReceipt","eth_getTransactionByHash"}


def word_address(value):
    if not isinstance(value,str) or not HEX.fullmatch(value) or len(value)!=66 or int(value[2:26],16)!=0:return None
    return "0x"+value[-40:].lower()


def word_number(value):
    if not isinstance(value,str) or not HEX.fullmatch(value) or len(value)!=66:return None
    return int(value,16)


class EthereumRPC:
    def __init__(self,settings,store,chain_id=1):
        self.settings,self.store=settings,store
        self.chain_id=chain_id
        self._lock=Lock()
        self._last=0

    def many(self,calls):
        if any(method not in ALLOWED for method,_ in calls):raise ValueError("read-only RPC methods only")
        if time.monotonic()>getattr(self,"deadline",float("inf")):
            return [failure("CYCLE_TIME_LIMIT","이 주기의 체인 수집 시간 상한에 도달해 다음 주기에 이어서 수집합니다.") for _ in calls]
        if not self.store.reserve("ethereum_rpc",len(calls),self.settings.monitor_rpc_daily_budget):
            return [failure("DAILY_BUDGET","서비스의 일일 공개 RPC 호출 예산에 도달했습니다.") for _ in calls]
        payload=[{"jsonrpc":"2.0","id":i+1,"method":method,"params":params} for i,(method,params) in enumerate(calls)]
        with self._lock:
            delay=0.4-(time.monotonic()-self._last)
            if delay>0:time.sleep(delay)
            self._last=time.monotonic()
        try:
            response=requests.post(self.settings.ethereum_rpc_url if self.chain_id==1 else self.settings.bsc_rpc_url,json=payload,timeout=(3.05,12),allow_redirects=False)
            if response.status_code!=200:
                code="RATE_LIMITED" if response.status_code==429 else "RPC_UNAVAILABLE"
                return [failure(code,"공개 RPC가 요청을 처리하지 못했습니다.") for _ in calls]
            body=response.json()
            if not isinstance(body,list):raise ValueError("batch response")
            by_id={row["id"]:row for row in body if isinstance(row,dict) and type(row.get("id")) is int}
            if len(by_id)!=len(payload):raise ValueError("missing batch responses")
            results=[]
            for item in payload:
                row=by_id[item["id"]]
                if "error" in row:
                    message=str(row["error"].get("message","")).lower()
                    code="RPC_RANGE_LIMIT" if item["method"]=="eth_getLogs" and any(term in message for term in ("range","limit","large","many","size")) else "RPC_CALL_UNAVAILABLE"
                    results.append(failure(code,"조회 범위 제한 또는 지원하지 않는 컨트랙트 읽기 호출입니다."))
                elif "result" in row:results.append(Success(data=row["result"]))
                else:raise ValueError("missing result")
            return results
        except (requests.RequestException,ValueError,KeyError,TypeError):
            return [failure("RPC_UNAVAILABLE","공개 RPC 연결 또는 응답을 확인하지 못했습니다.") for _ in calls]

    def call(self,method,params):return self.many([(method,params)])[0]

    def block(self,number):
        result=self.call("eth_getBlockByNumber",[hex(number),False])
        if isinstance(result,Failure):return result
        try:
            value=result.data
            if int(value["number"],16)!=number or not re.fullmatch(r"0x[0-9a-fA-F]{64}",value["hash"]):raise ValueError("block")
            return Success(data={"number":number,"timestamp":int(value["timestamp"],16),"hash":value["hash"].lower()})
        except (KeyError,TypeError,ValueError):return failure("INVALID_RESPONSE","확정 블록 정보를 확인하지 못했습니다.")

    def observe(self,address):
        chain,head=self.many([("eth_chainId",[]),("eth_blockNumber",[])])
        if isinstance(chain,Failure):return chain
        if isinstance(head,Failure):return head
        try:
            if int(chain.data,16)!=self.chain_id:return failure("WRONG_CHAIN","설정한 네트워크 응답이 아닙니다.")
            number=max(0,int(head.data,16)-self.settings.monitor_confirmations)
        except (TypeError,ValueError):return failure("INVALID_RESPONSE","체인·블록 번호를 검증하지 못했습니다.")
        block=self.block(number)
        if isinstance(block,Failure):return block
        tag=hex(number)
        names=["code","decimals","total_supply","owner",*SLOTS]
        calls=[("eth_getCode",[address,tag]),("eth_call",[{"to":address,"data":"0x313ce567"},tag]),
               ("eth_call",[{"to":address,"data":"0x18160ddd"},tag]),("eth_call",[{"to":address,"data":"0x8da5cb5b"},tag])]
        calls += [("eth_getStorageAt",[address,slot,tag]) for slot in SLOTS.values()]
        results=dict(zip(names,self.many(calls)))
        if not results["code"].ok:return results["code"]
        code=results["code"].data
        if not isinstance(code,str) or not HEX.fullmatch(code) or len(code)%2:
            return failure("INVALID_RESPONSE","컨트랙트 코드 응답을 검증하지 못했습니다.")
        if results["code"].data=="0x":return failure("NOT_CONTRACT","확정 블록에서 컨트랙트 코드를 확인하지 못했습니다.")
        def read(name,decoder):return decoder(results[name].data) if results[name].ok else None
        decimals=read("decimals",word_number)
        decimals=decimals if decimals is not None and 0<=decimals<=255 else None
        supply=read("total_supply",word_number)
        authorities={name:read(name,word_address) for name in ("owner",*SLOTS)}
        errors={name:result.error.code for name,result in results.items() if not result.ok}
        for name,value in {"decimals":decimals,"total_supply":supply,**authorities}.items():
            if value is None and name not in errors:errors[name]="NONSTANDARD_RESULT"
        nonzero={value for name,value in authorities.items() if name in ("owner","admin","beacon") and value and int(value,16)>0}
        controller_codes=self.many([("eth_getCode",[value,tag]) for value in sorted(nonzero)]) if nonzero else []
        controller_kinds={value:("코드 없음" if result.data=="0x" else "컨트랙트 또는 위임 코드") if result.ok and isinstance(result.data,str) and HEX.fullmatch(result.data) and len(result.data)%2==0 else "확인 불가" for value,result in zip(sorted(nonzero),controller_codes)}
        if authorities.get("beacon") and int(authorities["beacon"],16)>0 and authorities.get("implementation")=="0x"+"0"*40:
            implementation=self.call("eth_call",[{"to":authorities["beacon"],"data":"0x5c60da1b"},tag])
            authorities["beacon_implementation"]=word_address(implementation.data) if implementation.ok else None
        return Success(data={"source":"Ethereum JSON-RPC","block":block.data,"confirmations":self.settings.monitor_confirmations,
                             "decimals":decimals,"total_supply_raw":str(supply) if supply is not None else None,
                             "authorities":authorities,"controller_kinds":controller_kinds,"unavailable_calls":errors,
                             "checked_at":datetime.now(timezone.utc).isoformat(),
                             "scope":["owner() 읽기","ERC-1967 admin·implementation·beacon 슬롯","관측된 관리 주소의 코드 존재 여부"],
                             "limitations":["0 주소·0 슬롯은 모든 권한이 없다는 증명이 아닙니다.","역할 전체·멀티시그 구성·타임락·비표준 프록시·숨은 권한은 전수 검증하지 않습니다."]})
