"""Compare source rows by the documented main/detail key; do not aggregate levels."""

from collections import defaultdict


def comparison_section(sections):
    plan, execution = [section["result"] for section in sections]
    indexed = {"plan": defaultdict(list), "execution": defaultdict(list)}
    missing = []
    for side, result in (("plan", plan), ("execution", execution)):
        for record, business in zip(
            result["full_records"], result["full_presentation"]["records"], strict=True
        ):
            table = business["tables"][0]
            displays = {
                int(row[0]) - 1: dict(zip(table["columns"], row, strict=True))
                for row in table["rows"]
            }
            for index, row in enumerate(record["detail1"]):
                entry = (row, displays.get(index, {}))
                key = (
                    record["mainTable"].get("source_id"),
                    row.get("source_detail_id"),
                )
                if not all(isinstance(value, str) and value.strip() for value in key):
                    missing.append(
                        (
                            "缺少关联编号",
                            entry if side == "plan" else None,
                            entry if side == "execution" else None,
                        )
                    )
                else:
                    indexed[side][key].append(entry)
    pairs = list(missing)
    for key in sorted(indexed["plan"].keys() | indexed["execution"].keys()):
        plans, executions = (
            indexed["plan"].get(key, []),
            indexed["execution"].get(key, []),
        )
        if len(plans) > 1 or len(executions) > 1:
            pairs.extend(("关联编号重复，未关联", entry, None) for entry in plans)
            pairs.extend(("关联编号重复，未关联", None, entry) for entry in executions)
            continue
        p, e = plans[0] if plans else None, executions[0] if executions else None
        label = "仅有执行" if p is None else "仅有计划" if e is None else "已关联"
        if (
            p
            and e
            and (
                p[0].get("cur_id") not in {"CN", "CNY"}
                or e[0].get("cur_id") not in {"CN", "CNY"}
            )
        ):
            label = "币别待核对，不作金额比较"
        pairs.append((label, p, e))
    columns = [
        "序号",
        "关联情况",
        "科目代码",
        "科目名称",
        "计划上报金额",
        "执行侧上报金额",
        "内部执行",
        "内部执行-在途",
        "外部执行",
        "外部执行-在途",
        "剩余额度",
        "执行比例",
    ]
    rows = []
    for index, (label, p, e) in enumerate(pairs, 1):
        pd, ed = p[1] if p else {}, e[1] if e else {}
        rows.append(
            [
                str(index),
                label,
                pd.get("科目") or ed.get("科目代码", "—"),
                pd.get("科目名称") or ed.get("科目名称", "—"),
                pd.get("上报金额", "—"),
                ed.get("上报金额", "—"),
            ]
            + [ed.get(name, "—") for name in columns[6:]]
        )
    presentation = plan["full_presentation"]
    table = {
        "title": "科目计划执行对照",
        "description": "按同计划下的科目关联编号对照；内部、外部和在途分别展示，不累计科目层级。",
        "columns": columns,
        "rows": rows,
        "message": "逐科目对照原值，不计算单位汇总；缺少执行记录不等于零。",
    }
    return {
        "kind": "comparison",
        "result": {
            "full_records": [{"mainTable": {}, "detail1": [{} for _ in rows]}],
            "full_presentation": {
                "title": "科目计划执行对照",
                "message": "计划与执行逐科目对照，单位级指标暂不汇总。",
                "retrieved_at": f"计划：{presentation['retrieved_at']}；执行：{execution['full_presentation']['retrieved_at']}",
                "notes": ["两侧查询分别取数，OA 不保证跨查询为同一快照。"],
                "records": [
                    {
                        "fields": (
                            presentation["records"]
                            or execution["full_presentation"]["records"]
                        )[0]["fields"],
                        "tables": [table],
                    }
                ],
            },
        },
    }
