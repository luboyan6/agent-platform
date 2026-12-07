"""One budget page with exact financial values and complete detail nodes."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import httpx
from pydantic import ValidationError

from financial_budget_mcp.auth import AccessPolicy, AuthorizationError, Caller
from financial_budget_mcp.config import ServiceSettings
from financial_budget_mcp.errors import BudgetError
from financial_budget_mcp.models import (
    BUDGET_ROUTE,
    SELECT_OPTIONS,
    BudgetExecutionQuery,
    BudgetPlanQuery,
    DetailPage,
    ExecutionRecord,
    ExecutionResult,
    PlanRecord,
    PlanResult,
    ResultPage,
    ResultSource,
)
from financial_budget_mcp.scans import ScanStore
from financial_budget_mcp.tokens import TokenManager
from financial_budget_mcp.upstream import UpstreamHTTP


class BudgetClient:
    def __init__(
        self, settings: ServiceSettings, *, transport: httpx.AsyncBaseTransport | None = None, clock: Callable[[], float] = time.monotonic
    ):
        if not settings.business_queries_enabled or settings.app_credentials is None:
            raise BudgetError("BUSINESS_QUERIES_DISABLED")
        self._settings = settings
        self._policy = AccessPolicy(settings)
        self._http = UpstreamHTTP(settings, transport=transport)
        self._tokens = TokenManager(self._http, settings.app_credentials, clock=clock)
        self._global = asyncio.Semaphore(settings.global_concurrency)
        self._scans = ScanStore(clock)

    async def __aenter__(self) -> BudgetClient:
        return self

    async def __aexit__(self, *_) -> None:
        await self._scans.aclose()
        await self._http.aclose()

    async def search(self, caller: Caller, query: BudgetPlanQuery | BudgetExecutionQuery) -> PlanResult | ExecutionResult:
        try:
            self._policy.authorize(caller)
        except AuthorizationError:
            raise BudgetError("FORBIDDEN") from None
        interface = "zjysjh" if isinstance(query, BudgetPlanQuery) else "zjyszxmx"
        if query.scan_id is not None:
            entry = self._scans.get(query.scan_id, interface)
            supplied = query.filters.model_dump(exclude_unset=True).get("mainTable", {})
            if any(entry.filters["mainTable"].get(key) != value for key, value in supplied.items()):
                raise BudgetError("SCAN_FILTER_MISMATCH")
            model = PlanRecord if interface == "zjysjh" else ExecutionRecord
            start = query.page_no - 1
            records = [] if query.count_only else [model.model_validate_json(item) for item in entry.records[start : start + 1]]
            result = self._result(records, query, entry.filters, entry.started_at)
            result.scan = self._scans.progress(query.scan_id, entry)
            if entry.status == "complete":
                result.page.total = len(entry.records)
                result.page.has_more = len(entry.records) > start + 1
                result.page.remaining_records = max(0, len(entry.records) - query.page_no)
                result.page.remaining_pages = result.page.remaining_records
            elif len(entry.records) > start + 1:
                result.page.has_more = True
            result.warnings = [
                warning for warning in result.warnings if "主表剩余数量" not in warning and "当前条件本页为空" not in warning
            ]
            result.warnings.append("这是本次逐页扫描保存的数据；OA不支持一致快照，扫描期间数据变化可能造成遗漏。")
            if entry.status != "complete":
                result.warnings.append("统计尚未完成；空记录可能尚未扫描到，不代表OA没有数据，不能把已扫描数当作总数。")
            return result
        result = await self._search_page(caller, query)
        if query.start_scan:
            # Freeze the applied dates for every subsequent OA page, including year rollover.
            async def fetch(page_no):
                return await self._search_page(caller, type(query)(filters=result.applied_filters, page_no=page_no, detail_limit=0))

            key = self._scans.start(result, fetch)
            result.scan = self._scans.progress(key, self._scans.get(key, interface))
            if result.scan.status == "complete":
                result.page.total, result.page.has_more = 0, False
                result.page.remaining_records, result.page.remaining_pages = 0, 0
        return result

    async def _search_page(self, caller: Caller, query: BudgetPlanQuery | BudgetExecutionQuery) -> PlanResult | ExecutionResult:
        try:
            operator = self._policy.authorize(caller)
        except AuthorizationError:
            raise BudgetError("FORBIDDEN") from None
        if query.page_size > self._settings.page_size_max:
            raise BudgetError("INVALID_PAGE_SIZE")
        interface = "zjysjh" if isinstance(query, BudgetPlanQuery) else "zjyszxmx"
        filters = query.filters.model_dump(exclude_unset=True)
        main_filters = filters.setdefault("mainTable", {})
        year = datetime.now(timezone(timedelta(hours=8))).year
        main_filters.setdefault("begin_date", f"{year}-01-01")
        main_filters.setdefault("end_date", f"{year}-12-31")
        body = {
            "datajson": {
                "header": {"operator": operator},
                "mainTable": main_filters,
                "pageInfo": {"pageNo": str(query.page_no), "pageSize": str(query.page_size)},
            }
        }
        try:
            # Includes semaphore queues and authentication, not only the business POST.
            async with asyncio.timeout(self._settings.tool_timeout_seconds), self._global:
                token = await self._tokens.get()
                payload = await self._http.post(f"{BUDGET_ROUTE}/{interface}", body, access_token=token)
        except TimeoutError:
            raise BudgetError("UPSTREAM_TIMEOUT") from None
        envelope = payload.get("datajson")
        if not isinstance(envelope, dict):
            raise BudgetError("INVALID_UPSTREAM_RESPONSE")
        if envelope.get("status") is False:
            raise BudgetError("UPSTREAM_BUSINESS_ERROR")
        data = envelope.get("datas")
        if envelope.get("status") is not True or not isinstance(data, list) or len(data) > query.page_size:
            raise BudgetError("INVALID_UPSTREAM_RESPONSE")
        model = PlanRecord if interface == "zjysjh" else ExecutionRecord
        try:
            records = [model.model_validate(item) for item in data]
        except ValidationError:
            raise BudgetError("INVALID_UPSTREAM_RESPONSE") from None
        return self._result(records, query, filters, datetime.now(UTC).isoformat())

    def _result(
        self,
        records: list[PlanRecord] | list[ExecutionRecord],
        query: BudgetPlanQuery | BudgetExecutionQuery,
        filters: dict[str, dict[str, str]],
        retrieved_at: str,
    ) -> PlanResult | ExecutionResult:
        full_records = [record.model_copy(deep=True) for record in records]
        warnings = [
            "主表剩余数量和后续页状态未知；如需继续，显式使用 applied_filters 的日期并保持其他筛选条件和每页大小，"
            "递增 page_no 查询，直到返回空页。"
        ]
        if not records:
            warnings.append("当前条件本页为空；不要自动重试、翻页或放宽条件。请向用户展示 applied_filters，确认计划起止日期后再查询。")
        for record in records:
            nodes = [record.mainTable, *record.detail1, *(record.detail2 or [])]
            if isinstance(record, ExecutionRecord):
                nodes.extend(record.detail3)
            if any(
                value not in {None, ""} and value not in options
                for node in nodes
                for name, options in SELECT_OPTIONS.get(type(node), {}).items()
                if hasattr(node, name)
                for value in [getattr(node, name)]
            ):
                warnings.append("返回中存在文档未定义的选项值，已保留原代码。")
                break
        detail_pages = []
        for index, record in enumerate(records):
            for name in ("detail1", "detail2", "detail3") if isinstance(record, ExecutionRecord) else ("detail1", "detail2"):
                items = getattr(record, name)
                if items is None:
                    continue
                offset = query.detail_offsets.get(name, query.detail_offset)
                selected = items[offset : offset + query.detail_limit]
                remaining = max(0, len(items) - offset - len(selected))
                detail_pages.append(
                    DetailPage(
                        record_index=index,
                        node=name,
                        offset=offset,
                        returned=len(selected),
                        remaining=remaining,
                        next_offset=offset + len(selected) if remaining and query.detail_limit else None,
                    )
                )
                setattr(record, name, selected)
        if query.detail_limit == 0 and records:
            warnings.append(
                "仅主表模式不返回明细行；detail_pages.remaining 为偏移后剩余数，"
                "查询明细请设置大于0的 detail_limit。该模式不减少上游响应大小。"
            )
        elif any(page.remaining for page in detail_pages):
            warnings.append(
                "部分明细已截断；保持主表页码、筛选条件和 detail_limit，使用各节点 next_offset 再次查询；上游数据可能发生变化。"
            )
        interface = "zjysjh" if isinstance(query, BudgetPlanQuery) else "zjyszxmx"
        result_model = PlanResult if interface == "zjysjh" else ExecutionResult
        return result_model(
            records=records,
            full_records=full_records,
            page=ResultPage(page_no=query.page_no, page_size=query.page_size, returned_count=len(records), total=None, has_more=None),
            source=ResultSource(interface=interface, retrieved_at=retrieved_at),
            applied_filters=filters,
            detail_pages=detail_pages,
            warnings=warnings,
        )
