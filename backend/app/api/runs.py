"""Runs: list, inspect, cancel, and stream events over SSE."""

from fastapi import APIRouter, Depends, Header, Request
from sse_starlette import EventSourceResponse

from app.api.deps import get_runs
from app.runs.manager import RunInfo, RunKind, RunManager

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("")
def list_runs(
    kind: RunKind | None = None, active: bool = False, runs: RunManager = Depends(get_runs)
) -> list[RunInfo]:
    return [r.info() for r in runs.list_runs(kind, active_only=active)]


@router.get("/{run_id}")
def get_run(run_id: str, runs: RunManager = Depends(get_runs)) -> RunInfo:
    return runs.get(run_id).info()


@router.post("/{run_id}/cancel")
async def cancel_run(run_id: str, runs: RunManager = Depends(get_runs)) -> RunInfo:
    return (await runs.cancel(run_id)).info()


@router.get("/{run_id}/events")
async def stream_events(
    run_id: str,
    request: Request,
    after: int = -1,
    last_event_id: str | None = Header(None),
    runs: RunManager = Depends(get_runs),
) -> EventSourceResponse:
    """Server-Sent Events. Each event's ``event`` is its type, ``id`` its index in the
    run's log, ``data`` the JSON RunEvent. Reconnects resume after ``Last-Event-ID``
    (or ``?after=N``); the stream ends when the run finishes."""
    run = runs.get(run_id)
    if last_event_id and last_event_id.isdigit():
        after = max(after, int(last_event_id))

    async def events():
        async for index, ev in runs.subscribe(run, after):
            if await request.is_disconnected():
                break
            yield {"event": ev.type, "id": str(index), "data": ev.model_dump_json()}

    return EventSourceResponse(events(), ping=15)
