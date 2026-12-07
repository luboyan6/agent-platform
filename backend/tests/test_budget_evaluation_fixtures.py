"""Exercise synthetic report fixtures against the real report collector."""

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from deerflow_extension_api.auth import ExtensionPrincipal
from deerflow_extension_api.mcp import MCPAccessError

pytestmark = pytest.mark.asyncio


@pytest.fixture
def modules(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "examples/deerflow-extension-budget"))
    monkeypatch.syspath_prepend(str(root / "services/financial_budget_mcp/src"))
    return (
        importlib.import_module("evaluation.fixtures"),
        importlib.import_module("deerflow_extension_budget.report"),
        importlib.import_module("deerflow_extension_budget.service"),
    )


def context(fixtures, case_id):
    mcp = fixtures.FixtureMCP(case_id)
    outputs = fixtures.FixtureOutputs()
    role = "unauthorized" if case_id == "BR-06" else "finance"
    ctx = SimpleNamespace(principal=ExtensionPrincipal("synthetic-owner", roles=(role,)), thread_id="synthetic-thread", readonly_mcp=mcp, output_files=outputs)
    return ctx, mcp, outputs


async def test_multiple_pages_and_exact_raw_amount(modules):
    fixtures, report, service = modules
    ctx, mcp, outputs = context(fixtures, "BR-01")
    await report.collect_report_source(service.BudgetConversation(), {"filters": fixtures.FILTERS}, ctx)
    bundle = json.loads(outputs.files["budget-source.json"])
    assert [(call["tool"].split("_")[-1], call["arguments"]["page_no"]) for call in mcp.calls] == [("plans", 1), ("plans", 2), ("plans", 3), ("executions", 1), ("executions", 2), ("executions", 1), ("executions", 2)]
    assert bundle["requests"][0]["result"]["full_records"][0]["detail1"][0]["b_money"] == "9007199254740993.01"


async def test_timeout_and_denial_leave_no_published_data(modules):
    fixtures, report, service = modules
    for case_id, exception in (("BR-03", TimeoutError), ("BR-06", MCPAccessError)):
        ctx, mcp, outputs = context(fixtures, case_id)
        with pytest.raises(exception):
            await report.collect_report_source(service.BudgetConversation(), {"filters": fixtures.FILTERS}, ctx)
        assert outputs.files == {}
        assert len(mcp.calls) == (2 if case_id == "BR-03" else 0)


async def test_currency_and_precision_survive_real_import(modules):
    fixtures, report, service = modules
    ctx, _, outputs = context(fixtures, "BR-04")
    await report.collect_report_source(service.BudgetConversation(), {"filters": fixtures.FILTERS}, ctx)
    bundle = json.loads(outputs.files["budget-source.json"])
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("budget_evaluation_engine", root / "skills/public/budget-analysis/scripts/generate.py")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    state = engine.import_bundle(bundle)
    result = engine.analyze(state)
    assert state["phase"] == "complete"
    assert len(result["rows"]) == 1
    assert result["rows"][0]["currency"] == "CNY"
    for request in (bundle["requests"][0], bundle["requests"][2]):
        detail = request["result"]["full_records"][0]["detail1"][0]
        assert detail["b_money"] == "9007199254740993.01"
    assert bundle["requests"][0]["result"]["full_records"][0]["detail1"][0]["cur_id"] == "CN"
    assert bundle["requests"][2]["result"]["full_records"][0]["detail1"][0]["cur_id"] == "CNY"


async def test_unsupported_scenarios_fail_closed(modules):
    fixtures, _, _ = modules
    with pytest.raises(ValueError, match="not implemented"):
        fixtures.FixtureMCP("BR-05")


async def test_synthetic_mcp_rejects_unknown_tools_and_honors_filters(modules):
    fixtures, _, _ = modules
    mcp = fixtures.FixtureMCP("BR-01")
    args = {"filters": {"mainTable": {"corp_name": "另一单位"}}, "page_no": 1, "page_size": 1, "detail_offset": 0, "detail_limit": 0}
    result = await mcp.call("financial_budget", "search_budget_plans", args)
    assert result["full_records"] == []
    with pytest.raises(ValueError, match="unsupported"):
        await mcp.call("other", "search_budget_plans", args)


@pytest.mark.parametrize(
    ("case_id", "role", "status", "published"),
    [("BR-01", "finance", "completed", True), ("BR-02", "finance", "completed", True), ("BR-03", "finance", "timeout", False), ("BR-06", "unauthorized", "forbidden", False), ("BR-05", "finance", "not_implemented", None)],
)
async def test_component_run_reports_evidence_without_claiming_agent_success(modules, case_id, role, status, published):
    component = importlib.import_module("evaluation.component")
    case_type = importlib.import_module("evaluation.cases").Case
    result = await component.run_case(case_type(case_id, role, "request", "expected"))
    assert result["status"] == status
    if published is not None:
        assert result["published"] is published
        assert "no agent" in result["scope"]
    if case_id == "BR-06":
        assert result["calls"] == [] and result["authorization_count"] == 1


async def test_changed_data_is_not_claimed_as_consistent_snapshot(modules):
    fixtures, report, service = modules
    ctx, _, outputs = context(fixtures, "BR-07")
    result = await report.collect_report_source(service.BudgetConversation(), {"filters": fixtures.FILTERS}, ctx)
    bundle = json.loads(outputs.files["budget-source.json"])
    plan = bundle["requests"][0]["result"]["full_records"][0]["detail1"][0]["b_money"]
    execution = bundle["requests"][2]["result"]["full_records"][0]["detail1"][0]["b_money"]
    assert plan == "9007199254740993.01" and execution == "9007199254740993.02"
    assert "不保证一致快照" in result["说明"]


async def test_remote_run_verification_waits_for_ingestion_without_rewriting(modules):
    runner = importlib.import_module("evaluation.run_component_experiment")

    class Client:
        def __init__(self):
            self.count = 0

        def get_dataset_run(self, **kwargs):
            self.count += 1
            ids = ["one"] if self.count == 1 else ["one", "two"]
            return SimpleNamespace(dataset_run_items=[SimpleNamespace(dataset_item_id=i) for i in ids])

    client = Client()
    waits = []
    runner.verify_run(client, "dataset", "run", {"one", "two"}, sleep=waits.append)
    assert client.count == 2 and waits == [2]


async def test_remote_run_verification_rejects_unexpected_items(modules):
    runner = importlib.import_module("evaluation.run_component_experiment")
    client = SimpleNamespace(get_dataset_run=lambda **kwargs: SimpleNamespace(dataset_run_items=[SimpleNamespace(dataset_item_id="wrong")]))
    waits = []
    with pytest.raises(RuntimeError, match="did not converge"):
        runner.verify_run(client, "dataset", "run", {"one"}, sleep=waits.append)
    assert waits == [2] * 9
