"""Offline contract tests for the budget skill's MCP-to-report workflow."""

import copy
import json
import subprocess
import sys

import pytest
from skill_loader import load

budget = load("budget-analysis")


def response(request, rows, *, remaining=0, node="detail1"):
    interface = "zjysjh" if request["tool"].endswith("plans") else "zjyszxmx"
    args = request["arguments"]
    return {
        "records": rows,
        "page": {
            "page_no": args["page_no"],
            "page_size": 1,
            "returned_count": len(rows),
        },
        "source": {"interface": interface, "retrieved_at": "2026-11-29T10:00:00+08:00"},
        "applied_filters": args["filters"],
        "detail_pages": [
            {
                "record_index": 0,
                "node": n,
                "offset": args["detail_offset"],
                "returned": len(rows[0][n]),
                "remaining": remaining if n == node else 0,
                "next_offset": args["detail_offset"] + len(rows[0][n])
                if remaining and n == node
                else None,
            }
            for n in rows[0]
            if n != "mainTable"
        ]
        if rows
        else [],
        "warnings": [],
    }


def record(detail, *, execution=False):
    result = {
        "mainTable": {
            "source_id": "000123",
            "corp_name": "测试部",
            "begin_date": "2025-01-01",
            "end_date": "2025-12-31",
        },
        "detail1": detail,
        "detail2": [],
    }
    if execution:
        result["detail3"] = []
    return result


def completed():
    state = budget.initialize(
        {
            "mainTable": {
                "corp_name": "测试部",
                "begin_date": "2025-01-01",
                "end_date": "2025-12-31",
            }
        }
    )
    p = record(
        [
            {
                "source_detail_id": "00001",
                "b_money": "9007199254740993.01",
                "cur_id": "CNY",
                "item_name": "<科目>",
            }
        ]
    )
    budget.accept_response(state, response(budget.next_request(state), [p]))
    budget.accept_response(state, response(budget.next_request(state), []))
    e = record(
        [
            {
                "source_detail_id": "00001",
                "b_money": "9007199254740993.01",
                "remaining_quata": "-0.01",
                "cur_id": "CNY",
            }
        ],
        execution=True,
    )
    budget.accept_response(state, response(budget.next_request(state), [e]))
    budget.accept_response(state, response(budget.next_request(state), []))
    return state


def test_complete_historical_collection_and_exact_report(tmp_path):
    state = completed()
    assert budget.next_request(state) is None
    result = budget.analyze(state)
    assert result["counts"]["matched"] == 1
    assert result["rows"][0]["plan"]["b_money"] == "9007199254740993.01"
    assert result["rows"][0]["source_detail_id"] == "00001"
    assert result["totals"] == "暂不计算"
    budget.export_report(result, tmp_path / "report")
    html = (tmp_path / "report/report.html").read_text(encoding="utf-8")
    assert "&lt;科目&gt;" in html
    assert "<科目>" not in html
    assert "9,007,199,254,740,993.01" in html
    assert 'src="http' not in html and 'href="http' not in html
    assert "default-src 'none'" in html
    assert "-0.01" in (tmp_path / "report/chart.svg").read_text(encoding="utf-8")


def test_business_reports_hide_internal_data_but_preserve_exact_exports(tmp_path):
    state = completed()
    state["plans"][0]["detail1"][0]["project_name"] = ""
    state["executions"][0]["detail1"][0]["process_money_inner"] = "0"
    result = budget.analyze(state)
    budget.export_report(result, tmp_path)
    for filename in ("report.html", "report.md", "chart.svg"):
        document = (tmp_path / filename).read_text(encoding="utf-8")
        for technical in (
            "source_id",
            "source_detail_id",
            "remaining_quata",
            "complete_pages",
            "currency_mismatch",
            "000123",
            "00001",
        ):
            assert technical not in document
    document = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert all(
        value in document
        for value in (
            "计划上报金额",
            "执行侧上报金额",
            "北京时间",
            "未提供",
            "0.00",
            "不代表没有执行",
        )
    )
    assert "position:sticky" in document and "text-align:right" in document
    exported = json.loads((tmp_path / "analysis.json").read_text(encoding="utf-8"))
    assert exported["rows"][0]["source_id"] == "000123"
    assert exported["rows"][0]["plan"]["b_money"] == "9007199254740993.01"


def test_business_report_does_not_copy_raw_issue_records_or_unknown_codes(tmp_path):
    state = completed()
    state["plans"][0]["detail1"][0]["cur_id"] = "ZZZ"
    result = budget.analyze(state)
    budget.export_report(result, tmp_path)
    document = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "币别冲突" in document and "不作跨表金额比较" in document
    assert "ZZZ" not in document and "source_detail_id" not in document
    assert "币别待核对" in document


def test_slices_continue_without_duplicates():
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    budget.accept_response(
        state,
        response(
            budget.next_request(state),
            [record([{"source_detail_id": "a"}])],
            remaining=1,
        ),
    )
    assert budget.next_request(state)["arguments"]["detail_offset"] == 1
    budget.accept_response(
        state,
        response(budget.next_request(state), [record([{"source_detail_id": "b"}])]),
    )
    assert len(state["plans"][0]["detail1"]) == 2
    assert budget.next_request(state)["arguments"]["page_no"] == 2


def test_changed_slice_is_rejected():
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    budget.accept_response(
        state,
        response(
            budget.next_request(state),
            [record([{"source_detail_id": "a"}])],
            remaining=2,
        ),
    )
    with pytest.raises(ValueError, match="changed"):
        budget.accept_response(
            state,
            response(budget.next_request(state), [record([{"source_detail_id": "b"}])]),
        )


def test_missing_execution_is_not_zero():
    state = completed()
    state["executions"] = []
    row = budget.analyze(state)["rows"][0]
    assert row["status"] == "plan_only" and row["execution"] is None


def test_duplicate_and_missing_keys_are_not_arbitrarily_joined():
    state = completed()
    state["plans"][0]["detail1"] *= 2
    state["plans"][0]["detail1"].append({"source_detail_id": ""})
    result = budget.analyze(state)
    assert result["counts"]["matched"] == 0
    assert result["counts"]["duplicate_key"] == 3
    assert result["counts"]["missing_key"] == 1


@pytest.mark.parametrize("change", ["float", "period", "unfinished"])
def test_invalid_or_unfinished_data_cannot_generate_report(change):
    state = completed()
    if change == "float":
        state["plans"][0]["detail1"][0]["b_money"] = 0.1
    elif change == "period":
        state["executions"][0]["mainTable"]["end_date"] = "2026-12-31"
    else:
        state["phase"] = "plans"
    with pytest.raises(ValueError):
        budget.analyze(state)


def test_currency_conflict_exports_both_sources_without_assuming_equivalence(tmp_path):
    state = completed()
    state["plans"][0]["detail1"][0]["cur_id"] = "USD"
    result = budget.analyze(state)
    row = result["rows"][0]
    assert row["status"] == "currency_mismatch"
    assert row["plan"]["cur_id"] == "USD"
    assert row["execution"]["cur_id"] == "CNY"
    assert result["counts"]["currency_mismatch"] == 1
    assert result["counts"]["matched"] == 0
    assert result["totals"] == "暂不计算"
    budget.export_report(result, tmp_path)
    import csv

    with (tmp_path / "ledger.csv").open(encoding="utf-8-sig", newline="") as stream:
        record = next(csv.DictReader(stream))
    assert record["plan.cur_id"] == "USD" and record["execution.cur_id"] == "CNY"
    document = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "币别冲突" in document and "不作跨表金额比较" in document


def test_user_confirmed_rmb_alias_preserves_source_codes(tmp_path):
    state = completed()
    state["plans"][0]["detail1"][0]["cur_id"] = "CN"
    result = budget.analyze(state)
    row = result["rows"][0]
    assert row["status"] == "matched" and row["currency"] == "CNY"
    assert row["plan"]["cur_id"] == "CN" and row["execution"]["cur_id"] == "CNY"
    assert result["counts"]["currency_mismatch"] == 0
    assert result["issues"] == []
    assert result["totals"] == "暂不计算"
    budget.export_report(result, tmp_path)
    assert "人民币（CNY）" in (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "用户确认" in (tmp_path / "report.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("currency", [None, ""])
def test_missing_currency_is_unverified_and_is_not_filled_from_other_side(currency):
    state = completed()
    state["plans"][0]["detail1"][0]["cur_id"] = currency
    row = budget.analyze(state)["rows"][0]
    assert row["status"] == "currency_unverified"
    assert row["plan"]["cur_id"] == currency
    assert row["execution"]["cur_id"] == "CNY"


def test_repeated_main_record_and_empty_first_plan_fail():
    state = completed()
    state["phase"] = "plans"
    state["page_no"] = 2
    with pytest.raises(ValueError, match="duplicate"):
        budget.accept_response(
            state,
            response(budget.next_request(state), [copy.deepcopy(state["plans"][0])]),
        )
    empty = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    with pytest.raises(ValueError, match="empty"):
        budget.accept_response(empty, response(budget.next_request(empty), []))


def test_cli_error_is_nonzero_and_does_not_write_report(tmp_path):
    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            budget.initialize(
                {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
            )
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            budget.__file__,
            "report",
            "--state",
            str(state_file),
            "--output",
            str(tmp_path / "out"),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1 and "Error:" in proc.stderr and not proc.stdout
    assert not (tmp_path / "out").exists()


def test_433_details_and_uneven_nodes_with_smaller_visible_slices():
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    details = [{"source_detail_id": f"{i:05d}", "b_money": "0.00"} for i in range(433)]
    adjustments = [{"budget_id": "000123", "btemp_money": str(i)} for i in range(5)]
    for size in (2, 1, 200, 200, 200):
        req = budget.next_request(state)
        offset = req["arguments"]["detail_offset"]
        r = record(details[offset : offset + size])
        r["detail2"] = adjustments[offset : offset + size]
        payload = response(req, [r])
        for page in payload["detail_pages"]:
            total = 433 if page["node"] == "detail1" else 5
            page["remaining"] = max(0, total - offset - page["returned"])
            page["next_offset"] = (
                offset + page["returned"] if page["remaining"] else None
            )
        budget.accept_response(state, payload)
    assert state["plans"][0]["detail1"] == details
    assert state["plans"][0]["detail2"] == adjustments
    assert budget.next_request(state)["arguments"]["page_no"] == 2


def test_null_empty_zero_and_unmatched_execution_preserved():
    state = completed()
    state["plans"][0]["detail1"] += [
        {"source_detail_id": "null", "b_money": None},
        {"source_detail_id": "empty", "b_money": ""},
        {"source_detail_id": "zero", "b_money": "0"},
    ]
    state["executions"][0]["detail1"].append(
        {"source_detail_id": "orphan", "remaining_quata": "0"}
    )
    result = budget.analyze(state)
    plans = {r["source_detail_id"]: r["plan"] for r in result["rows"]}
    assert plans["null"]["b_money"] is None
    assert plans["empty"]["b_money"] == ""
    assert plans["zero"]["b_money"] == "0"
    assert result["counts"]["execution_only"] == 1


def test_reject_no_progress_and_wrong_filter_without_persisting(tmp_path):
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    payload = response(budget.next_request(state), [record([])], remaining=1)
    with pytest.raises(ValueError, match="progress"):
        budget.accept_response(state, payload)
    payload = response(budget.next_request(state), [record([])])
    payload["applied_filters"] = {"mainTable": {"begin_date": "2026-01-01"}}
    with pytest.raises(ValueError, match="filters"):
        budget.accept_response(state, payload)


def test_cli_generates_all_artifacts_without_network(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps(completed()), encoding="utf-8")
    output = tmp_path / "out"
    proc = subprocess.run(
        [
            sys.executable,
            budget.__file__,
            "report",
            "--state",
            str(state),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert set(p.name for p in output.iterdir()) == {
        "analysis.json",
        "ledger.csv",
        "chart.svg",
        "report.html",
        "report.md",
    }
    assert (
        json.loads((output / "analysis.json").read_text())["coverage"][
            "snapshot_consistent"
        ]
        is False
    )


def test_no_stale_output_overwrite(tmp_path):
    (tmp_path / "report.html").write_text("old", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        budget.export_report(budget.analyze(completed()), tmp_path)
    assert (tmp_path / "report.html").read_text() == "old"


def test_model_budget_zero_node_reduces_limit_and_preserves_received_rows():
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    req = budget.next_request(state)
    payload = response(
        req,
        [record([{"source_detail_id": "a"}, {"source_detail_id": "b"}])],
        remaining=1,
    )
    deferred = next(p for p in payload["detail_pages"] if p["node"] == "detail2")
    deferred.update(remaining=1, next_offset=None)
    budget.accept_response(state, payload)
    req = budget.next_request(state)
    assert req["arguments"]["detail_offset"] == 0
    assert req["arguments"]["detail_limit"] == 2
    r = record([{"source_detail_id": "a"}, {"source_detail_id": "b"}])
    r["detail2"] = [{"budget_id": "000123", "btemp_money": "1.00"}]
    budget.accept_response(state, response(req, [r], remaining=1))
    req = budget.next_request(state)
    assert req["arguments"]["detail_offset"] == 2
    assert req["arguments"]["detail_limit"] == 2
    budget.accept_response(state, response(req, [record([{"source_detail_id": "c"}])]))
    assert [r["source_detail_id"] for r in state["plans"][0]["detail1"]] == [
        "a",
        "b",
        "c",
    ]
    assert state["plans"][0]["detail2"] == [
        {"budget_id": "000123", "btemp_money": "1.00"}
    ]


def test_model_budget_reduction_stops_at_one_row():
    state = budget.initialize(
        {"mainTable": {"begin_date": "2025-01-01", "end_date": "2025-12-31"}}
    )
    state["detail_limit"] = 1
    payload = response(budget.next_request(state), [record([])], remaining=1)
    payload["detail_pages"][0]["next_offset"] = None
    with pytest.raises(ValueError, match="progress"):
        budget.accept_response(state, payload)


def full_bundle():
    """Full attachments with deliberately empty visible detail slices."""
    original = completed()
    state = budget.initialize(original["filters"])
    requests = []
    for side in ("plans", "executions"):
        for rows in (original[side], []):
            req = copy.deepcopy(budget.next_request(state))
            req["arguments"]["detail_limit"] = 0
            visible = copy.deepcopy(rows)
            for row in visible:
                for key in row:
                    if key.startswith("detail"):
                        row[key] = []
            result = response(req, visible)
            result["full_records"] = copy.deepcopy(rows)
            for page in result["detail_pages"]:
                page["remaining"] = len(rows[0][page["node"]])
                page["next_offset"] = None
            requests.append({**req, "result": result})
            # Only fixture scheduling; the importer must validate genuine full metadata.
            if rows:
                state[side].extend(copy.deepcopy(rows))
                state["page_no"] += 1
            elif side == "plans":
                state["phase"], state["page_no"] = "executions", 1
    return {"version": 1, "filters": original["filters"], "requests": requests}


def test_import_full_attachments_preserves_exact_values_and_terminal_pages(tmp_path):
    bundle = full_bundle()
    state = budget.import_bundle(bundle)
    assert state["phase"] == "complete" and state["pending"] is None
    assert state["calls"] == 4
    assert state["plans"][0]["detail1"][0]["b_money"] == "9007199254740993.01"
    budget.export_report(budget.analyze(state), tmp_path / "report")
    assert (tmp_path / "report" / "analysis.json").is_file()


@pytest.mark.parametrize(
    "change",
    [
        "missing_terminal",
        "wrong_filter",
        "bad_count",
        "changed_main",
        "float",
        "wrong_source",
        "duplicate",
        "wrong_args",
    ],
)
def test_import_full_attachments_rejects_unverifiable_input(change):
    bundle = full_bundle()
    first = bundle["requests"][0]
    if change == "missing_terminal":
        bundle["requests"].pop()
    elif change == "wrong_filter":
        first["result"]["applied_filters"]["mainTable"]["corp_name"] = "其他单位"
    elif change == "bad_count":
        first["result"]["detail_pages"][0]["remaining"] += 1
    elif change == "changed_main":
        first["result"]["full_records"][0]["mainTable"]["corp_name"] = "其他单位"
    elif change == "float":
        first["result"]["full_records"][0]["detail1"][0]["b_money"] = 1.01
    elif change == "wrong_source":
        first["result"]["source"]["interface"] = "other"
    elif change == "duplicate":
        repeated = copy.deepcopy(first)
        repeated["arguments"]["page_no"] = repeated["result"]["page"]["page_no"] = 2
        bundle["requests"].insert(1, repeated)
    else:
        first["arguments"]["detail_limit"] = 1
    with pytest.raises(ValueError):
        budget.import_bundle(bundle)


def test_cli_imports_program_saved_bundle_and_exports_without_network(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(full_bundle(), ensure_ascii=False), encoding="utf-8")
    state = tmp_path / "state.json"
    script = str(budget.__file__)
    imported = subprocess.run(
        [
            sys.executable,
            script,
            "import",
            "--input",
            str(source),
            "--state",
            str(state),
        ],
        capture_output=True,
        text=True,
    )
    assert imported.returncode == 0, imported.stderr
    assert json.loads(imported.stdout)["phase"] == "complete"
    exported = subprocess.run(
        [
            sys.executable,
            script,
            "report",
            "--state",
            str(state),
            "--output",
            str(tmp_path / "report"),
        ],
        capture_output=True,
        text=True,
    )
    assert exported.returncode == 0, exported.stderr
    assert sorted(p.name for p in (tmp_path / "report").iterdir()) == [
        "analysis.json",
        "chart.svg",
        "ledger.csv",
        "report.html",
        "report.md",
    ]
    again = subprocess.run(
        [
            sys.executable,
            script,
            "import",
            "--input",
            str(source),
            "--state",
            str(state),
        ],
        capture_output=True,
        text=True,
    )
    assert again.returncode != 0


def test_full_attachment_import_handles_433_subjects_and_uneven_flow_nodes(tmp_path):
    bundle = full_bundle()
    for entry in bundle["requests"]:
        result = entry["result"]
        if not result["full_records"]:
            continue
        full = result["full_records"][0]
        template = full["detail1"][0]
        full["detail1"] = [
            {**template, "source_detail_id": f"{index:05d}"} for index in range(433)
        ]
        if entry["tool"].endswith("executions"):
            full["detail2"] = [
                {"source_process_id": f"{index:05d}", "process_money": "0.0001"}
                for index in range(166)
            ]
            full["detail3"] = [{} for _ in range(156)]
        for page in result["detail_pages"]:
            page["remaining"] = len(full[page["node"]])
    state = budget.import_bundle(bundle)
    assert len(state["executions"][0]["detail2"]) == 166
    assert len(state["executions"][0]["detail3"]) == 156
    result = budget.analyze(state)
    assert len(result["rows"]) == result["counts"]["matched"] == 433
    assert (
        result["totals"] == "暂不计算"
        and result["coverage"]["snapshot_consistent"] is False
    )
    budget.export_report(result, tmp_path / "report")
    html = (tmp_path / "report" / "report.html").read_text(encoding="utf-8")
    assert html.split("<tbody>")[1].split("</tbody>")[0].count("<tr>") == 433
