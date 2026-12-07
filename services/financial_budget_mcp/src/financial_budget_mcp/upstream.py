"""Bounded, non-redirecting JSON transport for the fixed OA origin."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from decimal import Decimal

import httpx

from financial_budget_mcp.config import ServiceSettings
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.transport import MssTransport

logger = logging.getLogger(__name__)


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_: str) -> None:
    raise ValueError("invalid JSON constant")


class UpstreamHTTP:
    def __init__(self, settings: ServiceSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.api_origin,
            timeout=httpx.Timeout(settings.request_timeout_seconds, connect=settings.connect_timeout_seconds),
            trust_env=False,
            follow_redirects=False,
            transport=transport
            if transport is not None
            else MssTransport(settings.tcp_max_segment_size)
            if settings.tcp_max_segment_size is not None
            else None,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def post(self, path: str, body: dict[str, object], *, access_token: str | None = None) -> dict[str, object]:
        headers = {"accessToken": access_token} if access_token is not None else {}
        content = bytearray()
        started = time.monotonic()
        phase = "response_headers"
        limit = (
            min(self._settings.max_response_bytes, 65536) if path.startswith("/papi/openapi/oauth2/") else self._settings.max_response_bytes
        )
        try:
            async with (
                asyncio.timeout(self._settings.request_timeout_seconds),
                self._client.stream("POST", path, json=body, headers=headers) as response,
            ):
                phase = "response_body"
                if response.status_code in {401, 403}:
                    raise BudgetError("AUTH_REAUTHORIZATION_REQUIRED")
                if response.status_code == 429:
                    raise BudgetError("RATE_LIMITED")
                if response.status_code != 200:
                    raise BudgetError("UPSTREAM_UNAVAILABLE")
                if response.headers.get("content-encoding", "").strip().lower() not in {"", "identity"}:
                    raise BudgetError("INVALID_UPSTREAM_RESPONSE")
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > limit:
                        raise BudgetError("RESULT_TOO_LARGE")
                    content.extend(chunk)
        except (TimeoutError, httpx.TimeoutException):
            logger.warning(
                "OA request timed out phase=%s elapsed_seconds=%.2f received_bytes=%d tcp_max_segment_size=%s",
                phase,
                time.monotonic() - started,
                len(content),
                self._settings.tcp_max_segment_size,
            )
            raise BudgetError("UPSTREAM_TIMEOUT") from None
        except httpx.HTTPError:
            raise BudgetError("UPSTREAM_UNAVAILABLE") from None
        try:
            payload = json.loads(content, parse_float=Decimal, parse_constant=reject_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise BudgetError("INVALID_UPSTREAM_RESPONSE") from None
        if not isinstance(payload, dict):
            raise BudgetError("INVALID_UPSTREAM_RESPONSE")
        return payload
