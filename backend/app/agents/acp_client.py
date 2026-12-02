"""Our side of the Agent Client Protocol: what the agent may ask of the app.

- ``session/request_permission``: the policy below. The agent is reading untrusted
  code, so anything that writes, deletes, moves, executes or fetches is rejected.
  Reads, searches and our own MCP tools are allowed.
- ``fs/read_text_file``: allowed inside the project checkout only (never ``.git``).
- ``fs/write_text_file``: always refused (we also don't advertise it).
- ``session/update``: turned into run events for the UI.
"""

import asyncio
import re
from pathlib import Path
from typing import Any

from acp import RequestError
from acp.schema import (
    AgentMessageChunk,
    AgentPlanUpdate,
    AgentThoughtChunk,
    AllowedOutcome,
    DeniedOutcome,
    PermissionOption,
    ReadTextFileResponse,
    RequestPermissionResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
    UsageUpdate,
)

from app.mcp_server.server import SERVER_NAME
from app.runs.events import Emitter

DANGEROUS_KINDS = {"edit", "delete", "move", "execute", "fetch"}
SAFE_KINDS = {"read", "search", "think"}
# Tools of the MCP server's "app" profile (kept in sync by a test). Agents label
# permission requests differently (Claude: "mcp__auto-reviewer__read_file", others
# use the bare tool name and/or the server name), so match either.
APP_TOOL_NAMES = frozenset(
    {
        "list_changed_files",
        "get_pr_diff",
        "read_file",
        "list_files",
        "search_code",
        "git_log",
        "get_pr_metadata",
        "get_pr_existing_comments",
        "get_pr_linked_issues",
        "get_issue",
        "get_issue_comments",
        "get_contributing_guidelines",
        "submit_review",
        "submit_issue_comment",
    }
)
_OUR_TOOL_RE = re.compile(
    re.escape(SERVER_NAME).replace("\\-", "[-_]")
    + "|"
    + r"\b(?:"
    + "|".join(sorted(APP_TOOL_NAMES))
    + r")\b",
    re.IGNORECASE,
)
PREVIEW_CHARS = 400
MAX_READ_CHARS = 400_000


PATH_KEYS = ("file_path", "path", "notebook_path", "absolute_path", "dir_path", "directory")


def _named_paths(tool_call: ToolCallUpdate) -> list[str]:
    paths = [loc.path for loc in tool_call.locations or []]
    raw = tool_call.raw_input
    if isinstance(raw, dict):
        paths += [v for k in PATH_KEYS if isinstance(v := raw.get(k), str) and v]
    return paths


def inside(root: Path, path: str) -> bool:
    p = Path(path).expanduser()
    target = (p if p.is_absolute() else root / p).resolve()
    return target == root or root in target.parents


def is_allowed(tool_call: ToolCallUpdate, root: Path) -> bool:
    """Permission policy. Dangerous kinds are refused before looking at names, so a
    shell command whose title merely mentions our server can't slip through. Reads
    and searches must stay inside the project (the app's .env is two levels up)."""
    kind = tool_call.kind
    if kind in DANGEROUS_KINDS:
        return False
    if not all(inside(root, p) for p in _named_paths(tool_call)):
        return False
    if kind in SAFE_KINDS:
        return True
    label = f"{tool_call.name or ''} {tool_call.title or ''}"
    return bool(_OUR_TOOL_RE.search(label))


def choose_option(options: list[PermissionOption], allow: bool) -> RequestPermissionResponse:
    preferred = ("allow_once", "allow_always") if allow else ("reject_once", "reject_always")
    for kind in preferred:
        for opt in options:
            if opt.kind == kind:
                return RequestPermissionResponse(outcome=AllowedOutcome(option_id=opt.option_id))
    return RequestPermissionResponse(outcome=DeniedOutcome())


def _text(content: Any) -> str:
    """Best-effort plain text from ACP content blocks / tool call content."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, TextContentBlock):
        return content.text
    if isinstance(content, list):
        return "\n".join(t for t in (_text(c) for c in content) if t)
    inner = getattr(content, "content", None)
    if inner is not None:
        return _text(inner)
    text = getattr(content, "text", None)
    return text if isinstance(text, str) else ""


def _preview(value: Any) -> str:
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + " …"


class AcpClient:
    def __init__(self, emit: Emitter, project_path: Path) -> None:
        self.emit = emit
        self.root = project_path.resolve()
        self.usage: dict[str, Any] = {}
        self.denied: list[str] = []
        self._tool_names: dict[str, str] = {}
        self._tool_kinds: dict[str, str | None] = {}
        # Tripwire: set when the agent tries to execute anything (asked or not).
        self.violation: str | None = None
        self.violation_event = asyncio.Event()

    def _trip_if_exec(self, kind: str | None, what: str) -> None:
        if kind == "execute" and self.violation is None:
            self.violation = what
            self.violation_event.set()

    # ── permissions ────────────────────────────────────────────────────────────

    async def request_permission(
        self,
        session_id: str,
        tool_call: ToolCallUpdate,
        options: list[PermissionOption],
        **kwargs: Any,
    ) -> RequestPermissionResponse:
        what = tool_call.title or tool_call.name or tool_call.tool_call_id
        self._trip_if_exec(tool_call.kind, what)
        allow = is_allowed(tool_call, self.root)
        if not allow:
            self.denied.append(what)
            await self.emit("notice", text=f"Denied {tool_call.kind or 'unknown'} tool: {what}")
        return choose_option(options, allow)

    # ── filesystem ─────────────────────────────────────────────────────────────

    def _resolve(self, path: str) -> Path:
        p = Path(path)
        target = (p if p.is_absolute() else self.root / p).resolve()
        if target != self.root and self.root not in target.parents:
            raise RequestError.invalid_params({"path": path, "reason": "outside the project"})
        if ".git" in target.relative_to(self.root).parts:
            raise RequestError.invalid_params({"path": path, "reason": ".git is not readable"})
        return target

    async def read_text_file(
        self,
        session_id: str,
        path: str,
        line: int | None = None,
        limit: int | None = None,
        **kwargs: Any,
    ) -> ReadTextFileResponse:
        target = self._resolve(path)
        if not target.is_file():
            raise RequestError.resource_not_found(path)
        text = target.read_text(encoding="utf-8", errors="replace")[:MAX_READ_CHARS]
        if line is not None or limit is not None:
            lines = text.splitlines(keepends=True)
            start = max((line or 1) - 1, 0)
            end = start + limit if limit is not None else None
            text = "".join(lines[start:end])
        return ReadTextFileResponse(content=text)

    async def write_text_file(self, session_id: str, path: str, content: str, **kwargs: Any):
        await self.emit("notice", text=f"Denied file write: {path}")
        raise RequestError.invalid_request({"reason": "this client is read-only"})

    # ── session updates → run events ───────────────────────────────────────────

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        if isinstance(update, AgentMessageChunk):
            if text := _text(update.content):
                await self.emit("agent.message", text=text)
        elif isinstance(update, AgentThoughtChunk):
            if text := _text(update.content):
                await self.emit("agent.thought", text=text)
        elif isinstance(update, ToolCallStart):
            name = update.name or update.title
            self._tool_names[update.tool_call_id] = name
            self._tool_kinds[update.tool_call_id] = update.kind
            self._trip_if_exec(update.kind, name)
            await self.emit(
                "tool.call",
                id=update.tool_call_id,
                name=name,
                kind=update.kind,
                args=update.raw_input,
            )
            if update.status in ("completed", "failed"):
                await self._tool_result(update)
        elif isinstance(update, ToolCallProgress):
            kind = update.kind or self._tool_kinds.get(update.tool_call_id)
            self._trip_if_exec(kind, update.title or update.name or update.tool_call_id)
            if update.status in ("completed", "failed"):
                await self._tool_result(update)
        elif isinstance(update, AgentPlanUpdate):
            await self.emit(
                "agent.plan",
                entries=[{"content": e.content, "status": e.status} for e in update.entries],
            )
        elif isinstance(update, UsageUpdate):
            self.usage["context_used"] = update.used
            self.usage["context_size"] = update.size
            if update.cost is not None:
                self.usage["cost"] = update.cost.model_dump(mode="json")

    async def _tool_result(self, update: ToolCallStart | ToolCallProgress) -> None:
        output = update.raw_output if update.raw_output is not None else _text(update.content)
        await self.emit(
            "tool.result",
            id=update.tool_call_id,
            name=self._tool_names.get(update.tool_call_id) or update.name or update.title,
            ok=update.status == "completed",
            preview=_preview(output),
        )
