from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.core.workspace import Workspace
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_dirs()

    # MCP over streamable HTTP at /mcp (addon profile, follows the active account).
    # Its routes are added directly so /mcp works without a trailing-slash redirect;
    # the session manager must run inside our lifespan since mounted lifespans don't.
    mcp = create_server(ServerContext(ws=Workspace.default(), profile="addon"))
    mcp_http = mcp.streamable_http_app(streamable_http_path="/mcp")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Auto Reviewer", version="0.1.0", lifespan=lifespan)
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
