"""Collect visible MCP slices, join business keys and export a local budget report.

No network or credential access. MCP calls remain in the authorized agent tool chain.
"""

from __future__ import annotations

import argparse
import copy
import csv
import html
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from typing import Any

AMOUNTS = {
    "b_money",
    "budget_money_year",
    "proj_budget_total",
    "b_money_total",
    "bsuper_money",
    "btemp_money",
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
FIELDS = {
    "b_money": "上报金额",
    "process_money_inner": "内部执行",
    "process_money_inner_temp": "内部执行-在途",
    "process_money_out": "外部执行",
    "process_money_out_temp": "外部执行-在途",
    "remaining_quata": "剩余额度",
    "execution_ratio": "执行比例（OA原值）",
}
State = dict[str, Any]
# Confirmed by the user for this budget integration on 2026-11-30.
CURRENCY_ALIASES = {"CN": "CNY"}
CURRENCY_BASIS = (
    "用户确认：当前预算币别为人民币，CN与CNY统一按人民币（CNY）处理；保留原始代码。"
)
STATUS_LABELS = {
    "matched": "已关联",
    "plan_only": "仅有计划",
    "execution_only": "仅有执行",
    "duplicate_key": "关联编号重复",
    "missing_key": "缺少关联编号",
    "currency_mismatch": "币别冲突",
    "currency_unverified": "币别待核对",
}


def currency_code(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    return CURRENCY_ALIASES.get(value, value)


def classify_pair(plan: dict | None, execution: dict | None) -> tuple[str, str | None]:
    if plan is None:
        return "execution_only", currency_code(execution.get("cur_id"))
    if execution is None:
        return "plan_only", currency_code(plan.get("cur_id"))
    plan_currency = currency_code(plan.get("cur_id"))
    execution_currency = currency_code(execution.get("cur_id"))
    if plan_currency is None or execution_currency is None:
        return "currency_unverified", None
    if plan_currency != execution_currency:
        return "currency_mismatch", None
    return "matched", plan_currency


def exact_values(value: Any, field: str = "") -> None:
    """Validate exact types at the MCP/file boundary; retain absent/null/empty/zero."""
    if isinstance(value, (float, Decimal)):
        raise ValueError(
            "binary floats/numeric decimals are forbidden; preserve MCP decimal strings"
        )
    if field in AMOUNTS and value not in (None, ""):
        if not isinstance(value, str) or not re.fullmatch(
            r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value
        ):
            raise ValueError("amount must be an exact decimal string")
        if not Decimal(value).is_finite():
            raise ValueError("non-finite amount")
    if (
        field in {"source_id", "source_detail_id", "budget_id", "cur_id"}
        and value is not None
        and not isinstance(value, str)
    ):
        raise ValueError("IDs must remain strings")
    if isinstance(value, dict):
        for key, item in value.items():
            exact_values(item, key)
    elif isinstance(value, list):
        for item in value:
            exact_values(item)


def load_json(path: Path) -> Any:
    value = json.loads(
        path.read_text(encoding="utf-8-sig"),
        parse_float=Decimal,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite JSON")),
    )
    exact_values(value)
    return value


def save_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    temp.replace(path)


def initialize(filters: dict) -> State:
    if set(filters) != {"mainTable"} or not isinstance(filters["mainTable"], dict):
        raise ValueError("filters require mainTable")
    main = filters["mainTable"]
    if set(main) - {"source_id", "corp_name", "begin_date", "end_date"}:
        raise ValueError("unsupported filter")
    for key in ("begin_date", "end_date"):
        if (
            not isinstance(main.get(key), str)
            or date.fromisoformat(main[key]).isoformat() != main[key]
        ):
            raise ValueError("explicit plan begin_date/end_date required")
    if main["begin_date"] > main["end_date"]:
        raise ValueError("inverted plan period")
    if any(
        not isinstance(value, str) or not value.strip() or len(value) > 200
        for value in main.values()
    ):
        raise ValueError("invalid filter text")
    return {
        "version": 1,
        "filters": copy.deepcopy(filters),
        "phase": "plans",
        "page_no": 1,
        "execution_index": 0,
        "pending": None,
        "plans": [],
        "executions": [],
        "provenance": [],
        "started_at": datetime.now(UTC).isoformat(),
        "calls": 0,
        "detail_limit": 200,
    }


def next_request(state: State) -> dict | None:
    if state["phase"] == "complete":
        return None
    if state["phase"] not in {"plans", "executions"}:
        raise ValueError("invalid collection phase")
    filters = state["filters"]
    if state["phase"] == "executions":
        main = state["plans"][state["execution_index"]]["mainTable"]
        filters = {
            "mainTable": {
                key: main[key] for key in ("source_id", "begin_date", "end_date")
            }
        }
        if main.get("corp_name"):
            filters["mainTable"]["corp_name"] = main["corp_name"]
    offset = 0
    if state["pending"]:
        offset = min(
            len(state["pending"]["record"][node])
            for node, total in state["pending"]["totals"].items()
            if len(state["pending"]["record"][node]) < total
        )
    return {
        "tool": "financial_budget_search_budget_" + state["phase"],
        "arguments": {
            "filters": copy.deepcopy(filters),
            "page_no": state["page_no"],
            "page_size": 1,
            "detail_offset": offset,
            # Version-1 states saved before adaptive slicing used a fixed 200.
            "detail_limit": state.get("detail_limit", 200),
        },
    }


def accept_response(state: State, payload: dict) -> None:
    """Accept exactly the pending call; CLI persists only after successful validation."""
    exact_values(payload)
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(key), expected)
        for key, expected in (
            ("records", list),
            ("page", dict),
            ("source", dict),
            ("applied_filters", dict),
            ("detail_pages", list),
            ("warnings", list),
        )
    ):
        raise ValueError("invalid MCP result structure")
    request = next_request(state)
    if request is None:
        raise ValueError("collection already complete")
    args = request["arguments"]
    phase = state["phase"]
    if state["calls"] >= 4000 or state["page_no"] > 200:
        raise ValueError("collection limit reached; narrow filters")
    if payload.get("scan") is not None:
        raise ValueError("use ordinary pages, not running scan slices")
    if payload["applied_filters"] != args["filters"]:
        raise ValueError("applied filters changed")
    source = payload["source"]
    if (
        source["interface"] != ("zjysjh" if phase == "plans" else "zjyszxmx")
        or not source["retrieved_at"]
    ):
        raise ValueError("incorrect source")
    page = payload["page"]
    rows = payload["records"]
    if (
        page["page_no"] != args["page_no"]
        or page["page_size"] != 1
        or page["returned_count"] != len(rows)
        or len(rows) > 1
    ):
        raise ValueError("incorrect page")
    if not rows:
        if state["pending"]:
            raise ValueError("record disappeared during detail continuation")
        if phase == "plans" and not state["plans"]:
            raise ValueError(
                "empty first plan page; confirm applied dates/filters before restarting"
            )
        if phase == "plans":
            state["phase"] = "executions"
        else:
            state["execution_index"] += 1
            if state["execution_index"] == len(state["plans"]):
                state["phase"] = "complete"
        state["page_no"] = 1
    else:
        record = rows[0]
        if not isinstance(record, dict) or not isinstance(
            record.get("mainTable"), dict
        ):
            raise ValueError("invalid record structure")
        main = record["mainTable"]
        if not isinstance(main.get("source_id"), str) or not main["source_id"].strip():
            raise ValueError("missing main source_id")
        for key, expected in args["filters"]["mainTable"].items():
            if main.get(key) != expected:
                raise ValueError("record does not match query filters")
        nodes = (
            {"detail1", "detail2"}
            if phase == "plans"
            else {"detail1", "detail2", "detail3"}
        )
        if set(record) != {"mainTable"} | nodes or any(
            not isinstance(record[node], list) for node in nodes
        ):
            raise ValueError("incorrect detail nodes")
        pages = payload["detail_pages"]
        if any(not isinstance(p, dict) for p in pages) or any(
            not isinstance(detail, dict) for node in nodes for detail in record[node]
        ):
            raise ValueError("invalid detail structure")
        if len(pages) != len(nodes) or {p["node"] for p in pages} != nodes:
            raise ValueError("missing/duplicate detail pagination")
        totals = {}
        deferred = False
        for p in pages:
            returned, remaining, offset = p["returned"], p["remaining"], p["offset"]
            if any(type(v) is not int or v < 0 for v in (returned, remaining, offset)):
                raise ValueError("invalid detail counts")
            if (
                p["record_index"] != 0
                or offset != args["detail_offset"]
                or returned != len(record[p["node"]])
            ):
                raise ValueError("incorrect detail offset/count")
            if remaining:
                if not returned:
                    if p["next_offset"] is not None or args["detail_limit"] == 1:
                        raise ValueError(
                            "detail cannot progress; contact administrator"
                        )
                    deferred = True
                elif p["next_offset"] != offset + returned:
                    raise ValueError("detail cannot progress; incorrect next offset")
            if not remaining and p["next_offset"] is not None:
                raise ValueError("invalid terminal detail offset")
            totals[p["node"]] = offset + returned + remaining
        pending = state["pending"]
        if pending is None:
            if any(
                r["mainTable"]["source_id"] == main["source_id"] for r in state[phase]
            ):
                raise ValueError("duplicate main source_id; collection unstable")
            pending = {"record": copy.deepcopy(record), "totals": totals}
        else:
            if main != pending["record"]["mainTable"]:
                raise ValueError("main record changed during continuation")
            for node in nodes:
                previous = pending["record"][node]
                offset = args["detail_offset"]
                expected_total = pending["totals"][node]
                # An exhausted node reports zero beyond its end, not offset rows.
                if totals[node] != expected_total and not (
                    offset >= expected_total
                    and not record[node]
                    and totals[node] == offset
                ):
                    raise ValueError("detail count changed during continuation")
                overlap = min(max(0, len(previous) - offset), len(record[node]))
                if previous[offset : offset + overlap] != record[node][:overlap]:
                    raise ValueError("detail rows changed during continuation")
                previous.extend(copy.deepcopy(record[node][overlap:]))
        if all(len(pending["record"][n]) == t for n, t in pending["totals"].items()):
            state[phase].append(pending["record"])
            state["pending"] = None
            state["page_no"] += 1
        else:
            state["pending"] = pending
        if deferred:
            # The MCP text budget can hide a whole node. Retain visible rows and
            # revisit the earliest unfinished offset with strictly smaller slices.
            positive = [p["returned"] for p in pages if p["returned"]]
            state["detail_limit"] = max(
                1,
                min(
                    args["detail_limit"] // 2,
                    min(positive, default=args["detail_limit"] // 2),
                ),
            )
    state["calls"] += 1
    state["provenance"].append(
        {
            "source": source,
            "filters": payload["applied_filters"],
            "page_no": args["page_no"],
            "detail_offset": args["detail_offset"],
            "warnings": payload["warnings"],
        }
    )


def import_bundle(bundle: dict) -> State:
    """Validate complete native attachments, without pretending they are visible slices."""
    exact_values(bundle)
    if (
        not isinstance(bundle, dict)
        or set(bundle) != {"version", "filters", "requests"}
        or type(bundle["version"]) is not int
        or bundle["version"] != 1
    ):
        raise ValueError("invalid report source bundle")
    state = initialize(bundle["filters"])
    requests = bundle["requests"]
    if not isinstance(requests, list) or not 1 <= len(requests) <= 200:
        raise ValueError("report source call limit exceeded")
    for entry in requests:
        request = next_request(state)
        if (
            request is None
            or not isinstance(entry, dict)
            or set(entry) != {"tool", "arguments", "result"}
        ):
            raise ValueError("unexpected report source request")
        expected = copy.deepcopy(request["arguments"])
        expected["detail_limit"] = 0
        if (
            entry["tool"] != request["tool"]
            or entry["arguments"] != expected
            or any(
                type(entry["arguments"].get(key)) is not int
                for key in ("page_no", "page_size", "detail_offset", "detail_limit")
            )
        ):
            raise ValueError("report source arguments changed")
        payload = entry["result"]
        if not isinstance(payload, dict) or any(
            not isinstance(payload.get(key), kind)
            for key, kind in (
                ("records", list),
                ("full_records", list),
                ("page", dict),
                ("source", dict),
                ("applied_filters", dict),
                ("detail_pages", list),
                ("warnings", list),
            )
        ):
            raise ValueError("invalid full MCP result structure")
        phase = state["phase"]
        source = payload["source"]
        if (
            source.get("interface") != ("zjysjh" if phase == "plans" else "zjyszxmx")
            or not isinstance(source.get("retrieved_at"), str)
            or not source["retrieved_at"]
        ):
            raise ValueError("incorrect source")
        page, records = payload["page"], payload["full_records"]
        if (
            any(
                type(page.get(key)) is not int
                for key in ("page_no", "page_size", "returned_count")
            )
            or payload["applied_filters"] != expected["filters"]
            or page.get("page_no") != expected["page_no"]
            or page.get("page_size") != 1
            or page.get("returned_count") != len(records)
            or len(records) > 1
            or len(payload["records"]) != len(records)
        ):
            raise ValueError("full MCP page or filters changed")
        if not records:
            if payload["detail_pages"]:
                raise ValueError("empty page has detail metadata")
            accept_response(state, payload)
            continue
        record, visible = records[0], payload["records"][0]
        nodes = (
            {"detail1", "detail2"}
            if phase == "plans"
            else {"detail1", "detail2", "detail3"}
        )
        if (
            not isinstance(record, dict)
            or set(record) != nodes | {"mainTable"}
            or not isinstance(visible, dict)
            or set(visible) != set(record)
        ):
            raise ValueError("incorrect full detail nodes")
        main = record["mainTable"]
        if (
            not isinstance(main, dict)
            or visible["mainTable"] != main
            or not isinstance(main.get("source_id"), str)
            or not main["source_id"].strip()
        ):
            raise ValueError("missing or inconsistent full main table")
        if any(
            main.get(key) != value
            for key, value in expected["filters"]["mainTable"].items()
        ):
            raise ValueError("full record does not match filters")
        if any(
            prior["mainTable"]["source_id"] == main["source_id"]
            for prior in state[phase]
        ):
            raise ValueError("duplicate main source_id; collection unstable")
        pages = payload["detail_pages"]
        if (
            len(pages) != len(nodes)
            or any(not isinstance(p, dict) for p in pages)
            or {p.get("node") for p in pages} != nodes
        ):
            raise ValueError("incorrect full detail pagination")
        for p in pages:
            node = p["node"]
            rows, projected = record[node], visible[node]
            if (
                not isinstance(rows, list)
                or any(not isinstance(row, dict) for row in rows)
                or projected != []
            ):
                raise ValueError("full source requires main-only visible records")
            if any(
                type(p.get(key)) is not int
                for key in ("record_index", "offset", "returned", "remaining")
            ) or (
                p["record_index"],
                p["offset"],
                p["returned"],
                p["remaining"],
                p.get("next_offset"),
            ) != (0, 0, 0, len(rows), None):
                raise ValueError("full attachment count mismatch")
        state[phase].append(copy.deepcopy(record))
        state["page_no"] += 1
        state["calls"] += 1
        state["provenance"].append(
            {
                "source": copy.deepcopy(source),
                "filters": copy.deepcopy(payload["applied_filters"]),
                "page_no": page["page_no"],
                "detail_offset": 0,
                "warnings": copy.deepcopy(payload["warnings"]),
            }
        )
    if state["phase"] != "complete" or state["pending"] is not None:
        raise ValueError("collection unfinished; both terminal empty pages required")
    return state


def analyze(state: State) -> dict:
    exact_values(state)
    if state["phase"] != "complete" or state["pending"] is not None:
        raise ValueError("collection unfinished; cannot publish complete report")
    indexed = {}
    missing = []
    for side in ("plans", "executions"):
        index = defaultdict(list)
        for record in state[side]:
            for detail in record["detail1"]:
                key = (record["mainTable"]["source_id"], detail.get("source_detail_id"))
                entry = {"main": record["mainTable"], "detail": detail}
                if not key[1] or not key[1].strip():
                    missing.append({"status": "missing_key", "side": side, **entry})
                else:
                    index[key].append(entry)
        indexed[side] = index
    rows = []
    for key in sorted(indexed["plans"].keys() | indexed["executions"].keys()):
        plans, executions = (
            indexed["plans"].get(key, []),
            indexed["executions"].get(key, []),
        )
        if len(plans) > 1 or len(executions) > 1:
            missing.extend(
                {"status": "duplicate_key", "side": side, **entry}
                for side, entries in (("plans", plans), ("executions", executions))
                for entry in entries
            )
            continue
        p, e = plans[0] if plans else None, executions[0] if executions else None
        if p and e:
            for field in ("corp_name", "begin_date", "end_date"):
                if p["main"].get(field) != e["main"].get(field):
                    raise ValueError("associated main context mismatch")
        status, currency = classify_pair(
            p["detail"] if p else None, e["detail"] if e else None
        )
        rows.append(
            {
                "source_id": key[0],
                "source_detail_id": key[1],
                "status": status,
                "currency": currency,
                "main": (p or e)["main"],
                "plan": p["detail"] if p else None,
                "execution": e["detail"] if e else None,
            }
        )
    counts = Counter(
        dict.fromkeys(
            (
                "matched",
                "plan_only",
                "execution_only",
                "duplicate_key",
                "missing_key",
                "currency_mismatch",
                "currency_unverified",
            ),
            0,
        )
    )
    counts.update(row["status"] for row in rows + missing)
    return {
        "rows": rows,
        "issues": missing
        + [
            row
            for row in rows
            if row["status"] in {"currency_mismatch", "currency_unverified"}
        ],
        "counts": dict(counts),
        "totals": "暂不计算",
        "currency_basis": CURRENCY_BASIS,
        "coverage": {
            "complete_pages": True,
            "snapshot_consistent": False,
            "plan_records": len(state["plans"]),
            "execution_records": len(state["executions"]),
            "filters": state["filters"],
            "started_at": state["started_at"],
            "provenance": state["provenance"],
        },
    }


def display(value: Any) -> str:
    if value is None:
        return "未提供"
    if value == "":
        return "空字符串"
    return str(value)


def business_value(value: Any, *, amount: bool = False, currency: bool = False) -> str:
    if value is None:
        return "—"
    if value == "":
        return "未提供"
    if currency:
        return "人民币（CNY）" if currency_code(value) == "CNY" else "币别待核对"
    if amount:
        number = Decimal(value)
        with localcontext() as context:
            context.prec = max(
                28, len(number.as_tuple().digits) + abs(number.as_tuple().exponent) + 3
            )
            return f"{number.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"
    return str(value)


def beijing_time(value: str) -> str:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("source timestamp must include a timezone")
    return timestamp.astimezone(timezone(timedelta(hours=8))).strftime(
        "%Y-%m-%d %H:%M:%S 北京时间"
    )


def chart_svg(result: dict) -> str:
    """Separate panels per currency; compare individual source rows, never sum levels."""
    points = []
    for row in result["rows"]:
        e = row["execution"]
        if (
            e
            and currency_code(e.get("cur_id"))
            and e.get("remaining_quata") not in (None, "")
        ):
            points.append((row, Decimal(e["remaining_quata"])))
    points.sort(key=lambda p: (currency_code(p[0]["execution"]["cur_id"]), -abs(p[1])))
    points = points[:20]
    scales = {}
    for row, value in points:
        currency = currency_code(row["execution"]["cur_id"])
        scales[currency] = max(scales.get(currency, Decimal(0)), abs(value))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{110 + 46 * len(points)}" role="img" aria-label="逐条科目剩余额度">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<text x="20" y="28" font-size="18">执行侧逐条科目剩余额度（OA原值；最多20条；各币别独立刻度）</text>',
    ]
    if not points:
        parts.append(
            '<text x="20" y="70">没有币别明确且金额非空的科目；暂不绘制金额对比。</text>'
        )
    for i, (row, amount) in enumerate(points):
        e = row["execution"]
        currency = currency_code(e["cur_id"])
        width = abs(amount) / (scales[currency] or Decimal(1)) * 230
        y = 65 + i * 46
        x = Decimal(600) - width if amount < 0 else Decimal(600)
        currency_display = business_value(currency, currency=True)
        label = (
            f"{i + 1}. {e.get('item_name') or '未提供科目名称'} [{currency_display}]"
        )
        parts.extend(
            [
                f'<text x="20" y="{y}" font-size="12">{html.escape(label[:80])}</text>',
                f'<rect x="{x:.2f}" y="{y - 14}" width="{width:.2f}" height="19" fill="{"#b45309" if amount < 0 else "#0f766e"}"/>',
                f'<text x="850" y="{y}" font-size="12">{html.escape(business_value(e["remaining_quata"], amount=True))}</text>',
            ]
        )
    return "".join(parts) + "</svg>"


def export_report(result: dict, output: Path) -> None:
    # Refuse to merge a new report with stale artifacts from an earlier collection.
    if output.exists() and any(output.iterdir()):
        raise ValueError("report output must be a new or empty directory")
    output.mkdir(parents=True, exist_ok=True)
    save_json(output / "analysis.json", result)
    svg = chart_svg(result)
    (output / "chart.svg").write_text(svg, encoding="utf-8")
    columns = [
        "source_id",
        "source_detail_id",
        "status",
        "corp_name",
        "begin_date",
        "end_date",
        "item_name",
        "project_name",
        "plan.cur_id",
        "execution.cur_id",
        "currency",
        "plan.b_money",
    ] + ["execution." + field for field in FIELDS]
    table = []
    for row in result["rows"]:
        p, e, main = row["plan"] or {}, row["execution"] or {}, row["main"]
        table.append(
            [
                row["source_id"],
                row["source_detail_id"],
                row["status"],
                main.get("corp_name"),
                main.get("begin_date"),
                main.get("end_date"),
                p.get("item_name") or e.get("item_name"),
                p.get("project_name"),
                p.get("cur_id"),
                e.get("cur_id"),
                "人民币（CNY）" if row["currency"] == "CNY" else row["currency"],
                p.get("b_money"),
            ]
            + [e.get(field) for field in FIELDS]
        )
    with (output / "ledger.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for row in table:
            # Spreadsheet formula injection protection; JSON retains original bytes/types.
            writer.writerow(
                [
                    "'" + display(v)
                    if display(v).lstrip().startswith(("=", "+", "-", "@"))
                    else display(v)
                    for v in row
                ]
            )

    def esc(value: Any) -> str:
        return html.escape(business_value(value))

    coverage = result["coverage"]
    counts = "；".join(
        f"{STATUS_LABELS[status]} {count} 条"
        for status, count in result["counts"].items()
    )
    summary = f"已读取预算计划 {coverage['plan_records']} 条、预算执行 {coverage['execution_records']} 条。{counts}。"
    filters = coverage["filters"]["mainTable"]
    times = [entry["source"]["retrieved_at"] for entry in coverage["provenance"]]
    metadata = (
        f"单位：{business_value(filters.get('corp_name'))}；计划期间：{filters['begin_date']} 至 {filters['end_date']}。\n"
        f"数据来源：OA 资金预算；开始采集：{beijing_time(coverage['started_at'])}。\n"
        + (
            f"首次取数：{beijing_time(times[0])}；最后取数：{beijing_time(times[-1])}。\n"
            if times
            else ""
        )
        + "完整性：本次分页已读至空页；无一致快照保证，采集期间变化可能造成遗漏。\n"
        + "单位总额及总体执行率：暂不计算（加总口径未核实）。剩余额度及比例沿用 OA；零值不代表没有执行。\n"
        + "执行金额不等于实际付款；— 表示未返回值，未提供表示空文本。金额显示两位小数，核对以精确原值文件为准。\n"
        + result["currency_basis"]
        + "币别冲突或缺失的行不作跨表金额比较；图表使用执行侧数据，不加总科目层级。"
    )
    business_columns = [
        "序号",
        "关联情况",
        "单位名称",
        "计划开始日期",
        "计划结束日期",
        "科目名称",
        "项目名称",
        "计划币别",
        "执行币别",
        "统一币别",
        "计划上报金额",
    ] + [
        "执行侧上报金额" if field == "b_money" else label
        for field, label in FIELDS.items()
    ]
    business_rows = []
    for i, row in enumerate(table):
        business_rows.append(
            [str(i + 1), STATUS_LABELS[row[2]]]
            + [business_value(value) for value in row[3:8]]
            + [business_value(value, currency=True) for value in row[8:10]]
            + [
                business_value(result["rows"][i]["currency"], currency=True),
                business_value(row[11], amount=True),
            ]
            + [
                business_value(value, amount=field in AMOUNTS)
                for field, value in zip(FIELDS, row[12:], strict=True)
            ]
        )
    header = "".join(f"<th>{esc(c)}</th>" for c in business_columns)
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="{"amount" if i >= 10 else "text"}">{esc(v)}</td>'
            for i, v in enumerate(row)
        )
        + "</tr>"
        for row in business_rows
    )
    issue_counts = Counter(issue["status"] for issue in result["issues"])
    issues = (
        "；".join(
            f"{STATUS_LABELS[status]} {count} 条"
            for status, count in issue_counts.items()
        )
        or "未发现关联异常。"
    )
    document = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        "<title>预算执行汇总</title><style>body{font:15px system-ui;margin:32px;color:#17342f}table{border-collapse:collapse}"
        "td,th{border:1px solid #ccc;padding:7px;white-space:nowrap}th{position:sticky;top:0;background:#edf5f2}"
        ".amount{text-align:right;font-variant-numeric:tabular-nums}pre{white-space:pre-wrap}"
        ".table{overflow:auto;max-height:70vh}svg{max-width:100%;height:auto}</style>"
        f'<h1>预算执行汇总</h1><p>{esc(summary)}</p>{svg}<div class="table"><table>'
        f"<thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>"
        f"<h2>异常记录</h2><p>{esc(issues)}</p>"
        f"<h2>数据说明</h2><pre>{esc(metadata)}</pre></html>"
    )
    (output / "report.html").write_text(document, encoding="utf-8")
    (output / "report.md").write_text(
        "# 预算执行汇总\n\n"
        + summary
        + "\n\n![科目对比](chart.svg)\n\n"
        + "完整台账：[下载 CSV](ledger.csv)；精确原值与异常：[下载 JSON](analysis.json)。\n\n数据说明：\n\n"
        + metadata
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("init", "next", "accept", "import", "report")
    )
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument(
        "--input",
        type=Path,
        help="filters JSON for init; unmodified visible MCP JSON for accept; program-saved source bundle for import",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.action in {"init", "accept", "import"} and args.input is None:
            raise ValueError("--input required")
        if args.action in {"init", "import"}:
            if args.state.exists():
                raise ValueError("state already exists; use a new collection path")
            state = (
                import_bundle(load_json(args.input))
                if args.action == "import"
                else initialize(load_json(args.input))
            )
            save_json(args.state, state)
        else:
            state = load_json(args.state)
            if args.action == "accept":
                accept_response(state, load_json(args.input))
                save_json(args.state, state)
            elif args.action == "report":
                if args.output is None:
                    raise ValueError("--output required")
                export_report(analyze(state), args.output)
                print(str(args.output / "report.html"))
                return 0
        print(
            json.dumps(
                {
                    "next": next_request(state),
                    "calls": state["calls"],
                    "phase": state["phase"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        # Do not print source values or financial data on an error path.
        message = (
            str(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError)
            else type(exc).__name__
        )
        print(f"Error: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
