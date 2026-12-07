## 全局约定

### 沟通

- 对用户使用自然、清楚的简体中文；先给结论，再说明会影响判断的依据、取舍、风险和验证状态
- 区分已确认事实、合理推断和未验证事项，不把推断写成事实
- 需要用户决策时提供带字母编号的选项，标注推荐方案及主要取舍
- 任务未完全完成且存在明确可执行的后续步骤时，在回复末尾给出 1–3 个下一步建议，按推荐程度排序，并标明最推荐项及主要取舍；没有有价值的后续步骤时不强行提供

### 安全规则

本节规则不受项目局部约定覆盖；其余事项优先遵循项目约定和当前代码上下文。

- 不输出、记录或写入凭证及其他敏感信息；不得运行会枚举环境变量、展开密钥引用或显示完整敏感进程参数的命令，例如 `ps eww`、裸 `env`、`printenv` 和未脱敏的 `opencode debug config`
- 诊断进程时只查询必要字段；密钥不得作为命令行参数传入。确需受限命令且无安全替代时，请用户在本地执行，并仅提供脱敏后的必要结果，不要要求粘贴完整环境或进程参数
- 不回滚、覆盖或格式化与当前任务无关的用户改动
- 仅在用户当前请求中明确授权时执行 Git 写操作，授权仅限明确要求的操作和范围；不得将代码修改授权推定为 `add`、`commit`、`amend`、`push` 或 PR 写操作。即使文件此前已暂存，修改后也不得自动重新暂存，除非用户明确要求
- 高危、不可逆或会写入外部状态的操作，若当前用户消息未明确授权，执行前必须确认
- 未执行、失败或仅部分执行的检查不得声称通过；存在未验证事项时明确说明

### 上下文

- 能通过代码、配置、工具或权威资料确认的事实先自行调查
- 修改应融入周围代码，匹配项目现有架构、命名、注释密度、错误处理和测试方式
- 避免过度设计；在满足当前明确需求的前提下，优先采用最小、直接且易维护的实现
- 正确性优先；无法正确处理时应显式失败并暴露根因，除非有明确需求，不添加静默降级、吞错或掩盖问题的兜底逻辑

### Subagent

- 默认由主 agent 连续完成任务；仅当子任务边界独立，且并行、上下文隔离或独立复核的净收益明确时派发
- 派发前计入上下文重建、重复检索和结果整合成本；使用最少 subagent，主 agent 不重复其工作
- Skill 不会自动继承；派发时只传递对子任务适用的 skill，并要求 subagent 开始前自行加载。仅影响用户沟通或主会话流程的 skill 默认不传递

### 环境约定

- GitHub 操作使用本机 `gh` CLI；不熟悉的命令先查看 `gh help`，GraphQL 字段、mutation 和资源 ID 不得猜测
- Sentry 使用 `sentry`，阿里云 SLS 使用 `aliyunlog`
- 第三方库、框架版本、标准、漏洞、部署环境和其他时效性事实优先查权威来源
- 涉及跨文件架构、功能入口、调用链、依赖关系或改动影响面，且当前项目已初始化 CodeGraph 时，优先使用 CodeGraph 获取全局上下文；已知具体符号后的定义、引用和精确修改继续使用 Serena/LSP，精确文本搜索使用原生搜索工具
- CodeGraph、Serena 或其他索引结果与实际代码不一致时，以当前源码和可执行验证结果为准；不要为了使用图工具而替代简单直接的本地查询
- Serena 提示未激活项目，或 active project 与当前工作区不一致时，激活当前项目并重试一次；其他失败先查根因，不要反复重新激活

---

# AGENTS.md

Guidance source; `CLAUDE.md` imports `@AGENTS.md`.
Module guides:

- **[backend/AGENTS.md](backend/AGENTS.md)** — backend depth: harness/app split, agent &
  middleware chain, sandbox, MCP, skills, memory, IM channels, persistence/migrations,
  config system, test layout.
- **[frontend/AGENTS.md](frontend/AGENTS.md)** — frontend depth: Next.js App Router layout,
  thread/streaming data flow, code style, commands.

## What is DeerFlow

DeerFlow combines LangGraph and Next.js with thread-isolated sandbox execution,
memory, subagents and extensible tools. IM channels connect through the Gateway.

## Service Topology

A single `make dev` / Docker stack runs four cooperating services:

| Service | Port | Role |
| --- | --- | --- |
| **Nginx** | `2026` | Unified reverse-proxy entry point — open this in the browser |
| **Gateway API** | `8001` | FastAPI REST API + embedded LangGraph-compatible agent runtime |
| **Frontend** | `3000` | Next.js web interface |
| **Provisioner** | `8002` | Optional — only when sandbox is configured for provisioner/K8s mode |

Nginx is the single public entry: it proxies `/api/*` to the Gateway, rewriting
`/api/langgraph/*` onto the Gateway's native routes, and serves the frontend — see
[backend/AGENTS.md](backend/AGENTS.md) for the runtime and router detail. It compresses
HTML and configured textual assets, deliberately leaving SSE, fonts, images, audio, and
video uncompressed at the proxy layer.

Keep the dedicated `/api/threads/{thread_id}/browser/stream` WebSocket regex before
the generic threads regex in Docker, local and Helm nginx configs. Upgrade headers
and the 600s read timeout are pinned by `backend/tests/test_nginx_browser_websocket.py`.
Helm uses nginx's default connect/send timeouts for the in-cluster Gateway.

Both Compose files publish nginx at `"${BIND_HOST:-127.0.0.1}:${PORT:-2026}:2026"`
(README's **loopback default**); bare `"${PORT}:2026"` binds `0.0.0.0`. Root `PORT`
controls nginx ingress for Docker and local runs. Local Next.js uses
`DEER_FLOW_FRONTEND_PORT` (default `3000`); the launcher waits on that same port.
`scripts/nginx-local-conf.sh` renders both local port overrides together with
`BIND_HOST`, preserving loopback defaults. Nginx's IPv4+IPv6 `default_server` and Gateway's
`0.0.0.0:8001` bind are container-internal; only published nginx is external.
Require explicit bind addresses for new published ports;
`backend/tests/test_compose_default_bind_host.py` pins every service in both files.

Provisioner PVC mode declares `USERDATA_PVC_NAME` once as `user-data`; extra and
Lark broker credential mounts reuse it with their existing subPaths and read-only
flags. Keep credential mounts broker-only and keep distinct volumes in hostPath mode.

## Repository Map

```
deer-flow/
├── Makefile  # Root orchestration: drives the full stack (dev/start/stop, docker, setup)
├── config.example.yaml  # Template → copy to config.yaml (gitignored) at repo root
├── extensions_config.example.json  # Template → copy to extensions_config.json (gitignored): MCP servers + skills
├── backend/  # Python backend — see backend/AGENTS.md
│   ├── Makefile  # Per-module backend commands (dev, gateway, test, lint, migrate-rev)
│   ├── extensions/sources/  # Deployable snapshots of locally installed Python extensions
│   ├── packages/extension-api/  # deerflow-extension-api package (import: deerflow_extension_api.*) — public extension contract
│   ├── packages/harness/  # deerflow-harness package (import: deerflow.*) — agent framework
│   └── app/  # FastAPI Gateway + IM channels (import: app.*)
├── frontend/  # Next.js frontend (pnpm) — see frontend/AGENTS.md
├── docker/  # docker-compose files, nginx config, provisioner
├── skills/  # Agent skills: public/ (committed), custom/ (gitignored)
│  # Managed integration skill packs are global at .deer-flow/integrations/skills/{provider}/
│  # Integration credentials and enabled state remain per-user
├── contracts/  # Cross-component JSON contracts (e.g. subagent status, skill review)
├── examples/  # Extension examples: deerflow-extension-{example,bookmarks,agent-teams}
├── scripts/  # Root orchestration scripts invoked by the Makefile (check, configure, doctor, support_bundle, serve, nginx, docker, deploy, setup_wizard)
├── tests/  # Root-level tests (currently tests/skills/ — public skill tests)
└── docs/  # Cross-cutting docs, plans, and design notes
```

Third-party extensions load from operator-controlled `config.yaml -> plugins:`.
This imports code, so the list stays outside API-writable `extensions_config.json`.
Extensions contribute middleware, lifecycle observers, Gateway services, FastAPI
routers, and experimental full-stack plugins. Use
`deerflow extensions install/upgrade/list/enable/disable/remove` or root
`make extension-*` wrappers. Restart Gateway after every mutation. Build hooks
and extension code run with Gateway privileges; use only trusted operator sources.
Transactions, accepted source forms, locking, and contribution contracts:
[extensions guide](backend/packages/harness/deerflow/extensions/AGENTS.md).
User manual: `frontend/src/content/{en,zh}/harness/extensions/`.

**Extension-first evaluation** — before implementing a feature by editing core code,
evaluate whether it can ship as a packaged extension through the contribution points
above. Stay in core for bug fixes and for changes to the agent loop, memory, context
compaction, or authentication. If existing hooks cannot express the feature, add a
generic hook to the extension contract plus an extension that uses it — do not
hard-code business logic into core. Working examples:
`examples/deerflow-extension-{example,bookmarks,agent-teams}`.
[Workflow guide](examples/deerflow-extension-workflows/AGENTS.md): public
AgentRuns; POSIX, one process/store; approval and session-authorized recovery; uncertain admissions need reconciliation;
no multi-Gateway failover or hard currency budget.

Knowledge management/space policy: `examples/deerflow-extension-knowledge-{management,platform}/`
(scoped `AGENTS.md`, `CONTRACT.md`). Use existing plugin/router/principal contracts;
retrieval stays independent. Space policy intersects administrator/resource/operation
and upstream grants, never grants chat access. SQLite holds plugin-owned space policy.
Provider stages are not completion evidence; reconcile uncertain writes, never retry.

Financial budget MCP: `services/financial_budget_mcp/` exposes metadata and default-off
read-only plan/execution tools using Gateway role admission and one configured
OA operator. Empty filters add no organization restriction; principal/allowed_groups
are not configured. Gateway uses the shared query credential, without user_auth. JSON-object requests use string pagination and
accessToken headers. Token expiry obtains a new code; never use refreshToken.
`make financial-budget` starts the standalone service in the foreground using the root
`.env` and its existing service virtual environment; Ctrl+C stops it.
Private application JSON is referenced by FINANCIAL_BUDGET_APP_CREDENTIALS_FILE.
The current HTML response columns define the contract: plan (RestfulDocumentation)
4 filters / 31 response fields; execution (RestfulDocumentation1) 4 / 44.
Both queries accept only optional mainTable.source_id/corp_name/begin_date/end_date.
Missing dates default independently to the current Beijing calendar year boundaries and are displayed in output;
dates match the plan start/end fields by equality, not as range bounds. Reuse applied dates when continuing across pages.
The user confirmed that neither query supports detail filters, despite the HTML rows.
Query at most two main records per request; retain full detail in structured `full_records` and only bounded slices in model-visible JSON, with accurate slice remaining counts. Ordinary main-record totals remain unknown. Optional start_scan requires page 1/size 1, returns the first record and a scan_id, then counts main/detail rows in the background. Read cached records or count_only through the same tools; only completed scans expose collection totals. Cache: process-local, 4 scans, 8 MiB serialized records total, 600s TTL; scan: 120s/200 pages, one background OA read at a time. No snapshot consistency guarantee; missing/repeated main IDs stop the scan. ASGI lifespan owns the shared client across stateless MCP requests and drains scan tasks on shutdown. Keep the existing 512 KiB OA response limit. Oversized two-record requests return a framework tool error with the corresponding single-record page numbers; single-record oversize requires an administrator. Cross-page-size ordering is unverified; never silently return partial results or claim a shared snapshot. Detail nodes are sliced by detail_offset/detail_limit with per-node remaining counts; detail_limit=0 returns main tables only and remaining counts, with no next_offset, and does not reduce upstream response size;
main-record totals remain unknown. Approval technical IDs are validated but not
returned. Legacy filters and response aliases are rejected. On 2026-11-27 the user approved validating and hiding the five live OA detail platform ids; main-table id and all other unknown fields remain rejected. The probe
uses corp_name and reports only structure and unit match counts. Current columns
are listed in the research api-inventory; new-schema offline checks passed; current network/schema acceptance is documented in NETWORK_ACCEPTANCE.md, with browser/OA-page reconciliation separate. Historical OAuth/Header/Query calls passed with
pre-connect MSS limits (8948 timed out, 1460 worked).
The 2026-11-24 deployment used an eth0 OA /32 route via its real LAN gateway,
restored by /etc/wsl.conf boot.command (deploy/wsl-oa-route.sh). The optional
tcp_max_segment_size is enabled as 1460 in the current local runtime after the
2026-11-29 approved recovery: eth0 was down and eth4/MTU9000 timed out. The
2026-11-30 check sees the eth0 OA route again; the connection MSS setting remains
enabled. Current and historical evidence: services/financial_budget_mcp/docs/NETWORK_ACCEPTANCE.md.
Historical old-contract local MCP, two-page and group/id filtering acceptance passed. The old eth4 workaround is retired; current configuration and regression
evidence are in docs/NETWORK_ACCEPTANCE.md. Actual finance/admin role config, MCP entry and budget daemon are enabled;
real native lead/subagent middleware calls pass and other roles deny. The independently approved DB upgrade is complete at0058; Gateway health and
the current frontend/nginx entry http://localhost:8009 pass. See
docs/GATEWAY_STARTUP.md and docs/HOST_INTEGRATION.md; browser login remains unverified.
At the 2026-11-25 check, port 8766 had no listener and the new plan query timed out;
no services were started. Prior live results above are historical deployment evidence.
See its `docs/API_CONTRACT.md`.

Root runtime configs: copy `config.example.yaml` → `config.yaml` and
`extensions_config.example.json` → `extensions_config.json` (MCP/skills).
Both are gitignored and Gateway-editable; schema/resolution:
[backend/AGENTS.md](backend/AGENTS.md).

Skill quality review note:
- `skills/public/budget-analysis/` orchestrates existing role-admitted budget MCP
  calls; its standard-library collector consumes visible JSON slices or validates program-saved
  full attachment bundles and both terminal empty pages, pins plan
  dates, validates continuation and joins `(source_id, source_detail_id)`.
  It has no credentials/network access. Reports use local SVG and preserve exact
  financial strings in JSON; unverified aggregate metrics stay uncalculated.
  Model-budget-deferred nodes reduce slice size with a finite lower bound. Currency
  conflicts preserve both source codes and are flagged per row, without cross-table
  amount comparison or implicit aliasing; charts use execution-side values only.
  The user confirmed on 2026-11-30 that CN/CNY both mean RMB in this budget
  integration; analysis normalizes that known pair to CNY and retains raw codes.
  Budget MCP `presentation.py` supplies a Chinese business view in `presentation`,
  using the existing model field descriptions and OA option labels. Rebuild it after
  each model-budget slice reduction; never project hidden `full_records` rows.
  Raw IDs/codes/precision remain available for collection and audit, while the business
  view and HTML/Markdown/SVG reports omit IDs. Final model prose is guided by the tool
  description and skill. The optional `examples/deerflow-extension-budget/` consumes artifact-only
  `full_presentation` through the generic request-scoped read-only MCP capability.
  It contributes only a conversation model tool, without browser assets/actions or
  dedicated result cards. It returns Chinese business answers with exact source
  amounts, scope and bounded continuation; cache/cursors bind host owner AND thread,
  and every cached read rechecks native admission. Keep all budget processing in
  that package/skill. Rankings cover the current complete plan, not all unit records.
  No unit aggregates, guessed unit aliases or flow-to-subject associations. Native
  MCP names and exact finance/admin admission remain unchanged; the model tool has
  its own exact admission. Reports reuse budget-analysis and thread file delivery;
  ordinary hidden attachments do not automatically become sandbox files. The report
  action saves genuine full MCP responses through the generic owner/thread/run-bound
  output capability; the skill import validates original metadata and both terminal
  pages before its existing exporter runs, without model JSON transcription. Source, deployment
  and live model acceptance states: `.trellis/research/11-27-budget-analysis/implement.md`.
- `skills/public/skill-reviewer/` is the built-in read-only reviewer (harness tool
  `review_skill_package`, contracts in `contracts/skill_review/`). Model-visible review
  data is tag-neutralized; raw payloads stay in tool artifacts. See
  [backend/AGENTS.md](backend/AGENTS.md) for the ownership boundaries.
- CI waivers live in `.github/skill-review-waivers.v1.json`, enforced by
  `scripts/review_changed_public_skills.py`. Only the manifest from the trusted base
  revision can suppress a run, and blocker findings can never be waived.

Scheduled-task note:
- `scheduler.tool_enabled` (default off) offers owner-bound schedule tools only
  through Gateway capability admission. Interactive turns create/manage their
  schedules; scheduled turns can request stopping only their own schedule.
  Per-occurrence goal success does not end a recurring schedule.
- The scheduled-task MVP adds a workspace page at `/workspace/scheduled-tasks` plus a
  background scheduler gated by `config.yaml -> scheduler.enabled`.
- Scheduled runs are non-interactive: `ask_clarification` is excluded. `non_interactive`,
  `disable_clarification`, and `github_token` are honored only for internally-authenticated
  callers; client-supplied copies are dropped.
- Busy occurrences persist as `queued`; `scheduler.queue_timeout_seconds` bounds the wait.
  Do not reintroduce skip-on-overlap.

## Commands: Root vs. Module

**Root stack commands** (from repo root): See the [command reference](docs/development-workflows.md#root-stack-commands).

Production uses image Python (`uv run --no-sync`) and `exec` for SIGTERM;
Compose sets `init: true` (`backend/tests/test_gateway_sigterm_delivery.py`).
`make up` waits for Gateway `/health`; failures show Compose status and Gateway logs.

Docker logs/restarts resolve `DEER_FLOW_ROOT` from this checkout before Compose,
as start/stop do.

Full list: `make help`.

**Module commands** (from each module): See the [command reference](docs/development-workflows.md#module-commands).

Host pnpm calls use `scripts/pnpm.py`: native Windows tries `pnpm.cmd` before
`pnpm`; POSIX reverses the order. Its Corepack fallback applies the same ordering
to `corepack.cmd` and `corepack`. The runner operates from `frontend/` so
Corepack honors its pinned package-manager version.

### Prerequisites before `make dev`

Run `make config`, then `make install`, then `make dev` on first setup.
`make dev` requires existing config; both runtime configs are API-editable and
gitignored. Never commit them.

### Run a single test

```bash
# Backend (pytest); run one file or one test function
cd backend && python -m pytest tests/test_compose_default_bind_host.py -q
cd backend && python -m pytest tests/path/to/test.py::test_func -q

# Frontend (rstest)
cd frontend && pnpm rstest run <pattern>     # e.g. pnpm rstest run my-component
```

### Logs

- Docker stack: `make docker-logs` (or `docker compose -f docker/... logs -f <svc>`).
- Local `make dev`: Gateway and frontend output goes to
  `logs/gateway.log` and `logs/frontend.log` in the repository root.
  Run `tail -f logs/gateway.log logs/frontend.log` there to follow both.

## References

- Backend work → **[backend/AGENTS.md](backend/AGENTS.md)**
- Frontend work → **[frontend/AGENTS.md](frontend/AGENTS.md)**
- Setup & install → **[Install.md](Install.md)**, **[CONTRIBUTING.md](CONTRIBUTING.md)**
- Project overview & usage → **[README.md](README.md)** (translations: `README_zh.md`,
  `README_ja.md`, `README_fr.md`, `README_ru.md`, `README_pt.md`, `README_ko.md`)
- Security policy → **[SECURITY.md](SECURITY.md)**
- Changes → **[CHANGELOG.md](CHANGELOG.md)**
- Cutting a release → **[RELEASING.md](RELEASING.md)**

## Cross-Cutting Conventions

Repo-wide conventions:

- Update `README.md` for user-facing changes and the relevant `AGENTS.md` for
  development/architecture changes in the same change set.
- **Test-driven development** — features and bug fixes ship with tests. Backend tests live
  in `backend/tests/` (TDD is mandatory there; see [backend/AGENTS.md](backend/AGENTS.md));
  frontend tests live in `frontend/tests/`.
  Skill-creator tests must preserve YAML values/body, restore bytecode settings,
  and check invalid metadata through offline CLI subprocesses.
  Public skill script regressions live in `tests/skills/` and run in Skill Review CI
  independently of package review. Exercise dependency fallbacks with the optional
  import unavailable and mock HTTP transport to keep tests offline.
  Video, podcast, and chart-visualization CLI failures exit non-zero;
  diagnostics on stderr, success URLs on stdout; test offline.
- **Before pushing** — backend `make format`, frontend `pnpm check`.
  Backend CI enforces `ruff format --check`.
- **Skill text encoding** — use explicit UTF-8 for textual skill resources.
  Read `SKILL.md` with `encoding="utf-8-sig"` to strip a leading BOM; write with
  `encoding="utf-8"`. Never rely on the platform locale.
- **Version lockstep** — keep `backend/pyproject.toml`,
  `backend/packages/harness/pyproject.toml`, `frontend/package.json`, and
  `deploy/helm/deer-flow/Chart.yaml` (`version`/`appVersion`) identical.
  `backend/uv.lock` must match both `deer-flow` and `deerflow-harness` in PEP 440 form.
  Run `scripts/bump_version.sh <ver>` (requires `uv` on `PATH`) to update all five
  fields and the lock, then `scripts/verify_versions.sh <ver>`. `v*` tag CI blocks
  all publishing on drift. See [RELEASING.md](RELEASING.md).
- **Don't edit `CLAUDE.md`** — it only contains `@AGENTS.md`. All agent guidance changes
  belong here in `AGENTS.md`; `CLAUDE.md` is a thin import shim.

<!-- TRELLIS:START -->
# mini-trellis

This project uses mini-trellis as a memory layer. Working knowledge lives under `.trellis/`:

- `.trellis/spec/` — durable contracts (short markdown; read `index.md` first)
- `.trellis/research/` — topic inbox (`<topic>.md`; `README.md` is not a topic)
- `.trellis/workspace/` — per-developer journals

Record a session with `/mini-trellis:remember` (Claude/OpenCode), `/mini-trellis-remember` (Pi/OMP/Kiro/Antigravity/Droid), `$mini-trellis-remember` (Codex/ZCode), or the `mini-trellis-remember` skill (Cursor and DeepSeek Harness). When earlier decisions or relevant project rules are needed, use `mini-trellis mem recall "<topic or path>"`; expand evidence with `mini-trellis mem read "<ref>"`. No search is required for unrelated work. Promote lasting boundaries into spec with `mini-trellis-update-spec`.

When the user confirms or corrects a project rule, save it through remember even without an explicit “remember” request, unless they ask not to save. An agreed future policy is recorded as agreed, not implemented. Also record reusable findings or a useful session/compact handoff. Questions, reviews, ordinary edits and unconfirmed proposals need no new record. New installs write notes without an automatic git commit; use `mini-trellis doctor` to check host wiring and `mini-trellis refresh --dry-run` before refreshing assets.

Keep one current rule in the document that already owns it. Preserve conditions with their rules: “when X, do not Y” must not become “never Y.” Unconfirmed scope, exceptions, and implementation choices stay open or are labeled as inference, not added to the contract.

For a confirmed update, use remember to edit the existing topic, verify the saved section once, record the journal link, and check the new entry/index row. Complete these authorized steps in the same turn without asking again between writes. Reuse returned file contents while unchanged instead of repeating reads. Journal-only success is not topic success; report partial writes accurately. New notes follow the requested or discussion language; updates preserve the document language.

For a memory-only update, reply with one short sentence using actual topic and journal Markdown links; expand for conflicts or partial writes. In a development task, include the links briefly with the requested result. Update affected README/docs/spec/research descriptions, including stale implementation status, in the same turn as the code. This maintenance needs no separate remember request or new journal entry.

When recall excerpts already answer the question with source and qualifiers, cite them and stop. Expand only missing context; do not repeat a lookup or fall back to dialogue-only `search` merely to reconfirm sufficient evidence.

Use project knowledge or supply Markdown/text exports when working with earlier ZCode, Kiro, OMP, or Antigravity conversations. To organize selected past sessions or supplied exports into project knowledge, use `mini-trellis-session-insight`, update existing documents, and preserve sources.

mini-trellis does not create or drive tasks.

Managed by mini-trellis. Edits outside this block are preserved.
<!-- TRELLIS:END -->
