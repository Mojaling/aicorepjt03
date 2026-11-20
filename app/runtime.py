from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from app.agent.graph import ObservationAgent
from app.config import get_settings
from app.events import EventBus, LoggingAgent
from app.storage import Store
from app.tools.etherscan import EtherscanClient
from app.tools.market import MarketClient
from app.tools.registry import ToolRegistry
from app.agent.llm import LLMGateway
from app.agent.audit import ExecutionEvaluator
from app.tools.calendar import CalendarService, CalendarWindow, RegisterPlan
from app.tools.knowledge import KnowledgeService, SearchDocuments
from app.monitoring.service import MonitoringService
from app.detector.service import DetectorService


class SessionBusy(Exception):
    pass


class Runtime:
    def __init__(self, settings=None, *, store=None, registry=None, llm=None):
        settings = settings or get_settings()
        self.store = store or Store(settings.database_path)
        self.settings=settings
        gateway=llm or LLMGateway()
        self.bus = EventBus()
        self.logger = LoggingAgent(self.store,ExecutionEvaluator(self.store,gateway,settings.audit_replan_threshold))
        self.bus.subscribe(lambda event: self.logger(self.redact(event)))
        self.etherscan = EtherscanClient(settings)
        self.market = MarketClient(settings.timeout_seconds)
        self.registry = registry or ToolRegistry(self.etherscan, self.market)
        self.calendar=CalendarService(self.store,settings)
        self.knowledge=KnowledgeService(settings)
        if registry is None:
            self.registry.register_local("search_documents",SearchDocuments,self.knowledge.search,"프록시·민팅·전송 규격처럼 실시간 API로 답할 수 없는 개념이나 문서 근거가 필요할 때 사용한다. 현재 토큰 상태를 추정하지 않는다.","Chroma","knowledge")
            self.registry.register_local("get_calendar_events",CalendarWindow,self.calendar.get_events,"사용자가 지정한 관찰 기간과 겹치는 기존 일정을 확인하거나 일정 충돌을 판단할 때 사용한다.","Calendar","calendar")
            self.registry.register_local("register_calendar_plan",RegisterPlan,self.calendar.register_plan,"사용자가 저장된 계획을 캘린더에 등록하라고 명시한 경우에만 사용한다. 입력은 계획 식별자뿐이며 제목·시각은 저장소에서 읽는다.","Calendar","calendar")
        self.agent = ObservationAgent(self.store, self.bus, self.registry, gateway, settings.max_replans,settings=settings,logger=self.logger)
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="observation")
        self._busy = set()
        self._lock = Lock()
        self.monitoring=MonitoringService(self)
        self.detector=DetectorService(self)

    @staticmethod
    def redact(value):
        settings = get_settings()
        secrets = [secret for secret in (
            settings.api_key.get_secret_value(),settings.llm_api_key.get_secret_value(),
            settings.coingecko_demo_key.get_secret_value(),settings.graph_api_key.get_secret_value(),
        ) if secret]
        def clean(item):
            if isinstance(item, dict):
                return {key: "[REDACTED]" if key.lower() in {"api_key", "apikey", "authorization", "llm_api_key", "coingecko_demo_api_key", "graph_api_key", "x-cg-demo-api-key"} else clean(val) for key, val in item.items()}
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
