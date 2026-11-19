"""실제 API/LLM 검증. --agent는 과제용 모델 요청 2회를 발생시킨다."""
import argparse
import json
import time
from pathlib import Path

import requests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--agent", action="store_true")
    args = parser.parse_args()
    token = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
    base = args.base_url.rstrip("/")
    health = requests.get(base + "/health", timeout=10).json()["data"]
    if args.agent:
        payload = {"mode": "agent", "message": f"이더리움 토큰 {token}를 내일 14시부터 16시까지 관찰하는 계획을 만들어줘. 5분 간격을 선호하지만 유동성 조회는 최대 20회로 제한하고, 부족하면 10분 간격도 허용할게."}
    else:
        payload = {"mode":"structured","intent":"inspect","conditions":{"token_address":token}}
    response = requests.post(base + "/api/chat", json=payload, timeout=10)
    response.raise_for_status()
    run_id = response.json()["data"]["run_id"]
    print(json.dumps({"submitted":True,"run_id":run_id,"mode":payload["mode"]}), flush=True)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        data = requests.get(base + "/api/runs/" + run_id, timeout=10).json()["data"]
        if data["run"]["status"] not in {"pending","running"}:
            break
        time.sleep(0.8)
    else:
        raise RuntimeError("Live run did not finish within 180 seconds")
    result = data["run"].get("result") or {}
    summary = {"health":{"network":health["network"],"llm_configured":health["llm_configured"]},
               "run_id":run_id,"status":data["run"]["status"],"replans":result.get("replans"),
               "llm_calls":result.get("llm_calls"),"event_count":len(data["events"]),
               "tools":result.get("tools"),"tool_failures":result.get("tool_failures"),
               "sample_count":(result.get("plan_draft") or {}).get("sample_count"),
               "token_status":(result.get("report") or {}).get("status")}
    destination = Path(__file__).resolve().parent.parent / "docs" / "validation"
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "live-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (destination / "live-run.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=True), flush=True)
    assert data["run"]["status"] == "completed", result.get("error", {}).get("code", "Run did not complete")
    if args.agent:
        assert result["llm_calls"] == 2
        assert result["replans"] == 1
        assert result["plan_draft"]["sample_count"] == 13


if __name__ == "__main__":
    main()
