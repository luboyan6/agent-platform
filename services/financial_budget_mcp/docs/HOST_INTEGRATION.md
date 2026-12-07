# Gateway 角色接入

2026-11-30补充：用户11-29真实账户报告已确认aftersales预算工具目录不可见、直接请求工具不能调用；这是目录准入证据。另以实际AppConfig/原生provider和明确的合成aftersales角色上下文，验证lead/subagent对三个预算工具共6次执行层拒绝，transport调用0次；不冒充真实账户登录。finance宿主程序完整70次采集和报告生成已通过。真实Finance模型对话与OA核账以[预算分析实施记录](../../../.trellis/research/11-27-budget-analysis/implement.md)为准。当前本地MSS1460已开启，以下旧日期的网络状态仅为历史。

2026-11-27：本轮网络/响应修复后，运行预算服务的真实 MCP 直连、两路明细续取及发现凭据拒绝通过，见[当前验收](NETWORK_ACCEPTANCE.md#2026-11-27-超时复发与新版响应修复)。本轮没有重配角色或重启Gateway；用户提供的finance网页调用证据不替代无权限真实账户反例，OA页面逐项核账仍未完成。下文2026-11-24调用链结果为历史证据。

用户于 2026-11-24 确认启用方案。实际 MCP 条目、业务开关与角色规则已经写入，预算 MCP 已在 127.0.0.1:8766 后台运行。用户随后单独确认数据库迁移，Gateway及前端/统一入口现已启动，结果见 [GATEWAY_STARTUP.md](GATEWAY_STARTUP.md)。OA 认证、正式 HTTPX 与临时真实 MCP 验收已通过；业务查询的实测进度以 [实施进度](../../../.trellis/research/11-23-fanwei-rest-mcp/implement.md) 为准。

## 连接形状

根 [extensions_config.example.json](../../../extensions_config.example.json) 已提供默认关闭的 `financial_budget` HTTP 条目。使用 `X-MCP-Auth-Token: $FINANCIAL_MCP_USER_TOKEN`，变量沿用既有名称，现在代表统一查询凭据；必须与 `query_token_file` 内容一致。发现专用凭据禁止调用，不能作为宿主调用凭据。不配置个人 `user_auth`。

示例回环地址适用于 Gateway 与桥接服务在同一主机的部署。容器部署须根据实际网络确认地址，不将回环地址当作其他容器。

## 已确认并应用的角色变更

本机当前启用原生 RBAC、fail_closed，已有 `finance`、`admin`、`user`、`guest`、`internal`、`aftersales`。用户已确认让 `finance` 调用，`admin` 沿用现有管理权限。以下规则已按精确名单合并到实际 `config.yaml`，没有改变任何账户的角色。

精确工具名：

- `financial_budget_get_budget_api_metadata`
- `financial_budget_search_budget_plans`
- `financial_budget_search_budget_executions`

在保留现有角色其他规则的基础上：将三个名字追加到 `finance.tools.allow`；为当前 `user` 和 `internal` 的通配 allow 追加三个精确 deny；`guest`、`aftersales` 当前显式 allow 不含这些工具，维持拒绝；`admin` 维持原来的 `allow: "*"`。不能用 `financial_budget_*` 代替精确名称，不能只配置 `mcp_servers` 权限。

若将来为其他角色使用通配 allow，须重新检查这三个工具的策略。routing 关键词仅影响选工具偏好，不改变权限。

## 验收与启用顺序

1. OA Header、响应、完整明细及空筛选查询验收通过。
2. 核对并确认上述角色变更，合并三个精确名字，不覆盖现有角色规则或其他 MCP 配置。
3. 独立服务在回环启动并显式开启业务；Gateway 使用现有环境中的查询凭据，实际 MCP 条目启用。
4. 验证 Gateway 目录与调用：finance/admin 正例，user/guest/internal/aftersales 反例；主 Agent、子 Agent 均须在传输前拒绝未授权调用。真实登录身份另行验收，不能把合成角色上下文当作登录验收。

本轮实际角色/运行配置及预算服务启动已获用户确认并执行。后续数据库迁移需独立确认，不能从服务启动授权推定。回滚时先禁用该 MCP 条目，再将业务关闭并停止桥接服务；不修改 OA 数据。

## 2026-11-24 实际启用与验收

- finance.tools.allow 追加三个精确名字；user/internal.tools.deny 各追加三个名字。admin、guest、aftersales 规则保持原值；已验证其他 YAML/JSON 内容语义不变。
- extensions_config.json 新增 enabled=true 的 financial_budget，静态查询凭据使用既有环境变量引用，无 user_auth。修改使用现有双锁和原子写入帮助函数，没有覆盖其他 MCP/skills。
- 本地 TOML business_queries_enabled=true；预算服务监听 127.0.0.1:8766，/health=200 且报告已开启。后台 PID 记录 logs/financial-budget-mcp.pid，日志为 logs/financial-budget-mcp.log。未添加系统自启动。
- 使用宿主真实 get_mcp_tools_by_server 仅发现 financial_budget，恰好获得三个精确前缀工具；没有访问其他 MCP。
- 使用磁盘实际 AppConfig/原生 provider，finance/admin 各在 lead/subagent 中间件链真实调用两接口，共 8 次数据查询，均完整返回 1 主表与计划170/1、执行436/44/45明细；元数据也成功。
- user/guest/internal/aftersales/unknown/缺失角色目录为空，主/子 Agent 对三个工具均在传输前拒绝。角色上下文为显式测试值，不是浏览器登录会话；没有创建、提权或伪造任何实际用户登录。
- 相关原生角色/迁移离线检查为 28 passed、1 skipped；跳过的是缺少 TEST_POSTGRES_URI 的独立 PostgreSQL 迁移测试，实际应用数据库只做了 metadata/revision 读取。

## Gateway 与入口验收结果

用户独立确认迁移 A 后，Gateway 正常 bootstrap 已将现有 PostgreSQL deerflow schema 升至0058_merge_develop_main；新增8表及projects.memory存在，健康检查200。前端3100与Nginx8009按既有.env启动，统一入口 http://localhost:8009/login 返回200，匿名MCP/用户信息访问401，已有管理员初始化状态正常。迁移后上述真实loader/中间件调用链再次通过，详见 [GATEWAY_STARTUP.md](GATEWAY_STARTUP.md)。

当前仍未代验真实浏览器登录和模型对话：浏览器桥接没有可用会话，未创建用户、伪造登录或改变账户角色。请使用已具备finance/admin角色的账户登录统一入口验证预算提问。OA页面金额人工核对及开机自启动未实施；临时路由依赖已由连接级MSS修复。
