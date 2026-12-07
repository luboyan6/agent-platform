"""Thread-bound budget answers using only host-authorized complete MCP attachments."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from .comparison import comparison_section

TOOLS = {"plans": "search_budget_plans", "executions": "search_budget_executions"}
EXECUTION_FIELDS = (
    "process_money_inner",
    "process_money_out",
    "process_money_inner_temp",
    "process_money_out_temp",
)
# The service owns Chinese labels/dictionaries. This map identifies exact numeric
# source values for calculation; it never translates OA option codes.
AMOUNT_COLUMNS = {
    "上报金额合计": "b_money_total",
    "上报金额": "b_money",
    "本年度预算资金": "budget_money_year",
    "项目预算总额": "proj_budget_total",
    "新调整金额": "btemp_money",
    "已调整金额（已通过）": "bsuper_money",
    "新调整金额（未通过）": "btemp_money_nopass",
    "留存金额": "retained_amount",
    "追加金额（已追加）": "bsuper_money",
    "追加金额（在途）": "btemp_money",
    "内部执行": "process_money_inner",
    "内部执行-在途": "process_money_inner_temp",
    "外部执行": "process_money_out",
    "外部执行-在途": "process_money_out_temp",
    "计划上报合计金额": "plan_b_money_total",
    "剩余额度": "remaining_quata",
    "执行金额": "process_money",
    "科目余额（人民币）": "item_natual_bal",
    "上级科目余额": "item_parent_bal",
    "大科目余额": "item_top_bal",
    "执行金额（人民币）": "process_natual_money",
}
NUMERIC_COLUMNS = {
    **AMOUNT_COLUMNS,
    "执行比例": "execution_ratio",
    "剩余额度占比": "remaining_quata_ratio",
    "误差率": "deviation_rate",
}
DATASETS = {
    "subjects": 0,
    "adjustments": 1,
    "flows": 1,
    "approvals": 2,
    "comparison": 0,
}


@dataclass
class Cursor:
    options: dict[str, Any] = field(default_factory=dict)
    offset: int = 0
    total: int = 0


@dataclass
class Snapshot:
    created: float
    filters: dict
    page_no: int
    root_kind: str
    sections: dict[str, dict] = field(repr=False)
    mode: str
    dataset: str
    trace_id: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    cursors: dict[tuple[str, str], Cursor] = field(default_factory=dict, repr=False)


def _filters(filters):
    filters = copy.deepcopy(filters)
    if not isinstance(filters, dict) or set(filters) - {"mainTable"}:
        raise ValueError("查询条件无效")
    main = filters.setdefault("mainTable", {})
    if not isinstance(main, dict) or set(main) - {
        "corp_name",
        "source_id",
        "begin_date",
        "end_date",
    }:
        raise ValueError("查询条件无效")
    year = datetime.now(timezone(timedelta(hours=8))).year
    main.setdefault("begin_date", f"{year}-01-01")
    main.setdefault("end_date", f"{year}-12-31")
    for name, value in main.items():
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValueError("请提供单位全称及有效计划日期")
        if name.endswith("date"):
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("计划日期格式应为年-月-日")
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError("计划日期无效，请核对 OA 计划起止日期") from None
    return filters


def _exact(value):
    if value is None:
        return "—"
    return "未提供" if value == "" else value


def _number(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", value
    ):
        raise ValueError("预算数值格式无法核对，不能完成筛选或排序，请联系管理员")
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("预算数值无效，请联系管理员")
    return number


class BudgetConversation:
    MAX_BYTES = 8 * 1024 * 1024
    MAX_SNAPSHOTS = 16
    MAX_CONTENT_BYTES = 24 * 1024
    # Stay below the host's default 12,000-character externalization threshold,
    # including numeric-heavy tables whose UTF-8 byte size is comparatively small.
    MAX_CONTENT_CHARS = 9_000
    TTL = 600

    def __init__(self, server="financial_budget", *, clock=time.monotonic):
        self.server = server
        self.clock = clock
        self.snapshots: dict[tuple[str, str], Snapshot] = {}
        # Serialize continuation commits, including parallel subagent calls. Do not
        # leave unbounded per-thread locks behind after caches expire.
        self._lock = asyncio.Lock()

    @staticmethod
    def _key(context):
        owner, thread = context.principal.user_id, context.thread_id
        if not owner or not isinstance(thread, str) or not thread.strip():
            raise ValueError("预算查询缺少当前对话，请在已登录的对话中重试")
        return owner, thread

    @staticmethod
    def _access(context):
        if context.readonly_mcp is None:
            raise ValueError("预算查询暂不可用，请联系管理员检查服务")
        return context.readonly_mcp

    def _expire(self):
        for key, item in list(self.snapshots.items()):
            if self.clock() - item.created >= self.TTL:
                del self.snapshots[key]

    @staticmethod
    def _size(item):
        # Include cursor metadata as well as the complete source/business payload.
        return len(
            json.dumps(
                {
                    "filters": item.filters,
                    "sections": item.sections,
                    "cursors": [cursor.__dict__ for cursor in item.cursors.values()],
                },
                ensure_ascii=False,
            ).encode("utf-8")
        )

    async def _query(self, kind, arguments, context):
        result = await self._access(context).call(self.server, TOOLS[kind], arguments)
        records, presentation = (
            result.get("full_records"),
            result.get("full_presentation"),
        )
        if not isinstance(records, list) or not isinstance(presentation, dict):
            raise ValueError("预算服务尚未提供完整中文结果，请管理员更新并重启预算服务")
        business = presentation.get("records")
        if (
            not isinstance(business, list)
            or len(records) != len(business)
            or len(records) > 1
            or result["page"]["returned_count"] != len(records)
        ):
            raise ValueError("预算结果不完整，请联系管理员检查")
        result = copy.deepcopy(result)
        for record, displayed in zip(
            result["full_records"], result["full_presentation"]["records"], strict=True
        ):
            for name, value in arguments["filters"]["mainTable"].items():
                if record["mainTable"].get(name) != value:
                    raise ValueError(
                        "OA 返回的单位或期间与查询不一致，请联系管理员核对"
                    )
            tables = displayed["tables"]
            if len(tables) != (2 if kind == "plans" else 3):
                raise ValueError("预算结果不完整，请联系管理员检查")
            for index, table in enumerate(tables, 1):
                raw_rows = record.get(f"detail{index}") or []
                if record.get(f"detail{index}") is not None:
                    pages = [
                        page
                        for page in result["detail_pages"]
                        if page["record_index"] == 0
                        and page["node"] == f"detail{index}"
                    ]
                    if (
                        len(pages) != 1
                        or pages[0]["offset"] != 0
                        or pages[0]["returned"] != 0
                        or pages[0]["remaining"] != len(raw_rows)
                    ):
                        raise ValueError(
                            "预算结果不完整，不能完成全集分析，请联系管理员"
                        )
                rows = table["rows"]
                # A genuinely blank source row has a business explanation and no
                # projected rows. A partial nonempty projection is never rankable.
                if len(rows) != len(raw_rows) and not (
                    not rows and "OA 未提供" in table["message"]
                ):
                    raise ValueError("预算结果不完整，不能完成全集分析，请联系管理员")
                for ordinal, row in enumerate(rows, 1):
                    if len(row) != len(table["columns"]) or row[0] != str(ordinal):
                        raise ValueError("预算结果不完整，请联系管理员检查")
                    raw = raw_rows[int(row[0]) - 1]
                    for column, label in enumerate(table["columns"]):
                        if label in AMOUNT_COLUMNS:
                            value = raw.get(AMOUNT_COLUMNS[label])
                            if value not in (None, ""):
                                _number(value)
                            row[column] = _exact(value)
            for label, source in AMOUNT_COLUMNS.items():
                if label in displayed["fields"]:
                    displayed["fields"][label] = _exact(record["mainTable"].get(source))
        return {"kind": kind, "arguments": copy.deepcopy(arguments), "result": result}

    async def _authorize(self, item, context):
        for section in item.sections.values():
            await self._access(context).authorize(
                self.server, TOOLS[section["kind"]], section["arguments"]
            )

    async def _ensure(self, item, kind, context):
        if kind in item.sections:
            return
        root = item.sections[item.root_kind]
        records = root["result"]["full_records"]
        if not records:
            return
        main = records[0]["mainTable"]
        if not main.get("source_id"):
            raise ValueError("计划缺少关联信息，无法查询同计划数据，请联系管理员核对")
        arguments = {
            "filters": {
                "mainTable": {
                    name: main[name]
                    for name in ("source_id", "corp_name", "begin_date", "end_date")
                }
            },
            "page_no": 1,
            "page_size": 1,
            "detail_limit": 0,
        }
        item.sections[kind] = await self._query(kind, arguments, context)

    async def answer(self, payload, context):
        if set(payload) - {
            "action",
            "mode",
            "filters",
            "dataset",
            "search",
            "execution_filter",
            "sort_by",
            "descending",
            "limit",
        }:
            raise ValueError("预算查询参数无效，请通过对话说明查询要求")
        action = payload.get("action", "query")
        if action not in {"query", "continue", "next_record"} or (
            action != "query" and "filters" in payload
        ):
            raise ValueError("变更单位或期间时请重新查询")
        options = {
            name: payload[name]
            for name in ("search", "execution_filter", "sort_by", "descending", "limit")
            if name in payload
        }
        if (
            not isinstance(options.get("search", ""), str)
            or len(options.get("search", "")) > 200
        ):
            raise ValueError("请提供有效科目关键词")
        if options.get("execution_filter", "all") not in {
            "all",
            "nonzero",
            "zero",
            "unknown",
        }:
            raise ValueError("执行字段条件无效")
        if (
            not isinstance(options.get("sort_by", ""), str)
            or len(options.get("sort_by", "")) > 100
            or type(options.get("descending", False)) is not bool
        ):
            raise ValueError("排序要求无效")
        if (
            type(options.get("limit", 20)) is not int
            or not 1 <= options.get("limit", 20) <= 50
        ):
            raise ValueError("一次可回答一至五十条，请继续分批查看")
        key = self._key(context)
        async with self._lock:
            self._expire()
            cached = self.snapshots.get(key)
            if cached is None and (action != "query" or "filters" not in payload):
                raise ValueError(
                    "当前对话查询已过期或尚未开始，请重新提供单位和计划期间"
                )
            requested_filters = (
                _filters(payload["filters"]) if "filters" in payload else None
            )
            changed_conditions = requested_filters is not None and (
                cached is None or requested_filters != cached.filters
            )
            dataset = payload.get(
                "dataset",
                "comparison"
                if payload.get("mode") == "compare"
                else "subjects"
                if "mode" in payload
                else cached.dataset
                if cached
                else "subjects",
            )
            mode = payload.get(
                "mode",
                "executions"
                if dataset in {"flows", "approvals"}
                else "plans"
                if dataset == "adjustments"
                else "compare"
                if dataset == "comparison"
                else cached.mode
                if cached
                else "plans",
            )
            if (
                mode not in {"plans", "executions", "compare"}
                or dataset not in DATASETS
            ):
                raise ValueError("请选择预算计划、执行、科目对照或相应明细")
            if (
                (mode == "compare" and dataset != "comparison")
                or (mode == "plans" and dataset not in {"subjects", "adjustments"})
                or (
                    mode == "executions"
                    and dataset not in {"subjects", "flows", "approvals"}
                )
            ):
                raise ValueError("所需明细与查询类型不一致，请核对业务要求")
            if dataset != "subjects" or mode != "executions":
                if options.get("execution_filter", "all") != "all":
                    raise ValueError("执行字段条件仅适用于科目执行汇总")
            if cached is not None and not changed_conditions:
                await self._authorize(cached, context)
            if cached is None or changed_conditions or action == "next_record":
                filters = (
                    requested_filters
                    if requested_filters is not None
                    else cached.filters
                    if cached
                    else _filters({})
                )
                root_kind = (
                    cached.root_kind
                    if action == "next_record"
                    else "executions"
                    if mode == "executions"
                    else "plans"
                )
                page = cached.page_no + 1 if action == "next_record" else 1
                if (
                    action == "next_record"
                    and not cached.sections[cached.root_kind]["result"]["full_records"]
                ):
                    return self._result(cached, Cursor(), [], None, 0, 0)
                if page > 200:
                    raise ValueError("已达到本次查询上限，请明确缩小条件后重新查询")
                section = await self._query(
                    root_kind,
                    {
                        "filters": filters,
                        "page_no": page,
                        "page_size": 1,
                        "detail_limit": 0,
                    },
                    context,
                )
                item = Snapshot(
                    self.clock(),
                    filters,
                    page,
                    root_kind,
                    {root_kind: section},
                    mode,
                    dataset,
                )
            else:
                # Commit only after validation, authorization and bounded rendering.
                # A cancelled/failed read must not consume any continuation.
                item = copy.deepcopy(cached)
                item.mode, item.dataset = mode, dataset
            for kind in ("plans", "executions") if mode == "compare" else (mode,):
                await self._ensure(item, kind, context)
            cursor = item.cursors.setdefault((mode, dataset), Cursor())
            if (
                action != "continue"
                or options
                and any(
                    cursor.options.get(name) != value for name, value in options.items()
                )
            ):
                cursor.offset = 0
            cursor.options.update(options)
            table, raw = self._table(item)
            rows = self._select(table, raw, cursor.options, mode) if table else []
            cursor.total = len(rows)
            offset = cursor.offset
            count = min(cursor.options.get("limit", 20), max(0, len(rows) - offset))
            while True:
                result = self._result(
                    item, cursor, rows, table, offset, count, len(raw)
                )
                encoded = json.dumps(result, ensure_ascii=False)
                if (
                    len(encoded) <= self.MAX_CONTENT_CHARS
                    and len(encoded.encode("utf-8")) <= self.MAX_CONTENT_BYTES
                ):
                    break
                if count <= 1:
                    raise ValueError(
                        "单条预算内容过长，本次尚未读取，请联系管理员核对交付方式"
                    )
                count = max(1, count // 2)
            cursor.offset = offset + count
            size = self._size(item)
            if (
                len(self.snapshots) + (key not in self.snapshots) > self.MAX_SNAPSHOTS
                or size
                + sum(
                    self._size(value)
                    for name, value in self.snapshots.items()
                    if name != key
                )
                > self.MAX_BYTES
            ):
                raise ValueError("查询缓存已满，请稍后重试")
            self.snapshots[key] = item
            return result

    @staticmethod
    def _table(item):
        if item.mode == "compare":
            if len(item.sections) < 2:
                return None, []
            section = comparison_section(
                [item.sections["plans"], item.sections["executions"]]
            )
        else:
            section = item.sections.get(item.mode)
            if section is None:
                return None, []
        result = section["result"]
        if not result["full_presentation"]["records"]:
            return None, []
        index = DATASETS[item.dataset]
        return result["full_presentation"]["records"][0]["tables"][index], result[
            "full_records"
        ][0].get(f"detail{index + 1}") or []

    @staticmethod
    def _execution_state(row):
        values = [row.get(name) for name in EXECUTION_FIELDS]
        if any(value not in (None, "") and _number(value) != 0 for value in values):
            return "nonzero"
        return "zero" if all(value not in (None, "") for value in values) else "unknown"

    def _select(self, table, raw, options, mode):
        rows = list(table["rows"])
        search = options.get("search", "").casefold()
        if search:
            rows = [row for row in rows if search in " ".join(row[1:]).casefold()]
        state = options.get("execution_filter", "all")
        if state != "all":
            rows = [
                row
                for row in rows
                if self._execution_state(raw[int(row[0]) - 1]) == state
            ]
        sort = options.get("sort_by", "")
        if sort:
            if sort not in table["columns"] or sort == "序号":
                raise ValueError("所选排序字段未返回，请使用当前结果中的业务字段")
            column = table["columns"].index(sort)
            present = [row for row in rows if row[column] not in {"—", "未提供"}]
            missing = [row for row in rows if row[column] in {"—", "未提供"}]
            if sort in NUMERIC_COLUMNS or sort in {"计划上报金额", "执行侧上报金额"}:
                if mode == "compare" and any(
                    row[1] == "币别待核对，不作金额比较" for row in present
                ):
                    raise ValueError(
                        "存在待核对币别，不能跨币别进行金额排名，请先核对币别"
                    )
                if (
                    mode != "compare"
                    and "币别" in table["columns"]
                    and sort in AMOUNT_COLUMNS
                ):
                    currency = table["columns"].index("币别")
                    if any(row[currency] != "人民币（CNY）" for row in present):
                        raise ValueError(
                            "存在待核对币别，不能跨币别进行金额排名，请先核对币别"
                        )
                present.sort(
                    key=lambda row: _number(row[column]),
                    reverse=options.get("descending", False),
                )
            else:
                present.sort(
                    key=lambda row: row[column],
                    reverse=options.get("descending", False),
                )
            rows = present + missing
        return rows

    @staticmethod
    def _result(item, cursor, rows, table, offset, count, source_count=0):
        root = item.sections[item.root_kind]["result"]["full_presentation"]
        presentations = [
            section["result"]["full_presentation"] for section in item.sections.values()
        ]
        total = len(rows)
        if table:
            message = (
                "当前条件未找到记录。"
                if not rows and table["rows"]
                else "已展示完当前目标明细。"
                if rows and offset >= total
                else table["message"]
                if not table["rows"]
                else f"本次回答 {count} 条，尚有 {max(0, total - offset - count)} 条未展示。"
            )
        else:
            message = root["message"]
        if (
            table
            and source_count
            and not table["rows"]
            and "OA 未提供" in table["message"]
        ):
            message = f"OA 返回 {source_count} 条原始明细，但业务内容为空，可展示的业务记录为 0 条。{table['message']}"
        main = item.filters["mainTable"]
        return {
            "摘要": f"{table['title']}：完整读取当前计划后处理。"
            if table
            else root["message"],
            "条件": {
                "单位名称": main.get("corp_name", "未限制单位"),
                "计划开始日期": main["begin_date"],
                "计划结束日期": main["end_date"],
            },
            "概况": [
                {"类型": view["title"], "主表": record["fields"]}
                for view in presentations
                for record in view["records"]
            ],
            "明细": {
                "名称": table["title"] if table else "查询结果",
                "说明": table["description"] if table else "",
                "表头": table["columns"] if table else [],
                "记录": rows[offset : offset + count],
                "提示": message,
            },
            "范围": {
                "说明": "仅当前主记录及其完整明细；主记录总数未知，不能称为整个单位或年度全集排名。",
                "当前主记录序次": item.page_no,
                "源明细条数": source_count,
                "可展示源明细条数": len(table["rows"]) if table else 0,
                "目标条数": total,
                "已展示条数": min(total, offset + count),
                "尚未展示条数": max(0, total - offset - count),
            },
            "处理": {
                "关键词": cursor.options.get("search", ""),
                "执行字段条件": {
                    "all": "不限",
                    "nonzero": "任一执行字段非零",
                    "zero": "四个执行字段均为零",
                    "unknown": "执行字段缺失待核实",
                }[cursor.options.get("execution_filter", "all")],
                "排序字段": cursor.options.get("sort_by")
                or "OA 返回顺序（非金额排名）",
                "排序方向": "从高到低"
                if cursor.options.get("descending")
                else "从低到高",
            },
            "数据说明": list(
                dict.fromkeys(
                    [
                        *[
                            f"{view['title']}：{view['retrieved_at']}"
                            for view in presentations
                        ],
                        *[
                            note
                            for view in presentations
                            for note in view["notes"]
                            if not note.startswith("单位执行总额")
                            and not note.startswith("数据来源")
                        ],
                        "数据来源：OA 资金预算；金额按原始精度文本返回，正文可显示两位小数。",
                        "计划起止日期按等值匹配；继续查询保留实际期间。",
                        "单位级执行金额、剩余额度和执行率暂不汇总。",
                        "OA 不保证跨查询为同一快照；查询缓存十分钟后过期。",
                        "执行流水缺少科目关联字段。金额、余额、名称、日期或单据相近/不同，都不能用于推断流水属于同一或不同科目，不能猜归属、分组或业务原因。",
                        "原始明细存在但业务内容为空时，只说明没有可展示业务字段；不据此猜测统计口径差异、权限或审批是否发生。",
                    ]
                )
            ),
            "内部续查": [
                {
                    "名称": BudgetConversation._table_title(item, mode, dataset),
                    "已展示条数": offset + count if saved is cursor else saved.offset,
                    "目标条数": saved.total,
                    "调用": {"action": "continue", "mode": mode, "dataset": dataset},
                }
                for (mode, dataset), saved in item.cursors.items()
                if (offset + count if saved is cursor else saved.offset) < saved.total
            ],
            "回答约定": "在对话正文直接回答业务结果和实际范围，必要时使用中文表格。不输出内部参数或引导打开预算页面/卡片。用户继续某类明细时，按业务名称选择内部续查中的调用；回到科目不能继续最后查过的流水或审批，也不要重查前N条再手工截取。普通继续沿用当前类型，看下一主记录使用 next_record。报告走 budget-analysis 已有采集与附件流程，当前结果不是完整报告或可下载文件。",
        }

    @staticmethod
    def _table_title(item, mode, dataset):
        if mode == "compare":
            return "科目计划执行对照"
        return item.sections[mode]["result"]["full_presentation"]["records"][0][
            "tables"
        ][DATASETS[dataset]]["title"]

    def trace(self, context):
        item = self.snapshots[self._key(context)]
        return {
            "query_id": item.trace_id,
            "queries": [
                {
                    "kind": section["kind"],
                    "filters": section["arguments"]["filters"],
                    "source": section["result"]["source"],
                    "source_ids": [
                        record["mainTable"].get("source_id")
                        for record in section["result"]["full_records"]
                    ],
                }
                for section in item.sections.values()
            ],
        }
