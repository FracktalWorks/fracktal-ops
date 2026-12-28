"""Sign every stored-file link in JSON responses (see services/file_links.py).

Pure ASGI (not BaseHTTPMiddleware): only buffers application/json bodies,
streams everything else (file downloads included) straight through.

Error responses (status >= 400) are passed through unsigned. An error body
can carry text the client sent (FastAPI's 422 echoes the rejected input), so
signing it would mint a valid link for any file key written into a request.
A route hands out file links only in a success response, after its own
access check.
"""

from app.services.file_links import sign_links_in_json


class SignedFileUrlMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = None
        chunks: list = []
        passthrough = False

        async def wrapped_send(message):
            nonlocal start, passthrough
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers") or [])
                ctype = headers.get(b"content-type", b"")
                if (
                    # No status is malformed ASGI; treat it as an error (fail closed).
                    message.get("status", 500) >= 400
                    or not ctype.startswith(b"application/json")
                    or headers.get(b"content-encoding")
                ):
                    passthrough = True
                    await send(message)
                else:
                    start = message
                return
            if passthrough or message["type"] != "http.response.body":
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = sign_links_in_json(b"".join(chunks))
            headers = [(k, v) for k, v in start.get("headers", []) if k != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, wrapped_send)
