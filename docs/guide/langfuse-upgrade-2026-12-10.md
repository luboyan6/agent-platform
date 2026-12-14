# Langfuse 4.95.0 application upgrade

Validated on 2026-12-10. The server and Python SDK use independent versions.

## Application changes

- Harness dependency: `langfuse>=5.3.0,<6`; lock and local backend environment:
  **4.5.1 → 5.3.0**. Other installed dependency versions were retained.
- Initialize the project client with `base_url=config.host`, before constructing
  its project-key-bound LangChain callback. Existing `.env` project keys and
  `LANGFUSE_BASE_URL` need no replacement.
- Keep callback attachment at graph roots. The SDK propagates existing reserved
  metadata to root and child observations. Gateway, embedded client and subagent
  metadata injection stays in the existing shared helper.
- Root observations own input/output. No deprecated trace I/O setters or legacy
  read API calls were added. The SDK default LLM span filtering is retained.
- Optional native environment/release settings are documented in `.env.example`.
  `DEER_FLOW_ENV` continues to produce an environment tag as before.

SDK v5 needs Python >=3.11, langchain-core >=1 and self-hosted Langfuse >=4.59.0.
This checkout uses Python 3.12 and langchain-core 1.4.9.

## Server change and live evidence

The configured server's health API returned `{"status":"OK","version":"4.95.0"}`.
Initially, observations API v2 returned HTTP 404 because the deployment was in
`dual` mode with `LANGFUSE_MIGRATION_V4_ALLOW_PREVIEW_OPT_IN=false`.

After the user's separate approval, the shared web/worker Compose setting was
changed to `true` and only those two containers were recreated. The following
settings were verified after recreation:

```text
LANGFUSE_MIGRATION_V4_WRITE_MODE=dual
LANGFUSE_MIGRATION_V4_ALLOW_PREVIEW_OPT_IN=true
LANGFUSE_MIGRATION_V4_NATIVE_OTEL_BEHAVIOUR=dual_write
LANGFUSE_BACKGROUND_MIGRATION_V4_ENABLE_HISTORIC_BACKFILL=false
```

Compose backup on `dcu2`:
`/data/project-deployment/rag/rag-platform/release-backups/langfuse-20261210-upgrade/docker-compose.before-preview-205517.yml`.
No historic backfill, evaluator changes, export changes or final `events_only`
cutover were performed. Opening preview enables the v4 UI choice as well as v2 APIs.

One synthetic, provider-free streamed LangGraph invocation passed through the
application callback factory and metadata helper. The official CLI read it back
through `/api/public/v2/observations` after the API was opened:

- [Validated trace](http://192.168.1.202:3000/project/cmu2oh1lj000dlp0vhxmtm625/traces/c90a7e5f4036a094e3d08fae1d92756e)
- Exactly three observations: root, graph node, generation; parent IDs resolve
  within the same trace.
- All three retain session/user, trace name, environment/model tags and
  `metadata.deerflow_trace_id`.
- Root input/output is present; generation usage is input 3, output 2, total 5.
  These are synthetic usage values, not an actual provider call or billing test.
- SDK flush and server health after container recreation passed.

## Verification and remaining work

`tests/test_langfuse_sdk_contract.py` exercises real installed SDK exports through
sync, async and streamed LangGraph invocations with an in-memory exporter and
mock HTTP transport. All three pass offline, including hierarchy, root I/O,
attribute propagation and generation usage. SDK v5 JSON-encodes string metadata
in OTel attributes; the test decodes it before comparison.

The tracing/entry-point/Monocle selection produced **64 passed, 1 failed**.
The failure is `test_stream_abandoned_generator_cleanup_stays_inside_trace_binding`:
its callbacks are disabled, and repeating it with isolated SDK 4.5.1 also fails.
This pre-existing embedded stream cleanup issue was not changed here.

Both before and after the upgrade, the blocking-I/O target produced
**478 passed, 2 failed, 1 skipped**. The same DingTalk and HubSpot TLS setup tests
failed in both runs. Ruff checks/formatting for changed Python files, diff
whitespace checks and `uv lock --check --offline` passed.

The full offline suite was attempted before and after the change. The initial
full run was stopped to avoid duplicating the final run; it is not a completed
baseline. The final six-shard run was interrupted after failures accumulated
(93 reported failures; five shards reported 10,092 passed and 375 skipped; the
remaining shard raised a teardown exception on interruption). **This is a partial
run, not a passing full regression.** Full output: `/tmp/langfuse-after-tests.log`.
Failures include custom-agent fixture/config isolation, GitHub routing, budget
fixtures, root guidance shape/size, and uncommented existing environment-template
placeholders. HEAD already contains the oversized README and the same eight live
placeholder variables. The goal evaluator test also assumes Langfuse is disabled
while the full-suite environment has it enabled. These other failures were not
all individually reproduced with the old SDK and are not claimed as verified
pre-existing regressions. They were left outside this upgrade's scope.

Whole-backend `make lint` passed (Ruff lint and format check: 2,609 files).
The local Gateway was not listening on ports 8001/8009; it was not started as part
of this migration. A later normal startup will load the updated environment.

| Area | Status | Evidence / remaining action |
| --- | --- | --- |
| project access | ready | Existing project credentials authenticated the CLI observation read. |
| SDK/instrumentation | changed | SDK 5.3.0 installed and locked; initialization and docs updated; offline and live synthetic checks pass. Retest with normal application traffic after Gateway startup. |
| trace evaluators | manual action | No rule changes authorized or performed; active Legacy rows were not inspected in the UI. Inspect [Evaluators](http://192.168.1.202:3000/project/cmu2oh1lj000dlp0vhxmtm625/evals) before any final cutover; no evaluator target is claimed as verified. |
| dataset evaluators | manual action | Dataset/evaluator migration was not performed. Inspect [Evaluators](http://192.168.1.202:3000/project/cmu2oh1lj000dlp0vhxmtm625/evals) and validate successors before any final cutover. |
| direct APIs | ready | No production direct Langfuse public API consumers found in the application; verification uses observations API v2. Historical `/tmp` scripts are not maintained application code. |
| exports | manual action | Export configuration and downstream consumers were not inspected or changed. Review [project settings](http://192.168.1.202:3000/project/cmu2oh1lj000dlp0vhxmtm625/settings) before final cutover. |
| verification/rollback | changed | Synthetic remote readback and offline SDK contract pass; full regression is incomplete with failures listed above. Resolve fixture/environment and unrelated repository failures before rerunning `make test`. Compose backup retained; restoring it and recreating web/worker closes v4 preview/API again. Application rollback uses the previous dependency declaration/lock and `host` initialization, then sync/restart. |

## Sources

- [Python SDK v4 to v5](https://langfuse.com/docs/observability/sdk/upgrade-path/python-v4-to-v5)
- [Python SDK v3 to v4](https://langfuse.com/docs/observability/sdk/upgrade-path/python-v3-to-v4)
- [Self-hosted v3 to v4 migration, write modes and preview gate](https://langfuse.com/self-hosting/upgrade/upgrade-guides/upgrade-v3-to-v4)
- [LangChain integration](https://langfuse.com/integrations/frameworks/langchain)
