import json

import httpx
import pytest
from pydantic import SecretStr

from financial_budget_mcp.auth import AccessPolicy, AuthorizationError
from financial_budget_mcp.client import BudgetClient
from financial_budget_mcp.config import AppCredentials, ServiceSettings
from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery


def role_settings():
    return ServiceSettings(
        api_origin="https://oa.invalid",
        discovery_token_file="/unused-discovery",
        query_token_file="/unused-query",
        discovery_token=SecretStr("synthetic-discovery-token"),
        query_token=SecretStr("synthetic-query-token"),
        operator="101",
        business_queries_enabled=True,
        app_credentials=AppCredentials(corpid="corp", app_key="key", app_secret="secret"),
    )


@pytest.mark.parametrize("query", [BudgetPlanQuery(), BudgetExecutionQuery()])
async def test_role_credential_can_query_without_user_or_group_binding(query):
    settings = role_settings()
    policy = AccessPolicy(settings)
    caller = policy.authenticate(b"synthetic-query-token")
    calls = []

    async def handle(request):
        if request.url.path.endswith("authorize"):
            return httpx.Response(200, json={"errcode": "0", "code": "code"})
        if request.url.path.endswith("access_token"):
            return httpx.Response(200, json={"errcode": "0", "accessToken": "token", "expires_in": 7200})
        calls.append(json.loads(request.content))
        execution = request.url.path.endswith("zjyszxmx")
        record = {"mainTable": {"corp_name": "ANY_UNIT"}, "detail1": []}
        if execution:
            record.update(detail2=[], detail3=[])
        return httpx.Response(200, json={"datajson": {"status": True, "datas": [record]}})

    async with BudgetClient(settings, transport=httpx.MockTransport(handle)) as client:
        result = await client.search(caller, query)
    assert result.page.returned_count == 1
    main_filters = calls[0]["datajson"]["mainTable"]
    assert set(main_filters) == {"begin_date", "end_date"}
    assert main_filters == result.applied_filters["mainTable"]
    assert calls[0]["datajson"]["header"] == {"operator": "101"}
    with pytest.raises(AuthorizationError):
        policy.authorize(policy.authenticate(b"synthetic-discovery-token"))
