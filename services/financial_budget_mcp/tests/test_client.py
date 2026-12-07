import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from financial_budget_mcp.auth import Caller
from financial_budget_mcp.client import BudgetClient
from financial_budget_mcp.config import AppCredentials, ServiceSettings
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery


@pytest.fixture
def new_year_in_beijing(monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = datetime(2026, 12, 31, 16, 30, tzinfo=UTC)
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr("financial_budget_mcp.client.datetime", FixedDatetime)


def settings(**overrides):
    return ServiceSettings(
        api_origin="https://oa.invalid",
        discovery_token_file="/unused",
        discovery_token=SecretStr("synthetic-discovery-token"),
        query_token_file="/unused-query",
        query_token=SecretStr("synthetic-query-token"),
        operator="101",
        business_queries_enabled=True,
        app_credentials=AppCredentials(corpid="synthetic-corp", app_key="synthetic-app", app_secret="synthetic-secret"),
        **overrides,
    )


def caller():
    return Caller("101")


def plan(**filters):
    return BudgetPlanQuery(filters={"mainTable": {"corp_name": "UNIT_A", **filters}})


def response(interface="zjysjh", corp_name="UNIT_A"):
    record = {"mainTable": {"corp_name": corp_name}, "detail1": []}
    if interface == "zjyszxmx":
        record.update(detail2=[{"process_money": "0.0100"}], detail3=[{"approver": "synthetic reviewer"}])
    return {"datajson": {"status": True, "datas": [record]}}


class Upstream:
    def __init__(self):
        self.requests = []
        self.payload = response()

    async def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append((request.url.path, dict(request.headers), body))
        if request.url.path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "synthetic-single-use-code"})
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "synthetic-upstream-token", "expires_in": 7200})
        return httpx.Response(200, json=self.payload)


async def test_json_wire_format_token_reuse_full_details_and_exact_money(new_year_in_beijing):
    upstream = Upstream()
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), plan(begin_date="2026-11-01"))
        upstream.payload = response("zjyszxmx")
        result2 = await client.search(caller(), BudgetExecutionQuery(filters={"mainTable": {"corp_name": "UNIT_A"}}))
    assert [r[0].rsplit("/", 1)[-1] for r in upstream.requests] == ["authorize", "access_token", "zjysjh", "zjyszxmx"]
    _, headers, body = upstream.requests[2]
    assert headers["accesstoken"] == "synthetic-upstream-token"
    assert body == {
        "datajson": {
            "header": {"operator": "101"},
            "pageInfo": {"pageNo": "1", "pageSize": "1"},
            "mainTable": {"corp_name": "UNIT_A", "begin_date": "2026-11-01", "end_date": "2027-12-31"},
        }
    }
    assert result.records[0].mainTable.corp_name == "UNIT_A"
    dumped = result.model_dump(mode="json", exclude_unset=True)
    assert "detail2" not in dumped["records"][0]
    assert result.page.total is None and result.page.has_more is None
    assert result2.records[0].detail2[0].process_money == "0.0100"
    assert result2.records[0].detail3[0].approver == "synthetic reviewer"


async def test_expiry_reauthorizes_once_under_concurrent_queries():
    upstream = Upstream()
    now = [100.0]
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream), clock=lambda: now[0]) as client:
        await asyncio.gather(*(client.search(caller(), plan()) for _ in range(6)))
        now[0] += 7200
        await asyncio.gather(*(client.search(caller(), plan()) for _ in range(6)))
    paths = [r[0] for r in upstream.requests]
    assert sum(p.endswith("/authorize") for p in paths) == 2
    assert sum(p.endswith("/access_token") for p in paths) == 2
    assert not any("refresh" in p for p in paths)


@pytest.mark.parametrize("query_model,interface", [(BudgetPlanQuery, "zjysjh"), (BudgetExecutionQuery, "zjyszxmx")])
async def test_queries_only_send_four_main_conditions_and_echo_them_exactly(query_model, interface, new_year_in_beijing):
    upstream = Upstream()
    upstream.payload = response(interface)
    filters = {
        "mainTable": {"source_id": "90071992547409931234", "corp_name": "UNIT_A", "begin_date": "2026-11-01", "end_date": "2026-11-30"}
    }
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), query_model(filters=filters, page_no=2))
        await client.search(caller(), query_model())
    assert upstream.requests[2][0].endswith(f"/{interface}")
    assert upstream.requests[2][2]["datajson"] == {
        "header": {"operator": "101"},
        "pageInfo": {"pageNo": "2", "pageSize": "1"},
        **filters,
    }
    assert result.applied_filters == filters
    assert upstream.requests[3][2]["datajson"] == {
        "header": {"operator": "101"},
        "pageInfo": {"pageNo": "1", "pageSize": "1"},
        "mainTable": {"begin_date": "2027-01-01", "end_date": "2027-12-31"},
    }


@pytest.mark.parametrize("query_model,interface", [(BudgetPlanQuery, "zjysjh"), (BudgetExecutionQuery, "zjyszxmx")])
@pytest.mark.parametrize(
    "provided,expected",
    [
        ({}, {"begin_date": "2027-01-01", "end_date": "2027-12-31"}),
        ({"begin_date": "2024-02-01"}, {"begin_date": "2024-02-01", "end_date": "2027-12-31"}),
        ({"end_date": "2028-02-01"}, {"begin_date": "2027-01-01", "end_date": "2028-02-01"}),
        ({"begin_date": "2024-02-01", "end_date": "2024-03-01"}, {"begin_date": "2024-02-01", "end_date": "2024-03-01"}),
    ],
)
async def test_effective_dates_match_request_and_output(query_model, interface, provided, expected, new_year_in_beijing):
    upstream = Upstream()
    upstream.payload = response(interface)
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), query_model(filters={"mainTable": provided}))
    assert upstream.requests[2][2]["datajson"]["mainTable"] == expected
    assert result.applied_filters == {"mainTable": expected}


async def test_plan_string_time_type_is_not_validated_as_execution_select():
    upstream = Upstream()
    upstream.payload["datajson"]["datas"][0]["mainTable"]["time_type"] = "月"
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), plan())
    assert result.records[0].mainTable.time_type == "月"
    assert not any("未定义的选项值" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    "who,query",
    [
        (Caller(None, True), plan()),
        (Caller(None), plan()),
    ],
)
async def test_denial_before_any_auth_or_query(who, query):
    upstream = Upstream()
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        with pytest.raises(BudgetError, match="FORBIDDEN"):
            await client.search(who, query)
    assert upstream.requests == []


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"datajson": {"status": False, "message": "synthetic-private-error", "datas": []}}, "UPSTREAM_BUSINESS_ERROR"),
        ({"datajson": {"status": "true", "datas": []}}, "INVALID_UPSTREAM_RESPONSE"),
        ({"data": {"datajson": {"status": True, "datas": []}}}, "INVALID_UPSTREAM_RESPONSE"),
        ({"datajson": {"status": True, "datas": [{"mainTable": {"corp_name": "UNIT_A"}}]}}, "INVALID_UPSTREAM_RESPONSE"),
        (
            {"datajson": {"status": True, "datas": [{"mainTable": {"corp_name": "UNIT_A"}, "detail1": "bad"}]}},
            "INVALID_UPSTREAM_RESPONSE",
        ),
    ],
)
async def test_business_schema_and_scope_fail_closed_without_leaking(payload, code, caplog):
    upstream = Upstream()
    upstream.payload = payload
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        with pytest.raises(BudgetError) as caught:
            await client.search(caller(), plan())
    assert str(caught.value) == code
    assert "synthetic-private-error" not in caplog.text
    assert "GROUP_B" not in caplog.text


async def test_raw_json_decimal_precision():
    upstream = Upstream()

    async def handle(request):
        if "/oauth2/" in request.url.path:
            return await upstream(request)
        return httpx.Response(
            200,
            content=b'{"datajson":{"status":true,"datas":[{"mainTable":{"corp_name":"UNIT_A",'
            b'"b_money_total":12345678901234567890.12345678901234567890},"detail1":[]}]}}',
        )

    async with BudgetClient(settings(), transport=httpx.MockTransport(handle)) as client:
        result = await client.search(caller(), plan())
    assert result.records[0].mainTable.b_money_total == str(Decimal("12345678901234567890.12345678901234567890"))


@pytest.mark.parametrize(
    "kind,code",
    [
        ("redirect", "UPSTREAM_UNAVAILABLE"),
        ("large", "RESULT_TOO_LARGE"),
        ("compressed", "INVALID_UPSTREAM_RESPONSE"),
        ("timeout", "UPSTREAM_TIMEOUT"),
        ("duplicate", "INVALID_UPSTREAM_RESPONSE"),
        ("constant", "INVALID_UPSTREAM_RESPONSE"),
    ],
)
async def test_transport_limits_and_parse_failures(kind, code):
    upstream = Upstream()

    async def handle(request):
        if "/oauth2/" in request.url.path:
            return await upstream(request)
        match kind:
            case "redirect":
                return httpx.Response(302, headers={"Location": "https://other.invalid"})
            case "large":
                return httpx.Response(200, content=b"x" * 1100)
            case "compressed":
                return httpx.Response(200, headers={"Content-Encoding": "br"})
            case "timeout":
                raise httpx.ReadTimeout("synthetic-private-url-token")
            case "duplicate":
                return httpx.Response(200, content=b'{"datajson":{},"datajson":{}}')
            case "constant":
                return httpx.Response(200, content=b'{"datajson":NaN}')

    async with BudgetClient(settings(max_response_bytes=1024), transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(BudgetError) as caught:
            await client.search(caller(), plan())
    assert str(caught.value) == code


@pytest.mark.parametrize("after_headers", [False, True])
async def test_timeout_logs_phase_without_private_values(after_headers, caplog):
    from financial_budget_mcp.upstream import UpstreamHTTP

    class StalledBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"private-financial-value"
            raise httpx.ReadTimeout("private-url-token")

    async def handle(request):
        if not after_headers:
            raise httpx.ReadTimeout("private-url-token")
        return httpx.Response(200, stream=StalledBody())

    http = UpstreamHTTP(settings(), transport=httpx.MockTransport(handle))
    try:
        with pytest.raises(BudgetError, match=r"^UPSTREAM_TIMEOUT$"):
            await http.post("/private-path", {"private-filter": "private-unit"}, access_token="private-token")
    finally:
        await http.aclose()
    assert f"phase={'response_body' if after_headers else 'response_headers'}" in caplog.text
    assert f"received_bytes={23 if after_headers else 0}" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize("query", [BudgetPlanQuery(), BudgetExecutionQuery()])
async def test_empty_page_advises_confirmation_without_retry(query):
    upstream = Upstream()
    upstream.payload = {"datajson": {"status": True, "datas": []}}
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), query)
    assert not result.records and result.page.has_more is None
    assert any("不要自动重试、翻页或放宽条件" in warning for warning in result.warnings)
    assert len(upstream.requests) == 3  # authorize, token, one business query


@pytest.mark.parametrize("query_model", [BudgetPlanQuery, BudgetExecutionQuery])
@pytest.mark.parametrize("offset,remaining", [(0, 2), (1, 1), (3, 0)])
async def test_main_table_only_preserves_counts_without_claiming_oa_payload_was_smaller(query_model, offset, remaining):
    upstream = Upstream()
    execution = query_model is BudgetExecutionQuery
    upstream.payload = response("zjyszxmx" if execution else "zjysjh")
    upstream.payload["datajson"]["datas"][0]["detail1"] = [{"source_detail_id": "one"}, {"source_detail_id": "two"}]
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), query_model(detail_limit=0, detail_offset=offset))
    assert result.records[0].detail1 == []
    page = next(page for page in result.detail_pages if page.node == "detail1")
    assert (page.returned, page.remaining, page.next_offset) == (0, remaining, None)
    assert any("仅主表" in warning and "detail_limit" in warning for warning in result.warnings)
    assert len(upstream.requests) == 3
    assert "detail_limit" not in json.dumps(upstream.requests[-1][2])


@pytest.mark.parametrize(
    "exchange",
    [
        {"errcode": "0", "access_token": "synthetic-token", "expires_in": 7200},
        {"errcode": "0", "accessToken": "synthetic-token", "expires_in": True},
        {"errcode": "0", "accessToken": "synthetic-token", "expires_in": 0},
        {"errcode": "0", "accessToken": "synthetic-token", "expires_in": "7200"},
        {"errcode": "0", "accessToken": "synthetic-token\r\ninvalid", "expires_in": 7200},
    ],
)
async def test_token_contract_is_strict(exchange):
    upstream = Upstream()

    async def handle(request):
        if request.url.path.endswith("/access_token"):
            return httpx.Response(200, json=exchange)
        return await upstream(request)

    async with BudgetClient(settings(), transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(BudgetError, match="INVALID_UPSTREAM_RESPONSE"):
            await client.search(caller(), plan())
    assert not any("getFormDataList" in r[0] for r in upstream.requests)


async def test_uncertain_exchange_is_not_retried_and_next_call_uses_new_code():
    calls = []
    fail = True

    async def handle(request):
        nonlocal fail
        path = request.url.path
        calls.append((path, json.loads(request.content)))
        if path.endswith("/authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": f"synthetic-code-{len(calls)}"})
        if path.endswith("/access_token"):
            if fail:
                fail = False
                raise httpx.ReadTimeout("synthetic-private-error")
            return httpx.Response(200, json={"errcode": "0", "accessToken": "synthetic-token", "expires_in": 7200})
        return httpx.Response(200, json=response())

    async with BudgetClient(settings(), transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(BudgetError, match="AUTH_STATE_UNCERTAIN"):
            await client.search(caller(), plan())
        assert len(calls) == 2
        await client.search(caller(), plan())
    assert calls[1][1]["code"] != calls[3][1]["code"]


async def test_tool_deadline_covers_waiting_and_releases_permits_after_cancellation():
    upstream = Upstream()
    block = True

    async def handle(request):
        if "/getFormDataList/" in request.url.path and block:
            await asyncio.Event().wait()
        return await upstream(request)

    async with BudgetClient(
        settings(connect_timeout_seconds=0.01, request_timeout_seconds=0.02, tool_timeout_seconds=0.03),
        transport=httpx.MockTransport(handle),
    ) as client:
        results = await asyncio.gather(*(client.search(caller(), plan()) for _ in range(4)), return_exceptions=True)
        assert all(isinstance(result, BudgetError) and str(result) == "UPSTREAM_TIMEOUT" for result in results)
        block = False
        assert (await client.search(caller(), plan())).page.returned_count == 1


async def test_unknown_output_enum_is_preserved_with_warning():
    upstream = Upstream()
    upstream.payload["datajson"]["datas"][0]["detail1"] = [{"time_type_label": "99"}]
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), plan())
    assert result.records[0].detail1[0].time_type_label == "99"
    assert any("未定义的选项值" in warning for warning in result.warnings)


async def test_hundreds_of_execution_details_can_be_retrieved_in_pages():
    upstream = Upstream()
    upstream.payload = response("zjyszxmx")
    record = upstream.payload["datajson"]["datas"][0]
    record["detail1"] = [{"item_code": str(i), "b_money": "123456.0001"} for i in range(436)]
    record["detail2"] = [{"bill_no": str(i), "process_money": "0.0100"} for i in range(44)]
    record["detail3"] = [{"source_approval_id": str(i), "approve_message": "synthetic approval"} for i in range(45)]
    async with BudgetClient(settings(), transport=httpx.MockTransport(upstream)) as client:
        result = await client.search(caller(), BudgetExecutionQuery(filters={"mainTable": {"corp_name": "UNIT_A"}}))
        later = await client.search(
            caller(), BudgetExecutionQuery(filters={"mainTable": {"corp_name": "UNIT_A"}}, detail_offset=400, detail_limit=50)
        )
    returned = result.records[0]
    assert (len(returned.detail1), len(returned.detail2), len(returned.detail3)) == (20, 20, 20)
    assert result.detail_pages[0].remaining == 416 and result.detail_pages[0].next_offset == 20
    assert len(later.records[0].detail1) == 36
    assert later.records[0].detail1[-1].item_code == "435"
    assert later.detail_pages[0].remaining == 0 and later.detail_pages[0].next_offset is None
    assert returned.detail2[-1].process_money == "0.0100"
    assert "source_approval_id" not in result.model_dump(mode="json")["records"][0]["detail3"][0]
