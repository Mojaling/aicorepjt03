"""Uniswap v4 direct log evidence. Pool identity comes from Initialize, not ticker guesses."""
import re
from eth_hash.auto import keccak
from app.monitoring.rpc import word_address,word_number

MANAGERS={1:"0x000000000004444c5dc75cb358380d2e3de08a90",56:"0x28e2ea090877bf75740558f6bfb36a5ffee9e9df"}
INITIALIZE="0x"+keccak(b"Initialize(bytes32,address,address,uint24,int24,address,uint160,int24)").hex()
SWAP="0x"+keccak(b"Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)").hex()


def decode_swap(row,pool_id,target_index,decimal0,decimal1):
    if row.get("removed") or len(row["topics"])!=3 or row["topics"][0].lower()!=SWAP or row["topics"][1].lower()!=pool_id:raise ValueError("wrong swap")
    data=row["data"]
    if not re.fullmatch(r"0x[0-9a-fA-F]{384}",data):raise ValueError("swap ABI")
    words=[int(data[2+i*64:66+i*64],16) for i in range(6)]
    amounts=[w-(1<<256) if w>=(1<<255) else w for w in words[:2]]
    if any(not -(1<<127)<=a<(1<<127) for a in amounts) or not 0<words[2]<(1<<160):raise ValueError("swap bounds")
    ratio=(words[2]/(1<<96))**2*10**(decimal0-decimal1)
    price=ratio if target_index==0 else 1/ratio
    # v4 caller delta: negative pays target into pool; positive receives it.
    amount=amounts[target_index]
    sender=word_address(row["topics"][2])
    if sender is None or any(not re.fullmatch(r"0x[0-9a-fA-F]{64}",row[k]) for k in ("transactionHash","blockHash")):raise ValueError("swap provenance")
    return {"block":int(row["blockNumber"],16),"index":int(row["logIndex"],16),"tx":row["transactionHash"].lower(),"block_hash":row["blockHash"].lower(),
            "price_quote":price,"side":"buy" if amount>0 else "sell" if amount<0 else "other","pool_callback_sender":sender}


def decode_initialize(log,pool_id):
    topics=log["topics"];data=log["data"]
    if log.get("removed") or len(topics)!=4 or topics[0].lower()!=INITIALIZE or topics[1].lower()!=pool_id or not re.fullmatch(r"0x[0-9a-fA-F]{320}",data):raise ValueError("initialize ABI")
    currencies=[word_address(t) for t in topics[2:]]
    words=[data[2+i*64:66+i*64] for i in range(5)]
    fee=int(words[0],16);spacing=int(words[1],16);hooks=word_address('0x'+words[2]);sqrt=int(words[3],16)
    if any(c is None for c in currencies) or int(currencies[0],16)>=int(currencies[1],16) or fee>=1<<24 or not 0<spacing<1<<23 or hooks is None or not 0<sqrt<1<<160:raise ValueError("pool key bounds")
    encoded=''.join(c[2:].rjust(64,'0') for c in currencies)+''.join(words[:3])
    if '0x'+keccak(bytes.fromhex(encoded)).hex()!=pool_id:raise ValueError("pool id mismatch")
    return currencies


def verify_pool_key(key,pool_id):
    currencies=[key['currency0'].lower(),key['currency1'].lower()]
    if any(not re.fullmatch(r'0x[0-9a-f]{40}',c) for c in currencies) or int(currencies[0],16)>=int(currencies[1],16):raise ValueError('currencies')
    fee=int(key['fee']);spacing=int(key['tick_spacing']);hooks=key['hooks'].lower()
    if not 0<=fee<1<<24 or not 0<spacing<1<<15 or not re.fullmatch(r'0x[0-9a-f]{40}',hooks):raise ValueError('pool key bounds')
    encoded=''.join(c[2:].rjust(64,'0') for c in currencies)+f'{fee:064x}{spacing:064x}'+hooks[2:].rjust(64,'0')
    if '0x'+keccak(bytes.fromhex(encoded)).hex()!=pool_id:raise ValueError('pool key hash')
    return currencies


def dump_rebounds(rows):
    events=[];last_rebound=-1
    for i,trough in enumerate(rows):
        preceding=[r for r in rows[:i] if 0<=trough["time"]-r["time"]<=900]
        if not preceding:continue
        peak=max(preceding,key=lambda r:r["price_quote"])
        drop=(trough["price_quote"]/peak["price_quote"]-1)*100
        if drop>-15:continue
        rebound_index=next((j for j in range(i+1,len(rows)) if 0<=rows[j]["time"]-trough["time"]<=3600 and rows[j]["price_quote"]>=trough["price_quote"]*1.05),None)
        if rebound_index is not None and i>last_rebound:
            rebound=rows[rebound_index];buyers=[r for r in rows[i+1:rebound_index+1] if r["side"]=="buy"]
            events.append({"time":trough["time"],"rebound_time":rebound["time"],"drop_pct":drop,"rebound_pct":(rebound["price_quote"]/trough["price_quote"]-1)*100,"buy_transactions":[r["tx"] for r in buyers[:10]]})
            last_rebound=rebound_index
    return events


def inspect_v4(rpc,chain_id,address,pools,observation,boundary,store):
    pool=next((p for p in pools if p["dex"]=="uniswap" and "v4" in p.get("labels",[]) and p["pool_identifier_type"]=="pool_id" and p.get("created_at")),None)
    if not pool:return {"state":"미지원 풀","scope":"직접 Swap 해석은 Initialize로 검증된 Uniswap v4 풀만 지원합니다."}
    pid=pool["pool_address"];manager=MANAGERS[chain_id];head=observation["block"]["number"]
    identity_key=f"v4identity-v2:{chain_id}:{pid}"
    identity=store.cache(identity_key,30*86400)
    if not identity:
        from app.schemas import Success
        start=Success(data=pool['initialization_block']) if pool.get('initialization_block') is not None else boundary(rpc,int(pool["created_at"]/1000)-12,head)
        if not start.ok:return {"state":"풀 초기화 블록 확인 불가"}
        initialized=rpc.call("eth_getLogs",[{"address":manager,"fromBlock":hex(start.data),"toBlock":hex(min(head,start.data+(120 if chain_id==1 else 2000))),"topics":[INITIALIZE,pid]}])
        log=None
        if initialized.ok and isinstance(initialized.data,list) and len(initialized.data)==1:
            log=initialized.data[0]
            if log.get("removed") or log.get("address","").lower()!=manager or len(log.get("topics",[]))!=4:return {"state":"Initialize 검증 실패"}
            try:currencies=decode_initialize(log,pid)
            except (ValueError,TypeError,KeyError):return {"state":"Initialize PoolKey 검증 실패"}
        elif pool.get('verified_pool_key'):
            try:currencies=verify_pool_key(pool['verified_pool_key'],pid)
            except (ValueError,TypeError,KeyError):return {'state':'서브그래프 PoolKey 해시 검증 실패'}
        else:return {"state":"Initialize 확인 불가"}
        if address not in currencies or any(c is None for c in currencies):return {"state":"풀 통화 불일치"}
        decimals=[]
        for currency in currencies:
            if int(currency,16)==0:decimals.append(18);continue
            result=rpc.call("eth_call",[{"to":currency,"data":"0x313ce567"},hex(head)])
            value=word_number(result.data) if result.ok else None
            if value is None or value>36:return {"state":"풀 단위 확인 불가"}
            decimals.append(value)
        identity={"currencies":currencies,"decimals":decimals,"initialization_tx":log["transactionHash"] if log else None,
                  'verification':'RPC Initialize 이벤트' if log else '체인 앵커를 대조한 서브그래프 PoolKey 해시 일치. Initialize 이벤트 직접 조회는 미확인.'}
        store.put_cache(identity_key,identity)
    start=boundary(rpc,observation["block"]["timestamp"]-3600,head)
    if not start.ok:return {"state":"Swap 시작 블록 확인 불가"}
    response=rpc.call("eth_getLogs",[{"address":manager,"fromBlock":hex(start.data),"toBlock":hex(head),"topics":[SWAP,pid]}])
    if not response.ok or not isinstance(response.data,list) or len(response.data)>200:return {"state":"Swap 범위 확인 불가 또는 200건 처리 상한"}
    try:
        rows=[];ids=set()
        for log in response.data:
            if log.get("address","").lower()!=manager:raise ValueError("wrong manager")
            row=decode_swap(log,pid,identity["currencies"].index(address),*identity["decimals"])
            if not start.data<=row["block"]<=head or (row["tx"],row["index"]) in ids:raise ValueError("range or duplicate")
            ids.add((row["tx"],row["index"]));rows.append(row)
        rows.sort(key=lambda r:(r["block"],r["index"]))
        times={}
        for row in rows:
            if row["block"] not in times:
                block=rpc.block(row["block"])
                if not block.ok or block.data["hash"]!=row["block_hash"]:raise ValueError("block unavailable/reorg")
                times[row["block"]]=block.data["timestamp"]
            row["time"]=times[row["block"]]
        events=dump_rebounds(rows)
        buyers=[]
        for tx in dict.fromkeys(tx for event in events for tx in event["buy_transactions"]):
            transaction=rpc.call("eth_getTransactionByHash",[tx])
            if transaction.ok and transaction.data and transaction.data.get("hash","").lower()==tx:buyers.append({"transaction":tx,"initiator":transaction.data.get("from"),"label":"하락 후 매수 거래의 발신주소; 수익·실소유자 미확인"})
        return {"state":"관측 완료","pool":pid,"identity":identity,"swap_count":len(rows),"swaps":rows[-100:],"events":events,"buyers":buyers,"window_seconds":3600,
                "scope":"PoolKey를 검증한 한 Uniswap v4 풀의 최근 1시간 확정 Swap. 15분 내 -15%, 이후 60분 내 +5% 관측 기준. 전체 DEX·지갑 수익률을 뜻하지 않습니다.",
                "identity_scope":identity.get('verification','RPC Initialize 이벤트')}
    except (TypeError,KeyError,ValueError,OverflowError):return {"state":"Swap 응답 검증 실패"}
