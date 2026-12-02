"""The Settings "Test agent" check: proves the agent works without running a review."""

import json
import sys
from pathlib import Path

import pytest

from app.agents.acp_runner import ACPRunner
from app.agents.health import check_agent
from app.core.models import AppSettings
from app.core.workspace import Workspace
from tests.test_acp import FAKE_AGENT


def fake_runner(ws: Workspace, tmp_path: Path, scenario: str) -> ACPRunner:
    env = {
        "FAKE_ACP_SCENARIO": scenario,
        "FAKE_ACP_REPORT": str(tmp_path / "report.json"),
        "FAKE_ACP_SUBMIT": "{}",
    }
    return ACPRunner(ws, "claude-code", [sys.executable, str(FAKE_AGENT)], extra_env=env)


async def test_acp_agent_ok_without_any_prompt(ws: Workspace, tmp_path: Path) -> None:
    res = await check_agent(
        ws, AppSettings(agent_mode="acp"), acp_runner=fake_runner(ws, tmp_path, "native_system")
    )
    assert res.ok and res.summary == "Claude Code started a session"
    assert "System prompt: native" in res.details
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["prompts"] == []  # nothing was sent to the model
    assert report["session_meta"]["claudeCode"]["options"]["tools"] == ["Read", "Grep", "Glob"]


async def test_acp_agent_needs_login(ws: Workspace, tmp_path: Path) -> None:
    res = await check_agent(
        ws, AppSettings(agent_mode="acp"), acp_runner=fake_runner(ws, tmp_path, "auth")
    )
    assert not res.ok and "refused to start a session" in res.summary


async def test_acp_agent_missing_command(ws: Workspace) -> None:
    settings = AppSettings(agent_mode="acp", acp_agent="custom", acp_custom_command="/nope/agent")
    res = await check_agent(ws, settings)
    assert not res.ok and "not found" in res.summary


async def test_api_key_mode(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = AppSettings(agent_mode="api", api_provider="anthropic", api_model="m")
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    ok_model = FunctionModel(lambda messages, info: ModelResponse(parts=[TextPart("OK")]))
    res = await check_agent(ws, settings, model=ok_model)
    assert res.ok and res.details == ["Reply: 'OK'"] and res.agent == "anthropic:m"

    monkeypatch.setattr("app.agents.registry._provider_key", lambda p: None)
    res = await check_agent(ws, settings)
    assert not res.ok and "ANTHROPIC_API_KEY" in res.summary


async def test_test_agent_endpoint(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_api import make_client

    monkeypatch.setattr("app.agents.registry._provider_key", lambda p: None)
    ws.store.update_settings(agent_mode="api")
    client, _ = make_client(ws, None)
    async with client:
        res = (await client.post("/api/settings/test-agent")).json()
    assert res["ok"] is False and res["mode"] == "api" and "API_KEY" in res["summary"]
