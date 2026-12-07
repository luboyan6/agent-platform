"""Check confirmed query conditions and the exported response columns."""

from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

import pytest

from financial_budget_mcp.models import (
    SELECT_OPTIONS,
    BudgetExecutionFilters,
    BudgetPlanFilters,
    ExecutionApproval,
    ExecutionFlow,
    ExecutionMainTable,
    ExecutionRecord,
    ExecutionSummary,
    PlanAdjustment,
    PlanDetail,
    PlanMainTable,
    PlanRecord,
)

ROOT = Path(__file__).resolve().parents[3]


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.table = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = []
        elif tag == "tr":
            self.row = []
        elif tag in {"td", "th"}:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" / ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr":
            self.table.append(self.row)
        elif tag == "table":
            self.tables.append(self.table)


@pytest.mark.parametrize(
    "document,filters,record_model,models,request_count,response_count",
    [
        (
            "RestfulDocumentation/html/1339861962030907392.html",
            BudgetPlanFilters,
            PlanRecord,
            {"mainTable": PlanMainTable, "detail1": PlanDetail, "detail2": PlanAdjustment},
            4,
            31,
        ),
        (
            "RestfulDocumentation1/html/1339861068669321221.html",
            BudgetExecutionFilters,
            ExecutionRecord,
            {
                "mainTable": ExecutionMainTable,
                "detail1": ExecutionSummary,
                "detail2": ExecutionFlow,
                "detail3": ExecutionApproval,
            },
            4,
            44,
        ),
    ],
)
def test_queries_and_responses_match_every_published_column(document, filters, record_model, models, request_count, response_count):
    page = ROOT / "docs" / document
    assert f"html/{page.name}" in (page.parent.parent / "index.html").read_text(encoding="utf-8-sig")
    parser = Tables()
    parser.feed(page.read_text(encoding="utf-8-sig"))
    request_rows, response_rows = parser.tables[2][1:], parser.tables[3][1:]
    # User confirmed only the four mainTable conditions, not detail filters.
    request_rows = [row for row in request_rows if row[3] == "mainTable"]
    assert len(request_rows) == request_count
    assert len(response_rows) == response_count
    request_nodes = {row[3] for row in request_rows}
    assert set(filters.model_fields) == request_nodes
    for node in request_nodes:
        model = filters.model_fields[node].annotation
        assert set(model.model_fields) == {row[1] for row in request_rows if row[3] == node}
    record = {}
    for node, model in models.items():
        rows = [row for row in response_rows if row[3] == node]
        # OA additionally emits a platform detail id, validated but never exposed.
        fields = {name: field for name, field in model.model_fields.items() if name != "id"}
        assert set(fields) == {row[1] for row in rows}
        assert {name: field.description.split("；")[0] for name, field in fields.items()} == {row[1]: row[0] for row in rows}
        values = {}
        enum_fields = {}
        for _, name, kind, _, detail in rows:
            if kind == "Select":
                options = {part.strip().split(":", 1)[0] for part in detail.split("/")[1:]}
                enum_fields[name] = frozenset(options)
                values[name] = min(options)
            else:
                values[name] = Decimal("9007199254740993.0001") if kind == "Number" else "synthetic"
        assert SELECT_OPTIONS.get(model, {}) == enum_fields
        record[node] = values if node == "mainTable" else [values]
    validated = record_model.model_validate(record).model_dump(mode="json", exclude_unset=True)
    for node in models:
        original = record[node] if node == "mainTable" else record[node][0]
        output = validated[node] if node == "mainTable" else validated[node][0]
        assert output == {name: str(value) for name, value in original.items() if not models[node].model_fields[name].exclude}
