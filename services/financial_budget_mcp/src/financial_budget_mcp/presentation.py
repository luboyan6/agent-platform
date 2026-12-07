"""Chinese business view of the visible slice; original OA data stays untouched."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from financial_budget_mcp.models import (
    BudgetPresentation,
    BusinessRecord,
    BusinessTable,
    ExecutionApproval,
    ExecutionFlow,
    ExecutionMainTable,
    ExecutionSummary,
    PlanAdjustment,
    PlanDetail,
    PlanMainTable,
)

HIDDEN_FIELDS = {"id", "source_id", "source_detail_id", "source_process_id", "source_approval_id", "budget_id"}
FIELD_LABELS = {"corp_name": "单位名称", "begin_date": "计划开始日期", "end_date": "计划结束日期"}
PLAN_NODES = (
    ("detail1", PlanDetail, "预算科目明细", "各预算科目的项目、币别及上报金额。"),
    ("detail2", PlanAdjustment, "预算调整信息", "新调整、已通过及未通过调整金额与留存金额。"),
)
EXECUTION_NODES = (
    ("detail1", ExecutionSummary, "科目执行汇总", "逐科目上报金额、剩余额度、执行比例及内部、外部、在途金额，不作层级加总。"),
    ("detail2", ExecutionFlow, "执行流水", "执行日期、单据号及执行金额；现有数据无法逐笔归属科目。"),
    ("detail3", ExecutionApproval, "审批记录", "OA 返回的审批人、操作、时间及意见。"),
)


def cell_value(model: type, field: str, value: Any) -> str:
    if value is None:
        return "—"
    if value == "":
        return "未提供"
    if field == "cur_id":
        return "人民币（CNY）" if value in {"CN", "CNY"} else "币别待核对"
    definition = model.model_fields[field]
    description = definition.description or ""
    if field == "time_type":
        description = ExecutionMainTable.model_fields["time_type"].description
    options = dict(re.findall(r"/\s*(\d+):\s*([^/]+)", description))
    if options:
        label = options.get(value)
        if label is not None:
            if field in {"time_type", "time_type_label"}:
                return {"年": "年度计划", "季": "季度计划", "月": "月度计划", "周": "周计划", "天": "日计划"}[label.strip()]
            return label.strip()
        # OA sometimes supplies a real label instead of the documented option code.
        return "待核对" if str(value).isascii() else str(value)
    if field == "item_level":
        return f"第{value}级" if str(value).isdigit() else "层级待核对"
    if field in AMOUNT_FIELDS:
        number = Decimal(value)
        with localcontext() as context:
            context.prec = max(28, len(number.as_tuple().digits) + abs(number.as_tuple().exponent) + 3)
            return f"{number.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"
    return str(value)


AMOUNT_FIELDS = {
    "b_money_total",
    "b_money",
    "budget_money_year",
    "proj_budget_total",
    "btemp_money",
    "bsuper_money",
    "btemp_money_nopass",
    "retained_amount",
    "process_money_inner",
    "process_money_inner_temp",
    "process_money_out",
    "process_money_out_temp",
    "plan_b_money_total",
    "remaining_quata",
    "process_money",
    "item_natual_bal",
    "item_parent_bal",
    "item_top_bal",
    "process_natual_money",
}


def _fields(model: type, rows: list[dict]) -> list[str]:
    return [
        name
        for name, field in model.model_fields.items()
        if name not in HIDDEN_FIELDS and not field.exclude and any(name in row for row in rows)
    ]


def _label(model: type, name: str) -> str:
    return FIELD_LABELS.get(name) or model.model_fields[name].description.split("；")[0]


def present_result(data: dict) -> dict:
    """Only project returned rows: deferred rows must never leak into the business view."""
    plan = data["source"]["interface"] == "zjysjh"
    title = "预算计划" if plan else "预算执行"
    query = {FIELD_LABELS[name]: value for name, value in data["applied_filters"]["mainTable"].items() if name in FIELD_LABELS}
    retrieved = datetime.fromisoformat(data["source"]["retrieved_at"]).astimezone(timezone(timedelta(hours=8)))
    page = data["page"]
    scan = data.get("scan")
    count = page["returned_count"]
    message = f"第 {page['page_no']} 页，返回 {count} 条{title}。"
    if scan:
        if scan["status"] == "complete":
            message += f"本次扫描共 {page['total']} 条；扫描期间数据可能变化。"
        else:
            state = "统计尚未完成" if scan["status"] == "running" else "统计中断"
            message += f"{state}，已扫描 {scan['scanned_records']} 条，总数未知。"
    elif not count:
        unit = query.get("单位名称", "所选单位")
        message = (
            f"未找到【{unit}】在【{query.get('计划开始日期', '—')} 至 {query.get('计划结束日期', '—')}】的{title}"
            f"（第 {page['page_no']} 页）。请确认单位全称及计划起止日期；计划起止日期需与 OA 一致。"
        )
    if count and page.get("total") is None:
        message += "总数及是否还有下一页尚未知；需要时可继续查询下一页。"
    notes = [
        "数据来源：OA 资金预算；金额显示两位小数，原始精度保留供核对。",
        "— 表示未返回值；未提供表示 OA 返回空文本，不能据此判断权限。",
    ]
    if not plan:
        notes += ["单位执行总额及总体执行率：加总口径待核实。", "零值仅表示对应字段为零，不代表没有执行；请结合执行流水核对。"]
    records = []
    for index, record in enumerate(data["records"]):
        main_model = PlanMainTable if plan else ExecutionMainTable
        main = record["mainTable"]
        fields = {"序号": str((page["page_no"] - 1) * page["page_size"] + index + 1)}
        fields.update({_label(main_model, name): cell_value(main_model, name, main.get(name)) for name in _fields(main_model, [main])})
        tables = []
        for node, model, name, description in PLAN_NODES if plan else EXECUTION_NODES:
            rows = record.get(node, [])
            paging = next((entry for entry in data["detail_pages"] if entry["record_index"] == index and entry["node"] == node), None)
            offset = paging["offset"] if paging else 0
            remaining = paging["remaining"] if paging else 0
            names = _fields(model, rows)
            values = [[str(offset + i + 1)] + [cell_value(model, field, row.get(field)) for field in names] for i, row in enumerate(rows)]
            if rows and not any(row.get(field) not in (None, "") for row in rows for field in names):
                values = []
                table_message = f"OA 未提供{name}的业务内容，无法确认详情。"
            elif not rows:
                if remaining:
                    table_message = f"本次尚未展示{name}，还有 {remaining} 条可查看。"
                elif offset:
                    table_message = "当前分页没有可显示的记录。"
                elif node not in record:
                    table_message = f"OA 未返回{name}。"
                else:
                    table_message = f"暂无{name}"
            else:
                table_message = f"本次展示 {len(rows)} 条，还有 {remaining} 条可查看。按 OA 返回顺序，非金额排名。"
            tables.append(
                BusinessTable(
                    title=name,
                    description=description,
                    columns=["序号"] + [_label(model, field) for field in names],
                    rows=values,
                    message=table_message,
                )
            )
        records.append(BusinessRecord(fields=fields, tables=tables))
    return BudgetPresentation(
        title=title,
        query=query,
        retrieved_at=retrieved.strftime("%Y-%m-%d %H:%M:%S 北京时间"),
        message=message,
        records=records,
        notes=notes,
    ).model_dump()


def present_full_result(data: dict) -> dict:
    """Artifact-only complete business view for authorized backend analysis."""
    records = data["full_records"]
    pages = [
        {"record_index": index, "node": node, "offset": 0, "returned": len(rows), "remaining": 0, "next_offset": None}
        for index, record in enumerate(records)
        for node, rows in record.items()
        if node != "mainTable" and isinstance(rows, list)
    ]
    return present_result({**data, "records": records, "detail_pages": pages})
