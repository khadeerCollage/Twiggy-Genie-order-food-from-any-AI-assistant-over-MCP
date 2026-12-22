"""Starts the FastAPI app and attaches the MCP server at exactly /mcp."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.routing import Route

from app.mcp_server import mcp, mcp_app
from app.no_store import NoStoreMiddleware
from app.routers import health, probe


@asynccontextmanager
async def lifespan(app: FastAPI):
    # An attached app's own startup never runs, so we start the MCP session
    # manager here. Without this every /mcp call fails.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan, redirect_slashes=False)
app.add_middleware(NoStoreMiddleware)

app.include_router(health.router)
app.include_router(probe.router)

# app.mount("/mcp", ...) would redirect /mcp to /mcp/. An exact Route does not.
app.router.routes.append(Route("/mcp", endpoint=mcp_app))
