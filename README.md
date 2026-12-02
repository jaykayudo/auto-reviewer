# Auto Reviewer

A local web app that uses an LLM agent to:

- **Review** GitHub pull requests: a general review plus inline comments, edited by you and posted to GitHub as a single review.
- **Contribute**: draft an issue comment that asks to be assigned and includes a short proposed approach, edited by you and posted to GitHub.

The agent runs through **ACP** (Claude Code, Codex, Gemini CLI or any ACP agent) or in **API-key mode** (Pydantic AI). Its tools live in an **MCP server** that also works as a standalone addon.

## Layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI app, MCP server and agent runners (Python, uv) |
| `web/` | Next.js frontend (pnpm) |
| `projects/` | Cloned repositories, `{owner}_{repo}` (gitignored) |
| `reviews/` | Generated reviews, `{owner}_{repo}/PR_{n}_{ts}.json` (gitignored) |
| `issues/` | Generated issue comments, `{owner}_{repo}/ISSUE_{n}_{ts}.md` (gitignored) |
| `backend/data/data.json` | App state: accounts, settings, history (gitignored) |

## Requirements

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node 20+ and [pnpm](https://pnpm.io/)
- `git`

## Setup

```bash
cp .env.example .env          # add {username}_API_KEY tokens (and LLM keys for API mode)
cp web/.env.example web/.env.local
make install
make dev                      # backend on :8000, web on :3000
```

Other targets: `make backend`, `make web`, `make test`, `make lint`, `make format`.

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
| `GET/PUT /api/settings`, `GET /api/settings/health` | Agent mode, ACP agent, API provider and model, diff options; readiness check |
| `POST /api/reviews` `{url, instructions?}` | Start a review run, returns `{run_id}` |
| `GET /api/reviews`, `GET/PUT /api/reviews/{id}` | History, a draft, and edits (texts, severities, include flags) |
| `POST /api/reviews/{id}/publish` `{event?}`, `POST /api/reviews/{id}/regenerate` | Post as one GitHub review; run again |
| `POST /api/issues`, `GET /api/issues`, `GET/PUT /api/issues/{id}`, `…/publish`, `…/regenerate` | The same for issue comments |
| `GET /api/runs`, `GET /api/runs/{id}`, `POST /api/runs/{id}/cancel` | Runs in progress or recently finished |
| `GET /api/runs/{id}/events` | **Server-Sent Events**: every step, tool call and agent message, replayable with `Last-Event-ID` |
| `GET /api/projects` | Cloned repositories |

Published drafts are locked (409). Bad links return 422, and GitHub failures return 502 with GitHub's message.
