"""Authenticated budget tools; business access is opt-in at startup."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
import uvicorn
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from financial_budget_mcp.auth import MAX_MCP_REQUEST_BYTES, AccessMiddleware, AccessPolicy, Caller
from financial_budget_mcp.client import BudgetClient
from financial_budget_mcp.config import ConfigError, ServiceSettings, load_settings
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.models import (
    BUDGET_ROUTE,
    DEFAULT_DETAIL_LIMIT,
    MAX_MAIN_PAGE_SIZE,
    BudgetExecutionFilters,
    BudgetExecutionQuery,
    BudgetInterface,
    BudgetPlanFilters,
    BudgetPlanQuery,
    ExecutionResult,
    PlanResult,
    StrictModel,
)
from financial_budget_mcp.presentation import present_full_result, present_result
from financial_budget_mcp.scans import ScanStore

BUSINESS_OUTPUT_INSTRUCTIONS = (
    "各节点独立续取可使用 detail_offsets，未指定的节点沿用 detail_offset；日期和主表条件保持不变。"
    "面向用户回答时使用 presentation 的中文字段、表名、单元格和数据说明，不直接渲染 records 或技术元数据。"
    "source_id/source_detail_id/source_process_id等仅供内部续查关联，不出现在用户表格或正文。"
    "未知字典显示待核对，不猜测含义；金额为零不等于没有执行。空结果使用 presentation.message。"
    "技术错误只用于排查，向用户说明业务原因及下一步；不要粘贴技术参数、接口代号和错误码。"
    "full_presentation 和 full_records 仅在结构化附件，模型不可见；不得声称已读完这些附件。"
)

# FastMCP publishes a per-call dict factory without a shared mutable default.
_DETAIL_OFFSETS_DEFAULT = Field(default_factory=dict)


class PlannedOperation(StrictModel):
    interface: BudgetInterface
    planned_tool: str
    path: str
    query_schema: dict[str, Any]
    availability: Literal["disabled", "enabled"] = "disabled"


class Limits(StrictModel):
    max_mcp_request_bytes: int = MAX_MCP_REQUEST_BYTES
    page_size_default: int
    page_size_max: int
    global_concurrency: int
    connect_timeout_seconds: float
    request_timeout_seconds: float
    tool_timeout_seconds: float
    max_response_bytes: int
    enforced_now: list[str] = Field(default_factory=lambda: ["max_mcp_request_bytes"])


class BudgetApiMetadata(StrictModel):
    implementation_stage: Literal["budget_adapter"] = "budget_adapter"
    business_queries_enabled: bool
    authorization_mode: Literal["gateway_role_shared_oa"] = "gateway_role_shared_oa"
    planned_operations: list[PlannedOperation]
    limits: Limits
    limitations: list[str]
    scan_limits: dict[str, int]


def create_server(
    settings: ServiceSettings, *, transport: httpx.AsyncBaseTransport | None = None, client: BudgetClient | None = None
) -> FastMCP:
    metadata = BudgetApiMetadata(
        business_queries_enabled=settings.business_queries_enabled,
        scan_limits={
            "max_scans": ScanStore.MAX_SCANS,
            "max_cached_bytes": ScanStore.MAX_BYTES,
            "max_pages": ScanStore.MAX_PAGES,
            "scan_seconds": ScanStore.SCAN_SECONDS,
            "ttl_seconds": ScanStore.TTL_SECONDS,
            "background_concurrency": 1,
        },
        planned_operations=[
            PlannedOperation(
                interface=interface,
                planned_tool=tool,
                path=f"{BUDGET_ROUTE}/{interface}",
                query_schema=model.model_json_schema(),
                availability="enabled" if settings.business_queries_enabled else "disabled",
            )
            for interface, tool, model in [
                ("zjysjh", "search_budget_plans", BudgetPlanQuery),
                ("zjyszxmx", "search_budget_executions", BudgetExecutionQuery),
            ]
        ],
        limits=Limits(
            **{
                name: min(settings.page_size_max, MAX_MAIN_PAGE_SIZE) if name == "page_size_max" else getattr(settings, name)
                for name in Limits.model_fields
                if name not in {"enforced_now", "max_mcp_request_bytes"}
            },
            enforced_now=[name for name in Limits.model_fields if name != "enforced_now"]
            if settings.business_queries_enabled
            else ["max_mcp_request_bytes"],
        ),
        limitations=[
            "业务工具默认关闭；Gateway 按角色准入，MCP 使用统一 OA operator，不要求个人或组织绑定。",
            "page_size_max 是每页主表数量的参数上限；OA返回全部明细，实际能返回的主表数量受响应大小和超时限制。",
            "JSON 对象、字符串分页、顶层 datajson；只用 accessToken header，待部署网络与 OA 权限实测。",
            "Token 到期重新获取 code，不使用 refreshToken；不猜测失效错误码，不自动重试业务请求。",
            "四个 mainTable 条件均可省略；未填的开始/结束日期分别默认为北京时间当年首日/末日，并在结果中展示；不支持明细筛选。",
            "日期按计划开始/结束字段等值匹配，不是区间上下界；月度日期不会命中全年计划。空页先确认条件，不自动重试或放宽条件。",
            "普通查询不自动翻页；start_scan可后台逐页统计并缓存扫描结果，不支持执行日期区间、金额汇总和审批操作。",
            "各主记录明细按 detail_offset/detail_limit 截断，detail_limit=0只输出主表及明细数量；"
            "上游仍返回全量明细，响应超限时无法计算数量。",
        ],
    )

    @asynccontextmanager
    async def lifespan(_: FastMCP):
        if client is not None:
            yield client
        elif settings.business_queries_enabled:
            async with BudgetClient(settings, transport=transport) as session_client:
                yield session_client
        else:
            yield None

    server = FastMCP(
        "financial-budget",
        lifespan=lifespan,
        stateless_http=True,
        json_response=True,
        log_level="WARNING",
        max_request_body_size=MAX_MCP_REQUEST_BYTES,
        instructions=(
            "只读资金预算服务。Gateway 按角色控制调用；filters 仅使用 mainTable 的 source_id/corp_name/begin_date/end_date 四个条件；"
            "未填写的日期默认北京时间当年首日和末日；回答用户时展示返回的实际查询日期。一次一页；金额为精确字符串。"
        ),
    )

    @server.tool(
        description="返回计划/执行接口、筛选 Schema、有效限额、启用状态及未支持项；不请求上游。",
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True),
        structured_output=True,
    )
    async def get_budget_api_metadata() -> BudgetApiMetadata:
        return metadata.model_copy(deep=True)

    if settings.business_queries_enabled:
        annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=True)

        @server.tool(
            description=(
                "查询资金预算计划，用于了解单位的计划周期、上报金额、预算科目、项目和调整金额；"
                "执行流水请用 search_budget_executions。filters.mainTable 仅支持 source_id（主键ID）、corp_name（单位名称）、"
                "begin_date（计划开始日期）和 end_date（计划结束日期），日期格式 yyyy-MM-dd；"
                "四项均可省略；未填写的开始/结束日期分别默认北京时间当年首日/末日，返回中展示实际日期；"
                "日期为等值匹配，不是区间上下界；查询全年计划须使用该计划实际起止日期，不能用月份范围筛选全年计划。"
                "空页或超时不要自动重试或放宽条件，先向用户说明结果并确认。成功结果的文本JSON只含主表和有界明细切片，完整子表仅在结构化结果full_records，不在模型上下文；detail_pages给出实际剩余数和续取偏移；不要以完全相同的查询参数重复调用。不要声称已查看模型不可见的完整子表；若宿主仅显示摘要而无JSON，报告结果不可见并停止，不要猜测文件路径或用bash/read_file寻找数据；只有用户要求续取时才按next_offset继续。若宿主明确提示内容外化或截断，优先缩小detail_limit并保持当前offset读取，避免依赖不可用的沙箱。"
                '例如 filters={"mainTable":{"corp_name":"示例单位"}}。'
                "需要统计总数时首次设置start_scan=true、page_no=1、page_size=1：先返回首条，后台逐页统计主子表。"
                "之后携带scan_id、page_size=1读取同一快照；count_only=true只查看统计，不返回业务记录。"
                "不要重复start_scan，不要循环轮询；running/failed仅展示已扫描数，complete才可展示扫描总数和剩余量。"
                "扫描期间OA可能变化，该总数不是一致数据库快照。缓存10分钟失效，重启丢失；最多200页/120秒。"
                "普通查询仍只返回一页，最多2条，总数未知；扫描模式每页1条。"
                f"每个明细节点由 detail_offset（从 0 开始）和 detail_limit（默认 {DEFAULT_DETAIL_LIMIT}、最大 200）分页；"
                "设为0仅返回主表及偏移后明细剩余数，next_offset为空，不减少OA响应大小；查询明细需设置正数detail_limit和所需offset。"
                "正数detail_limit时根据 detail_pages 的 next_offset 续查并保持主表页码、条件和明细限制不变；"
                "续查显式传入 applied_filters 的日期，"
                "避免跨年变更；不支持按明细过滤。回答用户时展示实际查询日期。" + BUSINESS_OUTPUT_INSTRUCTIONS
            ),
            annotations=annotations,
            structured_output=True,
        )
        async def search_budget_plans(
            ctx: Context,
            filters: BudgetPlanFilters = Field(default_factory=BudgetPlanFilters),  # noqa: B008
            page_no: Annotated[int, Field(strict=True, ge=1)] = 1,
            page_size: Annotated[int, Field(strict=True, ge=1, le=MAX_MAIN_PAGE_SIZE)] = settings.page_size_default,
            detail_offset: Annotated[int, Field(strict=True, ge=0, description="明细起始偏移")] = 0,
            detail_offsets: dict[Literal["detail1", "detail2"], Annotated[int, Field(strict=True, ge=0)]] = _DETAIL_OFFSETS_DEFAULT,
            detail_limit: Annotated[
                int, Field(strict=True, ge=0, le=200, description="各明细节点的最大返回条数；0仅主表，不减少上游响应")
            ] = DEFAULT_DETAIL_LIMIT,
            start_scan: bool = False,
            scan_id: str | None = None,
            count_only: bool = False,
        ) -> Annotated[CallToolResult, PlanResult]:
            return await run_query(
                ctx,
                BudgetPlanQuery(
                    filters=filters,
                    page_no=page_no,
                    page_size=page_size,
                    detail_offset=detail_offset,
                    detail_offsets=detail_offsets,
                    detail_limit=detail_limit,
                    start_scan=start_scan,
                    scan_id=scan_id,
                    count_only=count_only,
                ),
            )

        @server.tool(
            description=(
                "查询资金预算执行明细，用于查看科目汇总、执行金额、单据和审批记录；"
                "预算项目及调整请用 search_budget_plans。filters.mainTable 仅支持 source_id（主键ID）、corp_name（单位名称）、"
                "begin_date（计划开始时间）、end_date（计划结束时间）；后两项为上游字符串，按计划起止日期等值匹配，"
                "不是区间上下界，也不是执行日期范围。空页或超时不要自动重试或放宽条件，先向用户说明结果并确认。成功结果的文本JSON只含主表和有界明细切片，完整子表仅在结构化结果full_records，不在模型上下文；detail_pages给出实际剩余数和续取偏移；不要以完全相同的查询参数重复调用。不要声称已查看模型不可见的完整子表；若宿主仅显示摘要而无JSON，报告结果不可见并停止，不要猜测文件路径或用bash/read_file寻找数据；只有用户要求续取时才按next_offset继续。若宿主明确提示内容外化或截断，优先缩小detail_limit并保持当前offset读取，避免依赖不可用的沙箱。"
                "四项均可省略；未填写的开始/结束日期分别默认北京时间当年首日/末日，返回中展示实际日期；"
                '例如 filters={"mainTable":{"corp_name":"示例单位"}}。'
                "需要统计总数时首次设置start_scan=true、page_no=1、page_size=1：先返回首条，后台逐页统计主子表。"
                "之后携带scan_id、page_size=1读取同一快照；count_only=true只查看统计，不返回业务记录。"
                "不要重复start_scan，不要循环轮询；running/failed仅展示已扫描数，complete才可展示扫描总数和剩余量。"
                "扫描期间OA可能变化，该总数不是一致数据库快照。缓存10分钟失效，重启丢失；最多200页/120秒。"
                "普通查询仍只返回一页，最多2条，总数未知；扫描模式每页1条。"
                f"每个明细节点使用 detail_offset（从 0 开始）和 detail_limit（默认 {DEFAULT_DETAIL_LIMIT}、最大 200）；"
                "设为0仅返回主表及偏移后明细剩余数，next_offset为空，不减少OA响应大小；查询明细需设置正数detail_limit和所需offset。"
                "正数detail_limit时依 detail_pages 的 next_offset 续查并保持主表页码、条件和明细限制不变；"
                "续查显式传入 applied_filters 的日期，"
                "避免跨年变更；不支持按明细过滤。回答用户时展示实际查询日期。" + BUSINESS_OUTPUT_INSTRUCTIONS
            ),
            annotations=annotations,
            structured_output=True,
        )
        async def search_budget_executions(
            ctx: Context,
            filters: BudgetExecutionFilters = Field(default_factory=BudgetExecutionFilters),  # noqa: B008
            page_no: Annotated[int, Field(strict=True, ge=1)] = 1,
            page_size: Annotated[int, Field(strict=True, ge=1, le=MAX_MAIN_PAGE_SIZE)] = settings.page_size_default,
            detail_offset: Annotated[int, Field(strict=True, ge=0, description="明细起始偏移")] = 0,
            detail_offsets: dict[
                Literal["detail1", "detail2", "detail3"], Annotated[int, Field(strict=True, ge=0)]
            ] = _DETAIL_OFFSETS_DEFAULT,
            detail_limit: Annotated[
                int, Field(strict=True, ge=0, le=200, description="各明细节点的最大返回条数；0仅主表，不减少上游响应")
            ] = DEFAULT_DETAIL_LIMIT,
            start_scan: bool = False,
            scan_id: str | None = None,
            count_only: bool = False,
        ) -> Annotated[CallToolResult, ExecutionResult]:
            return await run_query(
                ctx,
                BudgetExecutionQuery(
                    filters=filters,
                    page_no=page_no,
                    page_size=page_size,
                    detail_offset=detail_offset,
                    detail_offsets=detail_offsets,
                    detail_limit=detail_limit,
                    start_scan=start_scan,
                    scan_id=scan_id,
                    count_only=count_only,
                ),
            )

    return server


async def run_query(ctx: Context, query: BudgetPlanQuery | BudgetExecutionQuery) -> CallToolResult:
    context = ctx.request_context
    request = context.request
    caller = getattr(request.state, "financial_caller", None) if request is not None else None
    client = context.lifespan_context
    if not isinstance(caller, Caller) or not isinstance(client, BudgetClient):
        raise ToolError("IDENTITY_UNMAPPED")
    try:
        result = await client.search(caller, query)
    except BudgetError as error:
        if str(error) == "RESULT_TOO_LARGE":
            if query.page_size == 2:
                first_page = 2 * query.page_no - 1
                guidance = (
                    f"当前第 {query.page_no} 页的数据量过大，没有返回数据，剩余主表条数及页数未知。"
                    "可向用户说明后保持原筛选条件，改用 page_size=1，"
                    f"依次查询 page_no={first_page} 和 page_no={first_page + 1}；"
                    "日期曾省略时按查询时北京时间当年补全，跨年续查须先确认实际日期；"
                    "页码换算假设上游排序及数据稳定，尚未验证跨页大小排序一致，拆分可能重复或遗漏，请核对记录。"
                )
            else:
                guidance = (
                    "单条主表及其明细的数据量过大，没有返回数据，剩余主表条数及页数未知。请告知用户联系管理员处理该上游记录，不要反复重试。"
                )
            raise ToolError(f"RESULT_TOO_LARGE: {guidance} 减小 detail_limit 不能减少 OA 原始响应大小。") from None
        messages = {
            "SCAN_NOT_FOUND": "扫描已过期、服务已重启或编号无效；需要时以 start_scan=true 启动新的扫描。",
            "SCAN_FILTER_MISMATCH": "扫描编号与筛选条件不一致；沿用该扫描的条件，或显式新建扫描。",
            "SCAN_CAPACITY_EXCEEDED": "扫描缓存已达上限；当前查询可关闭 start_scan 单独读取，或稍后再扫描。",
            "INVALID_PAGE_SIZE": "page_size 超过服务配置的最大值；请调用 get_budget_api_metadata 查看 page_size_max 并重新设置。",
            "UPSTREAM_TIMEOUT": (
                "OA 查询超时；停止自动重试或放宽条件，请管理员检查 OA 目标路由、MTU/MSS 和上游日志。"
                "主页可达或空查询快速返回不能排除网络分段问题；detail_limit 仅在收到完整 OA 响应后切片，减小它不能减少上游取数。"
            ),
            "INVALID_UPSTREAM_RESPONSE": "OA 响应不符合预期结构；请检查上游接口版本和字段类型。",
        }
        code = str(error)
        raise ToolError(f"{code}: {messages.get(code, '查询失败，请根据错误码检查配置或上游服务。')}") from None
    # Keep full OA details in the structured artifact; model text gets a bounded slice.
    data = result.model_dump(mode="json", exclude_unset=True)
    data["full_presentation"] = present_full_result(data)
    # Bound the model-facing projection without truncating JSON or the artifact.
    # Adjust the shared slice metadata whenever a detail row is deferred.
    deferred = False
    while True:
        data["presentation"] = present_result(data)
        visible = {key: value for key, value in data.items() if key not in {"full_records", "full_presentation"}}
        model_json = json.dumps(visible, ensure_ascii=False, separators=(",", ":"))
        if len(model_json) <= 10000:
            break
        page = next((item for item in reversed(data["detail_pages"]) if item["returned"] > 0), None)
        if page is None:
            raise ToolError("MODEL_CONTENT_TOO_LARGE: 主表或分页信息超过模型文本预算，请联系管理员。")
        if not deferred:
            data["warnings"].append("模型文本受大小限制，已减少本次明细切片；完整明细保留在结构化结果，续查使用 next_offset。")
            deferred = True
        data["records"][page["record_index"]][page["node"]].pop()
        page["returned"] -= 1
        page["remaining"] += 1
        page["next_offset"] = page["offset"] + page["returned"] if page["returned"] else None
    if deferred and any(item["returned"] == 0 and item["remaining"] > 0 and item["next_offset"] is None for item in data["detail_pages"]):
        data["warnings"].append("部分节点未在模型文本返回，请对目标节点保持当前offset并减少其他明细输出；单条明细过大时联系管理员。")
        model_json = json.dumps(visible, ensure_ascii=False, separators=(",", ":"))
        if len(model_json) > 10000:
            raise ToolError("MODEL_CONTENT_TOO_LARGE: 分页提示超过模型文本预算，请联系管理员。")
    return CallToolResult(
        content=[
            TextContent(
                type="text",
                text=(
                    data["presentation"]["message"]
                    + f"计划开始日期：{result.applied_filters['mainTable']['begin_date']}；"
                    + f"计划结束日期：{result.applied_filters['mainTable']['end_date']}。"
                    + data["presentation"]["retrieved_at"]
                ),
            ),
            TextContent(type="text", text=model_json),
        ],
        structuredContent=data,
    )


def build_http_app(settings: ServiceSettings, *, transport: httpx.AsyncBaseTransport | None = None) -> AccessMiddleware:
    # Stateless MCP sessions have a per-request lifespan. Own the client at the
    # ASGI app boundary so scans and token/concurrency state survive requests.
    client = BudgetClient(settings, transport=transport) if settings.business_queries_enabled else None
    app = create_server(settings, client=client).streamable_http_app()
    mcp_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        if client is not None:
            async with client, mcp_lifespan(app):
                yield
        else:
            async with mcp_lifespan(app):
                yield

    app.router.lifespan_context = lifespan
    return AccessMiddleware(
        app,
        AccessPolicy(settings),
        business_queries_enabled=settings.business_queries_enabled,
    )


def main() -> None:
    try:
        settings = load_settings(
            Path(os.environ.get("FINANCIAL_BUDGET_CONFIG", "config.local.toml")),
            app_credentials_file=os.environ.get("FINANCIAL_BUDGET_APP_CREDENTIALS_FILE"),
        )
    except ConfigError as error:
        raise SystemExit(f"configuration error: {error}") from None
    uvicorn.run(build_http_app(settings), host=settings.host, port=settings.port, log_level="info", access_log=False)
