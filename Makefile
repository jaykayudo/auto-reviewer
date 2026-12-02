.PHONY: install dev backend web mcp test test-network lint format

BACKEND_PORT ?= 8000

install:
	cd backend && uv sync
	cd web && pnpm install

# Run backend and web together; Ctrl-C stops both.
dev:
	@trap 'kill 0' INT TERM; \
	$(MAKE) backend & \
	$(MAKE) web & \
	wait

backend:
	cd backend && uv run uvicorn app.main:app --reload --port $(BACKEND_PORT)

web:
	cd web && pnpm dev

# MCP server over stdio (available from Phase 2)
mcp:
	cd backend && uv run python -m app.mcp_server

test:
	cd backend && uv run pytest

# Real-GitHub smoke test (clone + checkout + diff). Override with SMOKE_PR_URL=...
test-network:
	cd backend && RUN_NETWORK_TESTS=1 uv run pytest tests/test_network_smoke.py -s

lint:
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd web && pnpm lint

format:
	cd backend && uv run ruff check --fix . && uv run ruff format .
