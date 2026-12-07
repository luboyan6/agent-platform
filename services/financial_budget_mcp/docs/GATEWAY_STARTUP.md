# Gateway 数据库升级与启动验收

2026-11-24，用户确认启用宿主接入后：预算 MCP、实际 MCP 条目、finance allow 与 user/internal deny 已启用，真实原生调用链验证通过；用户随后单独确认数据库迁移方案 A，现已通过正常启动完成升级并运行 Gateway。

## 升级前检查

只读预检发现，当前 config.yaml 指定的 PostgreSQL `deerflow` schema 版本为 `0053_merge_develop_main`，当前代码 head 为 `0058_merge_develop_main`。Gateway 正常启动会经现有 `bootstrap_schema` 自动升级数据库，因此没有直接启动并隐式执行此升级。

不是泛微适配需要新表，而是当前工作区其他已合入功能的迁移尚未应用。此为确认前状态；用户随后批准升级，实际执行结果见文末。没有手动 stamp 或 downgrade。另有 config_version 64→67 的提示，配置目前能读取；本轮没有顺带升级配置版本。

## 已确认执行的升级范围

升级前依据源码和只读 metadata 检查，以下 8 张表及 projects.memory 均不存在；升级后已全部确认存在：

| 修订 | 变更 |
| --- | --- |
| 0053_tool_approvals | 新增 tool_approvals 及索引 |
| 0054_project_memory | projects 新增可空 JSON 列 memory，既有项目没有写入初始记忆 |
| 0055_thread_shares | 新增 thread_shares、share_artifacts 及约束/索引 |
| 0056_coordination_task_state | 新增 coord_tasks、coord_inputs 及约束/索引 |
| 0057_coordination_workers | 新增 coord_assignments、coord_executions、coord_artifacts 及约束/索引 |
| 0058_merge_develop_main | 合并两个修订头，无额外 schema DDL |

已读 upgrade 不包含删除表/列或重写现有业务记录；仍属于真实数据库 DDL，会增加表、列、索引，并可能阻塞并发访问。批准范围应明确包含上述升级及随后正常 Gateway 启动，不能把前一轮服务接入授权自行解释成数据库迁移授权。

## 实际执行方式

沿用项目现有 Gateway 启动/bootstrap_schema 路径完成升级，不新增迁移脚本、不手动 stamp 或另造 Alembic 执行入口。成功后只读核对 head=0058_merge_develop_main，再检查 Gateway health、登录边界及工具目录/调用。启动脚本使用现有 .env 安全解析和已安装依赖；不输出数据库 URL、凭据或完整进程环境。

如果升级失败，停止继续启用 Gateway，保留错误类别并调查实际失败步骤；不自动 downgrade 或删除表。预算 MCP 可保持独立运行，仍只监听 127.0.0.1:8766。网络临时路由与回滚见 [NETWORK_ACCEPTANCE.md](NETWORK_ACCEPTANCE.md)。

## 2026-11-24 迁移与启动结果

用户独立确认 A 后，沿现有 Gateway 正常启动/bootstrap_schema 完成升级；只读复核当前head=0058_merge_develop_main，8张新表和projects.memory均存在，无待应用迁移。没有自建迁移脚本、手动stamp或downgrade。

- Gateway：127.0.0.1:8001，/health HTTP200、status=healthy。进程/日志在 logs/gateway.{pid,log}。
- 沿既有.env配置启动前端127.0.0.1:3100和Nginx入口8009（既有BIND_HOST=0.0.0.0），不安装依赖或升级配置版本。统一访问地址为 http://localhost:8009 。127.0.0.1入口按既有规则301规范到localhost，未修改该行为。
- 统一入口 /login 返回200 HTML，/api/v1/auth/setup-status 返回200且needs_setup=false，匿名 /api/mcp/servers 返回401；Gateway直连 /api/v1/auth/me 也为401。
- 迁移后复验实际MCP发现及实际角色配置：finance/admin 主/子Agent原生中间件链各调用两预算接口，共8次真实查询通过；其余角色目录为空、传输前拒绝。
- 没有可用已登录浏览器桥接会话；真实账号登录/模型对话与OA页面金额核对没有代验，不把测试角色上下文等同登录验收。

服务已在后台运行，未配置开机自启动。当前已通过持久的连接级MSS设置消除临时路由依赖，专用路由已撤除；服务仍未设置开机自启动，见NETWORK_ACCEPTANCE.md。
