# 预算对话分析扩展

用户在 Agent 对话中说出预算问题，工具经现有角色准入读取预算 MCP 的完整结构化附件，由程序筛选、精确排序或关联，再由 Agent 在正文直接回答中文结果。扩展仅贡献模型工具 `query_budget`，没有预算页面、侧栏入口、浏览器 actions、专用结果卡片或下载接口。

例如“查询某单位全年执行情况”“只看执行字段非零的科目”“按剩余额度从低到高列前十项”“继续”“看执行流水”“审批记录呢”。用户无需了解明细节点、页码和偏移。普通答案与完整报告分开：用户要求图表或报告时，使用现有 [budget-analysis](../../skills/public/budget-analysis/SKILL.md) 的完整采集、核验和对话附件流程。

## 工具与查询范围

- 模型填写 `mode=plans|executions|compare`，按问题选择科目、调整、流水、审批或对照；`search`、`execution_filter`、中文 `sort_by` 与 `limit` 由 Agent 组织。程序先处理当前主记录的完整目标明细，再返回有界结果，保留准确的已展示/尚未展示条数。金额按源精度文本返回，排序不使用四舍五入显示值。
- 工具默认一次回答最多 20 条，可指定 1–50 条；内容超过 24 KiB 或 9,000 字符时减少本次条数。单条仍超限则显式失败，不跳行或推进游标。
- `action=continue` 只推进选定明细；科目、流水、审批等进度独立。上下文由宿主用户及当前对话绑定，参数不能选择其他用户、对话或缓存编号。
- 沿用条件时省略 `filters`；改变单位/期间时用 `action=query` 并提供完整新条件；重复相同条件会复用已授权缓存，保留其他明细进度。`next_record` 按原条件继续下一主记录，不重复空页查询。日期按 OA 计划起止等值匹配，缺省日期各自取北京时间当年边界；月份流水问题不能改写年度计划条件。单位空白仍表示不增加单位限制，没有单位简称映射。
- 从已读计划切到执行或对照时，按实际 `source_id`、单位和计划期间匹配。主记录总数未知，当前结果的排序只覆盖当前计划，不能称为整个单位/年度的全集排名；跨主表完整报告用下述 report 程序落盘流程。
- 科目仅按 `(source_id, source_detail_id)` 关联；缺键、重复键独立保留。人民币已知代码 CN/CNY 沿用已确认规则，未知币别需核对。金额空值、空文本和零保持区别。单位级执行金额、剩余额度和执行率暂不汇总；没有流水到科目的关联字段时不猜归属或原因。

## 权限和缓存

计划、执行及缓存读取均重新检查原生 MCP 权限。扩展声明只缩小可调用范围，不授予预算权限；缓存不绕过当前调用者的策略。工具实际名称由宿主生成，声明名及命名空间保持 `query_budget` / `business.budget`，无需因本次改造新增角色权限。finance/admin 的原准入必须保留，其他角色不得补开。

每进程最多 16 个用户/对话上下文，完整查询数据与续查元数据合计不超过 8 MiB，10 分钟过期，不落盘。缓存不跨进程/重启共享，OA 不保证跨查询一致快照；多 Gateway 需要会话粘性或另行提供共享存储。查询失败、取消、无权限或结果无法完整输出时不推进已存游标。内部编号仅放模型不可见的追溯 artifact，不提供浏览器读取或导出能力。

普通查询的后台附件不会自动写入沙箱。完整报告用 `action=report` 加完整 `filters`：程序通过现有只读 MCP 准入读取完整计划/对应执行附件（每页1主表、detail_limit=0），两路读至终止空页，将原始结构化响应及查询参数保存为当前线程的 `budget-source.json`。新鲜查询不复用普通答案的局部筛选或缓存，保存前逐次重验原生权限。最多200次读取/8 MiB，不静默裁剪、自动重试或扩大范围。

宿主 `ToolContext.output_files` 绑定当前 owner/thread/run，检查原生 write_file 和 sandbox:execute 权限，在全新 outputs 子目录创建文件并同步远程沙箱；拒绝覆盖、路径穿越及借用的 fork 沙箱。只返回文件回执；普通工具响应不包含原始金融 JSON。随后 Agent 调用 budget-analysis 的 `import --input <实际数据文件> --state <全新状态路径>` 和 `report`，核验完整附件、金额与终止空页后沿已有线程文件接口交付五类报告。原始文件保存成功不等于报告完成，不向沙箱提供共享 OA 凭据。

源码及离线验证与部署验收分别记录在[实施记录](../../.trellis/research/11-27-budget-analysis/implement.md)；此改动需要管理器升级及 Gateway 重启后才能真实模型验收。

## 安装与升级

需要兼容的 Gateway/extension-api，以及提供 `full_records` 和 `full_presentation` 的预算 MCP。扩展管理器维护依赖、锁与可重建源快照；源码修改不会自动更新已安装快照。经运行变更确认后，在 `backend/` 运行：

```bash
uv run deerflow extensions upgrade ../examples/deerflow-extension-budget --yes
```

具体命令选项以当前 `deerflow extensions upgrade --help` 为准。部署配置沿用：

```yaml
plugins:
  - use: deerflow_extension_budget:install
    enabled: true
    config:
      enabled: true
      mcp_server: financial_budget
```

升级需要重启 Gateway，短暂影响全部对话；先检查活动任务和数据库版本，不进行未批准迁移。旧运行快照仍可能含旧页面，撤除运行入口需要实际升级后验收。运行版本及验收状态见[实施记录](../../.trellis/research/11-27-budget-analysis/implement.md)。

## 验证

`backend/tests/test_budget_workspace_extension.py` 验证直接答案、完整集合筛选/精确排序、独立续查、角色重验、用户/对话隔离、过期、空结果和输出预算。新方案的真实模型对话验收须单独进行，旧页面或程序直调结果不能替代。

`evaluation/` 提供预算报告的合成评估：组件实验使用内存 MCP，选路实验使用真实模型但不执行工具；运行脚本会向配置的 Langfuse 写入实验，选路实验还会调用模型。五文件判定需要完整、同一运行范围的产物和展示证据，不能单凭 Gateway 的通用交付成功状态推断。实验范围、固定提示词及已验证结果见[评估记录](../../.trellis/research/11-27-budget-analysis/langfuse-report-dataset-draft.md)；当前未验证完整 Agent 和浏览器交付。
