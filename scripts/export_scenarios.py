"""명세의 대표 시나리오를 모의 API로 재현해 제출용 실행 근거를 생성한다."""
import json
import sys
import tempfile
import time
from datetime import datetime,timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.domain import ChatRequest, Conditions
from app.runtime import Runtime
from tests.test_planner import TOKEN, POOL2, conditions, make_registry, pool


def main():
    cases = [
        ("normal", "한 번에 조건 충족", conditions(), "plan", False, 3, "completed", 0),
        ("replan", "허용 주기로 재계획", conditions(interval_minutes=5), "plan", False, 3, "completed", 1),
        ("limit", "재계획 상한 도달", conditions(interval_minutes=1, allowed_intervals=[2,3,4,5], max_liquidity_calls=1), "plan", False, 2, "unsatisfied", 2),
        ("provider_failure", "Tool 하나가 실패", conditions(), "plan", True, 3, "completed", 0),
        ("help", "Tool이 필요 없는 요청", None, "help", False, 3, "completed", 0),
        ("missing", "조건 부족 시 되묻기", Conditions(token_address=TOKEN), "plan", False, 3, "needs_input", 0),
        ("excluded_candidate", "자료가 없는 풀 제외 후 다른 풀 선택",conditions(),"plan",False,3,"completed",1),
    ]
    outputs = []
    destination = ROOT / "docs" / "validation"
    destination.mkdir(parents=True, exist_ok=True)
    for name, description, value, intent, fail, cap, status, replans in cases:
        with tempfile.TemporaryDirectory() as directory:
            registry, _, _ = make_registry(security_failure=fail)
            if name=='excluded_candidate':registry,_,_=make_registry(pools=[pool(volume=None),pool(POOL2)])
            runtime = Runtime(Settings(database_path=Path(directory)/"test.db", max_replans=cap), registry=registry)
            try:
                request = ChatRequest(mode="structured", intent=intent, message=description, conditions=value)
                payload = request.model_dump(mode="json")
                if value:
                    payload["conditions"] = value.model_dump(mode="json", exclude_unset=True)
                session_id = runtime.store.get_session()["id"]
                run_id = runtime.store.create_run(session_id, payload)
                started=time.perf_counter()
                runtime.agent.run(run_id, session_id, payload)
                duration_ms=round((time.perf_counter()-started)*1000,3)
                run = runtime.store.get_run(run_id)
                events = runtime.store.get_events(run_id)
                passed = run["status"] == status and run["result"]["replans"] == replans
                outputs.append({"scenario":name,"description":description,"data_mode":"mock APIs / no LLM",'checked_at':datetime.now(timezone.utc).isoformat(),'duration_ms':duration_ms,
                                'timing_scope':'실제 로컬 Agent·SQLite 처리 시간. 외부 API·LLM 네트워크 시간은 제외.',"expected":{"status":status,"replans":replans},
                                "actual":{"status":run["status"],"replans":run["result"].get("replans")},"passed":passed,"difference":None if passed else "기대 결과와 실제 결과가 다릅니다.","run":run,"events":events})
                if not passed:
                    raise AssertionError(name)
            finally:
                runtime.executor.shutdown(wait=True)
    (destination/"scenarios.json").write_text(json.dumps(outputs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"scenario_count":len(outputs),"passed":sum(case["passed"] for case in outputs),"external_calls":0}))


if __name__ == "__main__":
    main()
