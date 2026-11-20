"""Live, read-only evidence capture; writes no API keys and asserts real data, not labels."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.runtime import Runtime


if __name__=="__main__":
    runtime=Runtime(get_settings())
    detector=runtime.detector
    detector.store.control(True)
    progress=detector.store.progress
    detector.store.progress=lambda text:(progress(text),print(text,flush=True))
    try:
        detector.run_once()
        candidates=detector.candidates()
        print(json.dumps({"candidates":[{"id":a["id"],"symbol":a["symbol"],"chains":list(a["contracts"]),"status":a["status"],"events":a["event_count"]} for a in candidates],"control":detector.status()},ensure_ascii=False),flush=True)
        results=[]
        for candidate in candidates:
            value=detector.store.latest(candidate["id"])
            replays=[detector.backtest(candidate["id"],rule["id"]) for rule in detector.store.rules()]
            results.append({"asset":value["asset"],"as_of":value["as_of"],"spot":{k:v for k,v in value["spot"].items() if k!="candles"},"candle_count":len(value["spot"]["candles"]),
                            "oi_count":len(value["derivatives"].get("oi",[])),"funding_count":len(value["derivatives"].get("funding",[])),"analysis":value["analysis"],"onchain":value["onchain"],"source_errors":value["source_errors"],
                            "replay_summaries":[{"rule":r["rule"]["name"],"summary":r["summary"]} for r in replays]})
        destination=Path("docs/validation/detector-live.json")
        destination.write_text(json.dumps({"checked_at":time.time(),"status":detector.status(),"results":results},ensure_ascii=False,indent=2),encoding="utf-8")
        print("EVIDENCE",destination,"assets",len(results),flush=True)
    finally:
        detector.control(False);detector.stop();runtime.executor.shutdown(wait=False)
