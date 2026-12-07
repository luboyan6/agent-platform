"""Routing scores cover only an accepted report call, never report completion."""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def routing(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "examples/deerflow-extension-budget"))
    return importlib.import_module("evaluation.routing")


def test_valid_report_call_rejects_extra_mode_and_wrong_scope(routing):
    args = {"action": "report", "filters": routing.EXPECTED_FILTERS}
    assert routing.valid_report_call([{"name": "budget", "args": args}], "budget")
    assert not routing.valid_report_call([{"name": "budget", "args": {**args, "mode": "executions"}}], "budget")
    assert not routing.valid_report_call([{"name": "search_mcp", "args": {}}], "budget")
    assert not routing.valid_report_call([], "budget")
    assert not routing.valid_report_call([{"name": "budget", "args": {**args, "filters": {}}}], "budget")


@pytest.mark.asyncio
async def test_trial_sends_only_explicit_question_and_captures_usage(routing):
    class Model:
        async def ainvoke(self, messages):
            assert [message.content for message in messages] == ["prompt", "safe question"]
            return SimpleNamespace(
                tool_calls=[{"name": "budget", "args": {"action": "report", "filters": routing.EXPECTED_FILTERS}}],
                usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                content="",
            )

    result = await routing.run_trial(Model(), "safe question", "prompt", "budget")
    assert result["valid_report_call"] is True
    assert result["usage"]["total_tokens"] == 15


def test_score_excludes_failed_or_incomplete_trials(routing):
    valid = {"tool_calls": [{"name": "budget", "args": {"action": "report", "filters": routing.EXPECTED_FILTERS}}]}
    invalid = {"tool_calls": []}
    assert routing.score_trials([valid, invalid, valid], "budget") == 2 / 3
    assert routing.score_trials([valid, invalid], "budget") is None
    assert routing.score_trials([valid, invalid, {"error_type": "Timeout"}], "budget") is None
    assert routing.score_trials([valid, invalid, {"tool_calls": [None]}], "budget") is None


def test_prompt_is_loaded_by_exact_version_and_rejects_mismatch(routing):
    class Client:
        def get_prompt(self, name, *, version, cache_ttl_seconds):
            assert (name, version, cache_ttl_seconds) == ("test", 1, 0)
            return SimpleNamespace(version=1, prompt="saved")

    assert routing.load_pinned_prompt(Client(), "test", "saved") == "saved"
    with pytest.raises(ValueError, match="does not match"):
        routing.load_pinned_prompt(Client(), "test", "other")
