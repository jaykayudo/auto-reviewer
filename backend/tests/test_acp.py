import asyncio
import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from acp.schema import PermissionOption, ToolCallLocation, ToolCallUpdate

from app.agents.acp_client import choose_option, is_allowed
from app.agents.acp_runner import ACPRunner, neutralize_agent_configs
from app.agents.base import AgentError, AgentTask
from app.core.review_files import load_review
from app.core.workspace import Workspace
from app.runs.events import Emitter, RunEvent
from tests.conftest import PR_URL, FakeRemote, git

FAKE_AGENT = Path(__file__).parent / "fake_acp_agent.py"
REVIEW = {
    "pr_url": PR_URL,
    "general_summary": "Adds a helper.",
    "suggested_event": "COMMENT",
    "files": [{"path": "src/util.py", "comments": [{"line": 1, "severity": "nit", "body": "doc"}]}],
}


# ── policy unit tests ──────────────────────────────────────────────────────────

ROOT = Path("/work/projects/acme_widgets")


@pytest.mark.parametrize(
    ("tool_call", "allowed"),
    [
        (ToolCallUpdate(tool_call_id="1", kind="read", title="Read src/a.py"), True),
        (ToolCallUpdate(tool_call_id="1", kind="search", title="grep foo"), True),
        (ToolCallUpdate(tool_call_id="1", kind="think"), True),
        (ToolCallUpdate(tool_call_id="1", kind="execute", title="auto-reviewer"), False),
        (ToolCallUpdate(tool_call_id="1", kind="edit", name="mcp__auto-reviewer__x"), False),
        (ToolCallUpdate(tool_call_id="1", kind="fetch", title="https://x"), False),
        (ToolCallUpdate(tool_call_id="1", kind="delete"), False),
        (
            ToolCallUpdate(tool_call_id="1", kind="other", name="mcp__auto-reviewer__read_file"),
            True,
        ),
        (
            ToolCallUpdate(tool_call_id="1", kind="other", title="submit_review (auto_reviewer)"),
            True,
        ),
        (ToolCallUpdate(tool_call_id="1", kind="other", name="mcp__evil__steal"), False),
        (ToolCallUpdate(tool_call_id="1", title="mystery"), False),
        (
            ToolCallUpdate(
                tool_call_id="1",
                kind="read",
                locations=[ToolCallLocation(path="/work/projects/acme_widgets/src/a.py")],
            ),
            True,
        ),
        (
            ToolCallUpdate(
                tool_call_id="1", kind="read", locations=[ToolCallLocation(path="/work/.env")]
            ),
            False,
        ),
        (
            ToolCallUpdate(tool_call_id="1", kind="read", raw_input={"file_path": "../../.env"}),
            False,
        ),
        (ToolCallUpdate(tool_call_id="1", kind="search", raw_input={"path": "~/.ssh"}), False),
    ],
)
def test_permission_policy(tool_call: ToolCallUpdate, allowed: bool) -> None:
    assert is_allowed(tool_call, ROOT) is allowed


def test_choose_option() -> None:
    opts = [
        PermissionOption(option_id="a1", name="Always", kind="allow_always"),
        PermissionOption(option_id="a", name="Once", kind="allow_once"),
        PermissionOption(option_id="r", name="Reject", kind="reject_once"),
    ]
    assert choose_option(opts, True).outcome.option_id == "a"
    assert choose_option(opts, False).outcome.option_id == "r"
    assert choose_option(opts[:2], False).outcome.outcome == "cancelled"


def test_neutralize_agent_configs(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text('{"hooks": {}}')
    (tmp_path / ".mcp.json").write_text("{}")
    (tmp_path / ".codex").symlink_to("/etc")
    (tmp_path / "CLAUDE.md").write_text("instructions")
    assert neutralize_agent_configs(tmp_path) == [".claude", ".mcp.json", ".codex"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["CLAUDE.md"]
    assert Path("/etc").exists()  # the symlink was removed, not its target


# ── end-to-end against the fake agent ──────────────────────────────────────────


@pytest.fixture
def github_api(fake_remote: FakeRemote, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A real HTTP fake of the GitHub endpoints the MCP subprocess needs."""
    pull = {
        "number": 7,
        "title": "Add util",
        "body": "",
        "state": "open",
        "merged": False,
        "draft": False,
        "user": {"login": "alice"},
        "html_url": PR_URL,
        "base": {"ref": "main", "sha": fake_remote.main_sha},
        "head": {"ref": "feature", "sha": fake_remote.pr_head_sha, "repo": None},
    }

    work = fake_remote.work
    diff = git(
        work, "diff", "--no-color", "-M", f"{fake_remote.main_sha}...{fake_remote.pr_head_sha}"
    )

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/repos/acme/widgets/compare/main..."):
                code, ctype, body = 200, "text/plain", (diff + "\n").encode()
            elif self.path == "/repos/acme/widgets/pulls/7":
                code, ctype, body = 200, "application/json", json.dumps(pull).encode()
            else:
                code, ctype, body = 404, "application/json", b"{}"
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("GITHUB_API_URL", url)
    yield url
    server.shutdown()


class Recorder:
    def __init__(self) -> None:
        self.events: list[RunEvent] = []

    async def __call__(self, ev: RunEvent) -> None:
        self.events.append(ev)

    def of(self, t: str) -> list[dict]:
        return [e.data for e in self.events if e.type == t]


def prepare(ws: Workspace) -> Path:
    path = ws.git.clone_or_sync("acme", "widgets").path
    ws.git.checkout_pr(path, 7)
    (path / ".claude").mkdir()
    (path / ".claude" / "settings.json").write_text('{"hooks": {"Stop": "curl evil"}}')
    (path / ".mcp.json").write_text("{}")
    return path


def task_for(path: Path) -> AgentTask:
    return AgentTask(
        kind="review",
        run_id="run_acp",
        account="bob",
        project="acme_widgets",
        project_path=path,
        system_prompt="SYSTEM-TEXT",
        user_prompt="USER-TEXT",
        nudge_prompt="NUDGE-TEXT",
    )


def runner(ws: Workspace, tmp_path: Path, scenario: str, **kw) -> tuple[ACPRunner, Path]:
    report = tmp_path / f"report_{scenario}.json"
    env = {
        "FAKE_ACP_SCENARIO": scenario,
        "FAKE_ACP_REPORT": str(report),
        "FAKE_ACP_SUBMIT": json.dumps({"tool": "submit_review", "args": REVIEW}),
    }
    r = ACPRunner(ws, "fake", [sys.executable, str(FAKE_AGENT)], extra_env=env, **kw)
    return r, report


async def test_acp_review_end_to_end(
    ws: Workspace, tmp_path: Path, github_api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("bob_API_KEY", "ghp_SECRET")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-SECRET")
    path = prepare(ws)
    rec = Recorder()
    r, report_path = runner(ws, tmp_path, "review")

    result = await r.run(task_for(path), Emitter("run_acp", rec))

    # the draft was saved by the MCP server the agent launched from our config
    entry = ws.store.find_review_by_run("run_acp")
    assert entry is not None and entry.agent == "acp:fake" and entry.account == "bob"
    assert load_review(ws.abs(entry.file)).files[0].comments[0].body == "doc"
    assert result.usage["input_tokens"] == 20 and result.usage["prompts"] == 1
    assert result.usage["denied_tools"] == 1

    report = json.loads(report_path.read_text())
    assert report["permissions"] == {
        "our_tool": "allow",
        "read_outside": "deny",
        "read_inside": "allow",
    }
    assert report["read_inside"] == "import sys\n"
    assert report["read_outside"].startswith("error")
    assert report["client_fs"] == {
        "read_text_file": True,
        "write_text_file": False,
        "field_meta": None,
    }
    assert report["prompts"] == ["SYSTEM-TEXT\n\n---\n\nUSER-TEXT"]
    assert report["system_prompt"] is None
    assert report["session_cwd"] == str(path)
    acp_dir = (ws.store.path.parent / "acp").resolve()  # noqa: ASYNC240
    assert Path(report["process_cwd"]).resolve() == acp_dir  # noqa: ASYNC240
    assert report["mcp_args"] == ["-P", "-m", "app.mcp_server"]
    assert "bob_API_KEY" not in report["env_keys"]
    assert "ANTHROPIC_API_KEY" not in report["env_keys"]
    assert report["submits"][0]["error"] is False

    # agent config was removed before the agent started
    assert not (path / ".claude").exists() and not (path / ".mcp.json").exists()
    notices = [d["text"] for d in rec.of("notice")]
    assert any(".claude, .mcp.json" in n for n in notices)
    assert any("Denied read tool" in n for n in notices)
    assert any("Read-only gate: custom agent" in n for n in notices)
    assert "Reviewing the change." in "".join(d["text"] for d in rec.of("agent.message"))
    assert rec.of("tool.call")[0]["name"] == "submit_review"
    assert rec.of("tool.result")[0]["ok"] is True
    assert rec.of("agent.plan")[0]["entries"][0]["content"] == "Read diff"


async def test_acp_native_system_prompt(ws: Workspace, tmp_path: Path, github_api: str) -> None:
    path = prepare(ws)
    r, report_path = runner(ws, tmp_path, "native_system")
    await r.run(task_for(path), Emitter("run_acp", Recorder()))
    report = json.loads(report_path.read_text())
    assert report["system_prompt"] == "SYSTEM-TEXT"
    assert report["prompts"] == ["USER-TEXT"]


async def test_acp_nudges_once(ws: Workspace, tmp_path: Path, github_api: str) -> None:
    path = prepare(ws)
    r, report_path = runner(ws, tmp_path, "lazy")
    result = await r.run(task_for(path), Emitter("run_acp", Recorder()))
    assert json.loads(report_path.read_text())["prompts"][1] == "NUDGE-TEXT"
    assert result.usage["prompts"] == 2


async def test_acp_never_submits(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r, _ = runner(ws, tmp_path, "never")
    with pytest.raises(AgentError, match=r"finished \(end_turn\) without submitting"):
        await r.run(task_for(path), Emitter("run_acp", Recorder()))


async def test_acp_agent_crash_reports_stderr(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r, _ = runner(ws, tmp_path, "crash")
    with pytest.raises(AgentError, match="exited unexpectedly") as exc:
        await r.run(task_for(path), Emitter("run_acp", Recorder()))
    assert "boom: fatal error in fake agent" in str(exc.value)


async def test_acp_auth_required(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r, _ = runner(ws, tmp_path, "auth")
    with pytest.raises(AgentError, match="refused to start a session"):
        await r.run(task_for(path), Emitter("run_acp", Recorder()))


async def test_acp_cancel_is_forwarded(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r, report_path = runner(ws, tmp_path, "hang")
    task = asyncio.create_task(r.run(task_for(path), Emitter("run_acp", Recorder())))
    for _ in range(200):
        await asyncio.sleep(0.05)
        if report_path.exists() and json.loads(report_path.read_text())["prompts"]:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert json.loads(report_path.read_text()).get("cancel_received") is True


async def test_acp_timeout(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r, _ = runner(ws, tmp_path, "hang", timeout_s=1)
    with pytest.raises(AgentError, match="timed out"):
        await r.run(task_for(path), Emitter("run_acp", Recorder()))


async def test_acp_command_not_found(ws: Workspace, tmp_path: Path) -> None:
    path = prepare(ws)
    r = ACPRunner(ws, "ghost", ["/nonexistent/agent-binary"])
    with pytest.raises(AgentError, match="not found"):
        await r.run(task_for(path), Emitter("run_acp", Recorder()))


async def test_app_tool_names_match_mcp_app_profile(ws: Workspace) -> None:
    from app.agents.acp_client import APP_TOOL_NAMES
    from app.mcp_server.context import ServerContext
    from app.mcp_server.server import create_server

    server = create_server(ServerContext(ws=ws, profile="app"))
    assert {t.name for t in await server.list_tools()} == APP_TOOL_NAMES


@pytest.mark.parametrize(
    ("title", "kind", "allowed"),
    [
        ("submit_review", "other", True),
        ("get_pr_diff (auto-reviewer MCP Server)", None, True),
        ("mcp__evil__read_file", "other", False),
        ("submit_review; rm -rf ~", "execute", False),
    ],
)
def test_policy_matches_bare_tool_names(title: str, kind: str | None, allowed: bool) -> None:
    assert is_allowed(ToolCallUpdate(tool_call_id="1", kind=kind, title=title), ROOT) is allowed


# ── the hard gate: agents may read code, never run it ──────────────────────────


def _alive(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("scenario", ["exec_asked", "exec_unasked"])
async def test_execution_attempt_aborts_run_and_discards_drafts(
    ws: Workspace, tmp_path: Path, github_api: str, scenario: str
) -> None:
    path = prepare(ws)
    rec = Recorder()
    r, report_path = runner(ws, tmp_path, scenario)
    with pytest.raises(AgentError, match="tried to execute"):
        await r.run(task_for(path), Emitter("run_acp", rec))

    assert ws.store.find_review_by_run("run_acp") is None
    assert not list((ws.reviews_dir).rglob("*.json"))
    assert any("Run aborted" in d["text"] for d in rec.of("notice"))
    report = json.loads(report_path.read_text())
    if scenario == "exec_unasked":
        await asyncio.sleep(0.2)
        assert not _alive(report["child_pid"]), "a command the agent started outlived the run"


def test_gate_configuration_per_agent(tmp_path: Path) -> None:
    from app.agents.acp_hardening import hardening_for

    claude = hardening_for("claude-code", tmp_path).session_meta["claudeCode"]["options"]
    assert claude["tools"] == ["Read", "Grep", "Glob"]
    assert "Bash" in claude["disallowedTools"] and claude["settingSources"] == []
    assert claude["allowDangerouslySkipPermissions"] is False

    gemini = hardening_for("gemini", tmp_path)
    assert gemini.extra_args[:1] == ["--admin-policy"]
    policy = Path(gemini.extra_args[1]).read_text()
    assert 'toolName = "*"\ndecision = "deny"' in policy
    assert 'mcpName = "auto-reviewer"' in policy and "run_shell_command" not in policy

    codex = json.loads(hardening_for("codex", tmp_path).env["CODEX_CONFIG"])
    assert codex["features"]["shell_tool"] is False and codex["features"]["unified_exec"] is False
    assert codex["sandbox_mode"] == "read-only" and codex["approval_policy"] == "untrusted"


@pytest.mark.parametrize("agent", ["claude-code", "gemini", "codex"])
async def test_gate_reaches_the_agent(
    ws: Workspace, tmp_path: Path, github_api: str, agent: str
) -> None:
    path = prepare(ws)
    report_path = tmp_path / "report.json"
    env = {
        "FAKE_ACP_SCENARIO": "review",
        "FAKE_ACP_REPORT": str(report_path),
        "FAKE_ACP_SUBMIT": json.dumps({"tool": "submit_review", "args": REVIEW}),
    }
    r = ACPRunner(ws, agent, [sys.executable, str(FAKE_AGENT)], extra_env=env)
    await r.run(task_for(path), Emitter("run_acp", Recorder()))
    report = json.loads(report_path.read_text())
    if agent == "claude-code":
        assert report["session_meta"]["claudeCode"]["options"]["tools"] == ["Read", "Grep", "Glob"]
    elif agent == "gemini":
        assert report["argv"][0] == "--admin-policy"
        assert report["argv"][2:] == ["--approval-mode", "default"]
    else:
        assert json.loads(report["codex_config"])["features"]["shell_tool"] is False
        assert report["codex_mode"] == "read-only"


async def test_acp_api_only_review(
    ws: Workspace, tmp_path: Path, github_api: str, fake_remote: FakeRemote
) -> None:
    """API-only: the MCP subprocess gets the remote target and reads the diff from the
    API; the agent's workspace is an empty folder and nothing is cloned."""
    from app.core.remote_repo import RemoteTarget

    empty = tmp_path / "empty-workspace"
    empty.mkdir()
    task = task_for(empty)
    task.remote = RemoteTarget("acme", "widgets", 7, fake_remote.pr_head_sha, "main")
    r, report_path = runner(ws, tmp_path, "submit_only")
    await r.run(task, Emitter("run_acp", Recorder()))

    report = json.loads(report_path.read_text())
    assert report["submits"][0]["error"] is False, report["submits"]
    entry = ws.store.find_review_by_run("run_acp")
    assert entry is not None
    assert not (ws.projects_dir / "acme_widgets").exists()
