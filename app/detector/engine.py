"""동일한 시점별 feature 함수를 실시간·재생에 사용한다. 미래 자료는 feature에 넣지 않는다."""
from bisect import bisect_right
from statistics import mean,median
import operator

from app.detector.models import FEATURES


def change(current,previous):
    return (current/previous-1)*100 if current is not None and previous is not None and previous>0 else None


def at_or_before(rows,timestamp,max_age=7200):
    times=[r["time"] for r in rows]
    index=bisect_right(times,timestamp)-1
    return rows[index] if index>=0 and 0<=timestamp-rows[index]["time"]<=max_age else None


def continuous(rows):
    return all(b["time"]-a["time"]==3600 for a,b in zip(rows,rows[1:]))


def features_at(candles,oi,funding,index,liquidations=None):
    bars=candles[:index+1]
    current=bars[-1]
    cutoff=current["time"]+3600
    values={name:None for name in FEATURES}
    one=bars[-2:] if len(bars)>=2 else []
    four=bars[-5:] if len(bars)>=5 else []
    if one and continuous(one):values["price_return_1h_pct"]=change(current["close"],one[0]["close"])
    if four and continuous(four):values["price_return_4h_pct"]=change(current["close"],four[0]["close"])
    tail=bars[-24:]
    vwap,twap=None,None
    if len(tail)==24 and continuous(tail):
        twap=mean(r["close"] for r in tail)
        if all(r.get("base_volume") is not None and r.get("quote_volume") is not None for r in tail):
            base=sum(r["base_volume"] for r in tail)
            if base>0:vwap=sum(r["quote_volume"] for r in tail)/base
        values["distance_vwap_pct"]=change(current["close"],vwap)
    volume_window=bars[-28:]
    if len(volume_window)==28 and continuous(volume_window) and all(r.get("quote_volume") is not None for r in volume_window):
        baseline=sum(r["quote_volume"] for r in volume_window[:24])/6
        if baseline>0:values["volume_ratio_4h"]=sum(r["quote_volume"] for r in volume_window[-4:])/baseline
    latest_oi=at_or_before(oi,cutoff)
    previous_oi=at_or_before(oi,cutoff-4*3600)
    if latest_oi and previous_oi and latest_oi["time"]-previous_oi["time"]==4*3600:
        values["oi_change_4h_pct"]=change(latest_oi["value"],previous_oi["value"])
    oi_window=[r for r in oi if cutoff-86400<=r["time"]<=cutoff]
    if latest_oi and len(oi_window)>=24 and continuous(oi_window) and latest_oi["time"]==oi_window[-1]["time"]:
        values["oi_rebound_24h_pct"]=change(latest_oi["value"],min(r["value"] for r in oi_window))
    latest_funding=at_or_before(funding,cutoff,max_age=86400)
    if latest_funding and latest_funding.get("interval_hours"):
        values["funding_8h_bps"]=latest_funding["rate"]*8/latest_funding["interval_hours"]*10000
    if liquidations is not None:
        # None은 수집 안 됨, []는 해당 관측 구간에 수신된 이벤트 없음이다.
        values["short_liquidation_1h_usdt"]=sum(r["notional"] for r in liquidations if cutoff-3600<=r["time"]<cutoff and r["side"]=="short")
    return {"time":cutoff,"values":values,"vwap_24h":vwap,"twap_close_24h":twap,
            "latest_oi":latest_oi,"latest_funding":latest_funding}


OPERATORS={">=":operator.ge,"<=":operator.le,">":operator.gt,"<":operator.lt}


def evaluate(rule,feature):
    checks=[]
    missing=[]
    for clause in rule["clauses"]:
        value=feature["values"].get(clause["feature"])
        if value is None:missing.append(clause["feature"])
        label,unit=FEATURES[clause["feature"]]
        checks.append({**clause,"value":value,"label":label,"unit":unit,"passed":OPERATORS[clause["operator"]](value,clause["threshold"]) if value is not None else None})
    known_false=any(c["passed"] is False for c in checks)
    state="미충족" if known_false else "자료 부족" if missing else "충족"
    return {"rule_id":rule["id"],"version":rule["version"],"name":rule["name"],"state":state,"time":feature["time"],
            "checks":checks,"missing_features":missing,"counter_evidence":rule["counter_evidence"],
            "notice":"명시한 관찰 조건의 일치이며 범죄·조작 판정이나 향후 가격 예측이 아닙니다."}


def replay(candles,oi,funding,rule):
    events=[]
    evaluated=0
    unknown=0
    prior=False
    for i in range(len(candles)):
        feature=features_at(candles,oi,funding,i)
        result=evaluate(rule,feature)
        evaluated+=result["state"]!="자료 부족"
        unknown+=result["state"]=="자료 부족"
        matched=result["state"]=="충족"
        if matched and not prior:
            # 미래 변화는 신호가 만들어진 뒤의 평가 결과로만 별도 계산한다.
            cutoff=feature["time"]
            following=next((r for r in candles[i+1:] if r["time"]+3600==cutoff+4*3600),None)
            events.append({**result,"bar_index":i,"price":candles[i]["close"],"forward_4h_pct":change(following["close"],candles[i]["close"]) if following else None})
        prior=matched
    outcomes=[e["forward_4h_pct"] for e in events if e["forward_4h_pct"] is not None]
    return {"rule":rule,"events":events,"summary":{"bars":len(candles),"evaluated_bars":evaluated,"unavailable_bars":unknown,
            "trigger_count":len(events),"forward_4h_observations":len(outcomes),"median_forward_4h_pct":median(outcomes) if outcomes else None},
            "method":"시간순·완료한 1시간 캔들·조건 최초 충족 시점 기록. feature는 해당 시각 이전 자료만 사용합니다.",
            "limitations":["현재 버전 가설을 같은 과거 구간에 재생한 사후 검증이며 독립 표본 예측 성능이 아닙니다.",
                            "미래 4시간 가격 변화는 관측 결과이며 수익률·매매 승률이나 범죄 판정 정확도가 아닙니다.",
                            "캔들로 확보하지 못한 과거 청산·지갑·거래소 입금 조건은 0으로 채우지 않습니다."]}


def analyze_market(candles,derivatives,rules,as_of,liquidations=None):
    oi=derivatives.get("oi",[])
    funding=derivatives.get("funding",[])
    if not candles:
        return {"status":"판정 불가","feature":None,"evaluations":[],"events":[],"overlays":[],"core_ready":False,
                "reason":"완료된 현물 캔들을 확보하지 못했습니다."}
    feature=features_at(candles,oi,funding,len(candles)-1,liquidations)
    evaluations=[evaluate(rule,feature) for rule in rules]
    current_matches=[e for e in evaluations if e["state"]=="충족"]
    events=[event for rule in rules for event in replay(candles,oi,funding,rule)["events"] if as_of-86400<=event["time"]<=as_of]
    events.sort(key=lambda e:e["time"],reverse=True)
    core_ready=feature["values"]["price_return_4h_pct"] is not None and feature["values"]["volume_ratio_4h"] is not None and 0<=as_of-feature["time"]<=7200
    status="관찰 필요" if events or current_matches else "정상" if core_ready else "판정 불가"
    overlays=[]
    for i in range(len(candles)):
        f=features_at(candles,[],[],i)
        overlays.append({"time":candles[i]["time"],"vwap":f["vwap_24h"],"twap":f["twap_close_24h"]})
    return {"status":status,"feature":feature,"evaluations":evaluations,"events":events[:60],"current_matches":current_matches,"overlays":overlays,"core_ready":core_ready,
            "reason":"현재 가설 조건의 충족을 관측했습니다." if current_matches else "최근 24시간에 가설 조건의 일치 구간을 관측했습니다." if events else "확보한 현물 가격·거래량 범위에서 기본 가설 조건 미해당입니다." if core_ready else "현물 구간·시각·거래량 기준 자료가 부족합니다.",
            "scope":"관찰 상태와 자료 충족도를 분리합니다. 미확인 선물·온체인 항목은 별도로 표시합니다."}
