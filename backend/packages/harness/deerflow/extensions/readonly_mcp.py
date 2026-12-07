"""Re-use native MCP discovery and both authorization checks for plugin reads."""

from __future__ import annotations

import asyncio
import copy
import re
import uuid
from collections.abc import Mapping
from typing import Any

from deerflow_extension_api.mcp import MCPAccessError

from deerflow.authz.principal import build_principal_from_context, normalize_authz_attributes
from deerflow.authz.provider import AuthzDecision, AuthzRequest
from deerflow.authz.runtime import resolve_authorization_provider
from deerflow.config.app_config import get_app_config
from deerflow.config.extensions_config import get_extensions_config
from deerflow.mcp.tools import get_mcp_tools_by_server


class ReadOnlyMCPAccess:
    """A trusted plugin declaration narrows authority; it never grants a tool."""

    def __init__(self, context: Mapping[str, Any], declarations: tuple[tuple[str, str], ...]):
        identity_fields = {"user_id", "user_role", "oauth_provider", "oauth_id", "channel_user_id", "is_internal", "authz_attributes", "thread_id", "run_id"}
        self._context = {key: value for key, value in context.items() if key in identity_fields}
        self._context["authz_attributes"] = normalize_authz_attributes(context.get("authz_attributes"))
        self._declarations = frozenset(declarations)
        self._active = False

    async def __aenter__(self):
        self._active = True
        return self

    async def __aexit__(self, *_):
        self._active = False

    async def authorize(self, server: str, tool: str, arguments: Mapping[str, Any] | None = None) -> None:
        await self._authorize(server, tool, arguments or {})

    async def _authorize(self, server: str, tool: str, arguments: Mapping[str, Any]):
        if not self._active:
            raise MCPAccessError("ACCESS_EXPIRED", 403)
        if (server, tool) not in self._declarations or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", tool):
            raise MCPAccessError("UNDECLARED_TOOL", 403)
        config, extensions = await asyncio.gather(asyncio.to_thread(get_app_config), asyncio.to_thread(get_extensions_config))
        server_config = extensions.mcp_servers.get(server)
        if server_config is None or not server_config.enabled:
            raise MCPAccessError("UNAVAILABLE")
        name = f"{server}_{tool}" if server_config.tool_name_prefix else tool
        authz = config.authorization
        if authz.enabled is True:
            try:
                provider = await asyncio.to_thread(resolve_authorization_provider, authz)
                if provider is None:
                    raise MCPAccessError("FORBIDDEN", 403)
                principal = build_principal_from_context(self._context, default_role=authz.default_role)
                names = await asyncio.to_thread(provider.filter_resources, principal, "tool", [name])
                if not isinstance(names, list) or name not in names:
                    raise MCPAccessError("FORBIDDEN", 403)
                decision = await provider.aauthorize(AuthzRequest(principal=principal, resource="tool", action="call", target=name, context={"tool_input": dict(arguments)}))
                if not isinstance(decision, AuthzDecision) or decision.allow is not True:
                    raise MCPAccessError("FORBIDDEN", 403)
            except MCPAccessError:
                raise
            except Exception:
                raise MCPAccessError("FORBIDDEN", 403) from None
        return extensions, name

    async def call(self, server: str, tool: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        extensions, name = await self._authorize(server, tool, arguments)
        groups = await get_mcp_tools_by_server(extensions, server_names=[server])
        selected = next((candidate for candidate in getattr(groups.get(server), "tools", ()) if candidate.name == name), None)
        if selected is None:
            raise MCPAccessError("UNAVAILABLE")
        if (selected.metadata or {}).get("readOnlyHint") is not True:
            raise MCPAccessError("NOT_READ_ONLY", 403)
        # Recheck after discovery, before execution. No retry or background submission.
        current, current_name = await self._authorize(server, tool, arguments)
        if current_name != name or current.mcp_servers[server] != extensions.mcp_servers[server]:
            raise MCPAccessError("ACCESS_CHANGED", 409)
        if not self._active:
            raise MCPAccessError("ACCESS_EXPIRED", 403)
        try:
            message = await selected.ainvoke(
                {"name": name, "args": dict(arguments), "id": str(uuid.uuid4()), "type": "tool_call"},
                config={"configurable": dict(self._context)},
            )
        except Exception:
            raise MCPAccessError("QUERY_FAILED") from None
        if not self._active:
            raise MCPAccessError("ACCESS_EXPIRED", 403)
        if getattr(message, "status", None) == "error":
            raise MCPAccessError("QUERY_FAILED")
        artifact = getattr(message, "artifact", None)
        result = artifact.get("structured_content") if isinstance(artifact, Mapping) else None
        if not isinstance(result, Mapping):
            raise MCPAccessError("INVALID_RESULT")
        return copy.deepcopy(dict(result))
