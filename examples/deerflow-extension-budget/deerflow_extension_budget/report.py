"""Collect genuine full MCP attachments directly into an owner-bound output file."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import Any

from deerflow_extension_api.plugins import ToolContext

from .service import TOOLS, BudgetConversation, _filters

MAX_BYTES = 8 * 1024 * 1024
MAX_CALLS = 200


async def collect_report_source(
    conversation: BudgetConversation, payload: Mapping[str, Any], context: ToolContext
) -> dict[str, Any]:
    conversation._key(context)
    if set(payload) - {"action", "filters"} or "filters" not in payload:
        raise ValueError(
            "完整报告请提供单位全称和实际计划期间，不使用局部筛选或排序条件"
        )
    if getattr(context, "output_files", None) is None:
        raise ValueError("当前运行版本尚未支持报告数据落盘，请联系管理员升级")
    filters = _filters(payload["filters"])
    main = filters["mainTable"]
    if not main.get("corp_name") or main["begin_date"] > main["end_date"]:
        raise ValueError("完整报告请提供单位全称和有效计划起止日期")
    bundle = {"version": 1, "filters": filters, "requests": []}
    access = conversation._access(context)

    async def read(kind, conditions, page):
        if len(bundle["requests"]) >= MAX_CALLS:
            raise ValueError("报告取数超过200次限制，请缩小到明确单位和计划期间")
        args = {
            "filters": copy.deepcopy(conditions),
            "page_no": page,
            "page_size": 1,
            "detail_offset": 0,
            "detail_limit": 0,
        }
        result = await access.call(conversation.server, TOOLS[kind], args)
        records = result.get("full_records")
        metadata = result.get("page", {})
        if (
            not isinstance(metadata, Mapping)
            or not isinstance(records, list)
            or len(records) > 1
            or metadata.get("page_no") != page
            or metadata.get("page_size") != 1
            or metadata.get("returned_count") != len(records)
            or result.get("applied_filters") != conditions
        ):
            raise ValueError("预算完整附件或查询条件不一致，不能生成完整报告")
        if records:
            table = (
                records[0].get("mainTable") if isinstance(records[0], dict) else None
            )
            if not isinstance(table, dict) or any(
                table.get(key) != value
                for key, value in conditions["mainTable"].items()
            ):
                raise ValueError("预算主记录与查询条件不一致")
        bundle["requests"].append(
            {
                "tool": "financial_budget_" + TOOLS[kind],
                "arguments": args,
                "result": dict(result),
            }
        )
        if (
            len(json.dumps(bundle, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            > MAX_BYTES
        ):
            raise ValueError("报告原始数据超过8 MiB限制，请缩小计划范围")
        return records

    plans = []
    page = 1
    while records := await read("plans", filters, page):
        record = records[0]
        identity = record["mainTable"].get("source_id")
        if (
            not isinstance(identity, str)
            or not identity.strip()
            or any(r["mainTable"]["source_id"] == identity for r in plans)
        ):
            raise ValueError("预算主记录编号缺失或重复，停止完整采集")
        plans.append(record)
        page += 1
    if not plans:
        raise ValueError("未查询到计划，请先核对单位全称和OA计划起止日期")
    for plan in plans:
        table = plan["mainTable"]
        conditions = {
            "mainTable": {
                key: table[key]
                for key in ("source_id", "corp_name", "begin_date", "end_date")
            }
        }
        page = 1
        seen = set()
        while records := await read("executions", conditions, page):
            identity = records[0]["mainTable"].get("source_id")
            if identity in seen:
                raise ValueError("执行主记录重复，停止完整采集")
            seen.add(identity)
            page += 1
    # A changed grant must not publish data collected earlier in this invocation.
    for request in bundle["requests"]:
        kind = "plans" if request["tool"].endswith("_plans") else "executions"
        await access.authorize(conversation.server, TOOLS[kind], request["arguments"])
    content = json.dumps(bundle, ensure_ascii=False, allow_nan=False).encode("utf-8")
    paths = await context.output_files.publish({"budget-source.json": content})
    return {
        "状态": "完整原始数据已保存，尚待脚本核验和导出，不得宣称报告已完成",
        "数据文件": paths["budget-source.json"],
        "取数次数": len(bundle["requests"]),
        "计划主记录数": len(plans),
        "报告步骤": "使用 budget-analysis/scripts/generate.py import --input 数据文件绝对路径 --state 全新状态文件绝对路径；成功后再用 report --state 同一状态路径 --output 全新报告目录。交付实际生成的五类文件。",
        "说明": "两路已读至终止空页；OA不保证一致快照；单位指标暂不汇总，流水不猜科目关联。",
    }
