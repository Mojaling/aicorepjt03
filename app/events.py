"""이벤트 발행과 로깅 구독자의 결합을 분리한다. 수집·저장에 LLM을 쓰지 않는다."""
from collections.abc import Callable
from datetime import datetime, timezone
from threading import Lock
from typing import Any


class EventBus:
    def __init__(self):
        self._subscribers: list[Callable] = []
        self._lock = Lock()
        self.failures = 0

    def subscribe(self, subscriber: Callable):
        with self._lock:
            self._subscribers.append(subscriber)

    def publish(self, run_id: str, session_id: str, kind: str, stage: str, payload: dict[str, Any]):
        event = {
            "run_id": run_id, "session_id": session_id,
            "kind": kind, "stage": stage,
            "timestamp": datetime.now(timezone.utc).isoformat(), "payload": payload,
        }
        for subscriber in list(self._subscribers):
            try:
                subscriber(event)
            except Exception:
                # 로깅 실패 때문에 메인 Agent를 중단하지 않는다.
                self.failures += 1


class LoggingAgent:
    """원본 실행 이벤트를 그대로 SQLite에 저장하는 비LLM 로깅 Agent."""
    def __init__(self, store, evaluator=None):
        self.store = store
        self.evaluator=evaluator

    def __call__(self, event: dict[str, Any]):
        self.store.append_event(event)

    def evaluate(self, run_id: str, *, diagnose=True):
        if self.evaluator is None:
            return {"status":"판정 불가","findings":[],"diagnosis":None,"llm_calls":0}
        return self.evaluator.evaluate(run_id,diagnose=diagnose)
