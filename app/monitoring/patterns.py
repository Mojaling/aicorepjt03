"""출처가 있는 사건의 공통 구조 비교. 범죄 확률·학습된 분류 점수를 만들지 않는다."""
import json
from pathlib import Path


REFERENCE_PATH=Path(__file__).resolve().parents[2]/"references"/"cases.json"


def references():
    cases=json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
    archive=REFERENCE_PATH.with_name("verified-receipts.json")
    records=json.loads(archive.read_text(encoding="utf-8")) if archive.exists() else {}
    for case in cases:
        record=next((r for r in records.get("cases",[]) if r["case_id"]==case["id"]),{})
        receipts=[r for r in record.get("receipts",[]) if r.get("found") and r.get("status")=="0x1"]
        events=[event for r in receipts for event in r.get("decoded_events",[])]
        # 다른 토큰의 전송을 참조 토큰의 수량으로 섞지 않는다.
        token=next((event["emitter_address"] for event in events if event["type"]=="mint"),None)
        events=[event for event in events if event["type"] not in {"transfer","mint","burn"} or event["emitter_address"]==token]
        case["reference_evidence"]={"verified_at":records.get("verified_at"),"receipt_count":len(receipts),"events":events,
            "notice":"직접 확인한 일부 참조 거래입니다. 사건 전체 그래프·훈련 데이터·탐지 정확도 검증을 뜻하지 않습니다." if receipts else "출처의 사건 설명만 참조하며 원본 거래 그래프는 확보하지 못했습니다."}
    return cases


def compare_patterns(events,pools,controllers,coverage,large_threshold=None):
    ordered=sorted(events,key=lambda e:(e["block_number"],e["transaction_index"],e["log_index"]))
    results=[]
    for case in references():
        matches=[]
        cursor=0
        actor=None
        for step in case["steps"]:
            found=None
            for index in range(cursor,len(ordered)):
                event=ordered[index]
                kind=event["type"]
                accepted=False
                if step["kind"]=="authority_change":accepted=kind in {"ownership_change","admin_change"} and event.get("previous") not in (None,"0x"+"0"*40) and event.get("previous")!=event.get("current")
                if step["kind"]=="mint":accepted=kind=="mint" and large_threshold is not None and int(event["raw_value"])>=large_threshold
                if step["kind"]=="mint_recipient_to_pool":
                    accepted=kind=="transfer" and actor is not None and event.get("from_address")==actor and event.get("to_address") in pools and int(event["raw_value"])>0
                if step["kind"]=="pool_to_controller":
                    accepted=kind=="transfer" and event.get("from_address") in pools and event.get("to_address") in controllers and large_threshold is not None and int(event["raw_value"])>=large_threshold
                if step["kind"]=="controller_to_other":
                    accepted=kind=="transfer" and actor is not None and event.get("from_address")==actor and event.get("to_address") not in pools|controllers and large_threshold is not None and int(event["raw_value"])>=large_threshold
                if accepted:
                    found={"step":step["label"],"event_id":event["event_id"],"transaction_hash":event["transaction_hash"],"block_number":event["block_number"],"explorer_url":event["explorer_url"]}
                    cursor=index+1
                    if step["kind"] in {"mint","pool_to_controller"}:actor=event["to_address"]
                    break
            if found:matches.append(found)
            else:break  # 순서가 확인되지 않은 뒤쪽 단계를 일치로 세지 않는다.
        total=len(case["steps"])
        status="순서 일치" if total and len(matches)==total else "일부 단계 관측" if matches else "일치 흐름 미관측" if coverage and coverage["complete"] else "판정 불가"
        if not pools or large_threshold is None or (case["id"]=="safemoon-verdict-2025" and not controllers):
            if status!="순서 일치":status="판정 불가"
        results.append({**case,"status":status,"matched_steps":matches,"matched_count":len(matches),"required_count":total,
                        "coverage_complete":bool(coverage and coverage["complete"]),
                        "limitations":["공통 이벤트 순서를 비교하는 규칙이며 학습 모델·수치 유사도·범죄 확률이 아닙니다.",
                                       "대량 단계는 운영 기본값 1% 발행량 기준입니다. 사례에서 학습한 임계값이 아닙니다.",
                                       "일반적인 토큰 운영·거래에서도 같은 흐름이 나타날 수 있습니다.",
                                       "현재 owner/admin만 관리 주소로 인식하며 과거·숨은 운영 주체는 추정하지 않습니다."]})
    return results
