"""Separate model-visible requests from the pinned synthetic experiment cases."""

from dataclasses import dataclass
from typing import Any, Mapping


_CASES = {f"BR-{number:02d}" for number in range(1, 9)}
_QUESTION = "请生成示例单位2025年度完整预算执行分析报告，预算计划起止日期为2025-01-01至2025-12-31。"


@dataclass(frozen=True)
class Case:
    case_id: str
    role: str
    question: str
    expected: str


def prepare_case(item: Mapping[str, Any]) -> Case:
    """Validate an item from budget-report-delivery-v1 and isolate its prompt.

    The dataset's scenario text contains hidden fixture behavior, so it must
    never be passed as model input. The runner uses case_id to select a fixture.
    """
    inputs = item["input"]
    metadata = item["metadata"]
    expected = item["expected_output"]
    case_id = metadata["case_id"]
    if case_id not in _CASES or inputs["fixture"] != case_id:
        raise ValueError("unsupported or mismatched budget evaluation case")
    role = "unauthorized" if case_id == "BR-06" else "finance"
    if (
        inputs["role"] != role
        or metadata["synthetic"] is not True
        or metadata["review"] != "draft"
    ):
        raise ValueError("invalid budget evaluation case metadata")
    if not isinstance(expected["required"], str) or not expected["required"]:
        raise ValueError("missing budget evaluation expectation")
    return Case(
        case_id=case_id, role=role, question=_QUESTION, expected=expected["required"]
    )
