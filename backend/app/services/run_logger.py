"""Write every agent execution to the `agent_runs` table, plus any human-review requests."""
from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.shared.schemas import AgentExecutionResult
from backend.app.models import AgentRun, HumanReview, ProcurementRequestRow

MAX_LOGGED_OUTPUT_CHARS = 200_000  # keep log rows bounded


def make_run_logger(session_factory: Callable[[], Session]):
    def log(result: AgentExecutionResult, run_input: BaseModel | None) -> None:
        with session_factory() as db:
            request_id = result.request_id if result.request_id and db.get(ProcurementRequestRow, result.request_id) else None
            output = result.output.model_dump(mode="json") if result.output is not None else None
            if output is not None and len(str(output)) > MAX_LOGGED_OUTPUT_CHARS:
                output = {"truncated": True, "note": "output too large for the log; see result tables"}
            db.add(AgentRun(
                id=result.run_id, request_id=request_id, agent_name=result.agent_name, status=result.status,
                confidence=result.confidence, started_at=result.started_at, finished_at=result.finished_at,
                duration_ms=result.duration_ms,
                input=run_input.model_dump(mode="json") if run_input is not None else None,
                output=output, errors=[e.model_dump() for e in result.errors],
            ))
            for r in result.human_reviews:
                # Re-running an analysis raises the same issues again. If an identical issue is already
                # OPEN for this request, don't queue it twice (a decided issue can be raised again).
                already_open = db.scalar(select(HumanReview.id).where(
                    HumanReview.status == "open", HumanReview.reason == r.reason.value,
                    HumanReview.description == r.description,
                    HumanReview.request_id.is_(None) if request_id is None else HumanReview.request_id == request_id,
                ).limit(1))
                if already_open:
                    continue
                db.add(HumanReview(
                    id=r.id, request_id=request_id, entity_type=r.entity_type, entity_id=r.entity_id,
                    reason=r.reason.value, severity=r.severity.value, description=r.description,
                    details=r.details, status=r.status,
                ))
            db.commit()

    return log
