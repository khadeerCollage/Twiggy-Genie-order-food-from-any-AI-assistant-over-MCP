"""Starts the FastAPI app and attaches the MCP server at exactly /mcp."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app.db import CONNECT_ERRORS, get_engine
from app.mcp_server import mcp, mcp_app
from app.no_store import NoStoreMiddleware
from app.routers import auth, catalogue, chat, eval_token, group, health, ordering, profile
from app.services.errors import Refusal

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # An attached app's own startup never runs, so we start the MCP session
    # manager here. Without this every /mcp call fails.
    async with mcp.session_manager.run():
        yield
    await get_engine().dispose()


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan, redirect_slashes=False)
app.add_middleware(NoStoreMiddleware)
# Lets MCP clients that run inside a web page reach us. It is safe for any site
# because cookies are not allowed: such a page needs a bearer token.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])


@app.exception_handler(RequestValidationError)
async def explain_bad_input(request: Request, error: RequestValidationError) -> JSONResponse:
    """One readable sentence per problem. FastAPI's default also repeats the input, even a password."""
    problems = []
    for item in error.errors():
        field = ".".join(str(part) for part in item["loc"] if part != "body")
        message = item["msg"].removeprefix("Value error, ")
        problems.append(f"{field}: {message}" if field else message)
    # The message may quote input that can't be encoded, which would crash the answer.
    detail = " ".join(problems).encode("utf-8", "replace").decode()
    return JSONResponse({"detail": detail}, status_code=422)


@app.exception_handler(Refusal)
async def explain_refusal(request: Request, refusal: Refusal) -> JSONResponse:
    status = 404 if refusal.code.endswith("_NOT_FOUND") else 409
    return JSONResponse({"detail": refusal.message, "code": refusal.code}, status_code=status)


async def explain_no_database(request: Request, error: Exception) -> JSONResponse:
    logger.error("Database connection failed: %s", type(error).__name__)
    return JSONResponse({"detail": "The database is not answering. Please try again."}, status_code=503)


for error_type in CONNECT_ERRORS:
    app.add_exception_handler(error_type, explain_no_database)


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(eval_token.router)
app.include_router(catalogue.router)
app.include_router(ordering.router)
app.include_router(chat.router)
app.include_router(group.router)

# app.mount("/mcp", ...) would redirect /mcp to /mcp/. An exact Route does not.
app.router.routes.append(Route("/mcp", endpoint=mcp_app))


class TokenInAddress:
    """/mcp/<token> works like /mcp with that token as the bearer token.

    ChatGPT's and Claude's connector forms have no box for a token, only "no
    authentication" or a full OAuth login. The address itself is the key, so it
    is kept out of our logs, and it belongs to one user like any other token.
    """

    async def __call__(self, scope, receive, send):
        token = scope["path_params"]["token"]
        headers = [(name, value) for name, value in scope["headers"] if name != b"authorization"]
        headers.append((b"authorization", f"Bearer {token}".encode()))
        await mcp_app({**scope, "headers": headers, "path": "/mcp", "raw_path": b"/mcp"}, receive, send)


app.router.routes.append(Route("/mcp/{token}", endpoint=TokenInAddress(), methods=["GET", "POST", "DELETE"]))


class HideTokens(logging.Filter):
    """The access log prints every address. A token in one must never reach a log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) > 2 and str(record.args[2]).startswith("/mcp/"):
            record.args = (*record.args[:2], "/mcp/<token>", *record.args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(HideTokens())
