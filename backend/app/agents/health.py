"""Check that the configured agent works, without running a review."""

import asyncio
import time

from pydantic import BaseModel

from app.agents.base import AgentError
from app.agents.registry import acp_command, build_model
from app.core.models import AgentMode, AppSettings
from app.core.workspace import Workspace

ACP_NAMES = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "gemini": "Gemini CLI",
    "custom": "Custom agent",
}


class AgentTestResult(BaseModel):
    ok: bool
    mode: AgentMode
    agent: str
    summary: str
    details: list[str] = []
    duration_ms: int


async def check_agent(
    ws: Workspace, settings: AppSettings, *, model=None, acp_runner=None
) -> AgentTestResult:
    """ACP: start the agent and open a session (no prompt, nothing billed).
    API key: one tiny request to the model (a few tokens)."""
    started = time.monotonic()

    def done(
        ok: bool, agent: str, summary: str, details: list[str] | None = None
    ) -> AgentTestResult:
        return AgentTestResult(
            ok=ok,
            mode=settings.agent_mode,
            agent=agent,
            summary=summary,
            details=details or [],
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    if settings.agent_mode == "api":
        label = f"{settings.api_provider}:{settings.api_model}"
        from pydantic_ai import Agent

        try:
            agent = Agent(model or build_model(settings.api_provider, settings.api_model))
            async with asyncio.timeout(60):
                result = await agent.run(
                    "Reply with the single word: OK", model_settings={"max_tokens": 16}
                )
        except AgentError as e:
            return done(False, label, str(e))
        except Exception as e:  # provider errors: bad key, unknown model, network
            return done(False, label, f"The model request failed: {e}")
        reply = str(result.output).strip()[:80]
        return done(True, label, f"{label} answered", [f"Reply: {reply!r}"])

    name = ACP_NAMES.get(settings.acp_agent, settings.acp_agent)
    from app.agents.acp_runner import ACPRunner, probe_agent

    try:
        runner = acp_runner or ACPRunner(ws, settings.acp_agent, acp_command(settings))
        probe = await probe_agent(runner)
    except AgentError as e:
        return done(False, name, str(e))
    details = [
        f"{probe.agent_name or 'agent'} {probe.agent_version or ''}".strip()
        + f" · ACP protocol {probe.protocol}",
        "System prompt: " + ("native" if probe.native_system_prompt else "added to the prompt"),
    ]
    if probe.auth_methods:
        details.append("Login methods: " + ", ".join(probe.auth_methods))
    if not probe.session_ok:
        return done(False, name, probe.error or "The agent couldn't start a session", details)
    return done(True, name, f"{name} started a session", details)
