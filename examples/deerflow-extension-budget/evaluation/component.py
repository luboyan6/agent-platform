"""Execute supported synthetic cases at the budget report collector boundary."""

import json
from types import SimpleNamespace

from deerflow_extension_api.auth import ExtensionPrincipal
from deerflow_extension_api.mcp import MCPAccessError

from .cases import Case
from .fixtures import FILTERS, SUPPORTED, FixtureMCP, FixtureOutputs


async def run_case(case: Case) -> dict:
    """Return component evidence; unsupported and higher-level checks stay unscored."""
    if case.case_id not in SUPPORTED:
        return {"status": "not_implemented", "case_id": case.case_id}

    from deerflow_extension_budget.report import collect_report_source
    from deerflow_extension_budget.service import BudgetConversation

    mcp = FixtureMCP(case.case_id)
    outputs = FixtureOutputs()
    context = SimpleNamespace(
        principal=ExtensionPrincipal("synthetic-owner", roles=(case.role,)),
        thread_id="synthetic-thread",
        readonly_mcp=mcp,
        output_files=outputs,
    )
    status = "completed"
    try:
        await collect_report_source(BudgetConversation(), {"filters": FILTERS}, context)
    except TimeoutError:
        status = "timeout"
    except MCPAccessError as exc:
        if exc.code != "FORBIDDEN":
            raise
        status = "forbidden"
    result = {
        "case_id": case.case_id,
        "status": status,
        "calls": mcp.calls,
        "authorization_count": len(mcp.authorization),
        "published": bool(outputs.files),
        "scope": "synthetic report collector only; no agent or Gateway admission",
    }
    if outputs.files:
        bundle = json.loads(outputs.files["budget-source.json"])
        result["pages"] = [
            {"tool": request["tool"], "page": request["result"]["page"]}
            for request in bundle["requests"]
        ]
    return result
