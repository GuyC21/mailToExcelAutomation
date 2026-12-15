"""CORS-safe pure-ASGI fallback middleware for unhandled server exceptions.

Starlette's built-in ``ServerErrorMiddleware`` sits outside ``CORSMiddleware``,
so an uncaught exception (such as a transient database driver failure) normally
produces a bare HTTP 500 response without ``Access-Control-Allow-Origin``
headers. Browsers block cross-origin responses lacking CORS headers and reject
``fetch()`` as a network failure, disguising server errors as backend outages.

Registering :class:`UnhandledExceptionMiddleware` *before* ``CORSMiddleware``
places it inside the CORS wrapper so unexpected exceptions still return a
sanitized JSON 500 carrying valid CORS headers.
"""
import json
import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("billingstream.errors")

_SAFE_500_BODY: bytes = json.dumps(
    {"detail": "שגיאה פנימית בשרת. נסה שנית בעוד מספר רגעים."},
    ensure_ascii=False,
).encode("utf-8")


class UnhandledExceptionMiddleware:
    """Catches unexpected ``Exception`` instances inside ``CORSMiddleware``.

    Leaves FastAPI's ``HTTPException`` and ``RequestValidationError`` handling
    untouched (those are resolved deeper in Starlette's ``ExceptionMiddleware``),
    never intercepts ``BaseException`` subclasses such as ``CancelledError``, and
    avoids emitting a duplicate response start if streaming already began.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Initializes the middleware around the inner ASGI application.

        Args:
            app: The next inner ASGI application in the middleware chain.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Executes the inner ASGI app and converts uncaught errors to JSON 500.

        Args:
            scope: ASGI connection scope dictionary.
            receive: ASGI receive callable.
            send: ASGI send callable.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            # Log only exception class, method, and path (no query string, headers,
            # or raw DB parameters) to prevent accidental PII or token leakage.
            logger.error(
                "Unhandled %s during %s %s",
                type(exc).__name__,
                scope.get("method", "UNKNOWN"),
                scope.get("path", ""),
            )
            if response_started:
                raise
            await send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"content-length", str(len(_SAFE_500_BODY)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": _SAFE_500_BODY})
