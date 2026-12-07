import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_make_launcher_reads_dotenv_and_executes_service(tmp_path):
    service = tmp_path / "services" / "financial_budget_mcp"
    service.mkdir(parents=True)
    shutil.copy(ROOT / "services/financial_budget_mcp/serve.sh", service / "serve.sh")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(ROOT / "scripts/dotenv_exports.py", scripts / "dotenv_exports.py")
    (tmp_path / ".env").write_text('FINANCIAL_BUDGET_CONFIG="file path.toml"\n', encoding="utf-8")
    python = service / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nprintf "%s\\n" "$FINANCIAL_BUDGET_CONFIG" "$1" "$2"\n', encoding="utf-8")
    python.chmod(0o755)
    result = subprocess.run(
        ["bash", str(service / "serve.sh")],
        cwd=tmp_path,
        env={**os.environ, "FINANCIAL_BUDGET_CONFIG": "inherited.toml"},
        text=True,
        capture_output=True,
        check=True,
    )
    lines = result.stdout.splitlines()
    assert "等待下方 Uvicorn running" in lines[0]
    assert "127.0.0.1:8766/health" in lines[1]
    assert lines[2:] == ["file path.toml", "-m", "financial_budget_mcp"]
