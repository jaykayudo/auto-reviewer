"""Agent runner interface shared by the ACP and API-key implementations."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from app.runs.events import Emitter


class AgentError(Exception):
    """The agent could not produce a result (misconfiguration, crash, no submission)."""


@dataclass
class AgentTask:
    kind: Literal["review", "issue"]
    run_id: str
    account: str | None
    project: str  # "{owner}_{repo}"
    project_path: Path
    system_prompt: str
    user_prompt: str
    nudge_prompt: str  # sent once if the agent finishes without submitting


@dataclass
class AgentResult:
    usage: dict[str, Any] = field(default_factory=dict)


class AgentRunner(Protocol):
    @property
    def label(self) -> str:
        """Recorded on drafts, e.g. ``api:anthropic:claude-sonnet-5-5``."""
        ...

    async def run(self, task: AgentTask, emit: Emitter) -> AgentResult:
        """Run the agent until it submits its result through the MCP submit tool.

        Cancellation arrives as ``asyncio.CancelledError``; implementations must clean
        up (stop subprocesses, cancel sessions) and re-raise."""
        ...
