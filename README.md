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
