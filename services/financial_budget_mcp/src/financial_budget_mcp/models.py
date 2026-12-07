"""Document-derived query and financial result schemas."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator


def _exact_amount(value: object) -> str:
    if type(value) is int:
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite amount")
        return str(value)
    if isinstance(value, str):
        if value == "":
            return value
        if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
            raise ValueError("invalid decimal amount")
        try:
            if Decimal(value).is_finite():
                return value
        except InvalidOperation:
            pass
    raise ValueError("amount must be an exact decimal; binary floats are forbidden")


ExactAmount = Annotated[str, BeforeValidator(_exact_amount)]
FilterText = Annotated[str, Field(min_length=1, max_length=200)]
FilterId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[0-9]+$")]
BudgetInterface = Literal["zjysjh", "zjyszxmx"]
BUDGET_ROUTE = "/papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList"
DEFAULT_DETAIL_LIMIT = 20
MAX_MAIN_PAGE_SIZE = 2


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PlanMainFilters(StrictModel):
    # Defaults mean absent fields. Explicit null is rejected, preserving omission.
    source_id: FilterText = Field(default=None, description="主键ID")
    corp_name: FilterText = Field(default=None, description="单位")
    begin_date: FilterText = Field(
        default=None, description="计划开始时间 yyyy-MM-dd，等值匹配；省略时默认为北京时间当年 01-01，不是区间下界"
    )
    end_date: FilterText = Field(
        default=None, description="计划结束时间 yyyy-MM-dd，等值匹配；省略时默认为北京时间当年 12-31，不是区间上界"
    )

    @field_validator("begin_date", "end_date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("expected yyyy-MM-dd")
        datetime.strptime(value, "%Y-%m-%d")
        return value


class ExecutionMainFilters(StrictModel):
    source_id: FilterText = Field(default=None, description="主键ID")
    corp_name: FilterText = Field(default=None, description="单位")
    begin_date: FilterText = Field(
        default=None, description="计划开始时间，等值匹配；省略时默认为北京时间当年 01-01；上游 String，不是执行日期下界"
    )
    end_date: FilterText = Field(
        default=None, description="计划结束时间，等值匹配；省略时默认为北京时间当年 12-31；上游 String，不是执行日期上界"
    )


class BudgetPlanFilters(StrictModel):
    mainTable: PlanMainFilters = Field(default_factory=PlanMainFilters)


class BudgetExecutionFilters(StrictModel):
    mainTable: ExecutionMainFilters = Field(default_factory=ExecutionMainFilters)


class PageQuery(StrictModel):
    page_no: int = Field(default=1, ge=1)
    page_size: int = Field(default=1, ge=1, le=MAX_MAIN_PAGE_SIZE)
    detail_offset: int = Field(default=0, ge=0, description="每条主记录的各明细节点从此偏移开始，需保持页码、条件及明细限制不变")
    detail_limit: int = Field(
        default=DEFAULT_DETAIL_LIMIT, ge=0, le=200, description="每个明细节点最多返回行数；0仅输出主表和明细数量，不减少上游响应"
    )
    start_scan: bool = False
    scan_id: str | None = Field(default=None, min_length=16, max_length=100)
    count_only: bool = False

    @model_validator(mode="after")
    def validate_scan(self):
        if self.start_scan and (self.scan_id is not None or self.page_no != 1 or self.page_size != 1):
            raise ValueError("start_scan requires first page, page_size=1 and no scan_id")
        if self.count_only and self.scan_id is None:
            raise ValueError("count_only requires scan_id")
        if self.scan_id is not None and self.page_size != 1:
            raise ValueError("snapshot reads require page_size=1")
        return self


class BudgetPlanQuery(PageQuery):
    filters: BudgetPlanFilters = Field(default_factory=BudgetPlanFilters)
    detail_offsets: dict[Literal["detail1", "detail2"], Annotated[int, Field(ge=0)]] = Field(default_factory=dict)


class BudgetExecutionQuery(PageQuery):
    filters: BudgetExecutionFilters = Field(default_factory=BudgetExecutionFilters)
    detail_offsets: dict[Literal["detail1", "detail2", "detail3"], Annotated[int, Field(ge=0)]] = Field(default_factory=dict)


# Select fields and string-backed references may arrive as JSON integers.
# Accept those exactly, but never convert bool, float or nested field wrappers.
def _output_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if type(value) is int:
        return str(value)
    raise ValueError("expected a string or exact integer")


OutputText = Annotated[str, BeforeValidator(_output_text)]


class DetailNode(StrictModel):
    # Live OA adds this platform key beyond the exported business columns.
    id: OutputText | None = Field(default=None, exclude=True, repr=False)


class PlanMainTable(StrictModel):
    source_id: OutputText | None = Field(default=None, description="主键ID")
    corp_name: OutputText | None = Field(default=None, description="单位")
    time_type: OutputText | None = Field(default=None, description="计划周期类型")
    begin_date: OutputText | None = Field(default=None, description="计划开始时间；yyyy-MM-dd")
    end_date: OutputText | None = Field(default=None, description="计划结束时间；yyyy-MM-dd")
    b_money_total: ExactAmount | None = Field(default=None, description="上报金额合计")
    budget_man_dept: OutputText | None = Field(default=None, description="预算管理部室")
    bz: OutputText | None = Field(default=None, description="备注")


class PlanDetail(DetailNode):
    source_detail_id: OutputText | None = Field(default=None, description="明细ID")
    time_type_label: OutputText | None = Field(default=None, description="计划周期类型；按选项值 / 1:年 / 2:季 / 3:月 / 4:周 / 5:天")
    is_check_label: OutputText | None = Field(default=None, description="是否评审；按选项值 / 1:是 / 0:否")
    funds_nature_label: OutputText | None = Field(
        default=None, description="资金性质；按选项值 / 1:本级资金 / 2:上级资金 / 3:政府专债资金 / 4:贷款资金 / 5:其他资金"
    )
    project_type_label: OutputText | None = Field(default=None, description="项目性质；按选项值 / 1:经常性项目 / 2:一次性项目")
    acq_type_label: OutputText | None = Field(
        default=None,
        description=(
            "采购方式；按选项值 / 1:非采购 / 2:公开招标 / 3:单一来源采购 / 4:竞争性谈判"
            " / 5:竞争性磋商 / 6:自行采购（询价采购） / 7:直接采购"
        ),
    )
    is_addassets_label: OutputText | None = Field(default=None, description="是否新增资产；按选项值 / 1:是 / 0:否")
    item_code: OutputText | None = Field(default=None, description="科目")
    plan_item: OutputText | None = Field(default=None, description="计划科目")
    vesting_date: OutputText | None = Field(default=None, description="归属日期；yyyy-MM-dd")
    item_name: OutputText | None = Field(default=None, description="科目名称")
    project_name: OutputText | None = Field(default=None, description="项目名称")
    cur_id: OutputText | None = Field(default=None, description="币别")
    b_money: ExactAmount | None = Field(default=None, description="上报金额")
    project_contact: OutputText | None = Field(default=None, description="预算项目联系人")
    budget_money_year: ExactAmount | None = Field(default=None, description="本年度预算资金")
    project_limit: OutputText | None = Field(default=None, description="项目期限")
    proj_budget_total: ExactAmount | None = Field(default=None, description="项目预算总额")


class PlanAdjustment(DetailNode):
    budget_id: OutputText | None = Field(default=None, description="计划ID")
    btemp_money: ExactAmount | None = Field(default=None, description="新调整金额")
    bsuper_money: ExactAmount | None = Field(default=None, description="已调整金额（已通过）")
    btemp_money_nopass: ExactAmount | None = Field(default=None, description="新调整金额（未通过）")
    retained_amount: ExactAmount | None = Field(default=None, description="留存金额")


class ExecutionMainTable(StrictModel):
    source_id: OutputText | None = Field(default=None, description="主键ID")
    corp_name: OutputText | None = Field(default=None, description="单位")
    time_type: OutputText | None = Field(default=None, description="计划周期类型；按选项值 / 1:年 / 2:季 / 3:月 / 4:周 / 5:天")
    begin_date: OutputText | None = Field(default=None, description="计划开始时间")
    end_date: OutputText | None = Field(default=None, description="计划结束时间")


class ExecutionSummary(DetailNode):
    source_detail_id: OutputText | None = Field(default=None, description="明细ID")
    b_money: ExactAmount | None = Field(default=None, description="上报金额")
    item_code: OutputText | None = Field(default=None, description="科目代码")
    item_name: OutputText | None = Field(default=None, description="科目名称")
    cur_id: OutputText | None = Field(default=None, description="币别")
    item_level: OutputText | None = Field(default=None, description="科目显示级别")
    bsuper_money: ExactAmount | None = Field(default=None, description="追加金额（已追加）")
    btemp_money: ExactAmount | None = Field(default=None, description="追加金额（在途）")
    process_money_inner: ExactAmount | None = Field(default=None, description="内部执行")
    process_money_inner_temp: ExactAmount | None = Field(default=None, description="内部执行-在途")
    process_money_out: ExactAmount | None = Field(default=None, description="外部执行")
    process_money_out_temp: ExactAmount | None = Field(default=None, description="外部执行-在途")
    plan_b_money_total: ExactAmount | None = Field(default=None, description="计划上报合计金额")
    remaining_quata: ExactAmount | None = Field(default=None, description="剩余额度")
    remaining_quata_ratio: OutputText | None = Field(default=None, description="剩余额度占比")
    execution_ratio: OutputText | None = Field(default=None, description="执行比例")
    deviation_rate: OutputText | None = Field(default=None, description="误差率")
    rmk: OutputText | None = Field(default=None, description="备注")


class ExecutionFlow(DetailNode):
    source_process_id: OutputText | None = Field(default=None, description="执行流水ID")
    process_date: OutputText | None = Field(default=None, description="执行日期")
    process_money: ExactAmount | None = Field(default=None, description="执行金额")
    bill_no: OutputText | None = Field(default=None, description="单据号")
    payee: OutputText | None = Field(default=None, description="收款人")
    cash_project: OutputText | None = Field(default=None, description="现金流项目")
    funds_nature: OutputText | None = Field(
        default=None, description="资金性质；按选项值 / 1:本级资金 / 2:上级资金 / 3:政府专债资金 / 4:贷款资金 / 5:其他资金"
    )
    acq_type: OutputText | None = Field(
        default=None,
        description=(
            "采购方式；按选项值 / 1:非采购 / 2:公开招标 / 3:单一来源采购 / 4:竞争性谈判"
            " / 5:竞争性磋商 / 6:自行采购（询价采购） / 7:直接采购"
        ),
    )
    item_natual_bal: ExactAmount | None = Field(default=None, description="科目余额（人民币）")
    item_parent_bal: ExactAmount | None = Field(default=None, description="上级科目余额")
    item_top_bal: ExactAmount | None = Field(default=None, description="大科目余额")
    process_natual_money: ExactAmount | None = Field(default=None, description="执行金额（人民币）")
    exchange_rate: OutputText | None = Field(default=None, description="汇率")
    inner_sign: OutputText | None = Field(default=None, description="是否内转业务；按选项值 / 1:内转 / 0:非内转")
    status: OutputText | None = Field(default=None, description="状态；按选项值 / 0:暂存 / 11:待审批 / 95:审批通过")


class ExecutionApproval(DetailNode):
    source_approval_id: OutputText | None = Field(default=None, exclude=True, description="审批记录ID")
    source_process_id: OutputText | None = Field(default=None, exclude=True, description="执行流水ID")
    approver: OutputText | None = Field(default=None, description="审批人")
    approve_type: OutputText | None = Field(default=None, description="审批操作类型；按选项值 / 1:审批通过 / 2:打回上一级 / 3:打回制单")
    approve_time: OutputText | None = Field(default=None, description="审批时间")
    approve_message: OutputText | None = Field(default=None, description="审批意见")


SELECT_OPTIONS = {
    PlanDetail: {
        "time_type_label": frozenset({"3", "4", "5", "1", "2"}),
        "is_check_label": frozenset({"0", "1"}),
        "funds_nature_label": frozenset({"3", "4", "5", "1", "2"}),
        "project_type_label": frozenset({"2", "1"}),
        "acq_type_label": frozenset({"7", "3", "4", "6", "5", "1", "2"}),
        "is_addassets_label": frozenset({"0", "1"}),
    },
    ExecutionMainTable: {
        "time_type": frozenset({"3", "4", "5", "1", "2"}),
    },
    ExecutionFlow: {
        "funds_nature": frozenset({"3", "4", "5", "1", "2"}),
        "acq_type": frozenset({"7", "3", "4", "6", "5", "1", "2"}),
        "inner_sign": frozenset({"0", "1"}),
        "status": frozenset({"11", "0", "95"}),
    },
    ExecutionApproval: {
        "approve_type": frozenset({"3", "2", "1"}),
    },
}


class PlanRecord(StrictModel):
    mainTable: PlanMainTable
    detail1: list[PlanDetail]
    detail2: list[PlanAdjustment] = Field(default=None)


class ExecutionRecord(StrictModel):
    mainTable: ExecutionMainTable
    detail1: list[ExecutionSummary]
    detail2: list[ExecutionFlow]
    detail3: list[ExecutionApproval]


class ResultPage(StrictModel):
    page_no: int
    page_size: int
    returned_count: int
    total: int | None = None
    has_more: bool | None = None
    remaining_records: int | None = None
    remaining_pages: int | None = None


class ScanProgress(StrictModel):
    scan_id: str
    status: Literal["running", "complete", "failed"]
    scanned_records: int
    detail_counts: dict[str, int]
    started_at: str
    error_code: str | None = None
    snapshot_consistent: Literal[False] = False


class ResultSource(StrictModel):
    interface: BudgetInterface
    retrieved_at: str


class DetailPage(StrictModel):
    record_index: int
    node: str
    offset: int
    returned: int
    remaining: int
    next_offset: int | None


class BusinessTable(StrictModel):
    title: str
    description: str
    columns: list[str]
    rows: list[list[str]]
    message: str


class BusinessRecord(StrictModel):
    fields: dict[str, str]
    tables: list[BusinessTable]


class BudgetPresentation(StrictModel):
    title: str
    query: dict[str, str]
    retrieved_at: str
    message: str
    records: list[BusinessRecord]
    notes: list[str]


class QueryResult[Record: StrictModel](StrictModel):
    records: list[Record]
    full_records: list[Record]
    page: ResultPage
    source: ResultSource
    applied_filters: dict[str, dict[str, str]]
    detail_pages: list[DetailPage]
    warnings: list[str]
    scan: ScanProgress | None = None
    presentation: BudgetPresentation | None = None
    full_presentation: BudgetPresentation | None = None


PlanResult = QueryResult[PlanRecord]
ExecutionResult = QueryResult[ExecutionRecord]
