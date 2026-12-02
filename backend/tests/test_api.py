import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents.pydantic_runner import PydanticAIRunner
from app.api.deps import get_runner_factory, get_workspace
from app.core.workspace import Workspace
from app.main import create_app
from app.runs.events import RunEvent
from app.runs.manager import RunManager
from tests.conftest import ISSUE_URL, PR_URL
from tests.test_workflows import REVIEW, scripted

REVIEW_TWO = {
    **REVIEW,
    "files": [
        {
            "path": "src/util.py",
            "summary": "New helper.",
            "comments": [
                {"line": 1, "severity": "nit", "body": "add a docstring"},
                {"line": 2, "severity": "bug", "body": "magic number"},
            ],
        }
    ],
}
ISSUE_SUBMIT = {"issue_url": ISSUE_URL, "body": "I'd like to fix this. Could I be assigned?"}


def make_client(ws: Workspace, model: FunctionModel | None) -> tuple[httpx.AsyncClient, Any]:
    app = create_app()
    app.dependency_overrides[get_workspace] = lambda: ws
    if model is not None:
        app.dependency_overrides[get_runner_factory] = lambda: (
            lambda w: PydanticAIRunner(w, model, "api:test:scripted")
        )
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test"), app


async def wait_run(client: httpx.AsyncClient, run_id: str, limit_s: float = 30) -> dict:
    for _ in range(int(limit_s / 0.05)):
        info = (await client.get(f"/api/runs/{run_id}")).json()
        if info["status"] != "running":
            return info
        await asyncio.sleep(0.05)
    raise AssertionError("run did not finish")


def parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if line.startswith(":"):
                continue
            key, _, value = line.partition(": ")
            fields[key] = value
        if "data" in fields:
            events.append(
                {
                    "event": fields.get("event"),
                    "id": int(fields["id"]),
                    **json.loads(fields["data"]),
                }
            )
    return events


@pytest.fixture
def review_model() -> FunctionModel:
    return scripted([("tool", ("submit_review", REVIEW_TWO)), ("text", "done")])


# ── accounts & settings ────────────────────────────────────────────────────────


async def test_accounts_crud(ws: Workspace, gh: respx.Router) -> None:
    client, _ = make_client(ws, None)
    async with client:
        res = await client.post("/api/accounts", json={"username": "bob"})
        assert res.status_code == 201
        body = res.json()
        assert body["token_found"] and body["verified_login"] == "bob" and body["active"]
        assert "ghp_bob" not in res.text

        assert (await client.post("/api/accounts", json={"username": "Bob"})).status_code == 400
        assert (
            await client.post("/api/accounts", json={"username": "bad_name"})
        ).status_code == 400
        await client.post("/api/accounts", json={"username": "carol"})

        listed = (await client.get("/api/accounts")).json()
        assert [(a["username"], a["active"], a["token_found"]) for a in listed] == [
            ("bob", True, True),
            ("carol", False, False),
        ]
        assert listed[1]["expected_env_key"] == "carol_API_KEY"

        assert (await client.put("/api/accounts/active", json={"username": "carol"})).json()[
            "active"
        ]
        assert (await client.delete("/api/accounts/carol")).status_code == 204
        assert ws.store.read().active_account == "bob"
        assert (await client.delete("/api/accounts/ghost")).status_code == 404


async def test_settings_and_health(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.agents.registry._provider_key", lambda p: "k" if p == "openai" else None
    )
    client, _ = make_client(ws, None)
    async with client:
        assert (await client.get("/api/settings")).json()["agent_mode"] == "acp"
        res = await client.put(
            "/api/settings", json={"agent_mode": "api", "api_provider": "openai"}
        )
        assert res.json()["agent_mode"] == "api" and res.json()["acp_agent"] == "claude-code"
        assert (await client.put("/api/settings", json={"agent_mode": "nope"})).status_code == 422

        health = (await client.get("/api/settings/health")).json()
        assert health["mode"] == "api" and health["ready"] is True
        assert health["api"] == {
            "provider": "openai",
            "model": "claude-sonnet-5-5",
            "env_key": "OPENAI_API_KEY",
            "key_found": True,
        }
        assert health["acp"]["command"][:2] == ["npx", "-y"]


# ── reviews ────────────────────────────────────────────────────────────────────


async def test_review_lifecycle(ws: Workspace, gh: respx.Router, review_model) -> None:
    client, _ = make_client(ws, review_model)
    async with client:
        await client.post("/api/accounts", json={"username": "bob"})
        res = await client.post(
            "/api/reviews", json={"url": PR_URL + "/files", "instructions": "be brief"}
        )
        assert res.status_code == 202
        run_id = res.json()["run_id"]
        info = await wait_run(client, run_id)
        assert info["status"] == "completed", info
        review_id = info["result_id"]

        events = parse_sse((await client.get(f"/api/runs/{run_id}/events")).text)
        assert events[0]["event"] == "run.started" and events[-1]["event"] == "run.completed"
        assert [e["id"] for e in events] == list(range(len(events)))

        # resume after an event id: only later events
        later = parse_sse(
            (await client.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": "3"})).text
        )
        assert [e["id"] for e in later] == list(range(4, len(events)))

        history = (await client.get("/api/reviews")).json()
        assert [h["id"] for h in history] == [review_id]
        assert (await client.get("/api/reviews", params={"status": "published"})).json() == []

        detail = (await client.get(f"/api/reviews/{review_id}")).json()
        doc = detail["document"]
        assert doc["instructions"] == "be brief" and doc["account"] == "bob"
        c1, c2 = doc["files"][0]["comments"]

        snips = (await client.get(f"/api/reviews/{review_id}/snippets")).json()
        assert snips["available"] is True
        assert [(ln["kind"], ln["new"], ln["text"]) for ln in snips["snippets"][c2["id"]]] == [
            ("+", 1, "def helper():"),
            ("+", 2, "    return 42"),
        ]

        patch = {
            "general_summary": "Edited summary.",
            "suggested_event": "REQUEST_CHANGES",
            "files": [
                {
                    "path": "src/util.py",
                    "summary": "Edited file note.",
                    "comments": [
                        {"id": c1["id"], "included": False},
                        {"id": c2["id"], "body": "Use a named constant."},
                    ],
                }
            ],
        }
        edited = (await client.put(f"/api/reviews/{review_id}", json=patch)).json()["document"]
        assert edited["general"]["summary"] == "Edited summary."
        assert edited["files"][0]["comments"][0]["included"] is False
        bad = {"files": [{"path": "src/util.py", "comments": [{"id": "nope", "body": "x"}]}]}
        assert (await client.put(f"/api/reviews/{review_id}", json=bad)).status_code == 422
        bad_path = {"files": [{"path": "nope.py"}]}
        assert (await client.put(f"/api/reviews/{review_id}", json=bad_path)).status_code == 422

        res = await client.post(f"/api/reviews/{review_id}/publish", json={})
        assert res.status_code == 200, res.text
        out = res.json()
        assert out["event"] == "REQUEST_CHANGES" and out["inline_comments"] == 1
        sent = json.loads(gh["review"].calls.last.request.content)
        assert sent["body"].startswith("Edited summary.")
        assert sent["comments"] == [
            {
                "path": "src/util.py",
                "line": 2,
                "side": "RIGHT",
                "body": "**[bug]** Use a named constant.",
            }
        ]

        # locked after publishing
        assert (await client.post(f"/api/reviews/{review_id}/publish", json={})).status_code == 409
        assert (await client.put(f"/api/reviews/{review_id}", json=patch)).status_code == 409
        assert gh["review"].call_count == 1

        # regenerate → a new run and a new draft
        res = await client.post(
            f"/api/reviews/{review_id}/regenerate", json={"url": "", "instructions": "again"}
        )
        info2 = await wait_run(client, res.json()["run_id"])
        assert info2["status"] == "completed" and info2["result_id"] != review_id
        assert len((await client.get("/api/reviews")).json()) == 2


async def test_review_errors(ws: Workspace, gh: respx.Router, review_model) -> None:
    client, _ = make_client(ws, review_model)
    async with client:
        res = await client.post("/api/reviews", json={"url": ISSUE_URL})
        assert res.status_code == 422 and "pull request" in res.json()["detail"]
        assert (await client.get("/api/reviews/r_missing")).status_code == 404
        assert (await client.get("/api/runs/run_missing")).status_code == 404


async def test_failed_run_reports_error(ws: Workspace, gh: respx.Router) -> None:
    client, _ = make_client(ws, scripted([("text", "I won't submit.")]))
    async with client:
        run_id = (await client.post("/api/reviews", json={"url": PR_URL})).json()["run_id"]
        info = await wait_run(client, run_id)
        assert info["status"] == "failed" and "without submitting" in info["error"]
        events = parse_sse((await client.get(f"/api/runs/{run_id}/events")).text)
        assert events[-1]["event"] == "run.failed"


async def test_cancel_run(ws: Workspace, gh: respx.Router) -> None:
    async def slow(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        await asyncio.sleep(60)
        yield "never"

    client, _ = make_client(ws, FunctionModel(stream_function=slow))
    async with client:
        run_id = (await client.post("/api/reviews", json={"url": PR_URL})).json()["run_id"]
        for _ in range(200):  # wait until the agent step is running
            events = (
                parse_sse((await client.get(f"/api/runs/{run_id}/events?after=-1")).text)
                if False
                else []
            )
            info = (await client.get(f"/api/runs/{run_id}")).json()
            if info["events"] >= 10:
                break
            await asyncio.sleep(0.05)
        info = (await client.post(f"/api/runs/{run_id}/cancel")).json()
        assert info["status"] == "cancelled"
        events = parse_sse((await client.get(f"/api/runs/{run_id}/events")).text)
        assert events[-1]["event"] == "run.cancelled"
        assert ws.store.read().reviews == []
        active = (await client.get("/api/runs", params={"active": True})).json()
        assert active == []


# ── issues ─────────────────────────────────────────────────────────────────────


async def test_issue_lifecycle(ws: Workspace, gh: respx.Router) -> None:
    model = scripted([("tool", ("submit_issue_comment", ISSUE_SUBMIT)), ("text", "done")])
    client, _ = make_client(ws, model)
    async with client:
        await client.post("/api/accounts", json={"username": "bob"})
        run_id = (await client.post("/api/issues", json={"url": ISSUE_URL})).json()["run_id"]
        info = await wait_run(client, run_id)
        assert info["status"] == "completed", info
        comment_id = info["result_id"]

        events = parse_sse((await client.get(f"/api/runs/{run_id}/events")).text)
        assert any(e["event"] == "precheck" for e in events)

        detail = (await client.get(f"/api/issues/{comment_id}")).json()
        assert detail["document"]["issue_title"] == "Greeting is rude"
        edited = await client.put(
            f"/api/issues/{comment_id}", json={"body": "Edited. Can I take it?"}
        )
        assert edited.json()["document"]["body"] == "Edited. Can I take it?"

        out = (await client.post(f"/api/issues/{comment_id}/publish")).json()
        assert out["url"].endswith("#c77")
        assert json.loads(gh["comment"].calls.last.request.content) == {
            "body": "Edited. Can I take it?"
        }
        assert (await client.post(f"/api/issues/{comment_id}/publish")).status_code == 409
        assert (await client.get("/api/issues", params={"status": "published"})).json()[0][
            "id"
        ] == comment_id
        projects = (await client.get("/api/projects")).json()
        assert [(p["slug"], p["repo"], p["cloned"]) for p in projects] == [
            ("acme_widgets", "widgets", True)
        ]
        assert projects[0]["size_bytes"] > 0 and projects[0]["busy"] is False


# ── run manager streaming ──────────────────────────────────────────────────────


async def test_run_manager_live_subscription() -> None:
    from app.core.models import ReviewEntry

    runs = RunManager()
    gate = asyncio.Event()

    async def work(run_id, emit):
        await emit("step.started", step="a")
        await gate.wait()
        await emit("step.completed", step="a")
        return ReviewEntry(id="r_1", project="p", file="f", pr_number=1, pr_url="u")

    run = runs.start("review", "u", None, work)
    await asyncio.sleep(0.01)
    seen: list[tuple[int, RunEvent]] = []

    async def consume():
        async for item in runs.subscribe(run):
            seen.append(item)

    consumer = asyncio.create_task(consume())
    await asyncio.sleep(0.01)
    gate.set()
    await asyncio.wait_for(consumer, 5)
    assert [(i, e.type) for i, e in seen] == [(0, "step.started"), (1, "step.completed")]
    assert run.status == "completed" and run.result_id == "r_1"
    assert not run.subscribers


async def test_project_maintenance(ws: Workspace, gh: respx.Router, review_model) -> None:
    from app.workflows.common import repo_lock

    client, _ = make_client(ws, review_model)
    async with client:
        run_id = (await client.post("/api/reviews", json={"url": PR_URL})).json()["run_id"]
        await wait_run(client, run_id)
        [p] = (await client.get("/api/projects")).json()
        assert p["slug"] == "acme_widgets" and p["cloned"]

        gc = (await client.post("/api/projects/acme_widgets/gc")).json()
        assert gc["after_bytes"] > 0

        async with repo_lock("acme_widgets"):  # a run is using it
            assert (await client.post("/api/projects/acme_widgets/gc")).status_code == 409
            assert (await client.delete("/api/projects/acme_widgets")).status_code == 409

        assert (await client.delete("/api/projects/acme_widgets")).status_code == 204
        assert not (ws.projects_dir / "acme_widgets").exists()
        assert (await client.get("/api/projects")).json() == []
        assert len((await client.get("/api/reviews")).json()) == 1  # drafts are kept

        for bad in ("..", "x", "a_..%2Fetc", "nope_missing"):
            assert (await client.delete(f"/api/projects/{bad}")).status_code in (404, 422)
