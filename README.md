# Auto Reviewer

A local web app that uses an LLM agent to:

- **Review** GitHub pull requests: a general review plus inline comments, edited by you and posted to GitHub as a single review.
- **Contribute**: draft an issue comment that asks to be assigned and includes a short proposed approach, edited by you and posted to GitHub.

The agent runs through **ACP** (Claude Code, Codex, Gemini CLI or any ACP agent) or in **API-key mode** (Pydantic AI). Its tools live in an **MCP server** that also works as a standalone addon.

See [IMPLEMENTATION.md](IMPLEMENTATION.md) for the full design and phase plan.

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

## Use the MCP server as an addon

The tools the app's agents use are also available to any MCP client (Claude Code, Claude Desktop, …). Standalone, the server runs in the **addon** profile: all tools, including clone/checkout and `post_review` / `post_issue_comment`, acting as the active account from Settings (or `AUTO_REVIEWER_ACCOUNT`). Drafts it creates show up in the web app's history.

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
| `AUTO_REVIEWER_PROFILE` | `addon` (default): every tool. `app`: read-only + submit only (used for the app's own agent runs) |
| `AUTO_REVIEWER_ACCOUNT` | GitHub username to act as; defaults to the active account. Its token is read from `.env` |
| `AUTO_REVIEWER_RUN_ID` | Set by the app to link a submitted draft to an agent run |
| `AUTO_REVIEWER_AGENT` | Label recorded on drafts, e.g. `acp:claude-code` |

The HTTP endpoint only accepts `localhost` / `127.0.0.1` hosts and origins (DNS-rebinding protection), since it can publish to GitHub.

## Developer CLI

Run a workflow without the web UI (uses the agent from Settings; `--provider/--model` override API-key mode for one run):

```bash
cd backend
uv run python -m app.cli review https://github.com/owner/repo/pull/123 -v
uv run python -m app.cli issue  https://github.com/owner/repo/issues/45 --account your-username
uv run python -m app.cli review <pr-url> --provider openrouter --model anthropic/claude-sonnet-5-5
```
