"""Choose and build the agent runner from Settings."""

import os
import shutil
from dataclasses import dataclass

from dotenv import dotenv_values

from app.agents.base import AgentError, AgentRunner
from app.config import ENV_FILE
from app.core.models import AcpAgent, ApiProvider, AppSettings
from app.core.workspace import Workspace

# Commands that start each ACP agent. Run through npx so no global install is
# needed; the agent still uses its own login (subscription) or config.
ACP_AGENT_COMMANDS: dict[AcpAgent, list[str]] = {
    "claude-code": ["npx", "-y", "@agentclientprotocol/claude-agent-acp"],
    "codex": ["npx", "-y", "@agentclientprotocol/codex-acp"],
    "gemini": ["npx", "-y", "@google/gemini-cli", "--acp"],
}

PROVIDER_KEYS: dict[ApiProvider, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "google": "GEMINI_API_KEY",
}


@dataclass(frozen=True)
class ProviderKeyStatus:
    provider: ApiProvider
    env_key: str
    found: bool


def _provider_key(provider: ApiProvider) -> str | None:
    env = {**{k: v for k, v in dotenv_values(ENV_FILE).items() if v}, **os.environ}
    return (env.get(PROVIDER_KEYS[provider]) or "").strip() or None


def provider_key_status(provider: ApiProvider) -> ProviderKeyStatus:
    return ProviderKeyStatus(provider, PROVIDER_KEYS[provider], _provider_key(provider) is not None)


def build_model(provider: ApiProvider, model_name: str):
    """A Pydantic AI model with its API key passed explicitly (keys live in the root
    .env, which isn't loaded into os.environ)."""
    key = _provider_key(provider)
    if not key:
        raise AgentError(f"Set {PROVIDER_KEYS[provider]} in .env to use {provider} models")
    from pydantic_ai.exceptions import UserError

    try:
        return _build_model(provider, model_name, key)
    except UserError as e:
        raise AgentError(str(e)) from e


def _build_model(provider: ApiProvider, model_name: str, key: str):
    match provider:
        case "anthropic":
            from pydantic_ai.models.anthropic import AnthropicModel
            from pydantic_ai.providers.anthropic import AnthropicProvider

            return AnthropicModel(model_name, provider=AnthropicProvider(api_key=key))
        case "openai":
            from pydantic_ai.models.openai import OpenAIResponsesModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIResponsesModel(model_name, provider=OpenAIProvider(api_key=key))
        case "openrouter":
            from pydantic_ai.models.openrouter import OpenRouterModel
            from pydantic_ai.providers.openrouter import OpenRouterProvider

            return OpenRouterModel(model_name, provider=OpenRouterProvider(api_key=key))
        case "google":
            from pydantic_ai.models.google import GoogleModel
            from pydantic_ai.providers.google import GoogleProvider

            return GoogleModel(model_name, provider=GoogleProvider(api_key=key))
    raise AgentError(f"Unknown provider {provider!r}")


def acp_command(settings: AppSettings) -> list[str]:
    if settings.acp_agent == "custom":
        import shlex

        if not settings.acp_custom_command:
            raise AgentError("Set a custom ACP command in Settings")
        return shlex.split(settings.acp_custom_command)
    return list(ACP_AGENT_COMMANDS[settings.acp_agent])


def acp_command_available(settings: AppSettings) -> bool:
    try:
        return shutil.which(acp_command(settings)[0]) is not None
    except AgentError:
        return False


def get_runner(ws: Workspace, settings: AppSettings | None = None) -> AgentRunner:
    settings = settings or ws.store.get_settings()
    if settings.agent_mode == "api":
        from app.agents.pydantic_runner import PydanticAIRunner

        model = build_model(settings.api_provider, settings.api_model)
        label = f"api:{settings.api_provider}:{settings.api_model}"
        return PydanticAIRunner(ws, model, label)
    from app.agents.acp_runner import ACPRunner

    command = acp_command(settings)
    if shutil.which(command[0]) is None:
        raise AgentError(f"{command[0]!r} is not installed or not on PATH (needed for ACP mode)")
    return ACPRunner(ws, settings.acp_agent, command)
