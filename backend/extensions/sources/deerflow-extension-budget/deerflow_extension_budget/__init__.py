"""Budget analysis in Agent conversations through the public read-only MCP contract."""

import json

from deerflow_extension_api import extension
from deerflow_extension_api.mcp import MCPAccessError
from deerflow_extension_api.plugins import (
    ModelTool,
    PluginActionError,
    PluginContribution,
    PluginToolResult,
)

from .report import collect_report_source
from .service import TOOLS, BudgetConversation


@extension(api="0.2.13", name="budget")
def install(registry, config):
    enabled = config.get("enabled", False)
    server = config.get("mcp_server", "financial_budget")
    if type(enabled) is not bool or not isinstance(server, str) or not server:
        raise ValueError("Configure enabled and mcp_server")
    conversation = BudgetConversation(server)

    async def model_query(payload, context):
        try:
            result = await collect_report_source(conversation, payload, context) if payload.get("action") == "report" else await conversation.answer(payload, context)
            return PluginToolResult(
                json.dumps(result, ensure_ascii=False),
                ({"budget_report_source": result["数据文件"]} if payload.get("action") == "report" else {"budget_query_trace": conversation.trace(context)}),
            )
        except MCPAccessError as error:
            message = "当前账号无预算查询权限，请联系管理员开通" if error.code == "FORBIDDEN" else "预算查询暂未完成，请联系管理员检查权限及服务状态"
            raise PluginActionError(message, error.status_code) from None
        except ValueError as error:
            raise PluginActionError(str(error)) from None

    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "action": {
                "type": "string",
                "enum": ["query", "continue", "next_record", "report"],
                "description": "默认查询；continue 续取当前明细，next_record 下一主记录；report 按完整 filters 保存报告原始数据，不能带局部分析参数。",
            },
            "mode": {
                "type": "string",
                "enum": ["plans", "executions", "compare"],
                "description": "预算计划、执行或同计划科目对照；省略时沿用当前对话。",
            },
            "filters": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "mainTable": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            name: {"type": "string", "minLength": 1, "maxLength": 200}
                            for name in (
                                "source_id",
                                "corp_name",
                                "begin_date",
                                "end_date",
                            )
                        },
                    }
                },
                "description": "新查询的单位全称和实际计划起止日期；日期等值匹配，省略时北京时间本年度。续查省略整个 filters。",
            },
            "dataset": {
                "type": "string",
                "enum": ["subjects", "adjustments", "flows", "approvals", "comparison"],
                "description": "分别为科目、计划调整、执行流水、审批、科目对照。各类明细独立续取；compare 使用 comparison。",
            },
            "search": {
                "type": "string",
                "maxLength": 200,
                "description": "在完整目标明细中查找业务关键词；空字符串清除。",
            },
            "execution_filter": {
                "type": "string",
                "enum": ["all", "nonzero", "zero", "unknown"],
                "description": "仅科目执行汇总；判定内部/外部/各在途四字段，保留缺失与零的区别。",
            },
            "sort_by": {
                "type": "string",
                "maxLength": 100,
                "description": "按返回表头中的中文字段精确排序，例如剩余额度；空字符串恢复 OA 顺序。先完整筛选排序再取所需条数。",
            },
            "descending": {"type": "boolean"},
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 50,
                "description": "本次回答条数，例如前十项传10；继续时沿用。工具可能按内容大小减少条数并返回准确剩余量。",
            },
        },
    }
    plugin = PluginContribution(
        namespace="business.budget",
        title="预算对话分析",
        description="通过 Agent 对话查询、核对和分析预算，直接回答中文结果。",
        enabled=enabled,
        tools=(
            ModelTool(
                "query_budget",
                (
                    "通过对话查询预算计划、执行或同计划科目对照，直接返回中文结果与完整性说明。"
                    "已有单位/计划期间时直接调用；"
                    "缺少必要条件才用业务问题澄清，不猜单位简称。"
                    "普通问题填 mode、dataset 和分析要求；"
                    "仅看非零用 execution_filter，前十用 limit=10，剩余额度排序用 sort_by=剩余额度。"
                    "程序先在当前主记录的完整目标明细上筛选排序，不能称为整个单位全集排名。"
                    "上下文由宿主按用户与对话绑定；"
                    "继续某类明细时按返回的内部续查名称选择其调用，须带正确 mode/dataset；"
                    "回到科目不能继续最后查过的流水或审批。"
                    "看下一主记录用 next_record。"
                    "已有查询省略 filters 可固定原单位期间，变更条件须 query 并提供完整 filters。"
                    "无页面或交互卡片，直接在正文回答中文表格；"
                    "不展示技术参数和内部标识。"
                    "单位指标暂不汇总；"
                    "流水缺关联字段时，金额/余额/名称/日期差异不能证明属于同一或不同科目，不推测科目归属、分组或业务原因；"
                    "完整报告用 action=report 并提供 filters；"
                    "程序保存完整原始数据后，按返回步骤调用 budget-analysis 的 import 和 report，不能转写 JSON 或把数据文件当成完成报告。"
                    "不编造文件链接。"
                ),
                schema,
                model_query,
                response_format="content_and_artifact",
            ),
        ),
        readonly_mcp_tools=tuple((server, tool) for tool in TOOLS.values()),
    )
    if registry.plugin(plugin) is not True:
        raise RuntimeError("This extension requires plugin model tools and read-only MCP access")
