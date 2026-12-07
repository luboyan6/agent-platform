"""Discovery and shared query credentials; role admission belongs to Gateway."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from dataclasses import dataclass, field

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from financial_budget_mcp.config import ServiceSettings

MAX_MCP_REQUEST_BYTES = 65536
DISCOVERY_METHODS = frozenset({"initialize", "notifications/initialized", "tools/list", "ping"})


class AuthorizationError(ValueError):
    """Safe admission error code, with no credential or personnel data."""


@dataclass(frozen=True, slots=True)
class Caller:
    operator: str | None = field(repr=False)
    discovery_only: bool = False


class AccessPolicy:
    def __init__(self, settings: ServiceSettings):
        self._credentials = [
            (hashlib.sha256(settings.discovery_token.get_secret_value().encode("ascii")).digest(), Caller(None, True)),
            (hashlib.sha256(settings.query_token.get_secret_value().encode("ascii")).digest(), Caller(settings.operator)),
        ]

    def authenticate(self, token: bytes) -> Caller:
        digest = hashlib.sha256(token).digest()
        match = None
        for expected, caller in self._credentials:
            if hmac.compare_digest(expected, digest):
                match = caller
        if match is None:
            raise AuthorizationError("IDENTITY_UNMAPPED")
        return match

    def authorize(self, caller: Caller) -> str:
        if caller.discovery_only or caller.operator is None:
            raise AuthorizationError("FORBIDDEN")
        return caller.operator


class AccessMiddleware:
    def __init__(self, app: ASGIApp, policy: AccessPolicy, *, business_queries_enabled: bool = False):
        self._app = app
        self._policy = policy
        self._business_queries_enabled = business_queries_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        if scope["path"] == "/health" and scope["method"] == "GET":
            await JSONResponse(
                {"status": "ok", "service": "financial-budget-mcp", "business_queries_enabled": self._business_queries_enabled},
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        tokens = [value for key, value in scope["headers"] if key.lower() == b"x-mcp-auth-token"]
        if len(tokens) != 1 or not 16 <= len(tokens[0]) <= 4096:
            await self._error(scope, receive, send, "IDENTITY_UNMAPPED", 401)
            return
        try:
            caller = self._policy.authenticate(tokens[0])
        except AuthorizationError:
            await self._error(scope, receive, send, "IDENTITY_UNMAPPED", 401)
            return
        scope.setdefault("state", {})["financial_caller"] = caller
        if scope["method"] != "POST":
            await self._app(scope, receive, send)
            return
        body = bytearray()
        try:
            async with asyncio.timeout(5.0):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > MAX_MCP_REQUEST_BYTES:
                        await self._error(scope, receive, send, "REQUEST_TOO_LARGE", 413)
                        return
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await self._error(scope, receive, send, "REQUEST_TIMEOUT", 408)
            return
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeError, RecursionError):
            await self._error(scope, receive, send, "INVALID_REQUEST", 400)
            return
        if not isinstance(payload, dict) or not isinstance(payload.get("method"), str):
            await self._error(scope, receive, send, "INVALID_REQUEST", 400)
            return
        if caller.discovery_only and payload["method"] not in DISCOVERY_METHODS:
            await self._error(scope, receive, send, "FORBIDDEN", 403)
            return
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self._app(scope, replay, send)

    @staticmethod
    async def _error(scope: Scope, receive: Receive, send: Send, code: str, status: int) -> None:
        await JSONResponse({"error": code}, status_code=status, headers={"Cache-Control": "no-store"})(scope, receive, send)
