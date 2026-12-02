"""Run events: the stream a workflow emits while it works (sent to the UI as SSE)."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.utils import utc_now

EventType = Literal[
    "run.started",
    "step.started",
    "step.completed",
    "step.failed",
    "precheck",
    "agent.message",
    "agent.thought",
    "agent.plan",
    "notice",
    "tool.call",
    "tool.result",
    "run.completed",
    "run.failed",
    "run.cancelled",
]


class RunEvent(BaseModel):
    type: EventType
    run_id: str
    ts: datetime = Field(default_factory=utc_now)
    data: dict[str, Any] = Field(default_factory=dict)


EventSink = Callable[[RunEvent], Awaitable[None]]


class Emitter:
    """Binds a run id to an event sink: ``await emit("step.started", step="diff")``."""

    def __init__(self, run_id: str, sink: EventSink) -> None:
        self.run_id = run_id
        self._sink = sink

    async def __call__(self, type: EventType, **data: Any) -> None:
        await self._sink(RunEvent(type=type, run_id=self.run_id, data=data))


async def discard(_: RunEvent) -> None:
    """Sink that drops events."""
