from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from financial_budget_mcp.models import BudgetExecutionQuery, BudgetPlanQuery, ExactAmount, ExecutionRecord, PlanRecord


def test_plan_filters_preserve_document_nodes_and_dates():
    filters = {
        "mainTable": {"corp_name": "synthetic-unit", "begin_date": "2026-02-28", "end_date": "2026-03-31"},
    }
    query = BudgetPlanQuery.model_validate({"filters": filters})
    assert query.page_no == 1 and query.page_size == 1
    assert query.filters.model_dump(exclude_unset=True) == filters
    assert BudgetPlanQuery().filters.model_dump(exclude_unset=True) == {}


@pytest.mark.parametrize(
    "payload",
    [
        {"operator": "123"},
        {"filters": {"operator": "123"}},
        {"filters": {"mainTable": {"corp_name": ""}}},
        {"filters": {"mainTable": {"corp_name": None}}},
        {"filters": {"mainTable": None}},
        {"filters": {"detail1": None}},
        {"filters": {"detail1": [{"item_code": "x"}]}},
        {"filters": {"detail1": {"time_type_label": "6"}}},
        {"filters": {"mainTable": {"begin_date": "2026-02-30"}}},
        {"filters": {"mainTable": {"begin_date": "2026-2-01"}}},
        {"page_no": 0},
        {"page_no": True},
        {"page_size": 11},
        {"page_size": "10"},
    ],
)
def test_plan_rejects_unsupported_or_invalid_input(payload):
    with pytest.raises(ValidationError):
        BudgetPlanQuery.model_validate(payload)


@pytest.mark.parametrize("query", [BudgetPlanQuery, BudgetExecutionQuery])
def test_main_page_is_limited_to_two_records(query):
    assert query(page_size=2).page_size == 2
    with pytest.raises(ValidationError):
        query(page_size=3)


@pytest.mark.parametrize("query", [BudgetPlanQuery, BudgetExecutionQuery])
@pytest.mark.parametrize(
    "field", ["id", "group_code", "jtshxym", "update_time", "data_status", "time_type_label", "zjid", "jhkssj", "jhjssj"]
)
def test_obsolete_main_table_filters_are_rejected(query, field):
    with pytest.raises(ValidationError):
        query.model_validate({"filters": {"mainTable": {field: "1"}}})


@pytest.mark.parametrize("query", [BudgetPlanQuery, BudgetExecutionQuery])
def test_source_id_filter_is_an_exact_nonempty_string(query):
    value = "90071992547409931234"
    assert query.model_validate({"filters": {"mainTable": {"source_id": value}}}).filters.mainTable.source_id == value
    assert query.model_validate({"filters": {"mainTable": {"source_id": "record-A"}}}).filters.mainTable.source_id == "record-A"
    for invalid in ("", None, True, 1, "x" * 201):
        with pytest.raises(ValidationError):
            query.model_validate({"filters": {"mainTable": {"source_id": invalid}}})


@pytest.mark.parametrize("query", [BudgetPlanQuery, BudgetExecutionQuery])
@pytest.mark.parametrize(
    "filters",
    [
        {"detail1": {"time_type_label": "3", "item_code": "001", "plan_item": "item-1", "cur_id": "CNY"}},
        {"detail2": {"budget_id": "90071992547409931234"}},
        {"mainTable": {"item_code": "001"}},
        {"mainTable": {"plan_item": "item-1"}},
        {"mainTable": {"cur_id": "CNY"}},
        {"mainTable": {"budget_id": "90071992547409931234"}},
    ],
)
def test_queries_reject_detail_conditions(query, filters):
    with pytest.raises(ValidationError):
        query.model_validate({"filters": filters})


def test_execution_does_not_invent_string_date_formats_or_detail_filters():
    query = BudgetExecutionQuery.model_validate({"filters": {"mainTable": {"corp_name": "synthetic-unit", "begin_date": "来源字符串"}}})
    assert query.filters.mainTable.begin_date == "来源字符串"
    for filters in [{"execution_date_from": "2026-01-01"}, {"detail1": {"item_code": "1"}}, {"mainTable": {"time_type": "3"}}]:
        with pytest.raises(ValidationError):
            BudgetExecutionQuery.model_validate({"filters": filters})


@pytest.mark.parametrize("model", [PlanRecord, ExecutionRecord])
@pytest.mark.parametrize(
    "node,field",
    [
        ("mainTable", "id"),
        ("mainTable", "group_code"),
        ("mainTable", "jtshxym"),
    ],
)
def test_unpublished_old_response_fields_are_rejected(model, node, field):
    payload = {"mainTable": {"corp_name": "synthetic-unit"}, "detail1": [{}], "detail2": [{}]}
    if model is ExecutionRecord:
        payload["detail3"] = []
    (payload[node] if node == "mainTable" else payload[node][0])[field] = "1"
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize("model", [PlanRecord, ExecutionRecord])
def test_live_technical_detail_ids_are_validated_and_hidden(model):
    nodes = ("detail1", "detail2", "detail3") if model is ExecutionRecord else ("detail1", "detail2")
    payload = {"mainTable": {}, **{node: [{"id": "90071992547409931234"}] for node in nodes}}
    result = model.model_validate(payload)
    assert all(result.model_dump(mode="json", exclude_unset=True)[node] == [{}] for node in nodes)
    schema = model.model_json_schema(mode="serialization")
    assert all("id" not in definition.get("properties", {}) for definition in schema["$defs"].values())
    for node in nodes:
        for invalid in (True, 1.5, {}, []):
            payload[node][0]["id"] = invalid
            with pytest.raises(ValidationError):
                model.model_validate(payload)
        payload[node][0]["id"] = "valid-id"
        payload[node][0]["unexpected_field"] = "x"
        with pytest.raises(ValidationError):
            model.model_validate(payload)
        del payload[node][0]["unexpected_field"]


@pytest.mark.parametrize("model", [PlanRecord, ExecutionRecord])
def test_published_ids_preserve_exact_values_and_approval_ids_remain_private(model):
    large_id = 90071992547409931234
    payload = {"mainTable": {"source_id": large_id}, "detail1": [{"source_detail_id": large_id}], "detail2": [{}]}
    if model is PlanRecord:
        payload["mainTable"]["bz"] = "synthetic note"
        payload["detail2"][0]["budget_id"] = str(large_id)
    else:
        payload["detail2"][0]["source_process_id"] = large_id
        payload["detail3"] = [{"source_approval_id": large_id, "source_process_id": large_id, "approver": "synthetic"}]
    output = model.model_validate(payload).model_dump(mode="json", exclude_unset=True)
    assert output["mainTable"]["source_id"] == str(large_id)
    assert output["detail1"][0]["source_detail_id"] == str(large_id)
    if model is PlanRecord:
        assert output["mainTable"]["bz"] == "synthetic note"
        assert output["detail2"][0]["budget_id"] == str(large_id)
    else:
        assert output["detail2"][0]["source_process_id"] == str(large_id)
        assert output["detail3"][0] == {"approver": "synthetic"}

    payload["detail1"][0]["source_detail_id"] = True
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("0"), "0"),
        (Decimal("-0.00001"), "-0.00001"),
        ("", ""),
        (Decimal("12345678901234567890.12345678901234567890"), "12345678901234567890.12345678901234567890"),
        ("001.2300", "001.2300"),
        (None, None),
        (0, "0"),
    ],
)
def test_amount_precision_and_empty_semantics(value, expected):
    assert TypeAdapter(ExactAmount | None).validate_python(value) == expected


@pytest.mark.parametrize("value", [0.1, True, "NaN", "Infinity", "1,234", Decimal("NaN"), Decimal("Infinity"), [], {}])
def test_amount_rejects_float_and_non_decimal_values(value):
    with pytest.raises(ValidationError):
        TypeAdapter(ExactAmount).validate_python(value)
