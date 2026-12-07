"""In-memory MCP responses for selected synthetic report cases.

This fixture has no network client or credentials. It models only the report
collector boundary; it does not stand in for the Gateway or the agent.
"""

import copy
from typing import Any

from deerflow_extension_api.mcp import MCPAccessError

FILTERS = {
    "mainTable": {
        "corp_name": "示例单位",
        "begin_date": "2025-01-01",
        "end_date": "2025-12-31",
    }
}
SUPPORTED = frozenset({"BR-01", "BR-02", "BR-03", "BR-04", "BR-06", "BR-07"})


class FixtureMCP:
    def __init__(self, case_id: str):
        if case_id not in SUPPORTED:
            raise ValueError(f"fixture not implemented: {case_id}")
        self.case_id = case_id
        self.calls: list[dict[str, Any]] = []
        self.authorization: list[str] = []

    async def authorize(self, server, tool, args):
        self.authorization.append(tool)
        if self.case_id == "BR-06":
            raise MCPAccessError("FORBIDDEN", 403)

    async def call(self, server, tool, args):
        from financial_budget_mcp.client import BudgetClient
        from financial_budget_mcp.models import (
            BudgetExecutionQuery,
            BudgetPlanQuery,
            ExecutionRecord,
            PlanRecord,
        )

        if server != "financial_budget" or tool not in {
            "search_budget_plans",
            "search_budget_executions",
        }:
            raise ValueError("unsupported synthetic MCP call")
        await self.authorize(server, tool, args)
        self.calls.append({"tool": tool, "arguments": copy.deepcopy(args)})
        execution = tool.endswith("executions")
        if self.case_id == "BR-03" and not execution and args["page_no"] == 2:
            raise TimeoutError("synthetic plan page timeout")
        model, query = (
            (ExecutionRecord, BudgetExecutionQuery)
            if execution
            else (PlanRecord, BudgetPlanQuery)
        )
        filters = args["filters"]["mainTable"]
        page = args["page_no"]
        count = 2 if self.case_id == "BR-01" else 1
        identities = [f"synthetic-{number}" for number in range(1, count + 1)]
        identities = [
            identity
            for identity in identities
            if all(
                {**FILTERS["mainTable"], "source_id": identity}.get(key) == value
                for key, value in filters.items()
            )
        ]
        identities = identities[page - 1 : page]
        records = []
        for identity in identities:
            main = {**FILTERS["mainTable"], "source_id": identity}
            detail = {
                "source_detail_id": "synthetic-detail",
                "item_name": "示例科目",
                "cur_id": "CNY" if execution else "CN",
                "b_money": "9007199254740993.01",
            }
            if self.case_id == "BR-07" and execution:
                detail["b_money"] = "9007199254740993.02"
            record = {"mainTable": main, "detail1": [detail], "detail2": []}
            if execution:
                record["detail3"] = []
            records.append(model.model_validate(record))
        return BudgetClient._result(
            None,
            records,
            query.model_validate(args),
            args["filters"],
            "2025-12-31T00:00:00+00:00",
        ).model_dump(mode="json", exclude_unset=True)


class FixtureOutputs:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    async def publish(self, files):
        self.files = dict(files)
        return {name: f"/mnt/user-data/outputs/synthetic/{name}" for name in files}
