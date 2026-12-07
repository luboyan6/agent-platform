"""Single-process code exchange and expiring accessToken cache; no refresh_token."""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from collections.abc import Callable
from decimal import Decimal

from pydantic import SecretStr

from financial_budget_mcp.config import AppCredentials
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.upstream import UpstreamHTTP


class TokenManager:
    def __init__(self, http: UpstreamHTTP, credentials: AppCredentials, *, clock: Callable[[], float] = time.monotonic):
        self._http = http
        self._credentials = credentials
        self._clock = clock
        self._lock = asyncio.Lock()
        self._token: SecretStr | None = None
        self._expires_at = 0.0

    async def get(self) -> str:
        async with self._lock:
            if self._token is not None and self._clock() < self._expires_at:
                return self._token.get_secret_value()
            self._token = None
            start = self._clock()
            authorization = await self._http.post(
                "/papi/openapi/oauth2/authorize",
                {"corpid": self._credentials.corpid.get_secret_value(), "response_type": "code", "state": secrets.token_urlsafe(16)},
            )
            if authorization.get("errcode") != "0":
                raise BudgetError("AUTH_REAUTHORIZATION_REQUIRED")
            code = authorization.get("code")
            if not isinstance(code, str) or not code or len(code) > 4096:
                raise BudgetError("INVALID_UPSTREAM_RESPONSE")
            # A cancelled/failed exchange never reuses the one-time code.
            try:
                exchanged = await self._http.post(
                    "/papi/openapi/oauth2/access_token",
                    {
                        "app_key": self._credentials.app_key.get_secret_value(),
                        "app_secret": self._credentials.app_secret.get_secret_value(),
                        "grant_type": "authorization_code",
                        "code": code,
                    },
                )
            except BudgetError as error:
                if str(error) in {"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE", "INVALID_UPSTREAM_RESPONSE", "RESULT_TOO_LARGE"}:
                    raise BudgetError("AUTH_STATE_UNCERTAIN") from None
                raise
            if exchanged.get("errcode") != "0":
                raise BudgetError("AUTH_REAUTHORIZATION_REQUIRED")
            token = exchanged.get("accessToken")
            expires = exchanged.get("expires_in")
            if (
                not isinstance(token, str)
                or not re.fullmatch(r"[\x21-\x7e]{1,4096}", token)
                or type(expires) not in {int, Decimal}
                or not Decimal(expires).is_finite()
                or not 0 < expires <= 86400
            ):
                raise BudgetError("INVALID_UPSTREAM_RESPONSE")
            duration = float(expires)
            self._expires_at = start + duration - min(60.0, duration * 0.1)
            if self._clock() >= self._expires_at:
                raise BudgetError("AUTH_REAUTHORIZATION_REQUIRED")
            self._token = SecretStr(token)
            return token
