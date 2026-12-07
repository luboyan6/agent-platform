"""Compare two synthetic BR-02 tool-selection prompts without executing tools.

Runs use the current local model profile and working tree; neither is an immutable
baseline. Every invocation creates two new Langfuse runs. Check printed run names
before retrying an interrupted or failed invocation.
"""

import base64
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import httpx
import requests
from dotenv import dotenv_values
from langfuse import Evaluation, Langfuse
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter


def main():
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "examples/deerflow-extension-budget"))
    from deerflow.config import get_app_config
    from deerflow.extensions.plugin_tools import plugin_tool_name
    from deerflow.extensions.registry import ExtensionRegistry
    from deerflow.models.factory import create_chat_model
    from evaluation.cases import prepare_case
    from evaluation.routing import (
        BASELINE,
        CANDIDATE,
        load_pinned_prompt,
        run_trial,
        score_trials,
    )
    from evaluation.run_component_experiment import verify_run
    import deerflow_extension_budget

    registry = ExtensionRegistry()
    with registry.attributed_to("budget-eval"):
        deerflow_extension_budget.install(registry, {"enabled": True})
    ((_, plugin),) = registry.build().plugins
    declaration = plugin.tools[0]
    tool_name = plugin_tool_name(plugin.namespace, declaration.name)
    budget = {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": declaration.description,
            "parameters": declaration.input_schema,
        },
    }
    search = {
        "type": "function",
        "function": {
            "name": "search_mcp",
            "description": "搜索已配置的 MCP 工具目录",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }
    config = get_app_config()
    profile = config.models[0]
    values = profile.model_dump(exclude_none=True)
    parameters = {
        key: values[key]
        for key in ("model", "model_name", "temperature", "max_tokens", "top_p")
        if key in values
    }
    v = dotenv_values(root / ".env")
    public, secret, host = (
        v["LANGFUSE_PUBLIC_KEY"],
        v["LANGFUSE_SECRET_KEY"],
        v["LANGFUSE_BASE_URL"].rstrip("/"),
    )
    session = requests.Session()
    session.trust_env = False
    auth = base64.b64encode(f"{public}:{secret}".encode()).decode("ascii")
    exporter = OTLPSpanExporter(
        endpoint=host + "/api/public/otel/v1/traces",
        headers={"Authorization": "Basic " + auth, "x-langfuse-public-key": public},
        session=session,
        timeout=10,
    )
    client = Langfuse(
        public_key=public,
        secret_key=secret,
        host=host,
        httpx_client=httpx.Client(trust_env=False, timeout=15),
        span_exporter=exporter,
    )
    try:
        dataset = client.get_dataset(
            "budget-report-delivery-v1",
            version=datetime.fromisoformat("2026-12-03T06:57:21.143883+00:00"),
        )
        if dataset.project_id != "cmu2oh1lj000dlp0vhxmtm625":
            raise RuntimeError("unexpected project")
        selected = [
            item for item in dataset.items if item.metadata.get("case_id") == "BR-02"
        ]
        if len(selected) != 1:
            raise RuntimeError("unexpected BR-02 count")
        dataset.items = selected

        def evaluate(*, output, **kwargs):
            score = (
                score_trials(output.get("trials"), tool_name)
                if isinstance(output, dict)
                else None
            )
            if score is None:
                return []
            return Evaluation(
                name="budget-report-valid-tool-call-rate",
                value=score,
                comment="BR-02 synthetic model-only tool selection; 3 trials; not report completion.",
            )

        for variant, prompt_name, expected_prompt in (
            ("baseline", "budget-routing-eval-baseline-v1", BASELINE),
            ("candidate", "budget-routing-eval-candidate-v1", CANDIDATE),
        ):
            prompt = load_pinned_prompt(client, prompt_name, expected_prompt)

            async def task(*, item, **kwargs):
                case = prepare_case(item.model_dump())
                trials = []
                with httpx.Client(trust_env=False) as sync_client:
                    async with httpx.AsyncClient(trust_env=False) as async_client:
                        model = create_chat_model(
                            name=profile.name,
                            attach_tracing=False,
                            model_overrides={
                                "max_retries": 0,
                                "timeout": 20,
                                "http_client": sync_client,
                                "http_async_client": async_client,
                            },
                        ).bind_tools([budget, search])
                        for _ in range(3):
                            try:
                                trials.append(
                                    await run_trial(
                                        model, case.question, prompt, tool_name
                                    )
                                )
                            except Exception as exc:
                                trials.append(
                                    {
                                        "error_type": type(exc).__name__,
                                        "http_status": getattr(
                                            exc, "status_code", None
                                        ),
                                    }
                                )
                return {
                    "case_id": case.case_id,
                    "variant": variant,
                    "scope": "model tool selection only; no tool execution or report",
                    "trials": trials,
                }

            run_name = f"routing-{variant}-" + uuid4().hex
            print("starting_run", run_name, flush=True)
            result = dataset.run_experiment(
                name="budget-routing-selection",
                run_name=run_name,
                description="Synthetic BR-02: model chooses among budget and synthetic MCP search; no tool execution.",
                task=task,
                evaluators=[evaluate],
                max_concurrency=1,
                metadata={
                    "dataset_snapshot": "2026-12-03T06:57:21.143883+00:00",
                    "case": "BR-02",
                    "scope": "isolated model tool selection",
                    "prompt_variant": variant,
                    "prompt_name": prompt_name,
                    "prompt_version": 1,
                    "system_prompt": prompt,
                    "model_profile": profile.name,
                    "model_parameters": parameters,
                    "source": "working tree; not an immutable code baseline",
                    "model_timeout_seconds": 20,
                    "model_retries": 0,
                },
            )
            client.flush()
            print("run_url", result.dataset_run_url, flush=True)
            for entry in result.item_results:
                print("result", variant, entry.output, flush=True)
            verify_run(client, dataset.name, run_name, {selected[0].id})
    finally:
        client.shutdown()


if __name__ == "__main__":
    main()
