"""The envelope every agent returns: AgentExecutionResult[OutputType].

Wrapping outputs the same way lets the orchestrator handle success, partial
success and failure uniformly, and log every run to the `agent_runs` table.
"""
from __future__ import annotations

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import Field, model_validator

from .common import Confidence, StrictModel, new_id, utcnow
from .results import HumanReviewRequest

T = TypeVar("T")


class AgentError(StrictModel):
    code: str  # machine-readable, e.g. "SOURCE_TIMEOUT"
    message: str
    retryable: bool = False


class AgentExecutionResult(StrictModel, Generic[T]):
    run_id: str = Field(default_factory=lambda: new_id("run"))
    agent_name: str
    request_id: str | None = None
    status: Literal["success", "partial", "failed"]
    output: T | None = None
    confidence: Confidence = 0.0
    errors: list[AgentError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    human_reviews: list[HumanReviewRequest] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _status_consistent(self):
        if self.status == "failed" and not self.errors:
            raise ValueError("a failed run must report at least one error")
        if self.status == "success" and self.output is None:
            raise ValueError("a successful run must have output")
        return self
