# Tracing (`deerflow/tracing/`)

Wires LangSmith, Langfuse and Monocle. The providers are enabled by environment
variables; the variable names and the Langfuse field mapping are in
`tracing/` and `config/`. The request correlation ID is covered in the
[harness guide](../AGENTS.md).

## Verify

```bash
cd backend
python -m pytest tests -q -k "tracing or langfuse or monocle"
```

## LangSmith and Langfuse

- **Callbacks attach at the graph invocation root, not at the model.** One run
  then produces one trace. SDK v5 establishes attribute propagation at the root
  chain start, covering the root and child observations (including generations).
- **SDK v5 requires self-hosted Langfuse >=4.59.0** (or Cloud), Python >=3.11
  and langchain-core >=1. Initialize with `base_url`, using `LANGFUSE_BASE_URL`.
  Keep root input/output on observations; do not add legacy trace I/O setters.
  SDK default filtering exports Langfuse/LLM spans, not all infrastructure spans.
  `tests/test_langfuse_sdk_contract.py` checks the installed SDK offline through
  synchronous, asynchronous and streamed LangGraph invocations.
- **Three places merge the trace metadata before they invoke a graph**: the run
  worker, `DeerFlowClient.stream` and the subagent executor. A new entry point
  that invokes a graph does the same, after model selection.
- **A subagent trace carries the parent `thread_id` as its session**, so it groups
  with the parent thread.
- **`build_langfuse_trace_metadata()` returns `{}` when Langfuse is off.** A
  LangSmith-only deployment is unaffected.

## Monocle

- **Monocle is not a callback.** Its setup installs a process-global OpenTelemetry
  `TracerProvider` and instruments the clients, once per process.
- **The Gateway lifespan is the only call site.** Importing `deerflow.agents` must
  not start tracing, and `build_tracing_callbacks()` does not call the setup.
- **The embedded client and the TUI are not instrumented.** An embedded user who
  wants Monocle traces calls `setup_monocle_tracing_if_enabled()` before the run.
- **DeerFlow adds no per-run fields to Monocle traces.** There is no attribute
  layer to maintain here.
- **Monocle and Langfuse share the global provider.** The library that starts
  second attaches its span processor to the existing provider, so Monocle's
  exporters also receive Langfuse's spans when both are on.
