"""Keep observed signals independent from the availability of other evidence."""
import time


def combine(value,now=None):
    now=time.time() if now is None else now
    signals=[]
    for chain in value.get("onchain",[]):
        chain["stale"]=not 0<=now-chain["as_of"]<=3600
        if chain["stale"]:continue
        cid=chain["chain_id"]
        concentration=chain.get("concentration",{}).get("top10_pct")
        if concentration is not None and concentration>=50:
            signals.append({"chain_id":cid,"signal":"상위 주소 집중도","value":concentration,"criterion":">=50%","source":"GoPlus",
                            "counter_evidence":"브리지·LP·거래소·소각 주소 집중으로도 나타납니다. 이 체인의 토큰 표현에 대한 주소 비중이며 팀 보유·실소유자를 뜻하지 않습니다."})
        transfer=chain.get("transfers",{})
        if transfer.get("large_count"):
            signals.append({"chain_id":cid,"signal":"1% 공급량 이상 전송 관측","value":transfer["large_count"],"coverage_complete":bool((transfer.get("coverage") or {}).get("complete")),"source":"JSON-RPC"})
        for comparison in chain.get("liquidity_comparisons",[]):
            if comparison["change_pct"]<=-20:
                signals.append({"chain_id":cid,"signal":"동일 풀 유동성 감소","value":comparison["change_pct"],"criterion":"<=-20%","source":"DEX Screener 저장 이력"})
        for comparison in chain.get('liquidity_history',{}).get('comparisons',[]):
            if comparison['change_pct']<=-20:signals.append({'chain_id':cid,'signal':'동일 풀 과거 TVL 감소','value':comparison['change_pct'],'criterion':'<=-20%','source':'The Graph 시간별 TVL'})
        for case in chain.get("case_comparisons",[]):
            if case["status"]=="순서 일치":
                signals.append({"chain_id":cid,"signal":"참조 사건 일부 이벤트 구조 순서 일치","case_id":case["id"],"source":case["source"]})
        if chain.get("dex",{}).get("events"):
            signals.append({"chain_id":cid,"signal":"동일 DEX 풀의 하락·반등 조건 일치","value":len(chain["dex"]["events"]),"source":"검증된 Uniswap v4 Swap"})
    analysis=value["analysis"]
    analysis["onchain_signals"]=signals
    if signals:
        analysis["status"]="관찰 필요"
        analysis["reason"]="직접 관측한 온체인 기준 초과가 있습니다. 개별 근거와 반대 설명을 함께 확인하세요."
    value["stale"]=not 0<=now-value["as_of"]<=7200
    if value["stale"]:
        analysis["status"]="판정 불가"
        analysis["reason"]="현물 관측이 2시간 이상 경과했거나 시각이 유효하지 않습니다. 아래는 마지막 관측 기록입니다."
    return value
