"""Review a pull request: deterministic prep (backend) + agent review (hybrid).

metadata → [repo lock] sync → checkout → diff → agent → draft
API-only:   metadata → diff (GitHub API) → agent (reads through the API) → draft
"""

import contextlib
import shutil
from pathlib import Path

from app.agents.base import AgentRunner, AgentTask
from app.agents.prompts import render
from app.core.accounts import resolve_token
from app.core.diff_parser import ParsedDiff, parse_diff
from app.core.drafts import load_review_draft, update_review_draft
from app.core.git_service import GitError
from app.core.github_client import GitHubClient, GitHubError
from app.core.linked_issues import MAX_ISSUE_BODY_CHARS, find_linked_issues, issue_label
from app.core.models import LinkedIssue, Project, ReviewEntry
from app.core.remote_repo import RemoteRepo, RemoteTarget
from app.core.url_parser import parse_pr_url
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

# Very large PRs: list at most this many files in the prompt (the agent can still
# fetch the full list and every file's diff with tools).
MAX_PROMPT_FILES = 300


def _parse(diff_text: str, globs: list[str], info: dict) -> tuple[ParsedDiff, int]:
    parsed = parse_diff(diff_text, globs)
    if not parsed.files:
        raise WorkflowError("The pull request has no changes against its base branch")
    size = parsed.annotated_size()
    info.update(files=len(parsed.files), chars=size)
    return parsed, size


async def run_review(
    ws: Workspace,
    *,
    run_id: str,
    pr_url: str,
    account: str | None,
    emit: Emitter,
    instructions: str | None = None,
    runner: AgentRunner | None = None,
    api_only: bool = False,
) -> ReviewEntry:
    async def body() -> ReviewEntry:
        return await _review(ws, run_id, pr_url, account, emit, instructions, runner, api_only)

    return await run_with_events(emit, "review", pr_url, account, body)


async def _review(
    ws: Workspace,
    run_id: str,
    pr_url: str,
    account: str | None,
    emit: Emitter,
    instructions: str | None,
    runner: AgentRunner | None,
    api_only: bool,
) -> ReviewEntry:
    token = resolve_token(account).token if account else None
    settings = ws.store.get_settings()

    async with step(emit, "metadata", "Fetch pull request") as info:
        ref = parse_pr_url(pr_url)
        what = f"{ref.owner}/{ref.repo}#{ref.number}"
        try:
            async with GitHubClient(token) as gh:
                pull = await gh.get_pull(ref.owner, ref.repo, ref.number)
                linked = await find_linked_issues(gh, ref.owner, ref.repo, ref.number, pull.body)
        except GitHubError as e:
            raise explain_github_error(e, what, account) from e
        state = "merged" if pull.merged else pull.state
        info.update(
            title=pull.title,
            author=pull.author,
            state=state,
            linked_issues=[f"{issue_label(i, ref.owner, ref.repo)} {i.title}" for i in linked],
        )
    if state != "open":
        await emit("notice", text=f"This pull request is {state}. Reviewing it anyway.")

    async with step(emit, "agent_setup", "Prepare agent") as info:
        runner = resolve_runner(ws, runner)
        info["agent"] = runner.label

    remote: RemoteTarget | None = None
    scratch: Path | None = None
    # API-only runs read through the GitHub API; there's no shared working tree to lock
    async with contextlib.nullcontext() if api_only else repo_lock(ref.slug):
        if api_only:
            remote = RemoteTarget(ref.owner, ref.repo, ref.number, pull.head_sha, pull.base_ref)
            head_sha = pull.head_sha
            async with step(emit, "diff", "Fetch diff from GitHub") as info:
                try:
                    diff_text = await RemoteRepo(remote, token).diff_text()
                except GitHubError as e:
                    raise explain_github_error(e, what, account) from e
                parsed, size = _parse(diff_text, settings.diff_exclude_globs, info)
            # the agent's workspace is empty: it reads code through our tools
            scratch = ws.store.path.parent / "remote" / run_id
            scratch.mkdir(parents=True, exist_ok=True)
            project_path = scratch
        else:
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

            async with step(emit, "checkout", f"Check out PR #{ref.number}") as info:
                try:
                    head_sha = await git_call(ws.git.checkout_pr, sync.path, ref.number, token)
                except GitError as e:
                    raise explain_git_error(e, what, account) from e
                info["head_sha"] = head_sha
                if head_sha != pull.head_sha:
                    info["note"] = "the PR head moved while preparing; reviewing the fetched commit"

            async with step(emit, "diff", "Compute diff") as info:
                diff_text = await git_call(
                    ws.git.pr_diff, sync.path, pull.base_ref, ref.number, token
                )
                parsed, size = _parse(diff_text, settings.diff_exclude_globs, info)
            project_path = sync.path

        task = AgentTask(
            kind="review",
            run_id=run_id,
            account=account,
            project=ref.slug,
            project_path=project_path,
            remote=remote,
            system_prompt=render("review_system"),
            user_prompt=render(
                "review_task",
                pr_url=ref.url,
                owner=ref.owner,
                repo=ref.repo,
                project=ref.slug,
                head_sha=head_sha,
                title=pull.title,
                author=pull.author,
                base_ref=pull.base_ref,
                head_ref=pull.head_ref,
                state="merged" if pull.merged else pull.state,
                body=neutralize_tag(pull.body, "pr_description"),
                files=parsed.files[:MAX_PROMPT_FILES],
                more_files=max(0, len(parsed.files) - MAX_PROMPT_FILES),
                diff=parsed.annotated() if size <= settings.review_max_diff_chars else None,
                diff_chars=size,
                instructions=instructions,
                api_only=api_only,
                linked_issues=[
                    {
                        "ref": issue_label(i, ref.owner, ref.repo),
                        "title": neutralize_tag(i.title, "linked_issue"),
                        "state": i.state,
                        "body": neutralize_tag(i.body[:MAX_ISSUE_BODY_CHARS], "linked_issue"),
                        "truncated": len(i.body) > MAX_ISSUE_BODY_CHARS,
                    }
                    for i in linked
                ],
            ),
            nudge_prompt=render("review_nudge", pr_url=ref.url),
        )
        try:
            async with step(emit, "agent", "Agent review") as info:
                result = await runner.run(task, emit)
                info["usage"] = result.usage
        finally:
            if scratch is not None:
                shutil.rmtree(scratch, ignore_errors=True)

    entry = ws.store.find_review_by_run(run_id)
    if entry is None:  # runners raise first; this guards against a misbehaving one
        raise WorkflowError("The agent did not submit a review")
    _, doc, _ = load_review_draft(ws, entry.id)
    agent = doc.agent.model_copy(update={"usage": result.usage}) if doc.agent else None
    pr = doc.pr.model_copy(
        update={
            "linked_issues": [
                LinkedIssue(
                    owner=i.owner,
                    repo=i.repo,
                    number=i.number,
                    title=i.title,
                    state=i.state,
                    url=i.url,
                )
                for i in linked
            ]
        }
    )
    update_review_draft(
        ws,
        doc.model_copy(
            update={"instructions": instructions, "agent": agent, "pr": pr, "api_only": api_only}
        ),
    )
    return ws.store.get_review(entry.id)
