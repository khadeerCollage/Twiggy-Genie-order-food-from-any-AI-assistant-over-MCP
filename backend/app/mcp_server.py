"""The Twiggy MCP server.

Phase 0 has one test tool. The 8 real tools arrive in Phase 3.
"""

import secrets

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel

from app.config import settings


class BearerTokenVerifier:
    """Turns a bearer token into a user. Returning None gives the client a 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        expected = settings.probe_token
        if expected and secrets.compare_digest(token.encode(), expected.encode()):
            return AccessToken(token=token, client_id="probe", subject="probe", scopes=[])
        return None


async def reject_unknown_arguments(ctx, call_next):
    """Refuse a tool call that contains an argument we don't know.

    The SDK drops unknown arguments silently. If a client sent `allergies`
    instead of `avoid_allergens`, the allergy would vanish and the call would
    still succeed, so we stop it and say which names are allowed.
    """
    if ctx.method == "tools/call":
        params = ctx.params or {}
        tools = {tool.name: tool for tool in await mcp.list_tools()}
        tool = tools.get(params.get("name"))
        if tool:
            allowed = set(tool.input_schema.get("properties", {}))
            unknown = set(params.get("arguments") or {}) - allowed
            if unknown:
                text = f"Unknown argument(s): {sorted(unknown)}. Allowed: {sorted(allowed)}."
                return CallToolResult(is_error=True, content=[TextContent(type="text", text=text)])
    return await call_next(ctx)


mcp = MCPServer(
    "twiggy",
    token_verifier=BearerTokenVerifier(),
    # The SDK needs AuthSettings next to a verifier. We have no OAuth server, so
    # issuer_url is only a label, and None stops us advertising a login page
    # that doesn't exist.
    auth=AuthSettings(issuer_url="https://twiggy.example", resource_server_url=None),
    middleware=[reject_unknown_arguments],
)


class WhoAmI(BaseModel):
    user: str


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
async def whoami() -> WhoAmI:
    """Phase 0 test tool: say which user this token belongs to."""
    return WhoAmI(user=get_access_token().subject)


mcp_app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,  # nothing kept in memory, so a Render restart loses no session
    json_response=True,  # plain JSON answers, easy for simple scripts to read
    # The SDK accepts only "localhost" by default and answers 421 to everyone
    # else. That check protects servers without a login. Ours needs a bearer
    # token and never reads cookies, so it is safe to turn off.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)
