"""Business projections must not turn missing or partial OA data into conclusions."""

import json

from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery, ExecutionRecord, PlanRecord
from financial_budget_mcp.presentation import present_result


def result(records, *, execution=False, offset=0, limit=20):
    # No transport is needed for the client's pure slicing/metadata operation.
    from financial_budget_mcp.client import BudgetClient

    query = (BudgetExecutionQuery if execution else BudgetPlanQuery)(detail_offset=offset, detail_limit=limit)
    return BudgetClient._result(
        None,
        records,
        query,
        {"mainTable": {"corp_name": "测试单位", "begin_date": "2026-01-01", "end_date": "2026-12-31"}},
        "2026-12-02T06:58:00+00:00",
    )


def test_plan_projection_translates_codes_without_changing_raw_values():
    raw = PlanRecord.model_validate(
        {
            "mainTable": {"source_id": "private-main", "corp_name": "测试单位", "time_type": "1", "b_money_total": "313058.8800"},
            "detail1": [
                {
                    "source_detail_id": "private-detail",
                    "time_type_label": "1",
                    "is_check_label": "0",
                    "funds_nature_label": "1",
                    "project_type_label": "2",
                    "acq_type_label": "6",
                    "is_addassets_label": "1",
                    "cur_id": "CN",
                    "b_money": "9007199254740993.015",
                    "project_name": "",
                    "item_name": None,
                }
            ],
            "detail2": [{"budget_id": "private-budget", "retained_amount": "0"}],
        }
    )
    data = result([raw])
    before = data.model_dump(mode="json", exclude_unset=True)
    view = present_result(before)
    text = json.dumps(view, ensure_ascii=False)
    for expected in ("预算科目明细", "预算调整信息", "人民币（CNY）", "313,058.88", "9,007,199,254,740,993.02", "北京时间", "14:58:00"):
        assert expected in text
    for forbidden in ("source_id", "source_detail_id", "private-", "detail1", "detail2", "b_money", "applied_filters"):
        assert forbidden not in text
    cells = view["records"][0]["tables"][0]["rows"][0]
    assert all(value in cells for value in ("年度计划", "否", "本级资金", "一次性项目", "自行采购（询价采购）", "是", "未提供", "—"))
    assert before == data.model_dump(mode="json", exclude_unset=True)
    assert before["records"][0]["detail1"][0]["b_money"] == "9007199254740993.015"


def test_execution_projection_uses_documented_labels_and_explains_zero_and_blank_approvals():
    raw = ExecutionRecord.model_validate(
        {
            "mainTable": {"source_id": "private-main", "time_type": "1"},
            "detail1": [{"item_level": "5", "b_money": "0", "remaining_quata": "0.00", "execution_ratio": "0.00%", "cur_id": "CNY"}],
            "detail2": [{"source_process_id": "private-flow", "process_money": "5475", "bill_no": "", "status": "95", "funds_nature": "1"}],
            "detail3": [{"approver": "", "approve_type": "", "approve_time": "", "approve_message": ""}] * 5,
        }
    )
    view = present_result(result([raw], execution=True).model_dump(mode="json", exclude_unset=True))
    text = json.dumps(view, ensure_ascii=False)
    assert all(value in text for value in ("科目执行汇总", "执行流水", "审批记录", "审批通过", "第5级", "5,475.00"))
    assert "不代表没有执行" in text and "加总口径待核实" in text
    approvals = view["records"][0]["tables"][2]
    assert approvals["rows"] == [] and "OA 未提供" in approvals["message"]
    assert "暂无审批记录" not in approvals["message"]
    assert all(value not in text for value in ("private-", "source_process_id", "remaining_quata", "detail3"))


def test_unknown_dictionary_code_is_not_guessed_or_rendered_as_a_number():
    raw = PlanRecord(mainTable={}, detail1=[{"time_type_label": "99", "funds_nature_label": "本级资金", "cur_id": "ZZZ"}])
    text = json.dumps(present_result(result([raw]).model_dump(mode="json", exclude_unset=True)), ensure_ascii=False)
    assert "待核对" in text and "本级资金" in text
    assert "99" not in text and "ZZZ" not in text


def test_empty_result_and_unread_details_have_different_business_messages():
    view = present_result(result([]).model_dump(mode="json", exclude_unset=True))
    assert all(value in view["message"] for value in ("测试单位", "2026-01-01", "2026-12-31", "计划起止日期需与 OA 一致"))
    raw = ExecutionRecord(mainTable={}, detail1=[{"b_money": "1"}], detail2=[], detail3=[])
    view = present_result(result([raw], execution=True, limit=0).model_dump(mode="json", exclude_unset=True))
    tables = view["records"][0]["tables"]
    assert "尚未展示" in tables[0]["message"]
    assert tables[1]["message"] == "暂无执行流水"
    assert tables[2]["message"] == "暂无审批记录"


def test_count_only_running_scan_is_not_reported_as_empty_or_complete():
    data = result([]).model_dump(mode="json", exclude_unset=True)
    data["scan"] = {"status": "running", "scanned_records": 1, "scan_id": "private-scan"}
    view = present_result(data)
    assert "统计尚未完成" in view["message"]
    assert "未找到" not in view["message"] and "private-scan" not in json.dumps(view)


def test_detail_nodes_can_keep_independent_offsets():
    from financial_budget_mcp.client import BudgetClient

    record = ExecutionRecord(
        mainTable={}, detail1=[{"item_name": str(i)} for i in range(4)], detail2=[{"bill_no": str(i)} for i in range(4)], detail3=[]
    )
    query = BudgetExecutionQuery(detail_offset=0, detail_limit=1, detail_offsets={"detail1": 2, "detail2": 0})
    data = BudgetClient._result(None, [record], query, {"mainTable": {}}, "2026-12-02T06:00:00+00:00")
    assert data.records[0].detail1[0].item_name == "2"
    assert data.records[0].detail2[0].bill_no == "0"
    assert [page.offset for page in data.detail_pages] == [2, 0, 0]
