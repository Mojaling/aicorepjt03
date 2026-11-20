import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseModel):
    api_key: SecretStr = SecretStr("")
    timeout_seconds: float = Field(default=10, gt=0, le=30)
    page_size: int = Field(default=1000, ge=1, le=1000)
    max_pages: int = Field(default=5, ge=1, le=10)
    request_interval_seconds: float = Field(default=1, ge=0, le=10)
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    llm_timeout_seconds: float = Field(default=30, gt=0, le=90)
    max_replans: int = Field(default=3, ge=0, le=5)
    database_path: Path = PROJECT_ROOT / "data" / "tokenwatch.db"
    agent_architecture: str = Field(default="planner_worker", pattern="^(baseline|planner_worker)$")
    worker_llm_enabled: bool = True
    worker_max_retries: int = Field(default=2, ge=0, le=3)
    audit_replan_threshold: int = Field(default=3, ge=1, le=5)
    rag_index_path: Path = PROJECT_ROOT / "data" / "rag_index"
    rag_collection: str = "chainnote_knowledge"
    rag_embedding_model: str = ""
    calendar_backend: str = Field(default="local", pattern="^(local|google)$")
    google_credentials_path: Path = PROJECT_ROOT / "data" / "google-client.json"
    google_token_path: Path = PROJECT_ROOT / "data" / "google-token.json"
    google_calendar_id: str = "primary"
    ethereum_rpc_url: str = "https://ethereum-rpc.publicnode.com"
    monitor_interval_seconds: int = Field(default=900,ge=60,le=86400)
    monitor_max_tokens: int = Field(default=5,ge=1,le=20)
    monitor_rpc_daily_budget: int = Field(default=10000,ge=50,le=50000)
    monitor_log_calls_per_cycle: int = Field(default=16,ge=1,le=40)
    monitor_confirmations: int = Field(default=12,ge=2,le=128)
    bsc_rpc_url: str = "https://bsc-rpc.publicnode.com"
    detector_interval_seconds: int = Field(default=180,ge=60,le=3600)
    detector_max_assets: int = Field(default=6,ge=1,le=20)
    detector_market_pages: int = Field(default=12,ge=1,le=20)
    detector_discovery_hours: int = Field(default=6,ge=1,le=24)
    detector_cg_monthly_budget: int = Field(default=8000,ge=20,le=100000)
    coingecko_demo_key: SecretStr = SecretStr("")
    graph_api_key: SecretStr = SecretStr("")
    graph_v4_subgraph_id: str = "8B2wKxnkciCTc5HSgsAojF6vhKn6wxQ1nVecYzMge1hA"
    graph_bsc_v4_subgraph_id: str = ""
    pattern_universe_size:int=Field(default=30,ge=6,le=50)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key.get_secret_value() and self.llm_model)


def get_settings() -> Settings:
    # .env 변경을 읽되 기존 프로세스의 환경변수가 우선한다. 키를 전역 환경에 복사하지 않는다.
    values = {**dotenv_values(PROJECT_ROOT / ".env"), **os.environ}
    return Settings(
        api_key=(values.get("ETHERSCAN_API_KEY") or "").strip(),
        timeout_seconds=values.get("ETHERSCAN_TIMEOUT_SECONDS") or values.get("BSCSCAN_TIMEOUT_SECONDS") or "10",
        page_size=values.get("ETHERSCAN_PAGE_SIZE") or values.get("BSCSCAN_PAGE_SIZE") or "1000",
        max_pages=values.get("ETHERSCAN_MAX_PAGES") or values.get("BSCSCAN_MAX_PAGES") or "5",
        request_interval_seconds=values.get("ETHERSCAN_REQUEST_INTERVAL_SECONDS") or values.get("BSCSCAN_REQUEST_INTERVAL_SECONDS") or "1",
        llm_base_url=(values.get("LLM_BASE_URL") or "").strip(),
        llm_api_key=(values.get("LLM_API_KEY") or "").strip(),
        llm_model=(values.get("LLM_MODEL") or "").strip(),
        llm_timeout_seconds=values.get("LLM_TIMEOUT_SECONDS") or "30",
        max_replans=values.get("MAX_REPLANS") or "3",
        agent_architecture=values.get("AGENT_ARCHITECTURE") or "planner_worker",
        worker_llm_enabled=str(values.get("WORKER_LLM_ENABLED") or "true").lower() == "true",
        worker_max_retries=values.get("WORKER_MAX_RETRIES") or "2",
        audit_replan_threshold=values.get("AUDIT_REPLAN_THRESHOLD") or "3",
        rag_index_path=values.get("RAG_INDEX_PATH") or PROJECT_ROOT / "data" / "rag_index",
        rag_collection=values.get("RAG_COLLECTION") or "chainnote_knowledge",
        rag_embedding_model=values.get("RAG_EMBEDDING_MODEL") or "",
        calendar_backend=values.get("CALENDAR_BACKEND") or "local",
        google_credentials_path=values.get("GOOGLE_CREDENTIALS_PATH") or PROJECT_ROOT / "data" / "google-client.json",
        google_token_path=values.get("GOOGLE_TOKEN_PATH") or PROJECT_ROOT / "data" / "google-token.json",
        google_calendar_id=values.get("GOOGLE_CALENDAR_ID") or "primary",
        ethereum_rpc_url=values.get("ETHEREUM_RPC_URL") or "https://ethereum-rpc.publicnode.com",
        monitor_interval_seconds=values.get("MONITOR_INTERVAL_SECONDS") or "900",
        monitor_max_tokens=values.get("MONITOR_MAX_TOKENS") or "5",
        monitor_rpc_daily_budget=values.get("MONITOR_RPC_DAILY_BUDGET") or "10000",
        monitor_log_calls_per_cycle=values.get("MONITOR_LOG_CALLS_PER_CYCLE") or "16",
        monitor_confirmations=values.get("MONITOR_CONFIRMATIONS") or "12",
        bsc_rpc_url=values.get("BSC_RPC_URL") or "https://bsc-rpc.publicnode.com",
        detector_interval_seconds=values.get("DETECTOR_INTERVAL_SECONDS") or "180",
        detector_max_assets=values.get("DETECTOR_MAX_ASSETS") or "6",
        detector_market_pages=values.get("DETECTOR_MARKET_PAGES") or "12",
        detector_discovery_hours=values.get("DETECTOR_DISCOVERY_HOURS") or "6",
        detector_cg_monthly_budget=values.get("DETECTOR_CG_MONTHLY_BUDGET") or "8000",
        coingecko_demo_key=values.get("COINGECKO_DEMO_API_KEY") or "",
        graph_api_key=values.get("GRAPH_API_KEY") or "",
        graph_v4_subgraph_id=values.get("GRAPH_V4_SUBGRAPH_ID") or "8B2wKxnkciCTc5HSgsAojF6vhKn6wxQ1nVecYzMge1hA",
        graph_bsc_v4_subgraph_id=values.get("GRAPH_BSC_V4_SUBGRAPH_ID") or "",
        pattern_universe_size=values.get('PATTERN_UNIVERSE_SIZE') or '30',
    )

