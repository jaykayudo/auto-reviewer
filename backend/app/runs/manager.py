"""In-memory registry of workflow runs and their event streams.

Each run is an asyncio task. Every event it emits is appended to the run's log
(so a client connecting late, or reconnecting with ``Last-Event-ID``, gets a full
replay) and pushed to live subscribers. Finished runs are kept for an hour.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.core.models import HistoryEntry
from app.core.store import NotFoundError
from app.core.utils import new_id, utc_now
from app.logging_setup import get_logger
from app.runs.events import Emitter, RunEvent

log = get_logger("runs")

RunKind = Literal["review", "issue"]
RunStatus = Literal["running", "completed", "failed", "cancelled"]
Work = Callable[[str, Emitter], Awaitable[HistoryEntry]]


class RunInfo(BaseModel):
    id: str
    kind: RunKind
    url: str
    account: str | None
    status: RunStatus
    created_at: datetime
    finished_at: datetime | None = None
    result_id: str | None = None
    error: str | None = None
    events: int = 0


@dataclass
class Run:
    id: str
    kind: RunKind
    url: str
    account: str | None
    created_at: datetime = field(default_factory=utc_now)
    status: RunStatus = "running"
    events: list[RunEvent] = field(default_factory=list)
    result_id: str | None = None
    error: str | None = None
    finished_at: datetime | None = None
    finished_mono: float | None = None
    task: asyncio.Task | None = None
    subscribers: set[asyncio.Queue[tuple[int, RunEvent] | None]] = field(default_factory=set)

    def info(self) -> RunInfo:
        return RunInfo(
            id=self.id,
            kind=self.kind,
            url=self.url,
            account=self.account,
            status=self.status,
            created_at=self.created_at,
            finished_at=self.finished_at,
            result_id=self.result_id,
            error=self.error,
            events=len(self.events),
        )


class RunManager:
    def __init__(self, retention_s: float = 3600, cancel_grace_s: float = 10) -> None:
        self.retention_s = retention_s
        self.cancel_grace_s = cancel_grace_s
        self._runs: dict[str, Run] = {}

    # ── lifecycle ──────────────────────────────────────────────────────────────

    def start(self, kind: RunKind, url: str, account: str | None, work: Work) -> Run:
        self._evict()
        run = Run(id=new_id("run"), kind=kind, url=url, account=account)

        async def sink(ev: RunEvent) -> None:
            index = len(run.events)
            run.events.append(ev)
            for q in run.subscribers:
                q.put_nowait((index, ev))

        async def body() -> None:
            started = time.monotonic()
            log.info("run=%s start kind=%s url=%s account=%s", run.id, kind, url, account)
            try:
                entry = await work(run.id, Emitter(run.id, sink))
                run.result_id = entry.id
                run.status = "completed"
            except asyncio.CancelledError:
                run.status = "cancelled"
            except Exception as e:  # the workflow already emitted run.failed
                run.status = "failed"
                run.error = str(e)
            finally:
                run.finished_at = utc_now()
                run.finished_mono = time.monotonic()
                log.log(
                    logging.WARNING if run.status == "failed" else logging.INFO,
                    "run=%s %s in %.1fs%s%s",
                    run.id,
                    run.status,
                    run.finished_mono - started,
                    f" result={run.result_id}" if run.result_id else "",
                    f" error={run.error!r}" if run.error else "",
                )
                for q in run.subscribers:
                    q.put_nowait(None)

        self._runs[run.id] = run
        run.task = asyncio.create_task(body(), name=f"run:{run.id}")
        return run

    def get(self, run_id: str) -> Run:
        run = self._runs.get(run_id)
        if run is None:
            raise NotFoundError(run_id)
        return run

    def list_runs(self, kind: RunKind | None = None, active_only: bool = False) -> list[Run]:
        self._evict()
        runs = [
            r
            for r in self._runs.values()
            if (kind is None or r.kind == kind) and (not active_only or r.status == "running")
        ]
        return sorted(runs, key=lambda r: r.created_at, reverse=True)

    async def cancel(self, run_id: str) -> Run:
        """Cancel a running run and wait (up to the manager's grace period) for it to stop."""
        run = self.get(run_id)
        if run.task and not run.task.done():
            run.task.cancel()
            await asyncio.wait({run.task}, timeout=self.cancel_grace_s)
        return run

    async def shutdown(self) -> None:
        tasks = [r.task for r in self._runs.values() if r.task and not r.task.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=10)

    def _evict(self) -> None:
        now = time.monotonic()
        for run_id, run in list(self._runs.items()):
            if run.finished_mono is not None and now - run.finished_mono > self.retention_s:
                del self._runs[run_id]

    # ── streaming ──────────────────────────────────────────────────────────────

    async def subscribe(self, run: Run, after: int = -1) -> AsyncIterator[tuple[int, RunEvent]]:
        """Yield ``(index, event)``: first the events after ``after`` already logged,
        then live ones until the run ends."""
        queue: asyncio.Queue[tuple[int, RunEvent] | None] = asyncio.Queue()
        # Register and snapshot with no await in between, so nothing is missed or
        # delivered twice.
        finished = run.finished_at is not None
        if not finished:
            run.subscribers.add(queue)
        backlog = list(enumerate(run.events))[after + 1 :]
        try:
            for item in backlog:
                yield item
            if finished:
                return
            while (item := await queue.get()) is not None:
                if item[0] > after:
                    yield item
        finally:
            run.subscribers.discard(queue)
