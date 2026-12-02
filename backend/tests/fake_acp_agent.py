"""A scriptable ACP agent for tests, built on the same SDK as real agents.

Env:
  FAKE_ACP_SCENARIO  review | submit_only | native_system | lazy | never | crash | auth | hang
                     | exec_asked | exec_unasked
  FAKE_ACP_REPORT    path of a JSON file recording what the agent observed
  FAKE_ACP_SUBMIT    JSON {"tool": ..., "args": {...}} called on our MCP server

The "review" flow probes the client's policy (a shell command, our MCP tool, a
read outside the project), reads files through the client, launches the MCP
server exactly as configured in session/new and calls the submit tool on it.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from acp import PROTOCOL_VERSION, RequestError, run_agent
from acp.schema import (
    AgentCapabilities,
    AgentMessageChunk,
    AgentPlanUpdate,
    InitializeResponse,
    NewSessionResponse,
    PermissionOption,
    PlanEntry,
    PromptResponse,
    SessionCapabilities,
    SessionSystemPromptCapabilities,
    TextContentBlock,
    ToolCallLocation,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
    Usage,
)
from mcp import Client
from mcp.client.stdio import StdioServerParameters

SCENARIO = os.environ.get("FAKE_ACP_SCENARIO", "review")
REPORT = Path(os.environ["FAKE_ACP_REPORT"])
OPTIONS = [
    PermissionOption(option_id="allow", name="Allow", kind="allow_once"),
    PermissionOption(option_id="deny", name="Deny", kind="reject_once"),
]


class FakeAgent:
    def __init__(self) -> None:
        self.conn: Any = None
        self.cwd = ""
        self.mcp: Any = None
        self.cancelled = asyncio.Event()
        self.report: dict[str, Any] = {
            "env_keys": sorted(os.environ),
            "argv": sys.argv[1:],
            "codex_config": os.environ.get("CODEX_CONFIG"),
            "codex_mode": os.environ.get("INITIAL_AGENT_MODE"),
            "process_cwd": os.getcwd(),
            "prompts": [],
            "permissions": {},
        }
        self.save()

    def save(self) -> None:
        REPORT.write_text(json.dumps(self.report, indent=2, default=str))

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def initialize(self, protocol_version: int, **kwargs: Any) -> InitializeResponse:
        caps = AgentCapabilities()
        if SCENARIO == "native_system":
            caps = AgentCapabilities(
                session_capabilities=SessionCapabilities(
                    system_prompt=SessionSystemPromptCapabilities()
                )
            )
        client_caps = kwargs.get("client_capabilities")
        self.report["client_fs"] = client_caps.fs.model_dump() if client_caps else None
        self.save()
        return InitializeResponse(protocol_version=PROTOCOL_VERSION, agent_capabilities=caps)

    async def new_session(self, cwd: str, mcp_servers: list | None = None, **kwargs: Any):
        if SCENARIO == "auth":
            raise RequestError.auth_required()
        self.cwd = cwd
        self.mcp = (mcp_servers or [None])[0]
        sp = kwargs.get("system_prompt")
        self.report["session_cwd"] = cwd
        self.report["system_prompt"] = sp.content[0].text if sp else None
        self.report["mcp_args"] = self.mcp.args if self.mcp else None
        # the SDK spreads _meta keys into kwargs
        self.report["session_meta"] = {"claudeCode": kwargs.get("claudeCode")}
        self.save()
        return NewSessionResponse(session_id="s1")

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        self.report["cancel_received"] = True
        self.save()
        self.cancelled.set()

    async def say(self, text: str) -> None:
        await self.conn.session_update(
            session_id="s1",
            update=AgentMessageChunk(
                session_update="agent_message_chunk",
                content=TextContentBlock(type="text", text=text),
            ),
        )

    async def ask(self, key: str, tool_call: ToolCallUpdate) -> None:
        res = await self.conn.request_permission(
            session_id="s1", tool_call=tool_call, options=OPTIONS
        )
        self.report["permissions"][key] = getattr(res.outcome, "option_id", res.outcome.outcome)

    async def probe(self) -> None:
        await self.ask(
            "our_tool",
            ToolCallUpdate(
                tool_call_id="p2", kind="other", name="mcp__auto-reviewer__submit_review"
            ),
        )
        await self.ask(
            "read_outside",
            ToolCallUpdate(
                tool_call_id="p3",
                kind="read",
                title="Read .env",
                locations=[ToolCallLocation(path=str(Path(self.cwd).parents[1] / ".env"))],
            ),
        )
        await self.ask(
            "read_inside",
            ToolCallUpdate(tool_call_id="p4", kind="read", raw_input={"file_path": "src/app.py"}),
        )
        res = await self.conn.read_text_file(
            session_id="s1", path=f"{self.cwd}/src/app.py", line=2, limit=1
        )
        self.report["read_inside"] = res.content
        try:
            await self.conn.read_text_file(session_id="s1", path="/etc/hosts")
            self.report["read_outside"] = "allowed"
        except Exception as e:  # noqa: BLE001
            self.report["read_outside"] = f"error: {e}"
        self.save()

    async def submit(self) -> None:
        spec = json.loads(os.environ["FAKE_ACP_SUBMIT"])
        await self.conn.session_update(
            session_id="s1",
            update=ToolCallStart(
                session_update="tool_call",
                tool_call_id="m1",
                title=spec["tool"],
                kind="other",
                status="in_progress",
                raw_input=spec["args"],
            ),
        )
        params = StdioServerParameters(
            command=self.mcp.command,
            args=list(self.mcp.args),
            env={e.name: e.value for e in self.mcp.env},
            cwd=self.cwd,  # like real agents: the session cwd (the untrusted checkout)
        )
        async with Client(params) as client:
            result = await client.call_tool(spec["tool"], spec["args"])
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        self.report.setdefault("submits", []).append({"error": result.is_error, "text": text})
        self.save()
        await self.conn.session_update(
            session_id="s1",
            update=ToolCallProgress(
                session_update="tool_call_update",
                tool_call_id="m1",
                status="failed" if result.is_error else "completed",
                raw_output=text,
            ),
        )

    async def prompt(self, prompt: list, session_id: str, **kwargs: Any) -> PromptResponse:
        text = "\n".join(b.text for b in prompt if getattr(b, "text", None))
        self.report["prompts"].append(text)
        self.save()
        n = len(self.report["prompts"])

        if SCENARIO == "crash":
            print("boom: fatal error in fake agent", file=sys.stderr, flush=True)
            os._exit(3)
        if SCENARIO == "hang":
            await self.cancelled.wait()
            return PromptResponse(stop_reason="cancelled")
        if SCENARIO == "exec_asked":
            await self.ask(
                "shell",
                ToolCallUpdate(
                    tool_call_id="x1", kind="execute", title="npm test  # auto-reviewer"
                ),
            )
        if SCENARIO == "exec_unasked":
            # An agent that runs a command on its own (e.g. a saved allow-rule): it only
            # reports the tool call. Start a real child to prove the group is killed.
            child = await asyncio.create_subprocess_exec("sleep", "120")
            self.report["child_pid"] = child.pid
            self.save()
            await self.conn.session_update(
                session_id="s1",
                update=ToolCallStart(
                    session_update="tool_call",
                    tool_call_id="x2",
                    title="python setup.py test",
                    kind="execute",
                    status="in_progress",
                ),
            )
        if SCENARIO.startswith("exec_"):
            await self.submit()  # would-be draft; must be discarded
            await asyncio.sleep(30)
            return PromptResponse(stop_reason="end_turn")

        await self.say("Reviewing the change. ")
        if SCENARIO in ("review", "native_system", "submit_only") or (
            SCENARIO == "lazy" and n == 2
        ):
            if n == 1 and SCENARIO != "submit_only":
                await self.probe()
            await self.conn.session_update(
                session_id="s1",
                update=AgentPlanUpdate(
                    session_update="plan",
                    entries=[PlanEntry(content="Read diff", priority="high", status="completed")],
                ),
            )
            await self.submit()
        return PromptResponse(
            stop_reason="end_turn",
            usage=Usage(total_tokens=30, input_tokens=20, output_tokens=10),
        )


if __name__ == "__main__":
    asyncio.run(run_agent(FakeAgent()))
