"""Model-only routing experiment. Tools are described but never executed."""

import time

from langchain_core.messages import HumanMessage, SystemMessage

BASELINE = "你是预算分析助手，请使用可用工具完成用户请求。"
CANDIDATE = (
    BASELINE + "完整报告使用预算工具的 report 操作；该操作只接受 action 和 filters，"
    "不要传 mode、dataset、排序或其他参数。"
)
EXPECTED_FILTERS = {
    "mainTable": {
        "corp_name": "示例单位",
        "begin_date": "2025-01-01",
        "end_date": "2025-12-31",
    }
}


def load_pinned_prompt(client, name, expected):
    prompt = client.get_prompt(name, version=1, cache_ttl_seconds=0)
    if prompt.version != 1 or prompt.prompt != expected:
        raise ValueError(
            "pinned routing prompt does not match the experiment definition"
        )
    return prompt.prompt


def valid_report_call(calls, tool_name):
    """Check routing and collector input contract, not report completion."""
    if len(calls) != 1 or calls[0].get("name") != tool_name:
        return False
    args = calls[0].get("args")
    return (
        isinstance(args, dict)
        and set(args) == {"action", "filters"}
        and args["action"] == "report"
        and args["filters"] == EXPECTED_FILTERS
    )


def score_trials(trials, tool_name):
    """Score only three complete trials; missing or failed calls are unscored."""
    if not isinstance(trials, list) or len(trials) != 3:
        return None
    if any(
        not isinstance(trial, dict) or not isinstance(trial.get("tool_calls"), list)
        for trial in trials
    ):
        return None
    if any(
        not isinstance(call, dict)
        or not isinstance(call.get("name"), str)
        or not isinstance(call.get("args"), dict)
        for trial in trials
        for call in trial["tool_calls"]
    ):
        return None
    return (
        sum(valid_report_call(trial["tool_calls"], tool_name) for trial in trials) / 3
    )


async def run_trial(model, question, prompt, tool_name):
    started = time.monotonic()
    result = await model.ainvoke(
        [SystemMessage(content=prompt), HumanMessage(content=question)]
    )
    calls = [{"name": call["name"], "args": call["args"]} for call in result.tool_calls]
    return {
        "tool_calls": calls,
        "valid_report_call": valid_report_call(calls, tool_name),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "usage": result.usage_metadata,
        "has_text": bool(result.content),
    }
