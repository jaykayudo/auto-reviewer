"""ACP mode: drive an external coding agent (Claude Code, Codex, Gemini CLI, …)
over the Agent Client Protocol, with our MCP server as its tool source.

Safety, since the agent works on untrusted pull requests:

- Agent config files in the checkout (``.claude/``, ``.mcp.json``, ``.gemini/``,
  ``.codex/``) are removed before the agent starts. Agents load these
  automatically and they can run commands (hooks, MCP servers). The diff comes
  from git refs, so changes to them are still reviewed; the next checkout
  restores them.
- The agent process starts in a neutral folder (not the checkout, so a committed
  ``.npmrc`` can't redirect ``npx``) with a minimal environment: no GitHub tokens
  and no LLM API keys. The session's cwd is the checkout.
- The MCP server runs with ``python -P`` so the checkout can't shadow our code.
- Permission requests follow :mod:`app.agents.acp_client`'s read-only policy.
"""

import asyncio
import contextlib
import os
import shutil
import signal
import sys
from collections import deque
from collections.abc import Awaitable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acp import PROTOCOL_VERSION, RequestError
from acp.schema import (
    ClientCapabilities,
    EnvVariable,
    FileSystemCapabilities,
    Implementation,
    InitializeResponse,
    McpServerStdio,
    PromptResponse,
    SystemPrompt,
    TextContentBlock,
)
from acp.stdio import spawn_agent_process

from app.agents.acp_client import AcpClient
from app.agents.acp_hardening import Hardening, hardening_for
from app.agents.base import AgentError, AgentResult, AgentTask, has_submission
from app.config import BACKEND_DIR
from app.core.drafts import discard_run_drafts
from app.core.remote_repo import ENV_VAR as REMOTE_ENV
from app.core.workspace import Workspace
from app.mcp_server.server import SERVER_NAME
from app.runs.events import Emitter

AGENT_CONFIG_PATHS = (".claude", ".mcp.json", ".gemini", ".codex")
# Passed through to the agent when set (auth/config locations, proxies, locale).
AGENT_ENV_PASSTHROUGH = (
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "NVM_DIR",
)
STDIO_LIMIT = 16 * 1024 * 1024
# Start the agent as the leader of a new process group, so stopping it also stops
# everything it started (a command it ran must not outlive the run).
SETSID_EXEC = "import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])"


class ExecutionBlockedError(AgentError):
    """The agent tried to execute something. The run is aborted, never resumed."""


def _kill_group(pid: int | None) -> None:
    if pid is None or os.name != "posix":
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


STDERR_LINES = 40


def neutralize_agent_configs(project_path: Path) -> list[str]:
    """Remove agent config files from the working tree; return what was removed."""
    removed = []
    for rel in AGENT_CONFIG_PATHS:
        p = project_path / rel
        if p.is_symlink() or p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
        else:
            continue
        removed.append(rel)
    return removed


def _agent_env(extra: dict[str, str] | None) -> dict[str, str]:
    """Added on top of the ACP SDK's minimal default env (HOME, PATH, SHELL, …)."""
    env = {k: os.environ[k] for k in AGENT_ENV_PASSTHROUGH if os.environ.get(k)}
    env["NO_COLOR"] = "1"
    return {**env, **(extra or {})}


class ACPRunner:
    def __init__(
        self,
        ws: Workspace,
        agent: str,
        command: list[str],
        *,
        timeout_s: float = 1800,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        if not command:
            raise AgentError("Empty ACP agent command")
        self.ws = ws
        self.agent = agent
        self.command = command
        self.timeout_s = timeout_s
        self.extra_env = extra_env

    @property
    def label(self) -> str:
        return f"acp:{self.agent}"

    def _mcp_server(self, task: AgentTask) -> McpServerStdio:
        env = {
            "PYTHONPATH": str(BACKEND_DIR),
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            "AUTO_REVIEWER_PROFILE": "app",
            "AUTO_REVIEWER_RUN_ID": task.run_id,
            "AUTO_REVIEWER_AGENT": self.label,
            **self.ws.to_env(),
        }
        if task.account:
            env["AUTO_REVIEWER_ACCOUNT"] = task.account
        if api := os.environ.get("GITHUB_API_URL"):
            env["GITHUB_API_URL"] = api
        if task.remote is not None:
            env[REMOTE_ENV] = task.remote.to_env()
        return McpServerStdio(
            name=SERVER_NAME,
            command=sys.executable,
            args=["-P", "-m", "app.mcp_server"],
            env=[EnvVariable(name=k, value=v) for k, v in env.items()],
        )

    def _launch(self, hardening: Hardening) -> list[str]:
        command = [*self.command, *hardening.extra_args]
        if shutil.which(command[0]) is None and not Path(command[0]).is_file():
            raise AgentError(f"ACP agent command not found: {command[0]}")
        return [sys.executable, "-c", SETSID_EXEC, *command] if os.name == "posix" else command

    async def run(self, task: AgentTask, emit: Emitter) -> AgentResult:
        removed = neutralize_agent_configs(task.project_path)
        if removed:
            await emit(
                "notice",
                text="Removed agent config from the checkout so the agent can't load it: "
                + ", ".join(removed),
            )
        workdir = self.ws.store.path.parent / "acp"
        workdir.mkdir(parents=True, exist_ok=True)
        hardening = hardening_for(self.agent, workdir)
        await emit("notice", text=f"Read-only gate: {hardening.note}")
        launch = self._launch(hardening)
        client = AcpClient(emit, task.project_path)
        stderr: deque[str] = deque(maxlen=STDERR_LINES)
        pid: int | None = None

        try:
            async with asyncio.timeout(self.timeout_s):
                async with spawn_agent_process(
                    client,
                    launch[0],
                    *launch[1:],
                    env=_agent_env({**hardening.env, **(self.extra_env or {})}),
                    cwd=workdir,
                    transport_kwargs={"limit": STDIO_LIMIT},
                ) as (conn, proc):
                    pid = proc.pid
                    drain = asyncio.create_task(_drain(proc.stderr, stderr))
                    try:
                        session = _Session(conn, proc, task, emit, client, self, stderr)
                        return await session.run(hardening.session_meta)
                    finally:
                        drain.cancel()
        except ExecutionBlockedError:
            discarded = discard_run_drafts(self.ws, task.run_id)
            await emit(
                "notice",
                text=f"Run aborted: the agent tried to execute {client.violation!r}. "
                + (f"Discarded draft(s): {', '.join(discarded)}." if discarded else ""),
            )
            raise
        except TimeoutError as e:
            raise AgentError(f"The agent timed out after {int(self.timeout_s)}s") from e
        except RequestError as e:
            raise AgentError(f"ACP agent error: {e}{_tail(stderr)}") from e
        finally:
            _kill_group(pid)  # nothing the agent started may outlive the run


@dataclass
class ProbeResult:
    agent_name: str | None
    agent_version: str | None
    protocol: int
    native_system_prompt: bool
    auth_methods: list[str]
    session_ok: bool
    error: str | None = None


async def probe_agent(runner: "ACPRunner", timeout_s: float = 120) -> ProbeResult:
    """Start the agent (with the read-only gate), initialize and open a session in an
    empty folder, then stop it. No prompt is sent, so nothing is billed. The first
    run may take a while: npx downloads the adapter."""
    workdir = runner.ws.store.path.parent / "acp"
    empty = workdir / "probe"
    empty.mkdir(parents=True, exist_ok=True)
    hardening = hardening_for(runner.agent, workdir)
    launch = runner._launch(hardening)
    stderr: deque[str] = deque(maxlen=STDERR_LINES)
    pid: int | None = None

    async def discard(_: object) -> None:
        return None

    client = AcpClient(Emitter("probe", discard), empty)
    try:
        async with asyncio.timeout(timeout_s):
            async with spawn_agent_process(
                client,
                launch[0],
                *launch[1:],
                env=_agent_env({**hardening.env, **(runner.extra_env or {})}),
                cwd=workdir,
                transport_kwargs={"limit": STDIO_LIMIT},
            ) as (conn, proc):
                pid = proc.pid
                drain = asyncio.create_task(_drain(proc.stderr, stderr))
                try:
                    session = _Session(conn, proc, None, None, client, runner, stderr)
                    init: InitializeResponse = await session.call(_initialize(conn))
                    caps = init.agent_capabilities
                    result = ProbeResult(
                        agent_name=init.agent_info.name if init.agent_info else None,
                        agent_version=init.agent_info.version if init.agent_info else None,
                        protocol=init.protocol_version,
                        native_system_prompt=bool(
                            caps
                            and caps.session_capabilities
                            and caps.session_capabilities.system_prompt
                        ),
                        auth_methods=[
                            getattr(m, "name", None) or getattr(m, "id", "?")
                            for m in init.auth_methods or []
                        ],
                        session_ok=False,
                    )
                    try:
                        await session.call(
                            conn.new_session(
                                cwd=str(empty), mcp_servers=[], **hardening.session_meta
                            )
                        )
                        result.session_ok = True
                    except RequestError as e:
                        result.error = _session_error(e, init)
                    return result
                finally:
                    drain.cancel()
    except TimeoutError as e:
        raise AgentError(f"The agent didn't respond within {int(timeout_s)}s") from e
    except RequestError as e:
        raise AgentError(f"ACP agent error: {e}{_tail(stderr)}") from e
    finally:
        _kill_group(pid)


async def _drain(stream: asyncio.StreamReader | None, sink: deque[str]) -> None:
    """Read the agent's stderr continuously (an unread pipe would eventually block
    the agent) and keep the last lines for error messages."""
    if stream is None:
        return
    while line := await stream.readline():
        sink.append(line.decode(errors="replace").rstrip())


def _initialize(conn) -> Awaitable[InitializeResponse]:
    """The initialize request: read-only file access, no terminal."""
    return conn.initialize(
        protocol_version=PROTOCOL_VERSION,
        client_capabilities=ClientCapabilities(
            fs=FileSystemCapabilities(read_text_file=True, write_text_file=False),
            terminal=False,
        ),
        client_info=Implementation(name="auto-reviewer", version="0.1.0"),
    )


def _tail(stderr: deque[str]) -> str:
    lines = [line for line in stderr if line.strip()]
    return ("\nAgent stderr:\n" + "\n".join(lines[-10:])) if lines else ""


class _Session:
    def __init__(self, conn, proc, task, emit, client, runner, stderr) -> None:
        self.conn = conn
        self.proc: asyncio.subprocess.Process = proc
        self.task: AgentTask = task
        self.emit: Emitter = emit
        self.client: AcpClient = client
        self.runner: ACPRunner = runner
        self.stderr: deque[str] = stderr
        self.session_id: str | None = None

    def _blocked(self) -> ExecutionBlockedError:
        _kill_group(self.proc.pid)
        return ExecutionBlockedError(
            f"The agent tried to execute {self.client.violation!r}; agents may only read code. "
            "The run was stopped."
        )

    async def call[T](self, coro: Awaitable[T]) -> T:
        """Await an ACP request, failing fast if the agent process exits or trips the
        execution gate meanwhile."""
        if self.client.violation:
            raise self._blocked()
        request = asyncio.ensure_future(coro)
        exited = asyncio.ensure_future(self.proc.wait())
        tripped = asyncio.ensure_future(self.client.violation_event.wait())
        waiters = {request, exited, tripped}
        try:
            done, _ = await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            for w in waiters:
                w.cancel()
            raise
        if tripped in done or self.client.violation:
            for w in waiters:
                w.cancel()
            raise self._blocked()
        tripped.cancel()
        if request in done:
            exited.cancel()
            try:
                return request.result()
            except ConnectionError as e:  # stdout closed: the process is going away
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.proc.wait(), timeout=2)
                raise self._exited() from e
        request.cancel()
        raise self._exited()

    def _exited(self) -> AgentError:
        return AgentError(
            f"The agent exited unexpectedly (code {self.proc.returncode}){_tail(self.stderr)}"
        )

    async def run(self, session_meta: dict[str, Any]) -> AgentResult:
        init: InitializeResponse = await self.call(_initialize(self.conn))
        caps = init.agent_capabilities
        native_system = bool(
            caps and caps.session_capabilities and caps.session_capabilities.system_prompt
        )

        kwargs: dict[str, Any] = {}
        if native_system:
            kwargs["system_prompt"] = SystemPrompt(
                mode="append", content=[TextContentBlock(type="text", text=self.task.system_prompt)]
            )
        try:
            session = await self.call(
                self.conn.new_session(
                    cwd=str(self.task.project_path),
                    mcp_servers=[self.runner._mcp_server(self.task)],
                    **kwargs,
                    **session_meta,
                )
            )
        except RequestError as e:
            raise AgentError(_session_error(e, init)) from e
        self.session_id = session.session_id

        first = self.task.user_prompt
        if not native_system:
            first = f"{self.task.system_prompt}\n\n---\n\n{first}"
        responses = [await self.prompt(first)]
        if not has_submission(self.runner.ws, self.task):
            await self.emit("agent.message", text="(no submission yet; reminding the agent)\n")
            responses.append(await self.prompt(self.task.nudge_prompt))
        if not has_submission(self.runner.ws, self.task):
            reason = responses[-1].stop_reason
            raise AgentError(f"The agent finished ({reason}) without submitting a result")
        return AgentResult(usage=self._usage(responses))

    async def prompt(self, text: str) -> PromptResponse:
        assert self.session_id is not None
        try:
            return await self.call(
                self.conn.prompt(
                    session_id=self.session_id,
                    prompt=[TextContentBlock(type="text", text=text)],
                )
            )
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    asyncio.shield(self.conn.cancel(session_id=self.session_id)), timeout=3
                )
            raise

    def _usage(self, responses: list[PromptResponse]) -> dict[str, Any]:
        usage = dict(self.client.usage)
        for r in responses:
            if r.usage:
                usage["input_tokens"] = usage.get("input_tokens", 0) + r.usage.input_tokens
                usage["output_tokens"] = usage.get("output_tokens", 0) + r.usage.output_tokens
        usage["prompts"] = len(responses)
        if self.client.denied:
            usage["denied_tools"] = len(self.client.denied)
        return usage


def _session_error(e: RequestError, init: InitializeResponse) -> str:
    msg = f"The agent refused to start a session: {e}"
    if getattr(e, "code", None) == -32000 and init.auth_methods:
        names = ", ".join(
            getattr(m, "name", None) or getattr(m, "id", "?") for m in init.auth_methods
        )
        msg += f". It needs authentication ({names}); log in with the agent's own CLI first."
    return msg
