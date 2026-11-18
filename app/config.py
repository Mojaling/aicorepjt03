import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseModel):
    api_key: SecretStr = SecretStr("")
    timeout_seconds: float = Field(default=10, gt=0, le=30)
    page_size: int = Field(default=1000, ge=1, le=1000)
    max_pages: int = Field(default=5, ge=1, le=10)
    request_interval_seconds: float = Field(default=1, ge=0, le=10)


@lru_cache
def get_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return Settings(
        api_key=os.getenv("ETHERSCAN_API_KEY", "").strip(),
        timeout_seconds=os.getenv("BSCSCAN_TIMEOUT_SECONDS", "10"),
        page_size=os.getenv("BSCSCAN_PAGE_SIZE", "1000"),
        max_pages=os.getenv("BSCSCAN_MAX_PAGES", "5"),
        request_interval_seconds=os.getenv("BSCSCAN_REQUEST_INTERVAL_SECONDS", "1"),
    )

