# Auto Reviewer

A local web app that uses an LLM agent to:

- **Review** GitHub pull requests: a general review plus inline comments, which you edit and then post to GitHub as a single review.
- **Contribute**: draft an issue comment that asks to be assigned, with a short proposed approach, which you edit and then post.

Nothing reaches GitHub until you click Send. Agents only read code: they never run, build or test the project they review.

The agent runs through **ACP** (Claude Code, Codex, Gemini CLI or any ACP agent, using its own login) or in **API-key mode** (Pydantic AI with a provider key). Its tools live in an **MCP server** that also works as a standalone addon.

![Review editor: general review, per-file comments with diff context, and the Send bar](docs/screenshots/review-editor.png)

| Live progress | Contribute: assignment request with pre-checks |
|---|---|
| ![Run progress](docs/screenshots/review-progress.png) | ![Issue comment editor](docs/screenshots/contribute-editor.png) |

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node 20+ and [pnpm](https://pnpm.io/) (Node is also needed for ACP agents, which run through `npx`)
- `git`

## Setup

```bash
cp .env.example .env              # GitHub tokens, and LLM keys if you use API-key mode
cp web/.env.example web/.env.local
make install
make dev                          # backend on :8000, web on :3000
```

Open http://localhost:3000, go to **Settings** and add your GitHub username. Its token is read from `.env` as `{username}_API_KEY` (for usernames with `-`, the uppercase form with `_` also works, e.g. `MY_USER_API_KEY`). **Verify tokens** checks that each token belongs to its account.

**Token permissions.** A classic token with the `repo` scope (or `public_repo` for public repositories only), or a fine-grained token with *Contents: read*, *Pull requests: read and write* and *Issues: read and write* on the repositories you work with. Public repositories can be reviewed without any token, but nothing can be posted.

Then pick the agent in **Settings → Agent** (see [Agents](#agents)). The **Readiness** panel shows what's missing.

## Using it

**Review.** Paste a pull request link (optionally with extra instructions). The app clones or updates the repository in `projects/`, checks out the PR, computes the diff and runs the agent; progress streams live. When it's done, the draft opens:

- Edit the general review and each inline comment (markdown, with preview), change severities, or leave comments out. Each comment shows the diff lines it points at. Edits save automatically.
- Linked issues (closing keywords, sidebar links or issue URLs in the PR description) are given to the agent so it can check the change against them.
- **API only (no clone)**, a switch under the link box that's off by default for every review: the pull request is read through the GitHub API instead of being cloned. The diff comes from GitHub's compare API at the reviewed commit, and the agent reads files, listings and history through the API. It's useful for very large repositories or when you want nothing on disk. The trade-offs: it's slower, it uses API rate limit (a token is strongly recommended), and code search only finds literal text on the default branch.
- Pick the review type (Comment, Approve or Request changes; the last two are disabled on your own PR) and **Send to GitHub**. It's posted as one review; comments on lines outside the diff go into the summary. Published drafts are locked; **Regenerate** creates a new one.

**Contribute.** Paste an issue link. Before drafting, the app checks whether the issue is closed, assigned, already requested by someone else, or has open pull requests, and shows these as warnings. The agent reads the contributing guidelines and the relevant code, then drafts a short comment with a proposed approach. Edit it and **Post comment**.

**History.** Each tab lists its drafts and published items, plus runs in progress.

**Settings.** GitHub accounts (the header switcher changes which one is active), the agent with a **Test agent** button (ACP: starts the agent and opens a session without sending a prompt, so nothing is billed; API key: one tiny model request), how much of the diff the agent gets up front, files to skip (lockfiles, build output), and **Cloned repositories**: disk usage, **Clean up** (`git gc`) and **Delete clone** (drafts are kept).

## Where things are stored

| Path | Contents |
|---|---|
| `backend/` | FastAPI app, MCP server and agent runners (Python, uv) |
| `web/` | Next.js frontend (pnpm) |
| `projects/` | Cloned repositories, `{owner}_{repo}` (gitignored) |
| `reviews/` | Review drafts, `{owner}_{repo}/PR_{n}_{ts}.json` (gitignored) |
| `issues/` | Issue comment drafts, `{owner}_{repo}/ISSUE_{n}_{ts}.md` (gitignored) |
| `backend/data/data.json` | Accounts, settings and history (gitignored) |

## Agents

Choose the agent in Settings.

**ACP mode (default)** drives an external coding agent with its own login, so no API key is needed. It runs through `npx`, so Node 20+ is required. Log in once with the agent's own CLI:

| Agent | Package | Login |
|---|---|---|
| Claude Code | `@agentclientprotocol/claude-agent-acp` | your Claude Code login (run `claude` once) |
| Codex | `@agentclientprotocol/codex-acp` | `codex login` (ChatGPT) |
| Gemini CLI | `@google/gemini-cli --acp` | run `gemini` once and sign in with Google |

### Agents never run the code they review

Agents only read code. They never build, test, install or execute the project, and this is enforced in layers:

1. **Execution tools are removed.** Claude Code gets only `Read`/`Grep`/`Glob` and loads no settings files (so no saved allow-rules or hooks). Gemini gets an admin policy that denies every tool except read-only ones and ours. Codex runs with shell, exec, browser, hooks, plugins and apps switched off and a read-only sandbox.
2. **Execution requests are refused.** So are edits, file writes, web fetches and reads outside the checkout.
3. **Tripwire:** if an agent starts a command anyway, asked or not, its whole process group is killed, the run fails and anything it submitted is discarded.
4. **Prompts** forbid running anything. In API-key mode the agent only has our read-only tools, so it has no way to execute anything.

Agent config files in the checked-out PR (`.claude/`, `.mcp.json`, `.gemini/`, `.codex/`) are also removed before the agent starts, and neither GitHub tokens nor LLM API keys are passed to it.

**API-key mode** uses Pydantic AI with a key from `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` or `GEMINI_API_KEY`).

## Use the MCP server as an addon

The tools the app's agents use are also available to any MCP client (Claude Code, Claude Desktop, …). Standalone, the server runs in the **addon** profile: the same tools plus clone/checkout, acting as the active account from Settings (or `AUTO_REVIEWER_ACCOUNT`). Drafts it creates show up in the web app's history.

**No MCP tool can post to GitHub.** Submitting only saves a draft file, and the server's GitHub client is read-only. Reviews and comments reach GitHub only when you publish them from the web app.

**Claude Code** (stdio):

```bash
claude mcp add auto-reviewer -- uv --directory "/absolute/path/to/auto_reviewer/backend" run python -m app.mcp_server
```

or over HTTP while `make backend` is running:

```bash
claude mcp add --transport http auto-reviewer http://localhost:8000/mcp
```

**Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "auto-reviewer": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/auto_reviewer/backend", "run", "python", "-m", "app.mcp_server"]
    }
  }
}
```

| Env var | Meaning |
|---|---|
| `AUTO_REVIEWER_PROFILE` | `addon` (default): read + submit tools plus clone/checkout. `app`: read + submit only (used for the app's own agent runs) |
| `AUTO_REVIEWER_ACCOUNT` | GitHub username to act as; defaults to the active account. Its token is read from `.env` |
| `AUTO_REVIEWER_RUN_ID` | Set by the app to link a submitted draft to an agent run |
| `AUTO_REVIEWER_AGENT` | Label recorded on drafts, e.g. `acp:claude-code` |

The HTTP endpoint only accepts `localhost` / `127.0.0.1` hosts and origins (DNS-rebinding protection).

## Developer CLI

Run a workflow without the web UI (uses the agent from Settings; `--provider/--model` override API-key mode for one run):

```bash
cd backend
uv run python -m app.cli review https://github.com/owner/repo/pull/123 -v
uv run python -m app.cli issue  https://github.com/owner/repo/issues/45 --account your-username
uv run python -m app.cli review <pr-url> --provider openrouter --model anthropic/claude-sonnet-5-5
```

## HTTP API

The backend serves a JSON API at `http://localhost:8000/api`. Interactive docs are at `/docs`.

| Endpoint | Purpose |
|---|---|
| `GET/POST /api/accounts`, `DELETE /api/accounts/{username}`, `PUT /api/accounts/active` | GitHub accounts and token status (tokens are never returned) |
| `GET/PUT /api/settings`, `GET /api/settings/health`, `POST /api/settings/test-agent` | Agent mode, ACP agent, API provider and model, diff options; readiness check; test the configured agent |
| `POST /api/reviews` `{url, instructions?, api_only?}` | Start a review run, returns `{run_id}`. `api_only` reads the PR through the GitHub API without cloning |
| `GET /api/reviews`, `GET/PUT /api/reviews/{id}`, `GET /api/reviews/{id}/snippets` | History, a draft, edits (texts, severities, include flags), and the diff lines around each comment |
| `POST /api/reviews/{id}/publish` `{event?}`, `POST /api/reviews/{id}/regenerate` | Post as one GitHub review; run again |
| `POST /api/issues`, `GET /api/issues`, `GET/PUT /api/issues/{id}`, `…/publish`, `…/regenerate` | The same for issue comments |
| `GET /api/runs`, `GET /api/runs/{id}`, `POST /api/runs/{id}/cancel` | Runs in progress or recently finished |
| `GET /api/runs/{id}/events` | **Server-Sent Events**: every step, tool call and agent message, replayable with `Last-Event-ID` |
| `GET /api/projects`, `POST /api/projects/{slug}/gc`, `DELETE /api/projects/{slug}` | Cloned repositories with disk usage; clean up; delete a clone (409 while a run uses it) |

Published drafts are locked (409). Bad links return 422, and GitHub failures return 502 with GitHub's message.

## Troubleshooting

| Message | What to do |
|---|---|
| *GitHub can't find owner/repo#n. If it's private…* | The repository is private (or the link is wrong). Make sure the active account's token can access it. |
| *GitHub rejected @user's token* | The token expired or was revoked. Create a new one and update `{username}_API_KEY` in `.env` (no restart needed). |
| *GitHub's API rate limit was reached* | Wait until the reset time shown. Without a token the limit is 60 requests an hour; adding an account raises it to 5,000. |
| *Git couldn't access owner/repo* | Same as above: a private repository needs a token with access. Git never falls back to your system's saved credentials. |
| *The agent refused to start a session… needs authentication* | Log in once with the agent's own CLI (`claude`, `codex login`, `gemini`). **Settings → Test agent** checks it without starting a review. |
| *The agent tried to execute …* | The read-only gate stopped the run and discarded its draft. Run it again; if it keeps happening with Codex or a custom agent, use API-key mode. |
| *The agent finished without submitting a result* | The model didn't call its submit tool, even after a reminder. Regenerate, or try another model. |
| A run is stuck or the UI shows *Lost the connection* | Runs are kept in memory for an hour after they finish and don't survive a backend restart. Start it again. |

The backend logs one line per run (start, failed steps, outcome with duration), tagged `run=…`.

## Development

```bash
make test           # backend tests (offline)
make test-network   # clone + checkout + diff against real GitHub
make lint           # ruff + eslint
cd web && pnpm build
```
