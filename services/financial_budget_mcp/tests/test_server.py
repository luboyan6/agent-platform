import asyncio
import json
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr

from financial_budget_mcp.config import ServiceSettings
from financial_budget_mcp.server import build_http_app, create_server


async def test_large_detail_output_keeps_full_artifact_and_bounded_continuation():
    from financial_budget_mcp.auth import Caller
    from financial_budget_mcp.client import BudgetClient
    from financial_budget_mcp.config import AppCredentials
    from financial_budget_mcp.models import BudgetPlanQuery
    from financial_budget_mcp.server import run_query

    configured = settings().model_copy(
        update={
            "business_queries_enabled": True,
            "app_credentials": AppCredentials(corpid="corp", app_key="key", app_secret="secret"),
        }
    )

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "token", "expires_in": 7200})
        return httpx.Response(
            200,
            json={
                "datajson": {
                    "status": True,
                    "datas": [
                        {
                            "mainTable": {"b_money_total": "1.2300"},
                            "detail1": [{"project_name": "x" * 900, "source_detail_id": str(i)} for i in range(30)],
                        }
                    ],
                }
            },
        )

    async with BudgetClient(configured, transport=httpx.MockTransport(handle)) as client:
        context = SimpleNamespace(request=SimpleNamespace(state=SimpleNamespace(financial_caller=Caller("101"))), lifespan_context=client)
        result = await run_query(SimpleNamespace(request_context=context), BudgetPlanQuery(detail_limit=20))
    visible = assert_model_visible_data(result)
    assert len(result.content[1].text) <= 10000
    assert len(result.structuredContent["full_records"][0]["detail1"]) == 30
    page = visible["detail_pages"][0]
    assert 0 < page["returned"] < 20
    assert page["remaining"] == 30 - page["returned"]
    assert page["next_offset"] == page["returned"]
    assert len(visible["records"][0]["detail1"]) == page["returned"]
    assert visible["records"][0]["mainTable"]["b_money_total"] == "1.2300"
    business_table = visible["presentation"]["records"][0]["tables"][0]
    assert len(business_table["rows"]) == page["returned"]
    assert f"还有 {page['remaining']} 条" in business_table["message"]


def assert_model_visible_data(result):
    # The host sends text blocks to the model and keeps structuredContent as artifact only.
    visible = json.loads(result.content[1].text)
    assert visible == {key: value for key, value in result.structuredContent.items() if key not in {"full_records", "full_presentation"}}
    assert "full_presentation" not in visible
    assert "北京时间" in visible["presentation"]["retrieved_at"]
    projection = json.dumps(visible["presentation"], ensure_ascii=False)
    assert all(field not in projection for field in ("source_id", "source_detail_id", "source_process_id", "detail1", "applied_filters"))
    return visible


@pytest.mark.parametrize("timeout", [False, True])
async def test_empty_and_timeout_guidance_reaches_mcp_client(timeout):
    from financial_budget_mcp.config import AppCredentials

    configured = settings().model_copy(
        update={
            "business_queries_enabled": True,
            "app_credentials": AppCredentials(corpid="synthetic-corp", app_key="synthetic-key", app_secret="synthetic-secret"),
        }
    )
    calls = []

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "synthetic-code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "synthetic-token", "expires_in": 7200})
        calls.append(request.url.path)
        if timeout:
            raise httpx.ReadTimeout("private-token-url")
        return httpx.Response(200, json={"datajson": {"status": True, "datas": []}})

    async with (
        live_server(configured, httpx.MockTransport(handle)) as base,
        httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": configured.query_token.get_secret_value()}) as client,
        streamable_http_client(base + "/mcp", http_client=client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        for tool in ("search_budget_plans", "search_budget_executions"):
            result = await session.call_tool(tool, {})
            text = result.content[0].text
            assert result.isError is timeout
            if timeout:
                assert "UPSTREAM_TIMEOUT" in text and "停止自动重试" in text
            else:
                assert "计划起止日期需与 OA 一致" in text
                assert not result.structuredContent["records"]
                assert result.structuredContent["page"]["has_more"] is None
                assert_model_visible_data(result)
    assert len(calls) == 2


@pytest.mark.parametrize("tool", ["search_budget_plans", "search_budget_executions"])
@pytest.mark.parametrize("page_size", [1, 2])
async def test_oversized_result_has_actionable_error_without_partial_data(tool, page_size):
    from financial_budget_mcp.config import AppCredentials

    configured = settings().model_copy(
        update={
            "business_queries_enabled": True,
            "app_credentials": AppCredentials(corpid="corp", app_key="key", app_secret="secret"),
            "max_response_bytes": 1024,
        }
    )
    calls = []

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "token", "expires_in": 7200})
        calls.append(request.url.path)
        return httpx.Response(200, content=b"x" * 1100)

    async with (
        live_server(configured, httpx.MockTransport(handle)) as base,
        httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": configured.query_token.get_secret_value()}) as client,
        streamable_http_client(base + "/mcp", http_client=client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        result = await session.call_tool(tool, {"page_no": 3, "page_size": page_size})
    assert result.isError and result.structuredContent is None
    message = result.content[0].text
    assert "RESULT_TOO_LARGE" in message and "没有返回" in message and "detail_limit" in message
    if page_size == 2:
        assert "page_no=5" in message and "page_no=6" in message and "page_size=1" in message
        assert "用户" in message
    else:
        assert "管理员" in message and "page_no=5" not in message
    assert len(calls) == 1


def settings():
    return ServiceSettings(
        api_origin="http://oa.invalid",
        discovery_token_file="/unused",
        discovery_token=SecretStr("synthetic-discovery-credential-0001"),
        query_token_file="/unused-query",
        query_token=SecretStr("synthetic-user-credential-0000001"),
        operator="101",
    )


async def test_only_implemented_metadata_is_published_with_structured_schema():
    server = create_server(settings())
    tools = await server.list_tools()
    assert [tool.name for tool in tools] == ["get_budget_api_metadata"]
    assert tools[0].outputSchema is not None
    assert tools[0].annotations.readOnlyHint is True
    _, result = await server.call_tool("get_budget_api_metadata", {})
    assert result["business_queries_enabled"] is False
    assert result["authorization_mode"] == "gateway_role_shared_oa"
    assert result["limits"]["page_size_max"] == 2
    assert result["limits"]["enforced_now"] == ["max_mcp_request_bytes"]
    assert {operation["interface"] for operation in result["planned_operations"]} == {"zjysjh", "zjyszxmx"}
    for operation in result["planned_operations"]:
        schema = operation["query_schema"]
        filters_schema = schema["$defs"]["BudgetPlanFilters" if operation["interface"] == "zjysjh" else "BudgetExecutionFilters"]
        assert set(filters_schema["properties"]) == {"mainTable"}
        main_schema = schema["$defs"]["PlanMainFilters" if operation["interface"] == "zjysjh" else "ExecutionMainFilters"]
        assert set(main_schema["properties"]) == {"source_id", "corp_name", "begin_date", "end_date"}
    serialized = str(result)
    for private in ["synthetic-user", "synthetic-discovery", "synthetic-group", "user-1", "oa.invalid"]:
        assert private not in serialized


@asynccontextmanager
async def live_server(service_settings=None, transport=None):
    ready = asyncio.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = Server(
        uvicorn.Config(
            build_http_app(service_settings or settings(), transport=transport), log_level="warning", access_log=False, ws="none"
        )
    )
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
        if task.done():
            task.result()
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=5)
        finally:
            listener.close()


async def test_real_http_sdk_initialize_discover_call_and_repeat_session(caplog):
    async with live_server() as base_url:
        async with httpx.AsyncClient(trust_env=False) as client:
            health = await client.get(f"{base_url}/health")
            assert health.status_code == 200 and health.json()["business_queries_enabled"] is False
        async with (
            httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": "synthetic-discovery-credential-0001"}) as client,
            streamable_http_client(f"{base_url}/mcp", http_client=client) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            assert [tool.name for tool in (await session.list_tools()).tools] == ["get_budget_api_metadata"]
        async with httpx.AsyncClient(trust_env=False) as client:
            denied = await client.post(
                f"{base_url}/mcp",
                headers={"X-MCP-Auth-Token": "synthetic-discovery-credential-0001"},
                json={"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_budget_api_metadata", "arguments": {}}},
            )
            assert denied.status_code == 403
        for _ in range(2):
            async with (
                httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": "synthetic-user-credential-0000001"}) as client,
                streamable_http_client(f"{base_url}/mcp", http_client=client) as streams,
                ClientSession(streams[0], streams[1]) as session,
            ):
                await session.initialize()
                result = await session.call_tool("get_budget_api_metadata", {})
                assert result.isError is False
                assert result.structuredContent["business_queries_enabled"] is False
    assert "synthetic-discovery" not in caplog.text
    assert "synthetic-user" not in caplog.text
    assert "synthetic-group" not in caplog.text


async def test_enabled_mcp_tools_full_output_request_identity_and_denials(caplog):
    import json

    import jsonschema

    from financial_budget_mcp.config import AppCredentials

    loaded = settings().model_copy(
        update={
            "business_queries_enabled": True,
            "app_credentials": AppCredentials(corpid="synthetic-corp", app_key="synthetic-key", app_secret="synthetic-secret"),
        }
    )
    business_calls = []

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "synthetic-code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "synthetic-upstream-token", "expires_in": 7200})
        body = json.loads(request.content)["datajson"]
        business_calls.append(body)
        execution = request.url.path.endswith("zjyszxmx")
        record = {
            "mainTable": {"corp_name": body["mainTable"].get("corp_name", "any-unit"), "source_id": 90071992547409931234},
            "detail1": [{"source_detail_id": "detail-1"} for _ in range(25)],
        }
        if not execution:
            record["mainTable"]["b_money_total"] = "4591750.00"
        if execution:
            record.update(
                detail2=[{"process_money": "1.2300", "source_process_id": "flow-1"}],
                detail3=[{"approve_message": "synthetic-approval", "source_process_id": "flow-1", "source_approval_id": "approval-1"}],
            )
        return httpx.Response(200, json={"datajson": {"status": True, "datas": [record]}})

    async with live_server(loaded, httpx.MockTransport(handle)) as base_url:
        async with httpx.AsyncClient(trust_env=False) as client:
            assert (await client.get(f"{base_url}/health")).json()["business_queries_enabled"] is True
            denied = await client.post(
                f"{base_url}/mcp",
                headers={"X-MCP-Auth-Token": "synthetic-discovery-credential-0001"},
                json={
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "search_budget_plans", "arguments": {"filters": {"mainTable": {"corp_name": "synthetic-unit"}}}},
                },
            )
            assert denied.status_code == 403 and not business_calls

        async def query(token, group, operator):
            async with (
                httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": token}) as client,
                streamable_http_client(f"{base_url}/mcp", http_client=client) as streams,
                ClientSession(streams[0], streams[1]) as session,
            ):
                await session.initialize()
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert set(tools) == {"get_budget_api_metadata", "search_budget_plans", "search_budget_executions"}
                assert all(
                    tools[name].inputSchema["properties"]["page_size"]["maximum"] == 2
                    for name in ("search_budget_plans", "search_budget_executions")
                )
                assert all(
                    "filters" not in tools[name].inputSchema.get("required", [])
                    for name in ("search_budget_plans", "search_budget_executions")
                )
                assert all(
                    tools[name].inputSchema["properties"]["detail_limit"]["default"] == 20
                    for name in ("search_budget_plans", "search_budget_executions")
                )
                filters = {"mainTable": {"corp_name": group, "source_id": "90071992547409931234"}}
                result = await session.call_tool("search_budget_plans", {"filters": filters})
                assert result.isError is False, result.content
                visible = assert_model_visible_data(result)
                assert visible["records"][0]["mainTable"]["b_money_total"] == "4591750.00"
                assert len(visible["records"][0]["detail1"]) == 20
                assert len(result.structuredContent["full_records"][0]["detail1"]) == 25
                only_main = await session.call_tool("search_budget_plans", {"filters": filters, "detail_limit": 0})
                main_data = assert_model_visible_data(only_main)
                assert main_data["records"][0]["detail1"] == []
                assert main_data["detail_pages"][0]["remaining"] == 25
                assert main_data["detail_pages"][0]["next_offset"] is None
                jsonschema.validate(result.structuredContent, tools["search_budget_plans"].outputSchema)
                assert "detail2" not in result.structuredContent["records"][0]
                assert result.structuredContent["records"][0]["mainTable"]["source_id"] == "90071992547409931234"
                assert result.structuredContent["records"][0]["detail1"][0]["source_detail_id"] == "detail-1"
                assert len(result.structuredContent["records"][0]["detail1"]) == 20
                assert result.structuredContent["detail_pages"][0]["next_offset"] == 20
                assert result.structuredContent["page"]["total"] is None
                result2 = await session.call_tool("search_budget_executions", {"filters": filters})
                assert result2.isError is False, result2.content
                assert_model_visible_data(result2)
                only_main_execution = await session.call_tool("search_budget_executions", {"filters": filters, "detail_limit": 0})
                main_execution = assert_model_visible_data(only_main_execution)
                assert all(not main_execution["records"][0][node] for node in ("detail1", "detail2", "detail3"))
                assert len(result2.structuredContent["records"][0]["detail1"]) == 20
                assert len(result2.structuredContent["full_records"][0]["detail1"]) == 25
                assert result2.structuredContent["detail_pages"][0]["next_offset"] == 20
                dates = result2.structuredContent["applied_filters"]["mainTable"]
                assert {key: dates[key] for key in filters["mainTable"]} == filters["mainTable"]
                assert dates["begin_date"].endswith("-01-01") and dates["end_date"].endswith("-12-31")
                assert dates["begin_date"] in result2.content[0].text and dates["end_date"] in result2.content[0].text
                jsonschema.validate(result2.structuredContent, tools["search_budget_executions"].outputSchema)
                assert result2.structuredContent["records"][0]["detail2"][0]["process_money"] == "1.2300"
                assert result2.structuredContent["records"][0]["detail2"][0]["source_process_id"] == "flow-1"
                assert result2.structuredContent["records"][0]["detail3"][0]["approve_message"] == "synthetic-approval"
                assert "source_process_id" not in result2.structuredContent["records"][0]["detail3"][0]
                assert "source_approval_id" not in result2.structuredContent["records"][0]["detail3"][0]
                continued = await session.call_tool("search_budget_executions", {"filters": filters, "detail_offset": 20})
                continued_data = assert_model_visible_data(continued)
                assert len(continued_data["records"][0]["detail1"]) == 5
                assert continued_data["detail_pages"][0]["remaining"] == 0
                assert continued_data["detail_pages"][0]["next_offset"] is None
                for tool in ("search_budget_plans", "search_budget_executions"):
                    unscoped = await session.call_tool(tool, {})
                    assert unscoped.isError is False, unscoped.content
                    dates = unscoped.structuredContent["applied_filters"]["mainTable"]
                    assert set(dates) == {"begin_date", "end_date"}
                    assert dates["begin_date"] in unscoped.content[0].text and dates["end_date"] in unscoped.content[0].text
                count = sum(body["mainTable"].get("corp_name") == group for body in business_calls)
                for arguments in [
                    {"filters": {"mainTable": {"corp_name": group}, "operator": "999"}},
                    {"filters": {"detail1": {"item_code": "001"}}},
                    {"filters": {"detail2": {"budget_id": "123"}}},
                    {"filters": {"mainTable": {"corp_name": group}}, "page_size": 11},
                    {"filters": {"mainTable": {"corp_name": group}}, "page_size": 3},
                ]:
                    assert (await session.call_tool("search_budget_plans", arguments)).isError is True
                assert sum(body["mainTable"].get("corp_name") == group for body in business_calls) == count
            own_calls = [body for body in business_calls if body["mainTable"].get("corp_name") == group]
            assert all(body["header"]["operator"] == operator for body in own_calls)
            assert all(body["mainTable"]["source_id"] == "90071992547409931234" for body in own_calls)

        await asyncio.gather(
            query("synthetic-user-credential-0000001", "synthetic-group", "101"),
            query("synthetic-user-credential-0000001", "second-group", "101"),
        )
    assert len(business_calls) == 14
    for secret in ["synthetic-upstream-token", "synthetic-secret", "synthetic-approval"]:
        assert secret not in caplog.text
