#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$root"

if [[ ! -f .env ]]; then
    echo "Missing .env in project root; configure the budget MCP first." >&2
    exit 1
fi
if [[ ! -x services/financial_budget_mcp/.venv/bin/python ]]; then
    echo "Missing budget MCP virtual environment; set up its existing dependencies first." >&2
    exit 1
fi

# Match the root launcher: .env values take precedence over inherited values.
dotenv_exports="$(python3 scripts/dotenv_exports.py .env)" || exit 1
eval "$dotenv_exports"
: "${FINANCIAL_BUDGET_CONFIG:?Set FINANCIAL_BUDGET_CONFIG in .env}"
echo "正在启动预算 MCP；等待下方 Uvicorn running 提示确认监听成功。"
echo "默认健康检查：curl --noproxy '*' http://127.0.0.1:8766/health（自定义监听地址请以启动日志为准）；按 Ctrl+C 停止。"
export PYTHONPATH="$root/services/financial_budget_mcp/src${PYTHONPATH:+:$PYTHONPATH}"
exec services/financial_budget_mcp/.venv/bin/python -m financial_budget_mcp
