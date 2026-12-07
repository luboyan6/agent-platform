import httpx
import pytest

from financial_budget_mcp.auth import AccessMiddleware, AccessPolicy, AuthorizationError
from financial_budget_mcp.config import load_settings


@pytest.fixture
def settings(tmp_path):
    for name in ("discovery", "alice"):
        path = tmp_path / name
        path.write_text(f"synthetic-{name}-credential-00000001", encoding="utf-8")
        path.chmod(0o600)
    config = tmp_path / "config.toml"
    config.write_text(
        f'api_origin = "http://oa.example"\ndiscovery_token_file = "{tmp_path}/discovery"\n'
        f'query_token_file = "{tmp_path}/alice"\noperator = "101"\n',
        encoding="utf-8",
    )
    return load_settings(config)


def test_shared_query_identity_and_discovery_separation(settings):
    policy = AccessPolicy(settings)
    caller = policy.authenticate(b"synthetic-alice-credential-00000001")
    assert policy.authorize(caller) == "101"
    with pytest.raises(AuthorizationError, match="IDENTITY_UNMAPPED"):
        policy.authenticate(b"synthetic-unknown-credential-00000001")
    discovery = policy.authenticate(b"synthetic-discovery-credential-00000001")
    with pytest.raises(AuthorizationError, match="FORBIDDEN"):
        policy.authorize(discovery)
    assert "101" not in repr(caller)


async def test_http_authentication_and_discovery_have_zero_forwarding_on_denial(settings):
    forwarded = []

    async def app(scope, receive, send):
        forwarded.append(scope["state"]["financial_caller"])
        assert await receive() == {"type": "http.request", "body": b'{"method":"tools/list"}', "more_body": False}
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    middleware = AccessMiddleware(app, AccessPolicy(settings))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=middleware), base_url="http://localhost") as client:
        assert (await client.get("/health")).json()["business_queries_enabled"] is False
        for headers, body, code in [
            ({}, b'{"method":"tools/list"}', 401),
            ({"X-MCP-Auth-Token": "unknown"}, b'{"method":"tools/list"}', 401),
            ({"X-MCP-Auth-Token": "synthetic-discovery-credential-00000001"}, b'{"method":"tools/call"}', 403),
            ({"X-MCP-Auth-Token": "synthetic-discovery-credential-00000001"}, b'{"method":"resources/read"}', 403),
            ({"X-MCP-Auth-Token": "synthetic-alice-credential-00000001"}, b"[{}]", 400),
            ({"X-MCP-Auth-Token": "synthetic-alice-credential-00000001"}, b"x" * 65537, 413),
        ]:
            response = await client.post("/mcp", headers=headers, content=body)
            assert response.status_code == code
            assert not forwarded
            assert "synthetic" not in response.text
        response = await client.post(
            "/mcp", headers={"X-MCP-Auth-Token": "synthetic-discovery-credential-00000001"}, content=b'{"method":"tools/list"}'
        )
        assert response.status_code == 204 and len(forwarded) == 1


async def test_duplicate_auth_headers_are_rejected(settings):
    async def unreachable(scope, receive, send):
        pytest.fail("rejected request reached MCP")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=AccessMiddleware(unreachable, AccessPolicy(settings))), base_url="http://localhost"
    ) as client:
        headers = [("X-MCP-Auth-Token", "synthetic-alice-credential-00000001")] * 2
        assert (await client.post("/mcp", headers=headers, json={"method": "tools/list"})).status_code == 401


@pytest.mark.parametrize("body", [b"{", b"\xff", b"null", b"1", b'{"method":null}', b"[" * 2000 + b"]" * 2000])
async def test_invalid_protocol_requests_are_safe_and_not_forwarded(settings, body):
    async def unreachable(scope, receive, send):
        pytest.fail("invalid request reached MCP")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=AccessMiddleware(unreachable, AccessPolicy(settings))), base_url="http://localhost"
    ) as client:
        response = await client.post("/mcp", headers={"X-MCP-Auth-Token": "synthetic-alice-credential-00000001"}, content=body)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_REQUEST"}
