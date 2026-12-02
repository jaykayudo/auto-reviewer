"""API-key mode: a Pydantic AI agent using our MCP server's tools.

The MCP server runs **in-process** here (``MCPToolset`` accepts an ``MCPServer``
directly): same tool code as the stdio server the ACP agents use, without a
subprocess. The server is built in the ``app`` profile with this run's id and
account, so the agent can read and submit but never publish.
"""

import os
from typing import Any

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from pydantic_ai import Agent, AgentRunResultEvent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    PartDeltaEvent,
    PartStartEvent,
    RetryPromptPart,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
)
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits

from app.agents.base import AgentError, AgentResult, AgentTask
from app.core.workspace import Workspace
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server
from app.runs.events import Emitter

RESULT_PREVIEW_CHARS = 400


def has_submission(ws: Workspace, task: AgentTask) -> bool:
    if task.kind == "review":
        return ws.store.find_review_by_run(task.run_id) is not None
    return ws.store.find_issue_comment_by_run(task.run_id) is not None


def _preview(content: Any) -> str:
    text = content if isinstance(content, str) else repr(content)
    return text if len(text) <= RESULT_PREVIEW_CHARS else text[:RESULT_PREVIEW_CHARS] + " …"


class PydanticAIRunner:
    def __init__(
        self,
        ws: Workspace,
        model: Model,
        label: str,
        *,
        request_limit: int = 80,
    ) -> None:
        self.ws = ws
        self.model = model
        self._label = label
        self.request_limit = request_limit

    @property
    def label(self) -> str:
        return self._label

    async def run(self, task: AgentTask, emit: Emitter) -> AgentResult:
        ctx = ServerContext(
            ws=self.ws,
            profile="app",
            run_id=task.run_id,
            fixed_account=task.account,
            agent=self.label,
        )
        toolset = MCPToolset(create_server(ctx), tool_error_behavior="failed")
        agent = Agent(self.model, instructions=task.system_prompt, toolsets=[toolset])
        limits = UsageLimits(request_limit=self.request_limit)

        usage: dict[str, Any] = {}
        history = await self._run_once(agent, task.user_prompt, None, limits, emit, usage)
        if not has_submission(self.ws, task):
            await emit("agent.message", text="(no submission yet; reminding the agent)\n")
            await self._run_once(agent, task.nudge_prompt, history, limits, emit, usage)
        if not has_submission(self.ws, task):
            raise AgentError("The agent finished without submitting a result")
        return AgentResult(usage=usage)

    async def _run_once(
        self,
        agent: Agent,
        prompt: str,
        history: list[ModelMessage] | None,
        limits: UsageLimits,
        emit: Emitter,
        usage: dict[str, Any],
    ) -> list[ModelMessage]:
        tool_names: dict[str, str] = {}
        messages: list[ModelMessage] = []
        async with agent.run_stream_events(
            prompt, message_history=history, usage_limits=limits
        ) as events:
            async for event in events:
                if isinstance(event, PartStartEvent):
                    if isinstance(event.part, TextPart) and event.part.content:
                        await emit("agent.message", text=event.part.content)
                    elif isinstance(event.part, ThinkingPart) and event.part.content:
                        await emit("agent.thought", text=event.part.content)
                elif isinstance(event, PartDeltaEvent):
                    if isinstance(event.delta, TextPartDelta) and event.delta.content_delta:
                        await emit("agent.message", text=event.delta.content_delta)
                    elif isinstance(event.delta, ThinkingPartDelta) and event.delta.content_delta:
                        await emit("agent.thought", text=event.delta.content_delta)
                elif isinstance(event, FunctionToolCallEvent):
                    part = event.part
                    tool_names[part.tool_call_id] = part.tool_name
                    await emit(
                        "tool.call", id=part.tool_call_id, name=part.tool_name, args=part.args
                    )
                elif isinstance(event, FunctionToolResultEvent):
                    part = event.part
                    failed = isinstance(part, RetryPromptPart) or (
                        getattr(part, "outcome", None) == "failed"
                    )
                    await emit(
                        "tool.result",
                        id=part.tool_call_id,
                        name=tool_names.get(part.tool_call_id, part.tool_name),
                        ok=not failed,
                        preview=_preview(part.content),
                    )
                elif isinstance(event, AgentRunResultEvent):
                    messages = event.result.all_messages()
                    u = event.result.usage
                    usage["requests"] = usage.get("requests", 0) + u.requests
                    usage["input_tokens"] = usage.get("input_tokens", 0) + u.input_tokens
                    usage["output_tokens"] = usage.get("output_tokens", 0) + u.output_tokens
        if not messages:
            raise AgentError("The agent run ended without a result")
        return messages
