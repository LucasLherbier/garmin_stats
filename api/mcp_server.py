"""Read-only MCP endpoint mounted at POST /mcp.

The secret is MCP_SECRET, sent as Authorization: Bearer. It is compared in
constant time and never logged. It is not part of any URL. When MCP_SECRET
is unset, nothing is mounted.

Tool implementations live in api.training_tools and are shared with chat.
MCP_STUB_QUERIES=1 swaps the BigQuery call for fixtures so local checks do not
query BigQuery. Leave it unset in production.
"""

from __future__ import annotations

import hashlib
import hmac
import inspect
import logging
import os
import re
from typing import Any

from starlette._utils import get_route_path
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from api import training_tools as tools

logger = logging.getLogger(__name__)

_server: Any = None


class _McpPathRedactor(logging.Filter):
    """Strip bearer tokens and any leftover secret path segment from log lines."""

    _pattern = re.compile(r"/mcp/[^/?#\s\"']+")
    _bearer = re.compile(r"(?i)\bBearer\s+\S+")

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact(record.msg)
        record.args = _redact_args(record.args)
        return True


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        value = _McpPathRedactor._pattern.sub("/mcp/<redacted>", value)
        return _McpPathRedactor._bearer.sub("Bearer <redacted>", value)
    return value


def _redact_args(args: Any) -> Any:
    if isinstance(args, tuple):
        return tuple(_redact(item) if isinstance(item, str) else item for item in args)
    if isinstance(args, dict):
        return {key: _redact(item) if isinstance(item, str) else item for key, item in args.items()}
    return args


def install_mcp_log_redaction() -> None:
    """Attach the redactor after uvicorn has configured logging, and again at import."""
    for name in ("", "uvicorn", "uvicorn.access", "uvicorn.error"):
        target = logging.getLogger(name)
        if not any(isinstance(existing, _McpPathRedactor) for existing in target.filters):
            target.addFilter(_McpPathRedactor())
        for handler in target.handlers:
            if not any(isinstance(existing, _McpPathRedactor) for existing in handler.filters):
                handler.addFilter(_McpPathRedactor())


def _secret() -> str | None:
    value = os.getenv("MCP_SECRET")
    if value is None or value.strip() == "":
        return None
    return value


def _build_server() -> Any:
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    read_only = ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
    mcp = MCPServer(
        "Garmin training",
        instructions=tools.READ_ONLY_INSTRUCTIONS,
        version="1.0.0",
    )

    @mcp.tool(annotations=read_only, description=inspect.cleandoc(tools.recent_activities.__doc__ or ""))
    def recent_activities(days: int = 30, sport: str | None = None) -> dict[str, Any]:
        return tools.recent_activities(days, sport)

    @mcp.tool(annotations=read_only, description=inspect.cleandoc(tools.activity_detail.__doc__ or ""))
    def activity_detail(activity_id: int) -> dict[str, Any]:
        return tools.activity_detail(activity_id)

    @mcp.tool(annotations=read_only, description=inspect.cleandoc(tools.training_totals.__doc__ or ""))
    def training_totals(days: int = 30) -> dict[str, Any]:
        return tools.training_totals(days)

    @mcp.tool(
        annotations=read_only,
        description=inspect.cleandoc(tools.search_activities.__doc__ or ""),
    )
    def search_activities(
        sport: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        min_distance_km: float | None = None,
    ) -> dict[str, Any]:
        return tools.search_activities(sport, date_from, date_to, min_distance_km)

    return mcp


_MISSING_TOKEN_DIGEST = b"\x00" * 32

_ALLOWED_HOSTS = [
    "garmin-stats.onrender.com",
    "localhost:*",
    "127.0.0.1:*",
]


def _authorization_bearer(scope: Scope) -> str | None:
    """Return the Bearer token, or None when the header is missing or malformed."""
    for name, value in scope.get("headers") or ():
        if name != b"authorization":
            continue
        try:
            text = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
        scheme, sep, token = text.partition(" ")
        if sep != " " or scheme.lower() != "bearer" or token == "":
            return None
        return token
    return None


def _token_digest(token: str | None) -> bytes:
    if token is None:
        return _MISSING_TOKEN_DIGEST
    return hashlib.sha256(token.encode("utf-8")).digest()


def _scope_for_inner(scope: Scope) -> Scope:
    """The inner route is /. Exact /mcp has an empty suffix, so present path /."""
    route_path = get_route_path(scope)
    if route_path not in ("", "/mcp"):
        return scope
    forwarded = dict(scope)
    forwarded["path"] = "/"
    forwarded["raw_path"] = b"/"
    return forwarded


class _BearerGate:
    """ASGI gate. Authorization: Bearer must match MCP_SECRET; otherwise 404."""

    def __init__(self, app: ASGIApp, expected: str) -> None:
        self.app = app
        self._digest = hashlib.sha256(expected.encode("utf-8")).digest()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Always compare equal-length digests so a miss is not a shorter path.
        if hmac.compare_digest(_token_digest(_authorization_bearer(scope)), self._digest):
            await self.app(_scope_for_inner(scope), receive, send)
            return
        response = JSONResponse({"detail": "Not Found"}, status_code=404)
        await response(scope, receive, send)


def mount_mcp(app: Any) -> None:
    """Mount Streamable HTTP at /mcp when MCP_SECRET is set."""
    global _server
    install_mcp_log_redaction()
    secret = _secret()
    if secret is None or _server is not None:
        return
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.routing import Route

    mcp = _build_server()
    # streamable_http_path="/" plus mount("/mcp") is POST /mcp, not /mcp/mcp.
    # DNS rebinding stays on. The SDK default allowlist is localhost only and
    # would answer 421 for the Render host.
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=list(_ALLOWED_HOSTS)),
    )
    gated = _BearerGate(mcp_app, secret)
    app.mount("/mcp", gated)
    # Starlette's mount matches /mcp/{path:path}, which requires a slash after
    # /mcp. Register the exact path so POST /mcp is the endpoint.
    app.router.routes.append(Route("/mcp", endpoint=gated, include_in_schema=False))
    _server = mcp
    logger.info("MCP endpoint mounted")


def mcp_session_manager() -> Any | None:
    """Session manager for the host lifespan. None when MCP is not mounted."""
    if _server is None:
        return None
    return _server.session_manager
