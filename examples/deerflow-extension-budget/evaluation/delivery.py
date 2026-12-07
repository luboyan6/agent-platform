"""Budget-specific delivery evidence, stricter than generic Gateway delivery."""

from pathlib import PurePosixPath

REPORT_FILES = frozenset(
    {"report.html", "report.md", "ledger.csv", "analysis.json", "chart.svg"}
)


def assess_delivery(report_directory, produced_paths, matched_paths, *, scan_complete):
    """Assess evidence already scoped to a single run; do not infer download success."""
    if (
        scan_complete is not True
        or not isinstance(produced_paths, list)
        or not isinstance(matched_paths, list)
    ):
        return {"status": "insufficient"}
    if any(not isinstance(path, str) for path in produced_paths + matched_paths):
        return {"status": "insufficient"}
    if not isinstance(report_directory, str):
        return {"status": "insufficient"}
    directory = PurePosixPath(report_directory)
    if (
        not report_directory.startswith("/mnt/user-data/outputs/")
        or ".." in directory.parts
        or str(directory) != report_directory.rstrip("/")
    ):
        return {"status": "insufficient"}
    required = {str(directory / name) for name in REPORT_FILES}
    missing_produced = sorted(required - set(produced_paths))
    missing_matched = sorted(required - set(matched_paths))
    return {
        "status": "complete"
        if not missing_produced and not missing_matched
        else "incomplete",
        "missing_produced": missing_produced,
        "missing_matched": missing_matched,
    }
