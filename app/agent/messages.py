"""Planner와 Worker가 주고받는 공개 업무 메시지. 내부 추론은 저장하지 않는다."""
from typing import Any, Literal

from pydantic import Field

from app.domain import StrictModel


class Task(StrictModel):
    id: str
    tool: str
    arguments: dict[str, Any]
    fixed_arguments: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)


class TaskList(StrictModel):
    revision: int = Field(ge=0)
    tasks: list[Task]


class WorkerDecision(StrictModel):
    action: Literal["retry", "skip", "replan"]
    arguments: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=1,max_length=300)


class WorkResult(StrictModel):
    task_id: str
    tool: str
    response: dict
    arguments: dict
    attempts: int = Field(ge=0)
    llm_calls: int = Field(default=0,ge=0)
    request_replan: bool = False
    reason: str = ""


class Diagnosis(StrictModel):
    agent: Literal["Planner", "Worker", "LoggingAgent", "unknown"]
    cause: str = Field(max_length=350)
    correction: str = Field(max_length=350)


class KnowledgeAnswer(StrictModel):
    answer: str = Field(min_length=1,max_length=2000)
    citation_ids: list[str] = Field(min_length=1,max_length=5)
