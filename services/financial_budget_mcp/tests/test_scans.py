import asyncio
import json

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from test_client import caller, settings
from test_server import assert_model_visible_data, live_server

from financial_budget_mcp.client import BudgetClient
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery, PlanRecord, PlanResult, ResultPage, ResultSource
from financial_budget_mcp.scans import ScanStore


@pytest.mark.parametrize("query_model", [BudgetPlanQuery, BudgetExecutionQuery])
async def test_first_record_returns_before_scan_and_snapshot_reads_never_fetch_oa(query_model):
    release = asyncio.Event()
    waiting = asyncio.Event()
    calls = []

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "token", "expires_in": 7200})
        body = json.loads(request.content)["datajson"]
        page = int(body["pageInfo"]["pageNo"])
        calls.append(body)
        if page == 2:
            waiting.set()
            await release.wait()
        records = []
        if page < 3:
            record = {"mainTable": {"source_id": str(page)}, "detail1": [{"item_name": "synthetic"}] * page}
            if query_model is BudgetExecutionQuery:
                record.update(detail2=[{}], detail3=[{}])
            records = [record]
        return httpx.Response(200, json={"datajson": {"status": True, "datas": records}})

    async with BudgetClient(settings(), transport=httpx.MockTransport(handle)) as client:
        first = await client.search(caller(), query_model(start_scan=True))
        assert len(first.records) == 1 and first.scan.status == "running"
        assert first.scan.scanned_records == 1 and first.page.total is None
        key = first.scan.scan_id
        await asyncio.wait_for(waiting.wait(), 1)
        pending = await client.search(caller(), query_model(scan_id=key, page_no=2))
        assert not pending.records and pending.scan.status == "running" and pending.page.has_more is None
        release.set()
        await asyncio.wait_for(client._scans.get(key, first.source.interface).task, 1)
        complete = await client.search(caller(), query_model(scan_id=key, count_only=True))
        assert complete.scan.status == "complete" and complete.page.total == 2
        assert complete.scan.detail_counts["detail1"] == 3
        assert complete.page.remaining_records == 1 and complete.page.remaining_pages == 1
        assert not complete.records and not complete.full_records
        second = await client.search(caller(), query_model(scan_id=key, page_no=2))
        assert second.records[0].mainTable.source_id == "2"
        assert second.page.has_more is False and second.page.remaining_records == 0
        assert second.page.remaining_pages == 0
        assert len(calls) == 3
        assert all(body["mainTable"] == first.applied_filters["mainTable"] for body in calls)
        with pytest.raises(BudgetError, match="SCAN_FILTER_MISMATCH"):
            await client.search(caller(), query_model(scan_id=key, filters={"mainTable": {"corp_name": "other"}}))


def scan_result(identifier):
    records = [] if identifier is None else [PlanRecord(mainTable={"source_id": identifier}, detail1=[{}])]
    return PlanResult(
        records=records,
        full_records=records,
        page=ResultPage(page_no=1, page_size=1, returned_count=len(records)),
        source=ResultSource(interface="zjysjh", retrieved_at="test"),
        applied_filters={"mainTable": {}},
        detail_pages=[],
        warnings=[],
    )


@pytest.mark.parametrize("failure", ["duplicate", "missing_id", "upstream", "timeout", "capacity", "pages"])
async def test_scan_failure_never_marks_partial_count_complete(failure):
    store = ScanStore()
    if failure == "capacity":
        store.MAX_BYTES = 1
        with pytest.raises(BudgetError, match="SCAN_CAPACITY_EXCEEDED"):
            store.start(scan_result("1"), None)
        assert not store._entries and store._bytes == 0
        return
    if failure == "pages":
        store.MAX_PAGES = 2
    if failure == "timeout":
        store.SCAN_SECONDS = 0.01

    async def fetch(page):
        if failure == "upstream":
            raise BudgetError("RESULT_TOO_LARGE")
        if failure == "timeout":
            await asyncio.Event().wait()
        return scan_result("1" if failure == "duplicate" else "" if failure == "missing_id" else str(page))

    key = store.start(scan_result("1"), fetch)
    entry = store.get(key, "zjysjh")
    await asyncio.wait_for(entry.task, 1)
    assert entry.status == "failed" and entry.error_code
    assert len(entry.records) >= 1
    await store.aclose()


async def test_expiration_capacity_interface_and_shutdown_cancel_tasks():
    now = [0.0]
    store = ScanStore(clock=lambda: now[0])
    store.MAX_SCANS = 1
    cancelled = asyncio.Event()
    waiting = asyncio.Event()

    async def fetch(_):
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    key = store.start(scan_result("1"), fetch)
    await waiting.wait()
    with pytest.raises(BudgetError, match="SCAN_NOT_FOUND"):
        store.get(key, "zjyszxmx")
    with pytest.raises(BudgetError, match="SCAN_CAPACITY_EXCEEDED"):
        store.start(scan_result("2"), fetch)
    now[0] = store.TTL_SECONDS
    with pytest.raises(BudgetError, match="SCAN_NOT_FOUND"):
        store.get(key, "zjysjh")
    await asyncio.wait_for(cancelled.wait(), 1)
    assert store._bytes == 0
    next_key = store.start(scan_result("2"), fetch)
    await asyncio.sleep(0)
    await store.aclose()
    assert not store._tasks
    with pytest.raises(BudgetError, match="SCAN_NOT_FOUND"):
        store.get(next_key, "zjysjh")


@pytest.mark.parametrize("model", [BudgetPlanQuery, BudgetExecutionQuery])
@pytest.mark.parametrize(
    "arguments",
    [
        {"start_scan": True, "page_size": 2},
        {"start_scan": True, "page_no": 2},
        {"start_scan": True, "scan_id": "a" * 32},
        {"count_only": True},
        {"scan_id": "a" * 32, "page_size": 2},
    ],
)
def test_invalid_scan_combinations_fail_at_input_boundary(model, arguments):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        model(**arguments)


async def test_sdk_scan_progress_is_model_visible_and_status_read_has_no_records():
    gate = asyncio.Event()
    waiting = asyncio.Event()
    calls = []

    async def handle(request):
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "token", "expires_in": 7200})
        page = int(json.loads(request.content)["datajson"]["pageInfo"]["pageNo"])
        calls.append(page)
        if page == 2:
            waiting.set()
            await gate.wait()
        records = [{"mainTable": {"source_id": "1", "b_money_total": "1.2300"}, "detail1": [{}]}] if page == 1 else []
        return httpx.Response(200, json={"datajson": {"status": True, "datas": records}})

    configured = settings()
    async with (
        live_server(configured, httpx.MockTransport(handle)) as base,
        httpx.AsyncClient(trust_env=False, headers={"X-MCP-Auth-Token": configured.query_token.get_secret_value()}) as client,
        streamable_http_client(base + "/mcp", http_client=client) as streams,
        ClientSession(streams[0], streams[1]) as session,
    ):
        await session.initialize()
        first = await session.call_tool("search_budget_plans", {"start_scan": True})
        visible = assert_model_visible_data(first)
        key = visible["scan"]["scan_id"]
        assert visible["scan"]["status"] == "running" and visible["page"]["total"] is None
        assert visible["records"][0]["mainTable"]["b_money_total"] == "1.2300"
        await asyncio.wait_for(waiting.wait(), 1)
        status = await session.call_tool("search_budget_plans", {"scan_id": key, "count_only": True})
        assert not status.isError, status.content
        assert not assert_model_visible_data(status)["records"]
        assert "没有数据" not in status.content[0].text
        gate.set()
        for _ in range(20):
            await asyncio.sleep(0.01)
            status = await session.call_tool("search_budget_plans", {"scan_id": key, "count_only": True})
            if status.structuredContent["scan"]["status"] == "complete":
                break
        data = assert_model_visible_data(status)
        assert data["page"]["total"] == 1 and data["page"]["remaining_records"] == 0
        assert "本次扫描共 1 条" in status.content[0].text and not data["records"]
        assert calls == [1, 2]
