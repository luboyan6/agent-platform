"""Request-scoped read-only MCP access; the host owns discovery and authorization."""

from collections.abc import Mapping
from typing import Any, Protocol


class MCPAccessError(Exception):
    def __init__(self, code: str, status_code: int = 502):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


class ReadOnlyMCPTools(Protocol):
    async def authorize(self, server: str, tool: str, arguments: Mapping[str, Any] | None = None) -> None:
        """Recheck host policy without querying business data, including cached reads."""
        ...

    async def call(self, server: str, tool: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        """Call a declared read-only tool once and return its structured JSON result."""
        ...
