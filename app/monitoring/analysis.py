from collections import defaultdict
from datetime import datetime,timedelta,timezone
from decimal import Decimal,localcontext,ROUND_CEILING

from app.analysis import aggregate_status
from app.schemas import Metric
from app.tools.etherscan import token_amount
from app.monitoring.policy import POLICY,ZERO,percent
from app.monitoring.patterns import compare_patterns
from app.tools.etherscan import ADDRESS


def metric(name,status,value,criterion,limitations):
    return Metric(name=name,status=status,value=value,criterion=criterion,limitations=limitations)


def build_monitor_sample(monitor,observation,security,pool,all_pools,collection,baselines,previous,at):
    signals=[]
    metrics=[]
    holders=security.data if security and security.ok else None
    top10=None
    if holders:
        with localcontext() as context:
            context.prec=180
            top10=format(sum(Decimal(row["share"]) for row in holders["holders"])*100,"f")
    concentration="관찰 필요" if top10 is not None and Decimal(top10)>=Decimal(POLICY["top10_percent"]) else "정상"
    if top10 is None or not holders["holders_complete"]:concentration="판정 불가"
    consistency={"status":"미확인"}
    balances=[row.get("balance") for row in holders["holders"]] if holders else []
    if balances and all(value is not None for value in balances) and observation.get("decimals") is not None and observation.get("total_supply_raw") is not None:
        with localcontext() as context:
            context.prec=360
            balance_sum=sum(Decimal(value) for value in balances)
            supply_amount=Decimal(token_amount(int(observation["total_supply_raw"]),observation["decimals"]))
        consistency={"status":"잔액 합계 범위 일치" if balance_sum<=supply_amount else "자료 불일치", "provider_balance_sum":format(balance_sum,"f"),
                     "rpc_total_supply":format(supply_amount,"f"), "confirmed_block":observation.get("block",{}).get("number"),
                     "notice":"범위 일치는 상위 순위·동일 시점·모든 잔액의 검증이 아닙니다."}
    conflict=consistency["status"]=="자료 불일치"
    if conflict:
        concentration="판정 불가"
        signals.append("GoPlus 보유 잔액 합계가 확정 블록의 총공급량을 초과해 자료 불일치를 관측했습니다. 집중도는 판정 불가입니다.")
    elif top10 is not None and Decimal(top10)>=Decimal(POLICY["top10_percent"]):signals.append(f"조회된 상위 주소의 보유 비중 합계 {top10}%가 운영 관찰 기준 50% 이상입니다.")
    metrics.append(metric("상위 보유자 집중도",concentration,{"observed_percent":top10,"complete":bool(holders and holders["holders_complete"]),"source":"GoPlus","holders":holders["holders"] if holders else [],"balance_supply_check":consistency},
                          "운영 기본값: 상위 10개 주소 합계 50% 이상. 제공자 잔액 합계가 RPC 총공급량을 초과하면 판정 불가",
                          ["주소는 실제 운영 주체와 다르며 LP·소각 주소를 임의 제외하지 않습니다."]+(["보유 잔액 합계와 RPC 총공급량이 불일치합니다. 제공자 시점·인덱싱·단위 차이 등을 구분할 수 없어 집중도를 판단하지 않습니다."] if conflict else [])+(holders.get("limitations",[]) if holders else ["보유자 자료를 확인하지 못했습니다."])))
    events=collection.get("events",[])
    transfers=[event for event in events if event["type"] in {"transfer","mint","burn"}]
    coverage=collection.get("coverage")
    supply=observation.get("total_supply_raw")
    reference_supply=(previous or {}).get("supply_raw") or supply
    decimals=observation.get("decimals")
    threshold=None
    if reference_supply and int(reference_supply)>0:
        with localcontext() as context:
            context.prec=180
            threshold=int((Decimal(reference_supply)*Decimal(POLICY["large_transfer_supply_percent"])/100).to_integral_value(rounding=ROUND_CEILING))
    large=[e for e in transfers if threshold is not None and int(e["raw_value"])>=threshold]
    total_raw=sum(int(e["raw_value"]) for e in large)
    transfer_status="관찰 필요" if large else "정상"
    if not coverage or not coverage["complete"] or threshold is None or decimals is None:transfer_status="판정 불가"
    if large:signals.append(f"확인된 범위에서 기준 발행량의 1% 이상인 전송 {len(large)}건을 관측했습니다. mint·burn·풀 관련 전송을 구분해 표시합니다.")
    transfer_value={"observed_transfer_event_count":len(transfers),"observed_large_transfer_event_count":len(large) if threshold else None,
                    "complete":bool(coverage and coverage["complete"]),"coverage":coverage,"reference_supply_raw":reference_supply,
                    "large_transfer_threshold_raw":str(threshold) if threshold else None,"large_transfer_threshold_amount":token_amount(threshold,decimals) if threshold and decimals is not None else None,
                    "observed_large_transfer_total_amount":token_amount(total_raw,decimals) if decimals is not None else None,
                    "mint_count":sum(e["type"]=="mint" for e in transfers),"burn_count":sum(e["type"]=="burn" for e in transfers),"source":"Ethereum JSON-RPC eth_getLogs"}
    metrics.append(metric("최근 24시간 대량 전송",transfer_status,transfer_value,"운영 기본값: 이전 관찰 발행량(없으면 현재)의 1% 이상. 확정 블록 기준 최근 24시간",
                          ["미완료 블록이 있으면 건수·규모는 확인된 범위의 하한입니다.","logIndex로 이벤트를 구별하고 전송 수량은 원본 정수로 합산합니다.","확정 대기 블록은 제외하며 제공자 인덱싱·응답 한계가 있습니다.","전송은 매매·자금 전용의 증거가 아닙니다."]))
    comparisons=[]
    market_checks=[]
    for hours,baseline in baselines.items():
        row={"hours":hours,"baseline_at":baseline.get("as_of") if baseline else None,"actual_seconds":(at-datetime.fromisoformat(baseline["as_of"])).total_seconds() if baseline else None,
             "liquidity_drop_percent":None,"volume_drop_percent":None}
        old_pool=baseline.get("pool") if baseline else None
        if pool and old_pool and old_pool["pool_address"]==pool["pool_address"]:
            for field,threshold_key in (("liquidity_usd","liquidity_drop_percent"),("volume_h24","volume_drop_percent")):
                current,old=pool.get(field),old_pool.get(field)
                if current is not None and old is not None and Decimal(old)>0:
                    with localcontext() as context:
                        context.prec=180
                        change=(Decimal(old)-Decimal(current))/Decimal(old)*100
                    row[threshold_key]=format(change,".4f")
                    market_checks.append(change>=Decimal(POLICY[threshold_key]))
                    if market_checks[-1]:signals.append(f"같은 풀의 {field}가 저장된 {hours}시간 비교 시점 대비 {change:.2f}% 감소했습니다.")
        comparisons.append(row)
    market_status="관찰 필요" if any(market_checks) else "정상" if len(market_checks)==4 else "판정 불가"
    # 일부 비교가 부족해도 관측된 감소 신호는 보존하고 전체 지표는 판정 불가로 유지한다.
    if len(market_checks)<4:market_status="판정 불가"
    metrics.append(metric("거래량 또는 유동성 급감",market_status,{"pool_address":pool.get("pool_address") if pool else None,"current_liquidity_usd":pool.get("liquidity_usd") if pool else None,
                           "current_volume_h24":pool.get("volume_h24") if pool else None,"comparisons":comparisons,"source":"DEX Screener"},
                          "운영 기본값: 동일 풀의 1시간·24시간 비교, 유동성 20% 또는 24시간 이동 거래량 30% 이상 감소",
                          ["첫 조회에는 비교 이력이 없습니다. 자료를 자동 누적한 뒤 계산합니다.","선택한 풀의 관측 값이며 모든 DEX를 합친 유동성이 아닙니다.","달러 유동성 감소를 실제 인출로 단정하지 않습니다. 거래량은 겹칠 수 있는 24시간 이동 합계입니다."]))
    authorities=observation.get("authorities",{})
    kinds=observation.get("controller_kinds",{})
    authority_events=[event for event in events if event["type"] not in {"transfer","mint","burn"}]
    flags=(holders or {}).get("permissions",{})
    permission_signals=[]
    if authority_events:permission_signals.append(f"표준 관리·업그레이드·역할 변경 이벤트 {len(authority_events)}건")
    for field,label in (("is_mintable","민팅 기능"),("transfer_pausable","일시정지 기능"),("owner_change_balance","잔액 변경 기능")):
        if flags.get(field) is True:permission_signals.append(f"GoPlus의 {label} 존재 응답")
    for name in ("owner","admin"):
        address=authorities.get(name)
        if address and address!=ZERO and kinds.get(address)=="코드 없음":permission_signals.append(f"{name}으로 읽힌 주소에 코드가 없음")
    signals.extend(permission_signals)
    permission_value={"owner_address":authorities.get("owner"),"authorities":authorities,"controller_kinds":kinds,"provider_flags":flags,
                      "observed_signals":permission_signals,"change_event_count":len(authority_events),"scope":observation.get("scope",[]),
                      "full_authority_verification":"판정 불가","source":"Ethereum JSON-RPC + GoPlus","block":observation.get("block"),"unavailable_calls":observation.get("unavailable_calls",{})}
    metrics.append(metric("컨트랙트 권한 집중", "판정 불가",permission_value,"owner()·ERC-1967 슬롯·표준 권한 변경 이벤트를 직접 확인. 전체 권한 미검증",
                          observation.get("limitations",[])+["관측된 관리 구조·기능과 실제 권한 행사 가능성·운영 주체는 구분합니다."]))
    # bytes32 Pool ID는 토큰 전송의 20바이트 수신 주소와 동일시할 수 없다.
    pools={row["pool_address"] for row in all_pools if ADDRESS.fullmatch(row["pool_address"])}
    controllers={address for name,address in authorities.items() if name in {"owner","admin"} and address and address!=ZERO}
    pattern_results=compare_patterns(events,pools,controllers,coverage,threshold)
    if any(not ADDRESS.fullmatch(row["pool_address"]) for row in all_pools):
        for result in pattern_results:result["limitations"].append("Pool ID와 개별 풀의 전송 주소를 매핑하지 못해 해당 풀 관련 전송 순서는 판정 불가입니다.")
    for match in pattern_results:
        if match["status"]=="순서 일치":signals.append(f"{match['name']}의 참고 구조와 {match['matched_count']}단계 공통 순서를 관측했습니다. 범죄 판단을 의미하지 않습니다.")
    flow=defaultdict(lambda:{"raw_value":0,"event_count":0,"examples":[]})
    for event in transfers:
        if int(event["raw_value"])<=0:continue
        edge=flow[(event["from_address"],event["to_address"])]
        edge["raw_value"]+=int(event["raw_value"])
        edge["event_count"]+=1
        if len(edge["examples"])<3:edge["examples"].append(event["explorer_url"])
    selected=sorted(flow.items(),key=lambda pair:pair[1]["raw_value"],reverse=True)[:20]
    edges=[{"from":key[0],"to":key[1],"raw_value":str(value["raw_value"]),"amount":token_amount(value["raw_value"],decimals) if decimals is not None else None,
            "event_count":value["event_count"],"examples":value["examples"]} for key,value in selected]
    addresses={address for edge in edges for address in (edge["from"],edge["to"])}
    nodes=[{"address":address,"role":"mint/burn" if address==ZERO else "관측된 풀" if address in pools else "관측된 관리 주소" if address in controllers else "주소"} for address in sorted(addresses)]
    report={"token_address":monitor["token_address"],"chain_id":1,"as_of":at.isoformat(),"status":aggregate_status(metrics),"observed_signals":signals,
            "rationale":[m.model_dump(mode="json") for m in metrics],"data_limitations":list(dict.fromkeys([limit for m in metrics for limit in m.limitations]+(["Pool ID는 지갑 주소가 아닙니다. 개별 풀과 전송 주소의 매핑을 확인하지 못해 해당 풀 관련 순서는 판정 불가입니다."] if any(not ADDRESS.fullmatch(row["pool_address"]) for row in all_pools) else []))),
            "notice":"공개 데이터 기반 참고 정보이며 투자 조언이나 범죄·사기 판단이 아닙니다.","source":"Ethereum JSON-RPC · GoPlus · DEX Screener"}
    return {"as_of":at.isoformat(),"report":report,"policy":POLICY,"pool":pool,"supply_raw":supply,"decimals":decimals,
            "rpc_observation":observation,"coverage":coverage,"patterns":pattern_results,"flow":{"nodes":nodes,"edges":edges,"edge_total":len(flow),"display_limit":20,
            "notice":"주소쌍별 누적 수량의 상위 20개 연결로, 개별 대량 전송 건수와 구분합니다. 미완료 블록이 있으면 전체 흐름이 아니며 실제 운영 주체를 추정하지 않습니다."}}
