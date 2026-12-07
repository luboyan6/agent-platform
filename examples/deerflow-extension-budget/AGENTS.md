# Budget conversation extension

The package owns budget processing and thread-bound query state. Platform code
supplies generic model tools, read-only MCP handles and explicit business errors.

- Never import `deerflow` or `app`; use `deerflow_extension_api`.
- Contribute only the existing `business.budget` / `query_budget` model tool.
  No browser assets, navigation, backend actions, result markers or dedicated cards.
- Every query and cached answer rechecks native MCP policy using original arguments.
  A declaration narrows access; it never grants budget authority.
- Cache by host-authenticated owner AND thread; fail closed without a thread.
  Bound bytes/count/TTL and serialize continuation commits. Failed, cancelled or
  oversized answers must not consume cursors; different detail types stay independent.
- Chinese labels/dictionaries come from artifact-only `full_presentation`. Validate
  complete projection before analysis; calculate/sort using exact raw amount strings,
  never rounded display values. Bound model text and report actual remaining counts.
- Pin main conditions and actual plan dates across continuations and execution lookup.
  Repeating identical conditions must preserve other detail cursors and reuse the
  authorized cache; only changed conditions or expiry start a new query.
  Sorting covers only the current complete main record, not all unit/year records.
- No unit aggregates, guessed aliases, subject-flow links, zero/missing equivalence,
  cross-level SUM or averaged ratios. Amount/balance/date differences never prove
  that flows belong to the same or different subjects. CN/CNY are confirmed RMB aliases.
- Join only by `(source_id, source_detail_id)`; missing/duplicate keys stay separate.
- Keep identifiers in hidden trace artifacts. Reports use the existing skill and
  thread file-delivery path; ordinary hidden attachments are not automatically sandbox files.
- Report action collects genuine full attachments into a program-written source bundle
  through ToolContext.output_files; exact original parameters/metadata stay intact.
  No fabricated slice counts. The skill import validates both terminal pages before
  its unchanged exporter runs. Never execute a user-editable skill as Gateway code.
- Tests: `backend/tests/test_budget_workspace_extension.py` and public skill
  regressions in `tests/skills/test_budget_analysis.py`. Live model chat is separate.
- Evaluation preparation in `evaluation/cases.py` separates the pinned synthetic
  report cases from model input. Pass only `Case.question` to the model; case ID,
  role and expected behavior belong to fixture setup and scoring. The module does
  not run the agent, provide fixtures or establish an experiment result.
- `evaluation/fixtures.py` provides in-memory MCP responses only for BR-01,
  BR-02, BR-03, BR-04, BR-06 and BR-07; unsupported cases fail explicitly. Its authorization
  and output publishing are synthetic, not evidence of Gateway admission or
  browser delivery. Never connect it to real OA credentials.
- `evaluation/run_component_experiment.py` writes a new synthetic collector-only
  Langfuse run from the fixed report dataset snapshot, with no model or OA access.
  Inspect the printed run name on uncertain writes before retrying. A working-tree
  run is exploratory, not a version-pinned baseline or an Agent evaluation.
- `evaluation/run_routing_experiment.py` compares two explicitly recorded
  prompts on BR-02 using a real model and two synthetic tool definitions. It
  never executes a tool; the valid-call rate is not end-to-end report success.
  Model calls use a process-local direct client, not Gateway's network path.
  Fetch each Langfuse routing prompt at version 1 and reject mismatched content;
  incomplete trial groups are unscored. Runs use the current working tree.
- `evaluation/delivery.py` assesses the five budget report files using
  run-scoped produced and matched paths plus an explicit complete-scan signal.
  Generic Gateway delivery accepts any matched file; its success alone cannot
  establish five-file completeness. The evaluator does not prove browser download.
