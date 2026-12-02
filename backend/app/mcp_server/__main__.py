"""stdio entry point: ``python -m app.mcp_server`` (run from ``backend/``).

Configured through env vars; see :mod:`app.mcp_server.context`.
"""

from app.config import get_settings
from app.mcp_server.context import ServerContext
from app.mcp_server.server import create_server


def main() -> None:
    get_settings().ensure_dirs()
    create_server(ServerContext.from_env()).run("stdio")


if __name__ == "__main__":
    main()
