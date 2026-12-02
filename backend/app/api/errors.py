"""Map domain errors to HTTP responses with a readable ``detail``."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.core.accounts import AccountError
from app.core.drafts import DraftLockedError
from app.core.git_service import GitError
from app.core.github_client import GitHubError
from app.core.publishing import PublishError
from app.core.store import NotFoundError
from app.core.url_parser import InvalidGitHubURL


def _json(status: int, detail: str, **extra: object) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail, **extra})


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotFoundError)
    async def not_found(_: Request, e: NotFoundError) -> JSONResponse:
        return _json(404, f"Not found: {e.args[0] if e.args else ''}")

    @app.exception_handler(DraftLockedError)
    async def locked(_: Request, e: DraftLockedError) -> JSONResponse:
        return _json(409, "Already published; published drafts can't be changed")

    @app.exception_handler(InvalidGitHubURL)
    async def bad_url(_: Request, e: InvalidGitHubURL) -> JSONResponse:
        return _json(422, str(e))

    @app.exception_handler(AccountError)
    async def account(_: Request, e: AccountError) -> JSONResponse:
        return _json(400, str(e))

    @app.exception_handler(PublishError)
    async def publish(_: Request, e: PublishError) -> JSONResponse:
        return _json(422, str(e))

    @app.exception_handler(ValidationError)
    async def invalid(_: Request, e: ValidationError) -> JSONResponse:
        return _json(422, "Invalid value", errors=e.errors(include_url=False, include_input=False))

    @app.exception_handler(GitHubError)
    async def github(_: Request, e: GitHubError) -> JSONResponse:
        hint = " (rate limited)" if e.rate_limited else ""
        return _json(502, f"GitHub API {e.status}: {e.message}{hint}", github_status=e.status)

    @app.exception_handler(GitError)
    async def git(_: Request, e: GitError) -> JSONResponse:
        return _json(500, f"git failed: {e.stderr.strip() or e}")
