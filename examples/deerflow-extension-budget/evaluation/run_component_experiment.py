"""Run the synthetic collector smoke experiment; no model or OA access.

Requires the existing backend environment and root .env Langfuse credentials.
Each invocation writes a new run. On errors, inspect the run before retrying.
"""

from datetime import datetime
from pathlib import Path
import base64
import sys
import time
from uuid import uuid4
import httpx
import requests
from dotenv import dotenv_values
from langfuse import Langfuse
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter


def verify_run(client, dataset_name, run_name, expected_ids, *, sleep=time.sleep):
    """Wait briefly for asynchronous ingestion without repeating any writes."""
    for attempt in range(10):
        saved = client.get_dataset_run(dataset_name=dataset_name, run_name=run_name)
        ids = [item.dataset_item_id for item in saved.dataset_run_items]
        if len(ids) == len(expected_ids) and set(ids) == expected_ids:
            return saved
        if attempt < 9:
            sleep(2)
    raise RuntimeError("remote run did not converge; inspect before retrying")


def main():
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "examples/deerflow-extension-budget"))
    sys.path.insert(0, str(root / "services/financial_budget_mcp/src"))
    from evaluation.cases import prepare_case
    from evaluation.component import run_case

    v = dotenv_values(root / ".env")
    public, secret, host = (
        v["LANGFUSE_PUBLIC_KEY"],
        v["LANGFUSE_SECRET_KEY"],
        v["LANGFUSE_BASE_URL"].rstrip("/"),
    )
    session = requests.Session()
    session.trust_env = False
    headers = {
        "Authorization": "Basic "
        + base64.b64encode(f"{public}:{secret}".encode()).decode("ascii"),
        "x-langfuse-public-key": public,
    }
    exporter = OTLPSpanExporter(
        endpoint=host + "/api/public/otel/v1/traces",
        headers=headers,
        session=session,
        timeout=10,
    )
    c = Langfuse(
        public_key=public,
        secret_key=secret,
        host=host,
        httpx_client=httpx.Client(trust_env=False, timeout=15),
        span_exporter=exporter,
    )

    async def task(*, item, **kwargs):
        return await run_case(prepare_case(item.model_dump()))

    try:
        ds = c.get_dataset(
            "budget-report-delivery-v1",
            version=datetime.fromisoformat("2026-12-03T06:57:21.143883+00:00"),
        )
        if ds.project_id != "cmu2oh1lj000dlp0vhxmtm625" or sorted(
            i.metadata["case_id"] for i in ds.items
        ) != [f"BR-{i:02}" for i in range(1, 9)]:
            raise RuntimeError("unexpected dataset")
        run_name = "collector-component-" + uuid4().hex
        print("starting_run", run_name, flush=True)
        result = ds.run_experiment(
            name="budget-report-collector-synthetic",
            run_name=run_name,
            description="Synthetic component evidence only; no agent, Gateway authorization, model or delivery validation.",
            task=task,
            max_concurrency=1,
            metadata={
                "dataset_snapshot": "2026-12-03T06:57:21.143883+00:00",
                "scope": "synthetic collector component",
                "source": "working tree; not an immutable code baseline",
                "model": "none",
            },
        )
        c.flush()
        print("run_url", result.dataset_run_url, flush=True)
        verify_run(c, ds.name, run_name, {item.id for item in ds.items})
        print(
            "run_name",
            result.run_name,
            "url",
            result.dataset_run_url,
            "items",
            len(result.item_results),
            flush=True,
        )
        for r in result.item_results:
            print(
                r.item.metadata["case_id"],
                r.output.get("status") if isinstance(r.output, dict) else "unexpected",
                "trace",
                r.trace_id,
                flush=True,
            )
    except Exception as exc:
        print("run_failed", type(exc).__name__, flush=True)
        if (
            isinstance(exc, RuntimeError)
            and str(exc) == "remote run did not converge; inspect before retrying"
        ):
            print(str(exc), flush=True)
        raise SystemExit(1)
    finally:
        c.shutdown()


if __name__ == "__main__":
    main()
