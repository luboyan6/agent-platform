"""Budget answers use complete attachments, exact values and thread-bound continuations."""

import copy
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from deerflow_extension_api.auth import ExtensionPrincipal
from deerflow_extension_api.mcp import MCPAccessError

pytestmark = [pytest.mark.asyncio, pytest.mark.bundled_extension]
ROOT = Path(__file__).resolve().parents[2]
FILTERS = {"mainTable": {"corp_name": "测试单位全称", "begin_date": "2026-01-01", "end_date": "2026-12-31"}}


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "examples/deerflow-extension-budget"))
    monkeypatch.syspath_prepend(str(ROOT / "services/financial_budget_mcp/src"))
    module = importlib.import_module("deerflow_extension_budget.service")
    return module.BudgetConversation()


class MCP:
    def __init__(self):
        self.denied = False
        self.calls = []

    async def authorize(self, *args):
        if self.denied:
            raise MCPAccessError("FORBIDDEN", 403)

    async def call(self, server, tool, args):
        from financial_budget_mcp.client import BudgetClient
        from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery, ExecutionRecord, PlanRecord
        from financial_budget_mcp.presentation import present_full_result

        await self.authorize()
        self.calls.append(copy.deepcopy(args))
        execution = tool.endswith("executions")
        model, query = (ExecutionRecord, BudgetExecutionQuery) if execution else (PlanRecord, BudgetPlanQuery)
        main = {"source_id": "private-main", "corp_name": "测试单位全称", "begin_date": "2026-01-01", "end_date": "2026-12-31"}
        details = [{"source_detail_id": f"private-{i}", "item_code": f"{80 - i:03}", "item_name": f"科目{i}", "cur_id": "CNY" if execution else "CN", "b_money": "9007199254740993.0001"} for i in range(60)]
        if execution:
            for i, row in enumerate(details):
                row.update(remaining_quata=f"{60 - i}.000{i % 10}", process_money_inner=str(i), process_money_out="0", process_money_inner_temp="0", process_money_out_temp="0")
        record = {"mainTable": main, "detail1": details, "detail2": []}
        if execution:
            record["detail2"] = [{"source_process_id": "private-flow", "process_money": "5475", "status": "95"}]
            record["detail3"] = []
        matches = all(main.get(name) == value for name, value in args["filters"]["mainTable"].items())
        records = [model.model_validate(record)] if args.get("page_no", 1) == 1 and matches else []
        data = BudgetClient._result(None, records, query.model_validate(args), args["filters"], "2026-12-02T06:58:00+00:00").model_dump(mode="json", exclude_unset=True)
        data["full_presentation"] = present_full_result(data)
        return data


def context(mcp, *, owner="owner", admin=False, thread="thread"):
    return SimpleNamespace(principal=ExtensionPrincipal(owner, is_admin=admin, roles=("finance",)), readonly_mcp=mcp, thread_id=thread)


async def queried(workspace, mcp, **options):
    return await workspace.answer({"filters": FILTERS, "mode": "executions", **options}, context(mcp))


async def test_answers_include_chinese_rows_exact_values_and_no_card(workspace):
    result = await queried(workspace, MCP(), limit=10)
    assert result["明细"]["名称"] == "科目执行汇总"
    assert len(result["明细"]["记录"]) == 10
    assert result["范围"]["目标条数"] == 60
    assert result["范围"]["已展示条数"] == 10
    text = json.dumps(result, ensure_ascii=False)
    assert "9007199254740993.0001" in text
    assert "private-" not in text and "snapshot_id" not in text and "budget_workspace" not in text
    assert "暂不汇总" in text and "主记录总数未知" in text


async def test_independent_nodes_keep_their_own_cursor_and_pinned_period(workspace):
    mcp = MCP()
    first = await queried(workspace, mcp, limit=10)
    await workspace.answer({"dataset": "flows"}, context(mcp))
    approvals = await workspace.answer({"dataset": "approvals"}, context(mcp))
    assert "暂无审批记录" in approvals["明细"]["提示"]
    more = await workspace.answer({"action": "continue", "dataset": "subjects"}, context(mcp))
    assert more["明细"]["记录"][0][0] == "11"
    assert more["概况"] == first["概况"]
    assert more["条件"] == first["条件"]
    assert len(mcp.calls) == 1
    assert "5475" in json.dumps(await workspace.answer({"dataset": "flows"}, context(mcp)), ensure_ascii=False)


async def test_execution_after_plan_is_matched_to_same_plan(workspace):
    mcp = MCP()
    await workspace.answer({"filters": FILTERS, "mode": "plans"}, context(mcp))
    result = await workspace.answer({"mode": "executions", "dataset": "flows"}, context(mcp))
    assert mcp.calls[1]["filters"]["mainTable"] == {**FILTERS["mainTable"], "source_id": "private-main"}
    assert result["明细"]["名称"] == "执行流水"
    assert result["条件"]["单位名称"] == "测试单位全称"


async def test_sort_and_nonzero_run_on_complete_set_before_limit(workspace):
    mcp = MCP()
    result = await queried(workspace, mcp, sort_by="剩余额度", execution_filter="nonzero", limit=10)
    rows = result["明细"]["记录"]
    assert result["范围"]["目标条数"] == 59
    assert rows[0][0] == "60" and rows[-1][0] == "51"
    more = await workspace.answer({"action": "continue"}, context(mcp))
    assert more["明细"]["记录"][0][0] == "50"
    assert len(mcp.calls) == 1


async def test_sort_uses_raw_precision_instead_of_rounded_display(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        value["full_records"][0]["detail1"][0]["remaining_quata"] = "0.0002"
        value["full_records"][0]["detail1"][1]["remaining_quata"] = "0.0001"
        return value

    mcp.call = changed
    result = await queried(workspace, mcp, sort_by="剩余额度", limit=1)
    assert result["明细"]["记录"][0][0] == "2"
    assert "0.0001" in result["明细"]["记录"][0]


async def test_filter_distinguishes_zero_missing_and_small_nonzero(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        rows = value["full_records"][0]["detail1"]
        rows[1]["process_money_inner"] = None
        rows[2]["process_money_inner"] = "0.00000001"
        return value

    mcp.call = changed
    zero = await queried(workspace, mcp, execution_filter="zero")
    assert zero["范围"]["目标条数"] == 1
    unknown = await workspace.answer({"execution_filter": "unknown"}, context(mcp))
    assert unknown["范围"]["目标条数"] == 1
    nonzero = await workspace.answer({"execution_filter": "nonzero", "sort_by": "内部执行", "limit": 1}, context(mcp))
    assert nonzero["明细"]["记录"][0][0] == "3"


async def test_cached_reads_reauthorize_and_threads_and_owners_do_not_mix(workspace):
    mcp = MCP()
    await queried(workspace, mcp)
    for ctx in (context(mcp, owner="other"), context(mcp, thread="other")):
        with pytest.raises(ValueError, match="重新提供"):
            await workspace.answer({"action": "continue"}, ctx)
    mcp.denied = True
    with pytest.raises(MCPAccessError, match="FORBIDDEN"):
        await workspace.answer({"action": "continue"}, context(mcp))
    assert len(mcp.calls) == 1


async def test_expired_context_requires_requery_and_does_not_reset_dates(workspace):
    mcp = MCP()
    await queried(workspace, mcp)
    workspace.clock = lambda: float("inf")
    with pytest.raises(ValueError, match="重新提供"):
        await workspace.answer({"action": "continue"}, context(mcp))
    assert len(mcp.calls) == 1


@pytest.mark.parametrize("payload", [{"snapshot_id": "x"}, {"page_no": 2}, {"limit": True}, {"limit": 51}, {"action": "continue", "filters": FILTERS}, {"sort_by": "不存在"}, {"dataset": "flows", "execution_filter": "nonzero"}])
async def test_invalid_requests_never_advance_context(workspace, payload):
    mcp = MCP()
    await queried(workspace, mcp, limit=1)
    with pytest.raises(ValueError):
        await workspace.answer(payload, context(mcp))
    more = await workspace.answer({"action": "continue"}, context(mcp))
    assert more["明细"]["记录"][0][0] == "2"


async def test_missing_host_thread_fails_closed(workspace):
    with pytest.raises(ValueError, match="对话"):
        await workspace.answer({"filters": FILTERS}, context(MCP(), thread=None))


async def test_empty_target_and_next_main_record_have_explicit_scope(workspace):
    mcp = MCP()
    await queried(workspace, mcp)
    empty = await workspace.answer({"search": "不存在的科目"}, context(mcp))
    assert empty["范围"]["目标条数"] == 0 and empty["明细"]["记录"] == []
    assert "未找到" in empty["明细"]["提示"]
    end = await workspace.answer({"action": "next_record"}, context(mcp))
    assert not end["概况"] and "未找到" in end["摘要"]
    calls = len(mcp.calls)
    again = await workspace.answer({"action": "next_record"}, context(mcp))
    assert again == end and len(mcp.calls) == calls


async def test_comparison_keeps_duplicate_keys_separate(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        value["full_records"][0]["detail1"][1]["source_detail_id"] = "private-0"
        return value

    mcp.call = changed
    result = await workspace.answer({"filters": FILTERS, "mode": "compare", "search": "关联编号重复"}, context(mcp))
    assert result["范围"]["目标条数"] == 4
    assert all(row[1] == "关联编号重复，未关联" for row in result["明细"]["记录"])
    assert "9007199254740993.0001" in json.dumps(result, ensure_ascii=False)


async def test_incomplete_presentation_is_rejected_instead_of_ranked(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        value["full_presentation"]["records"][0]["tables"][0]["rows"].pop()
        return value

    mcp.call = changed
    with pytest.raises(ValueError, match="不完整"):
        await queried(workspace, mcp, sort_by="剩余额度")


async def test_bounded_output_returns_truthful_continuation(workspace):
    mcp = MCP()
    workspace.MAX_CONTENT_BYTES = 5500
    result = await queried(workspace, mcp, limit=50)
    count = len(result["明细"]["记录"])
    assert 0 < count < 50
    assert result["范围"]["已展示条数"] == count and result["范围"]["尚未展示条数"] == 60 - count
    more = await workspace.answer({"action": "continue"}, context(mcp))
    assert int(more["明细"]["记录"][0][0]) == count + 1
    assert len(json.dumps(result, ensure_ascii=False).encode()) <= workspace.MAX_CONTENT_BYTES


async def test_model_contribution_has_no_browser_actions_or_result_marker(workspace):
    import deerflow_extension_budget

    from deerflow.extensions.registry import ExtensionRegistry

    registry = ExtensionRegistry()
    with registry.attributed_to("budget-test"):
        deerflow_extension_budget.install(registry, {"enabled": True})
    ((_, plugin),) = registry.build().plugins
    assert plugin.frontend is None and plugin.backend == ()
    mcp = MCP()
    result = await plugin.tools[0].handler({"mode": "executions", "filters": FILTERS, "limit": 1}, context(mcp))
    content = json.loads(result.content)
    assert content["明细"]["记录"] and "budget_workspace" not in result.content
    assert "private-main" not in result.content
    assert result.artifact["budget_query_trace"]["queries"][0]["source_ids"] == ["private-main"]
    mcp.denied = True
    from deerflow_extension_api.plugins import PluginActionError

    with pytest.raises(PluginActionError, match="无预算查询权限"):
        await plugin.tools[0].handler({"action": "continue"}, context(mcp))


async def test_output_budget_does_not_externalize_direct_answer(workspace):
    from langchain_core.messages import ToolMessage

    from deerflow.agents.middlewares.tool_output_budget_middleware import _patch_tool_message
    from deerflow.config.tool_output_config import ToolOutputConfig

    result = await queried(workspace, MCP(), limit=50)
    message = ToolMessage(content=json.dumps(result, ensure_ascii=False), tool_call_id="budget-answer", name="ext_business_budget_query")
    budgeted = _patch_tool_message(message, outputs_path=None, config=ToolOutputConfig())
    assert budgeted is message
    assert json.loads(budgeted.content)["明细"]["记录"] == result["明细"]["记录"]


async def test_concurrent_continuations_do_not_repeat_or_skip_rows(workspace):
    import asyncio

    mcp = MCP()
    await queried(workspace, mcp, limit=1)
    results = await asyncio.gather(*(workspace.answer({"action": "continue"}, context(mcp)) for _ in range(3)))
    assert [result["明细"]["记录"][0][0] for result in results] == ["2", "3", "4"]
    assert len(mcp.calls) == 1


async def test_oversized_or_full_cache_failure_does_not_consume_rows(workspace):
    mcp = MCP()
    await queried(workspace, mcp, limit=1)
    for setting in ("MAX_CONTENT_BYTES", "MAX_BYTES"):
        original = getattr(workspace, setting)
        setattr(workspace, setting, 1)
        with pytest.raises(ValueError):
            await workspace.answer({"action": "continue"}, context(mcp))
        setattr(workspace, setting, original)
    result = await workspace.answer({"action": "continue"}, context(mcp))
    assert result["明细"]["记录"][0][0] == "2"


async def test_expired_node_switch_does_not_query_an_unfiltered_new_year(workspace):
    mcp = MCP()
    await queried(workspace, mcp)
    workspace.clock = lambda: float("inf")
    with pytest.raises(ValueError, match="重新提供"):
        await workspace.answer({"dataset": "flows"}, context(mcp))
    assert len(mcp.calls) == 1


async def test_unknown_currency_is_never_ranked_with_rmb(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        value["full_records"][0]["detail1"][0]["cur_id"] = "ZZZ"
        table = value["full_presentation"]["records"][0]["tables"][0]
        table["rows"][0][table["columns"].index("币别")] = "币别待核对"
        return value

    mcp.call = changed
    with pytest.raises(ValueError, match="币别"):
        await queried(workspace, mcp, sort_by="剩余额度")


async def test_host_tool_node_preserves_direct_answer_and_thread_scope(workspace, monkeypatch):
    import deerflow_extension_budget
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    from deerflow.extensions import plugin_tools
    from deerflow.extensions.registry import ExtensionRegistry

    mcp = MCP()

    class Handle:
        def __init__(self, identity, declarations):
            assert identity["thread_id"] in {"one", "two"}
            assert declarations == (("financial_budget", "search_budget_plans"), ("financial_budget", "search_budget_executions"))

        async def __aenter__(self):
            return mcp

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr(plugin_tools, "ReadOnlyMCPAccess", Handle)
    registry = ExtensionRegistry()
    with registry.attributed_to("budget-test"):
        deerflow_extension_budget.install(registry, {"enabled": True})
    (tool,) = plugin_tools.build_plugin_tools(registry.build())
    graph = StateGraph(MessagesState)
    graph.add_node("tools", ToolNode([tool]))
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)
    runner = graph.compile()

    async def call(payload, thread):
        result = await runner.ainvoke({"messages": [AIMessage(content="", tool_calls=[{"id": "call", "name": tool.name, "args": payload}])]}, context={"user_id": "owner", "thread_id": thread})
        return result["messages"][-1]

    answer = await call({"mode": "executions", "filters": FILTERS, "limit": 1}, "one")
    assert answer.status == "success" and json.loads(answer.content)["明细"]["记录"]
    assert answer.artifact["budget_query_trace"]["queries"][0]["source_ids"] == ["private-main"]
    denied = await call({"action": "continue"}, "two")
    assert denied.status == "error" and "重新提供" in denied.content


async def test_execution_only_comparison_does_not_invent_plan_or_zero(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(server, tool, args):
        value = await original(server, tool, args)
        if tool.endswith("plans"):
            value["records"] = []
            value["full_records"] = []
            value["full_presentation"]["records"] = []
            value["page"]["returned_count"] = 0
            value["detail_pages"] = []
        return value

    mcp.call = changed
    await queried(workspace, mcp, limit=1)
    result = await workspace.answer({"mode": "compare"}, context(mcp))
    assert all(row[1] == "仅有执行" and row[4] == "—" for row in result["明细"]["记录"])
    assert result["范围"]["目标条数"] == 60


async def test_shortened_attachment_cannot_claim_complete_ranking(workspace):
    mcp = MCP()
    original = mcp.call

    async def changed(*args):
        value = await original(*args)
        value["full_records"][0]["detail1"].pop()
        value["full_presentation"]["records"][0]["tables"][0]["rows"].pop()
        return value

    mcp.call = changed
    with pytest.raises(ValueError, match="不完整"):
        await queried(workspace, mcp, sort_by="剩余额度", limit=10)


async def test_repeating_same_filters_does_not_erase_other_node_progress(workspace):
    mcp = MCP()
    await queried(workspace, mcp, limit=10)
    await workspace.answer({"filters": FILTERS, "mode": "executions", "dataset": "flows", "limit": 5}, context(mcp))
    await workspace.answer({"filters": FILTERS, "mode": "executions", "dataset": "approvals"}, context(mcp))
    result = await workspace.answer({"action": "continue", "mode": "executions", "dataset": "subjects"}, context(mcp))
    assert result["明细"]["记录"][0][0] == "11"
    assert len(mcp.calls) == 1


async def test_continuation_hints_resume_requested_node_after_empty_approvals(workspace):
    mcp = MCP()
    await queried(workspace, mcp, limit=10)
    await workspace.answer({"filters": FILTERS, "dataset": "flows", "limit": 5}, context(mcp))
    approvals = await workspace.answer({"filters": FILTERS, "dataset": "approvals"}, context(mcp))
    hint = next(hint for hint in approvals["内部续查"] if hint["名称"] == "科目执行汇总")
    assert hint["已展示条数"] == 10 and hint["目标条数"] == 60
    more = await workspace.answer(hint["调用"], context(mcp))
    assert more["明细"]["记录"][0][0] == "11"
    assert len(mcp.calls) == 1


async def test_blank_approval_rows_have_explicit_business_content_counts(workspace):
    from financial_budget_mcp.presentation import present_full_result

    mcp = MCP()
    original = mcp.call

    async def blank(*args):
        value = await original(*args)
        value["full_records"][0]["detail3"] = [{}, {}, {}]
        next(page for page in value["detail_pages"] if page["node"] == "detail3")["remaining"] = 3
        value["full_presentation"] = present_full_result(value)
        return value

    mcp.call = blank
    result = await queried(workspace, mcp, dataset="approvals")
    assert result["范围"]["源明细条数"] == 3
    assert result["范围"]["可展示源明细条数"] == 0
    assert result["明细"]["记录"] == []
    assert "3 条原始明细" in result["明细"]["提示"]
    assert "业务内容为空" in result["明细"]["提示"]


async def test_report_source_uses_four_native_reads_and_publishes_no_model_json(workspace):
    from deerflow_extension_budget.report import collect_report_source

    class Outputs:
        async def publish(self, files):
            self.files = files
            return {"budget-source.json": "/mnt/user-data/outputs/plugin-new/budget-source.json"}

    mcp, outputs = MCP(), Outputs()
    ctx = context(mcp)
    ctx.output_files = outputs
    result = await collect_report_source(workspace, {"filters": FILTERS}, ctx)
    bundle = json.loads(outputs.files["budget-source.json"])
    assert len(bundle["requests"]) == len(mcp.calls) == 4
    assert bundle["requests"][0]["result"]["full_records"][0]["detail1"][0]["b_money"] == "9007199254740993.0001"
    assert len(result["数据文件"]) > 0
    assert "9007199254740993" not in json.dumps(result)
    assert [r["result"]["page"]["returned_count"] for r in bundle["requests"]] == [1, 0, 1, 0]
    assert all(call["detail_limit"] == 0 for call in mcp.calls)


async def test_report_bundle_imports_with_existing_engine(workspace):
    import importlib.util

    from deerflow_extension_budget.report import collect_report_source

    class Outputs:
        async def publish(self, files):
            self.bundle = json.loads(files["budget-source.json"])
            return {"budget-source.json": "/mnt/user-data/outputs/new/budget-source.json"}

    ctx = context(MCP())
    ctx.output_files = Outputs()
    await collect_report_source(workspace, {"filters": FILTERS}, ctx)
    spec = importlib.util.spec_from_file_location("report_engine_test", ROOT / "skills/public/budget-analysis/scripts/generate.py")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    state = engine.import_bundle(ctx.output_files.bundle)
    assert state["phase"] == "complete" and state["calls"] == 4
    assert len(engine.analyze(state)["rows"]) == 60


async def test_report_does_not_publish_after_native_revocation(workspace):
    from deerflow_extension_budget.report import collect_report_source

    class Revoked(MCP):
        async def call(self, *args):
            value = await super().call(*args)
            if len(self.calls) == 4:
                self.denied = True
            return value

    class Outputs:
        async def publish(self, files):
            pytest.fail("revoked native grants must not publish")

    ctx = context(Revoked())
    ctx.output_files = Outputs()
    with pytest.raises(MCPAccessError, match="FORBIDDEN"):
        await collect_report_source(workspace, {"filters": FILTERS}, ctx)


async def test_report_second_plan_page_timeout_does_not_publish(workspace):
    from deerflow_extension_budget.report import collect_report_source

    class TimeoutOnSecondPlanPage(MCP):
        async def call(self, server, tool, args):
            if tool.endswith("plans") and args["page_no"] == 2:
                self.calls.append(copy.deepcopy(args))
                raise TimeoutError("simulated second plan page timeout")
            return await super().call(server, tool, args)

    class Outputs:
        async def publish(self, files):
            pytest.fail("incomplete collection must not be published")

    mcp = TimeoutOnSecondPlanPage()
    ctx = context(mcp)
    ctx.output_files = Outputs()
    with pytest.raises(TimeoutError, match="second plan page"):
        await collect_report_source(workspace, {"filters": FILTERS}, ctx)
    assert [call["page_no"] for call in mcp.calls] == [1, 2]
    assert all(call["filters"] == FILTERS for call in mcp.calls)


async def test_report_denied_before_budget_transport_or_publication(workspace):
    from deerflow_extension_budget.report import collect_report_source

    class Outputs:
        async def publish(self, files):
            pytest.fail("unauthorized collection must not be published")

    mcp = MCP()
    mcp.denied = True
    ctx = context(mcp)
    ctx.output_files = Outputs()
    with pytest.raises(MCPAccessError, match="FORBIDDEN"):
        await collect_report_source(workspace, {"filters": FILTERS}, ctx)
    assert mcp.calls == []


async def test_report_rejects_repeated_or_mismatched_main_records(workspace):
    from deerflow_extension_budget.report import collect_report_source

    class Repeated(MCP):
        async def call(self, server, tool, args):
            args = copy.deepcopy(args)
            args["page_no"] = 1
            result = await super().call(server, tool, args)
            result["page"]["page_no"] = len(self.calls)
            return result

    ctx = context(Repeated())
    ctx.output_files = SimpleNamespace()
    with pytest.raises(ValueError, match="重复"):
        await collect_report_source(workspace, {"filters": FILTERS}, ctx)


async def test_report_limits_do_not_publish_partial_source(workspace, monkeypatch):
    import deerflow_extension_budget.report as module

    class Outputs:
        async def publish(self, files):
            pytest.fail("incomplete collection must not be published")

    ctx = context(MCP())
    ctx.output_files = Outputs()
    monkeypatch.setattr(module, "MAX_CALLS", 1)
    with pytest.raises(ValueError, match="限制"):
        await module.collect_report_source(workspace, {"filters": FILTERS}, ctx)
    monkeypatch.setattr(module, "MAX_CALLS", 200)
    monkeypatch.setattr(module, "MAX_BYTES", 1)
    with pytest.raises(ValueError, match="限制"):
        await module.collect_report_source(workspace, {"filters": FILTERS}, ctx)


async def test_report_action_dispatch_returns_source_receipt_without_financial_json(workspace):
    import deerflow_extension_budget

    from deerflow.extensions.registry import ExtensionRegistry

    registry = ExtensionRegistry()
    with registry.attributed_to("budget-test"):
        deerflow_extension_budget.install(registry, {"enabled": True})
    ((_, plugin),) = registry.build().plugins

    class Outputs:
        async def publish(self, files):
            return {"budget-source.json": "/mnt/user-data/outputs/new/budget-source.json"}

    ctx = context(MCP())
    ctx.output_files = Outputs()
    result = await plugin.tools[0].handler({"action": "report", "filters": FILTERS}, ctx)
    assert json.loads(result.content)["取数次数"] == 4
    assert "9007199254740993" not in result.content
    assert result.artifact == {"budget_report_source": "/mnt/user-data/outputs/new/budget-source.json"}
    with pytest.raises(Exception, match="不使用局部"):
        await plugin.tools[0].handler({"action": "report", "filters": FILTERS, "limit": 5}, ctx)
