from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import accounts, issues, projects, reviews, runs
from app.api import settings as settings_api
from app.api.errors import install_error_handlers
from app.config import get_settings
from app.core.workspace import Workspace
from app.logging_setup import configure_logging, get_logger
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server
from app.runs.manager import RunManager


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()

    # MCP over streamable HTTP at /mcp (addon profile, follows the active account).
    # Its routes are added directly so /mcp works without a trailing-slash redirect;
    # the session manager must run inside our lifespan since mounted lifespans don't.
    mcp = create_server(ServerContext(ws=Workspace.from_env(), profile="addon"))
    mcp_http = mcp.streamable_http_app(streamable_http_path="/mcp")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        if removed := Workspace.from_env().git.cleanup_partial_clones():
            get_logger("startup").info("removed interrupted clones: %s", ", ".join(removed))
        async with mcp.session_manager.run():
            yield
            await app.state.runs.shutdown()

    app = FastAPI(title="Auto Reviewer", version="0.1.0", lifespan=lifespan)
    app.state.runs = RunManager()
    install_error_handlers(app)
    for module in (accounts, settings_api, projects, reviews, issues, runs):
        app.include_router(module.router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    app.router.routes.extend(mcp_http.routes)
    return app


app = create_app()
