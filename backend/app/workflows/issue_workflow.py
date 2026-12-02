"""Draft an assignment-request comment for an issue.

metadata → prechecks → [repo lock] sync → checkout default branch → agent → draft
"""

import re
from typing import Any

from app.agents.base import AgentRunner, AgentTask
from app.agents.prompts import render
from app.core.accounts import resolve_token
from app.core.drafts import load_issue_comment_draft, update_issue_comment_draft
from app.core.git_service import GitError
from app.core.github_client import Comment, GitHubClient, GitHubError, Issue
from app.core.models import IssueCommentEntry, IssuePrechecks, Project
from app.core.url_parser import parse_issue_url
from app.core.utils import utc_now
from app.core.workspace import Workspace
from app.runs.events import Emitter
from app.workflows.common import (
    WorkflowError,
    explain_git_error,
    explain_github_error,
    git_call,
    neutralize_tag,
    repo_lock,
    resolve_runner,
    run_with_events,
    step,
)

MAX_PROMPT_COMMENTS = 30
MAX_COMMENT_CHARS = 1_500

# Phrases people use to claim an issue.
ASSIGN_REQUEST_RE = re.compile(
    r"/assign\b|\bassign (?:it |this )?to me\b|\bplease assign\b|\bbe assigned\b"
    r"|\bcan i (?:work on|take|pick up|tackle|handle)\b"
    r"|\bi(?:'d| would) (?:like|love) to (?:work on|take|tackle|handle|pick up)\b"
    r"|\bi(?:'ll| will| can) (?:work on|take|pick up|tackle) (?:this|it)\b"
    r"|\bmay i (?:work on|take)\b",
    re.IGNORECASE,
)


def _date(c: Comment) -> str:
    return c.created_at.date().isoformat() if c.created_at else "unknown date"


def compute_prechecks(
    issue: Issue, comments: list[Comment], timeline: list[dict[str, Any]], account: str | None
) -> IssuePrechecks:
    me = (account or "").lower()
    pc = IssuePrechecks(state="closed" if issue.state == "closed" else "open")
    pc.assignees = list(issue.assignees)

    own_requests = []
    for c in comments:
        if not c.author or not ASSIGN_REQUEST_RE.search(c.body):
            continue
        if c.author.lower() == me:
            own_requests.append(c)
        elif c.author.lower() not in {a.lower() for a in issue.assignees}:
            pc.competing_requests.append(f"@{c.author} ({_date(c)})")

    for ev in timeline:
        if ev.get("event") != "cross-referenced":
            continue
        src = (ev.get("source") or {}).get("issue") or {}
        if "pull_request" in src and src.get("state") == "open":
            user = (src.get("user") or {}).get("login", "unknown")
            repo = (src.get("repository") or {}).get("full_name", "")
            pc.linked_prs.append(f"{repo}#{src.get('number')} by @{user}".lstrip())

    if pc.state == "closed":
        pc.warnings.append("This issue is closed")
    if me and me in {a.lower() for a in pc.assignees}:
        pc.warnings.append("You are already assigned to this issue")
    elif pc.assignees:
        pc.warnings.append("Already assigned to " + ", ".join(f"@{a}" for a in pc.assignees))
    if pc.competing_requests:
        n = len(pc.competing_requests)
        pc.warnings.append(f"{n} other{'s' if n > 1 else ''} already asked to work on this")
    if pc.linked_prs:
        pc.warnings.append("Open pull requests already reference this issue")
    if own_requests:
        pc.warnings.append(f"You already asked to be assigned on {_date(own_requests[-1])}")
    return pc


async def run_issue(
    ws: Workspace,
    *,
    run_id: str,
    issue_url: str,
    account: str | None,
    emit: Emitter,
    instructions: str | None = None,
    runner: AgentRunner | None = None,
) -> IssueCommentEntry:
    async def body() -> IssueCommentEntry:
        return await _issue(ws, run_id, issue_url, account, emit, instructions, runner)

    return await run_with_events(emit, "issue", issue_url, account, body)


async def _issue(
    ws: Workspace,
    run_id: str,
    issue_url: str,
    account: str | None,
    emit: Emitter,
    instructions: str | None,
    runner: AgentRunner | None,
) -> IssueCommentEntry:
    token = resolve_token(account).token if account else None

    async with step(emit, "metadata", "Fetch issue") as info:
        ref = parse_issue_url(issue_url)
        try:
            async with GitHubClient(token) as gh:
                issue = await gh.get_issue(ref.owner, ref.repo, ref.number)
                if issue.is_pull_request:
                    raise WorkflowError("That link is a pull request; use the Review tab instead")
                comments = await gh.list_issue_comments(ref.owner, ref.repo, ref.number)
                try:
                    timeline = await gh.list_issue_timeline(ref.owner, ref.repo, ref.number)
                except GitHubError:
                    timeline = []  # optional context; not worth failing the run
        except GitHubError as e:
            raise explain_github_error(e, f"{ref.owner}/{ref.repo}#{ref.number}", account) from e
        info.update(title=issue.title, comments=len(comments))

    async with step(emit, "prechecks", "Check issue status") as info:
        prechecks = compute_prechecks(issue, comments, timeline, account)
        info["warnings"] = len(prechecks.warnings)
    await emit("precheck", **prechecks.model_dump())

    async with step(emit, "agent_setup", "Prepare agent") as info:
        runner = resolve_runner(ws, runner)
        info["agent"] = runner.label

    async with repo_lock(ref.slug):
        async with step(emit, "sync", "Clone or update repository") as info:
            try:
                sync = await git_call(ws.git.clone_or_sync, ref.owner, ref.repo, token)
            except GitError as e:
                raise explain_git_error(e, f"{ref.owner}/{ref.repo}", account) from e
            ws.store.upsert_project(
                ref.slug,
                Project(
                    owner=ref.owner,
                    repo=ref.repo,
                    path=ws.rel(sync.path),
                    default_branch=sync.default_branch,
                    last_synced_at=utc_now(),
                ),
            )
            info["cloned"] = sync.cloned

        async with step(emit, "checkout", "Check out default branch") as info:
            info["branch"] = await git_call(ws.git.checkout_default_branch, sync.path, token)

        recent = comments[-MAX_PROMPT_COMMENTS:]
        task = AgentTask(
            kind="issue",
            run_id=run_id,
            account=account,
            project=ref.slug,
            project_path=sync.path,
            system_prompt=render("issue_system"),
            user_prompt=render(
                "issue_task",
                issue_url=ref.url,
                owner=ref.owner,
                repo=ref.repo,
                project=ref.slug,
                account=account,
                title=issue.title,
                author=issue.author,
                labels=issue.labels,
                body=neutralize_tag(issue.body, "issue_body"),
                comments=[
                    {
                        "author": c.author or "unknown",
                        "date": _date(c),
                        "body": neutralize_tag(c.body[:MAX_COMMENT_CHARS], "comment"),
                    }
                    for c in recent
                ],
                prechecks=prechecks,
                instructions=instructions,
            ),
            nudge_prompt=render("issue_nudge", issue_url=ref.url),
        )
        async with step(emit, "agent", "Agent drafting comment") as info:
            result = await runner.run(task, emit)
            info["usage"] = result.usage

    entry = ws.store.find_issue_comment_by_run(run_id)
    if entry is None:
        raise WorkflowError("The agent did not submit a comment")
    _, doc, _ = load_issue_comment_draft(ws, entry.id)
    # Computed prechecks are authoritative; keep the agent's extra warnings after them.
    warnings = list(prechecks.warnings)
    warnings += [w for w in doc.prechecks.warnings if w not in warnings]
    merged = prechecks.model_copy(update={"warnings": warnings})
    update_issue_comment_draft(
        ws, doc.model_copy(update={"prechecks": merged, "instructions": instructions})
    )
    return ws.store.get_issue_comment(entry.id)
