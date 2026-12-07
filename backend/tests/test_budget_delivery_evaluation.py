"""Budget delivery needs all five files even if Gateway matches one."""

import importlib
from pathlib import Path

import pytest


@pytest.fixture
def evaluator(monkeypatch):
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "examples/deerflow-extension-budget"))
    return importlib.import_module("evaluation.delivery")


def test_all_five_files_are_required(evaluator):
    directory = "/mnt/user-data/outputs/report"
    paths = [f"{directory}/{name}" for name in sorted(evaluator.REPORT_FILES)]
    assert evaluator.assess_delivery(directory, paths, paths, scan_complete=True)["status"] == "complete"
    result = evaluator.assess_delivery(directory, paths[:-1], paths[:-1], scan_complete=True)
    assert result["status"] == "incomplete"
    assert len(result["missing_produced"]) == len(result["missing_matched"]) == 1
    result = evaluator.assess_delivery(directory, paths, paths[:1], scan_complete=True)
    assert result["status"] == "incomplete" and len(result["missing_matched"]) == 4


def test_missing_or_untrusted_scope_is_insufficient(evaluator):
    assess = evaluator.assess_delivery
    assert assess("/mnt/user-data/outputs/report", [], [], scan_complete=False)["status"] == "insufficient"
    assert assess("/mnt/user-data/outputs/../other", [], [], scan_complete=True)["status"] == "insufficient"
    assert assess("/tmp/report", [], [], scan_complete=True)["status"] == "insufficient"


def test_gateway_any_match_does_not_prove_complete_budget_delivery(evaluator):
    from deerflow.runtime.runs.worker import _delivery_content_with_outputs

    directory = "/mnt/user-data/outputs/report"
    paths = [f"{directory}/{name}" for name in sorted(evaluator.REPORT_FILES)]
    delivery = _delivery_content_with_outputs({"by_tool": {"present_files": paths[:1]}}, paths)
    assert delivery["satisfied"] is True
    result = evaluator.assess_delivery(directory, delivery["produced_paths"], delivery["matched_paths"], scan_complete=True)
    assert result["status"] == "incomplete"
