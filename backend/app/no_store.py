"""Tell every proxy never to cache or compress our responses.

- no-store: Vercel sits in front of us and can cache forwarded responses.
  A cached cart could be shown to a different user.
- no-transform: a proxy that gzips a stream holds it back until it has
  enough text, so the chat would arrive in lumps.

This is a plain ASGI middleware because Starlette's BaseHTTPMiddleware adds
its own layer around streaming responses, which we don't want.
"""


class NoStoreMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                headers = [h for h in message["headers"] if h[0].lower() != b"cache-control"]
                headers.append((b"cache-control", b"no-store, no-transform"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_header)
