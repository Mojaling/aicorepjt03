"""투자 판단과 분리된 관찰 조건·저장 계획·대화 스키마."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.schemas import TokenAddress


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Criteria(StrictModel):
    top10_percent: Decimal | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    large_transfer_amount: Decimal | None = Field(default=None, ge=Decimal("1e-255"), le=Decimal("1e78"), allow_inf_nan=False)
    liquidity_drop_percent: Decimal | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)
    volume_drop_percent: Decimal | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)
    comparison_hours: int = Field(default=24, ge=1, le=168)


class Conditions(StrictModel):
    token_address: TokenAddress | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    allowed_intervals: list[int] = Field(default_factory=list, max_length=8)
    max_liquidity_calls: int | None = Field(default=None, ge=1, le=10000)
    preferred_pool: TokenAddress | None = None
    require_volume: bool = True
    criteria: Criteria = Field(default_factory=Criteria)
    check_calendar: bool = False
    saved_plan_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")

    @model_validator(mode="after")
    def check_intervals(self):
        if any(type(value) is not int or not 1 <= value <= 1440 for value in self.allowed_intervals):
            raise ValueError("허용 주기는 1~1440분이어야 합니다.")
        return self


class ChatRequest(StrictModel):
    message: str = Field(default="", max_length=4000)
    session_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    mode: Literal["agent", "structured"] = "agent"
    intent: Literal["plan", "inspect", "help", "knowledge", "calendar_list", "calendar_register"] = "plan"
    conditions: Conditions | None = None

    @model_validator(mode="after")
    def require_input(self):
        if not self.message.strip() and self.conditions is None:
            raise ValueError("메시지 또는 관찰 조건을 입력하세요.")
        return self


class IntentResult(StrictModel):
    intent: Literal["plan", "inspect", "help", "knowledge", "calendar_list", "calendar_register"]
    updates: Conditions
    reason: str = Field(max_length=300)


class PlanDraft(StrictModel):
    title: str = Field(default="토큰 관찰 계획", min_length=1, max_length=120)
    token_address: TokenAddress
    token_symbol: str | None = Field(default=None, max_length=50)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    interval_minutes: int = Field(ge=1, le=1440)
    max_liquidity_calls: int | None = Field(default=None, ge=1, le=10000)
    pool_address: TokenAddress
    pool_name: str = Field(max_length=160)
    criteria: Criteria = Field(default_factory=Criteria)
    require_volume: bool = True
    source_run_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_window(self):
        duration = (self.ends_at - self.starts_at).total_seconds()
        if duration <= 0 or duration > 7 * 86400:
            raise ValueError("관찰 기간은 0초 초과, 7일 이하여야 합니다.")
        if self.max_liquidity_calls is not None and self.sample_count > self.max_liquidity_calls:
            raise ValueError("계획의 유동성 조회 횟수가 상한을 초과합니다.")
        if self.sample_count > 1440:
            raise ValueError("한 계획의 점검은 최대 1440회입니다.")
        return self

    @property
    def sample_count(self) -> int:
        return int((self.ends_at - self.starts_at).total_seconds() // (60 * self.interval_minutes)) + 1


class PlanUpdate(PlanDraft):
    pass
