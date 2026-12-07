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
