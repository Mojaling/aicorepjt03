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
    )

