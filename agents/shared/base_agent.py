"""BaseAgent: the common skeleton every specialist agent inherits.

It gives every agent, for free:
* a uniform result envelope: AgentExecutionResult[Output]
* timing (started_at / finished_at / duration_ms)
* input validation errors -> status "failed" with code INVALID_INPUT
* unexpected exceptions -> status "failed" with code INTERNAL_ERROR (never a crash)
* collection of warnings, errors and human-review requests during the run
* an optional `run_logger` callback (the backend uses it to write `agent_runs`)
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError

from .schemas import AgentError, AgentExecutionResult, HumanReviewRequest, utcnow

In = TypeVar("In", bound=BaseModel)
Out = TypeVar("Out", bound=BaseModel)


class AgentFailure(Exception):
    """Raise inside an agent when it cannot produce any useful output."""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class RunContext:
    def __init__(self, request_id: str | None):
        self.request_id = request_id
        self.warnings: list[str] = []
        self.errors: list[AgentError] = []
        self.reviews: list[HumanReviewRequest] = []
        self.confidence: float = 0.0
        self.partial: bool = False  # set when output is usable but incomplete

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def error(self, code: str, message: str, retryable: bool = False) -> None:
        self.errors.append(AgentError(code=code, message=message, retryable=retryable))

    def review(self, **fields) -> None:
        fields.setdefault("request_id", self.request_id)
        self.reviews.append(HumanReviewRequest(**fields))


RunLogger = Callable[[AgentExecutionResult, BaseModel | None], None]


class BaseAgent(Generic[In, Out]):
    name: str = "base"
    input_model: type[In]

    def __init__(self, run_logger: RunLogger | None = None):
        self.run_logger = run_logger

    def execute(self, data: In, ctx: RunContext) -> Out:  # pragma: no cover - implemented by subclasses
        raise NotImplementedError

    def run(self, data: In | dict, *, request_id: str | None = None) -> AgentExecutionResult[Out]:
        started = utcnow()
        t0 = time.perf_counter()
        ctx = RunContext(request_id)
        output: Out | None = None
        parsed: In | None = None
        try:
            parsed = data if isinstance(data, self.input_model) else self.input_model.model_validate(data)
            ctx.request_id = ctx.request_id or getattr(getattr(parsed, "request", None), "id", None)
            output = self.execute(parsed, ctx)
        except ValidationError as exc:
            ctx.error("INVALID_INPUT", str(exc)[:1000])
        except AgentFailure as exc:
            ctx.error(exc.code, str(exc), exc.retryable)
        except Exception as exc:  # last line of defence: report, don't crash the orchestrator
            ctx.error("INTERNAL_ERROR", f"{type(exc).__name__}: {exc}"[:1000])

        if output is None:
            status = "failed"
            ctx.confidence = 0.0
        elif ctx.errors or ctx.partial:
            status = "partial"
        else:
            status = "success"

        result = AgentExecutionResult[Out](
            agent_name=self.name,
            request_id=ctx.request_id,
            status=status,
            output=output,
            confidence=round(ctx.confidence, 3),
            errors=ctx.errors,
            warnings=ctx.warnings,
            human_reviews=ctx.reviews,
            started_at=started,
            finished_at=utcnow(),
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
        if self.run_logger:
            try:
                self.run_logger(result, parsed)
            except Exception as exc:  # logging must never break the agent result
                result.warnings.append(f"run logging failed: {type(exc).__name__}")
        return result
