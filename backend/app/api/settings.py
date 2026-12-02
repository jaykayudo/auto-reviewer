"""Agent and review settings, plus a health check of the configured agent."""

import shutil

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.agents.base import AgentError
from app.agents.health import AgentTestResult, check_agent
from app.agents.registry import acp_command, provider_key_status
from app.api.deps import get_workspace
from app.core.models import AcpAgent, AgentMode, ApiProvider, AppSettings
from app.core.workspace import Workspace

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsPatch(BaseModel):
    agent_mode: AgentMode | None = None
    acp_agent: AcpAgent | None = None
    acp_custom_command: str | None = None
    api_provider: ApiProvider | None = None
    api_model: str | None = None
    review_max_diff_chars: int | None = None
    diff_exclude_globs: list[str] | None = None


class AcpHealth(BaseModel):
    agent: AcpAgent
    command: list[str] | None
    available: bool
    error: str | None = None


class ApiHealth(BaseModel):
    provider: ApiProvider
    model: str
    env_key: str
    key_found: bool


class Health(BaseModel):
    mode: AgentMode
    ready: bool
    acp: AcpHealth
    api: ApiHealth


@router.get("")
def get_settings(ws: Workspace = Depends(get_workspace)) -> AppSettings:
    return ws.store.get_settings()


@router.put("")
def update_settings(body: SettingsPatch, ws: Workspace = Depends(get_workspace)) -> AppSettings:
    return ws.store.update_settings(**body.model_dump(exclude_unset=True))


@router.post("/test-agent")
async def test_configured_agent(ws: Workspace = Depends(get_workspace)) -> AgentTestResult:
    """Check the configured agent works. ACP: start it and open a session (no prompt,
    nothing billed). API key: one tiny model request (a few tokens)."""
    return await check_agent(ws, ws.store.get_settings())


@router.get("/health")
def health(ws: Workspace = Depends(get_workspace)) -> Health:
    s = ws.store.get_settings()
    try:
        command = acp_command(s)
        acp = AcpHealth(
            agent=s.acp_agent, command=command, available=shutil.which(command[0]) is not None
        )
        if not acp.available:
            acp.error = f"{command[0]!r} not found on PATH"
    except AgentError as e:
        acp = AcpHealth(agent=s.acp_agent, command=None, available=False, error=str(e))
    key = provider_key_status(s.api_provider)
    api = ApiHealth(
        provider=s.api_provider, model=s.api_model, env_key=key.env_key, key_found=key.found
    )
    ready = acp.available if s.agent_mode == "acp" else api.key_found
    return Health(mode=s.agent_mode, ready=ready, acp=acp, api=api)
