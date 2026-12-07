from types import SimpleNamespace

import pytest
from deerflow_extension_api.mcp import MCPAccessError
from langchain_core.tools import StructuredTool

from deerflow.extensions import readonly_mcp as module

pytestmark = pytest.mark.asyncio


@pytest.fixture
def host(monkeypatch):
    config = SimpleNamespace(authorization=SimpleNamespace(enabled=False))
    monkeypatch.setattr(module, "get_app_config", lambda: config)
    monkeypatch.setattr(module, "get_extensions_config", lambda: SimpleNamespace(mcp_servers={"budget": SimpleNamespace(enabled=True, tool_name_prefix=True)}))
    return config


async def test_undeclared_or_revoked_handle_never_discovers(host, monkeypatch):
    async def discover(*args, **kwargs):
        pytest.fail("must not discover")

    monkeypatch.setattr(module, "get_mcp_tools_by_server", discover)
    async with module.ReadOnlyMCPAccess({"user_id": "owner"}, (("budget", "query"),)) as access:
        with pytest.raises(MCPAccessError, match="UNDECLARED_TOOL"):
            await access.call("budget", "write", {})
    with pytest.raises(MCPAccessError, match="ACCESS_EXPIRED"):
        await access.call("budget", "query", {})


async def test_denial_happens_before_discovery_and_execution(host, monkeypatch):
    host.authorization.enabled = True
    host.authorization.default_role = "user"
    provider = SimpleNamespace(filter_resources=lambda principal, resource, names: [])
    monkeypatch.setattr(module, "resolve_authorization_provider", lambda _: provider)

    async def discover(*args, **kwargs):
        pytest.fail("denied caller must not discover")

    monkeypatch.setattr(module, "get_mcp_tools_by_server", discover)
    async with module.ReadOnlyMCPAccess({"user_id": "owner", "user_role": "aftersales"}, (("budget", "query"),)) as access:
        with pytest.raises(MCPAccessError, match="FORBIDDEN"):
            await access.call("budget", "query", {})


@pytest.mark.parametrize("readonly", [False, None])
async def test_mutating_or_unmarked_tools_are_not_callable(host, monkeypatch, readonly):
    async def execute():
        pytest.fail("not a declared read-only tool")

    tool = StructuredTool.from_function(coroutine=execute, name="budget_query", description="fixture", metadata={"readOnlyHint": readonly})

    async def discover(*args, **kwargs):
        return {"budget": SimpleNamespace(tools=[tool])}

    monkeypatch.setattr(module, "get_mcp_tools_by_server", discover)
    async with module.ReadOnlyMCPAccess({"user_id": "owner"}, (("budget", "query"),)) as access:
        with pytest.raises(MCPAccessError, match="NOT_READ_ONLY"):
            await access.call("budget", "query", {})


async def test_structured_result_and_trusted_identity_are_preserved(host, monkeypatch):
    async def execute(value: str):
        return "完成", {"structured_content": {"amount": value, "source_id": "0001"}}

    tool = StructuredTool.from_function(coroutine=execute, name="budget_query", description="fixture", response_format="content_and_artifact", metadata={"readOnlyHint": True})

    async def discover(*args, **kwargs):
        return {"budget": SimpleNamespace(tools=[tool])}

    monkeypatch.setattr(module, "get_mcp_tools_by_server", discover)
    async with module.ReadOnlyMCPAccess({"user_id": "owner", "user_role": "finance"}, (("budget", "query"),)) as access:
        result = await access.call("budget", "query", {"value": "9007199254740993.0001"})
    assert result == {"amount": "9007199254740993.0001", "source_id": "0001"}


@pytest.mark.parametrize("role,allowed", [("finance", True), ("admin", True), ("aftersales", False), ("unknown", False)])
async def test_native_rbac_applies_to_extension_reads(host, monkeypatch, role, allowed):
    from deerflow.authz.rbac import RbacAuthorizationProvider

    host.authorization.enabled = True
    host.authorization.default_role = "aftersales"
    provider = RbacAuthorizationProvider(roles={"finance": {"tools": {"allow": ["budget_query"]}}, "admin": {"tools": {"allow": "*"}}, "aftersales": {"tools": {"allow": []}}})
    monkeypatch.setattr(module, "resolve_authorization_provider", lambda _: provider)
    async with module.ReadOnlyMCPAccess({"user_id": "owner", "user_role": role}, (("budget", "query"),)) as access:
        if allowed:
            await access.authorize("budget", "query", {})
        else:
            with pytest.raises(MCPAccessError, match="FORBIDDEN"):
                await access.authorize("budget", "query", {})
