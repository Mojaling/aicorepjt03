"""현재 로컬 서버의 실제 관측 상태를 키 없이 요약 보존한다. 과거 시각을 생성하지 않는다."""
import json
from datetime import datetime, timezone
from pathlib import Path

import requests


def main():
    base="http://127.0.0.1:8000"
    response=requests.get(base+"/api/monitors",timeout=15)
    response.raise_for_status()
    value=response.json()["data"]
    observations=[]
    for monitor in value["monitors"]:
        detail=requests.get(base+"/api/monitors/"+monitor["id"],timeout=15).json()["data"]
        monitor=detail
        sample=monitor.get("latest") or {}
        observations.append({"token_address":monitor["token_address"],"enabled":monitor["enabled"],"collecting":monitor["collecting"],
            "last_error":monitor["last_error"],"sample_count":monitor["state"].get("sample_count",0),"as_of":sample.get("as_of"),
            "status":sample.get("report",{}).get("status"),"coverage":sample.get("coverage"),
            "metrics":sample.get("report",{}).get("rationale",[]),
            "patterns":[{"id":p["id"],"status":p["status"],"matched_count":p["matched_count"],"receipt_count":p["reference_evidence"]["receipt_count"]} for p in sample.get("patterns",[])],
            "history_timestamps":[row["as_of"] for row in detail["history"]]})
    result={"checked_at":datetime.now(timezone.utc).isoformat(),"collector_running":value["collector_running"],
            "interval_seconds":value["interval_seconds"],"discovery":value["discovery"],"observations":observations,
            "notice":"실제 조회 시점의 관측 기록이다. 첫날 비교 이력·범위 미완료를 성공이나 정상으로 바꾸지 않는다. 외부 제공자는 이후 변경될 수 있다."}
    path=Path(__file__).resolve().parents[1]/"docs"/"validation"/"monitoring-live.json"
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"saved":str(path),"samples":[o["sample_count"] for o in observations],"coverage":[(o["coverage"] or {}).get("queried_block_percent") for o in observations]}))


if __name__=="__main__":main()
