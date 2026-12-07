"""Verify that synthetic fault instructions never enter the model request."""

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def prepare_case(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "examples/deerflow-extension-budget"))
    return importlib.import_module("evaluation.cases").prepare_case


def item(case_id="BR-03", role="finance"):
    return {
        "input": {"fixture": case_id, "role": role, "question_and_scenario": "秘密故障：第二页超时"},
        "expected_output": {"required": "不能声称完整"},
        "metadata": {"case_id": case_id, "synthetic": True, "review": "draft"},
    }


def test_model_question_excludes_fixture_and_expectation(prepare_case):
    case = prepare_case(item())
    assert "示例单位" in case.question and "2025" in case.question
    assert "超时" not in case.question and "不能声称完整" not in case.question
    assert case.case_id == "BR-03" and case.expected == "不能声称完整"


def test_role_and_fixture_are_checked(prepare_case):
    assert prepare_case(item("BR-06", "unauthorized")).role == "unauthorized"
    with pytest.raises(ValueError):
        prepare_case(item("BR-06", "finance"))
    invalid = item()
    invalid["input"]["fixture"] = "BR-02"
    with pytest.raises(ValueError):
        prepare_case(invalid)
