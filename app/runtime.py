from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from app.agent.graph import ObservationAgent
from app.config import get_settings
from app.events import EventBus, LoggingAgent
from app.storage import Store
from app.tools.etherscan import EtherscanClient
from app.tools.market import MarketClient
from app.tools.registry import ToolRegistry


class SessionBusy(Exception):
    pass


class Runtime:
    def __init__(self, settings=None, *, store=None, registry=None, llm=None):
        settings = settings or get_settings()
        self.store = store or Store(settings.database_path)
        self.bus = EventBus()
        self.logger = LoggingAgent(self.store)
        self.bus.subscribe(lambda event: self.logger(self.redact(event)))
        self.etherscan = EtherscanClient(settings)
        self.market = MarketClient(settings.timeout_seconds)
        self.registry = registry or ToolRegistry(self.etherscan, self.market)
        self.agent = ObservationAgent(self.store, self.bus, self.registry, llm, settings.max_replans)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="observation")
        self._busy = set()
        self._lock = Lock()

    @staticmethod
    def redact(value):
        settings = get_settings()
        secrets = [secret for secret in (settings.api_key.get_secret_value(), settings.llm_api_key.get_secret_value()) if secret]
        def clean(item):
            if isinstance(item, dict):
                return {key: "[REDACTED]" if key.lower() in {"api_key", "apikey", "authorization", "llm_api_key"} else clean(val) for key, val in item.items()}
            if isinstance(item, list):
                return [clean(val) for val in item]
            if isinstance(item, str):
                for secret in secrets:
                    item = item.replace(secret, "[REDACTED]")
            return item
        return clean(value)

    def submit(self, request):
        session = self.store.get_session(request.session_id)
        session_id = session["id"]
        with self._lock:
            if session_id in self._busy:
                raise SessionBusy()
            self._busy.add(session_id)
        try:
            payload = request.model_dump(mode="json")
            if request.conditions is not None:
                payload["conditions"] = request.conditions.model_dump(mode="json", exclude_unset=True)
            payload = self.redact(payload)
            run_id = self.store.create_run(session_id, payload)
            def work():
                try:
                    self.agent.run(run_id, session_id, payload)
                finally:
                    with self._lock:
                        self._busy.discard(session_id)
            self.executor.submit(work)
        except Exception:
            with self._lock:
                self._busy.discard(session_id)
            raise
        return {"run_id": run_id, "session_id": session_id, "status": "pending"}
