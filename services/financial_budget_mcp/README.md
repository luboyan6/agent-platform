# Financial budget MCP

2026-12-04：预算服务、包、MCP 服务标识和对应本地配置已改名为 `financial`。现有运行进程尚未随改名重启，新配置的实时调用尚未验收；历史认证迁移和第三方协议字段保持原样。

2026-12-02 展示改造：两路业务工具新增统一的中文 `presentation`，包含字段/字典翻译、业务明细标题、金额与空值格式、北京时间和空结果提示；内部编号只留原始技术数据。中文展示与实际可见切片同步受字符预算约束，原始精度、查询、权限和总数未知的约定不变。技能和本地报告已适配；当前运行进程尚未重启、真实对话展示未验收。见[展示合同](docs/API_CONTRACT.md#2026-12-02-中文展示投影)和[逐项实施状态](../../.trellis/research/11-27-budget-analysis/display-improvements.md)。

补全改造增加独立节点偏移 `detail_offsets`，以及仅在附件中的完整中文视图 `full_presentation`。可选[预算对话分析扩展](../../examples/deerflow-extension-budget/README.md)经宿主获准 MCP 能力处理完整附件，在对话直接回答中文明细、筛选、精确排序和逐科目对照，没有预算页面或卡片。缓存按用户与对话隔离并逐次重验权限；单位指标暂不汇总。普通答案限定当前完整计划，报告仍走已有采集/附件路径；源码、运行升级和真实模型验收状态见[实施记录](../../.trellis/research/11-27-budget-analysis/implement.md)。

2026-11-30当前状态：经批准的本地MSS1460配置已生效，预算取数及宿主完整采集/本地报告验收通过；此前eth0失效时默认连接超时的证据、恢复范围和剩余浏览器/OA核账项见[最新网络验收](docs/NETWORK_ACCEPTANCE.md#当前部署与预算分析恢复2026-11-30)。下文较早的MSS关闭和eth0部署描述为历史记录。

独立 Python 3.12+ / Streamable HTTP 只读服务，POSIX 单进程部署。Gateway 按角色控制工具调用，MCP 使用统一 OA 查询身份，不配置 principal 或 allowed_groups。

已按 [Apipost 调试说明](../../docs/资金预算计划-Apipost调试说明.md) 实现两项预算查询、Token 获取及到期重取。**业务查询默认关闭；两种认证及正式 HTTPX/临时真实 MCP 已验收；实际角色、预算服务与统一入口已启用；真实浏览器登录待验收。** 离线测试使用合成财务数据，不证明生产隔离已成立。

## 工具与协议

| 工具 | 行为 |
| --- | --- |
| `get_budget_api_metadata` | 不请求 OA，返回 Schema、启用状态、有效限额及限制 |
| `search_budget_plans` | 四个主表条件查询一页计划，返回 mainTable/detail1/detail2；无调整时保留 detail2 缺失 |
| `search_budget_executions` | 主表条件查询一页执行，返回 mainTable/detail1/detail2/detail3，明细按偏移分页 |

关闭业务时只注册元数据工具；显式开启后注册三个工具。发现身份只能初始化和列工具，不能调用任何工具。查询凭据对应配置中的统一 operator，不能从工具输入选择人员；角色判定由 Gateway 原生 RBAC 负责，MCP 不自行判断角色。

上游固定 JSON 对象 `datajson`，其中 header、mainTable、pageInfo 同级；页码和页大小编码为字符串。省略日期时分别补入北京时间当年 01-01 和 12-31；已提供的日期保持原样。不附加组织条件或返回组织白名单检查；可选 filters.mainTable.corp_name 为单位业务筛选。未指定单位时不额外限定组织，仍按页返回 OA 应用和统一 operator 可见的数据，不自动全量翻页。

认证为 `/papi/openapi/oauth2/authorize` → `/papi/openapi/oauth2/access_token`，只在内存缓存 accessToken，到期提前留余量后重新取 code，不调用 refresh_token。并发共享一次成功交换，交换不确定时不重放 code。业务只使用 `accessToken` header，不自动回退 query。没有已确认的提前失效错误码，因此不自动重试业务请求；遇到失败报告安全错误，排查后可重启清除缓存。

成功响应固定顶层 datajson.status 为 JSON 布尔 true、datas 为数组；错误、未知结构或额外字段显式拒绝，不兼容通用 getAllData 的包装。金额精确转为字符串，保留缺失/null/空字符串/零，不以 float 中转；未知返回选项保留原代码并给警告。total/has_more 为 null，不根据满页推定后续页。

当前输入/输出以 [新版字段清单与示例](../../.trellis/research/11-23-fanwei-rest-mcp/research/api-inventory.md) 为准：计划 4 条查询条件、31 返回列；执行 4 条查询条件、44 返回列。filters 按原节点分组：

- 计划：仅 mainTable（source_id/corp_name/begin_date/end_date）。
- 执行：仅 mainTable（source_id/corp_name/begin_date/end_date）。

四个条件和 filters 都可省略；显式 null 或空字符串仍会被拒绝。查询结果的文本和 applied_filters 展示实际日期，日期按计划开始/结束字段等值匹配，不是区间上下界；月份日期不会命中全年计划。例如查询单位的计划：`{"filters":{"mainTable":{"corp_name":"示例单位"}},"page_no":1,"page_size":1}`。计划日期校验 yyyy-MM-dd；执行日期保留 String，不推定范围。旧版参数/拼音返回列仍拒绝；真实 OA 附带的五个明细技术 id 按用户确认仅校验并隐藏，不作为业务 ID 输出，无兼容别名。计划与执行均不支持明细查询条件；执行日期区间、自动翻页、跨页快照、汇总和审批操作未开放。

## 按需后台统计

需要总数时首次设置`start_scan=true,page_no=1,page_size=1`，先返回首条，后台逐条读取并统计主子表。随后携带返回的`scan_id`查看进度或按page_no读取同一份缓存；`count_only=true`只回计数。普通查询保持原行为，不为每个问题自动全量扫描。running/failed只显示已扫描数，complete才显示本次扫描集合的total及当前页之后的剩余数/页数。OA数据可变，不是数据库一致快照。

扫描有120秒、200上游页、最多4个扫描、合计8 MiB序列化缓存、10分钟过期等限制；这些是资源上限，不承诺任意规模都能统计完成。单页512 KiB保护不变，服务重启丢失扫描，失败不得视为完成。客户端不循环轮询；用户下次需要时用同一编号查询。原工具名和角色准入不变，跨用户隔离仍遵守当前统一OA身份边界。详见[扫描合同](docs/API_CONTRACT.md#按需后台扫描b-模式)。

## 结果分页与 Agent 提示

每次最多查询2条主表；结构化结果 `full_records` 保留本次完整子表，模型可见的JSON只含主表及受10,000字符预算约束的明细切片。超出预算时按完整行缩减并更新剩余数、续取偏移；单条上游响应超过512 KiB仍报错。主表总数与剩余主表条数/页数未知，不可猜测。此前两个预算工具的本地30,000字符宿主外化阈值仍保留；字符预算不等同模型token预算。详见[接口合同](docs/API_CONTRACT.md)。

本地Gateway的`config.yaml`仅增加以下精确工具覆盖（合并到已有`tool_output`，保留其他设置；变更后重启Gateway）：

```yaml
tool_output:
  tool_overrides:
    financial_budget_search_budget_plans: 30000
    financial_budget_search_budget_executions: 30000
```

主表按 `page_no`、`page_size` 分页，上游未提供已验证总数或后续页标志，`total`/`has_more` 为 null；可保持筛选条件和每页大小递增页码，直到空页，数据变化时不能保证跨次快照一致。`applied_filters` 回显实际使用的条件，包括自动补全的日期。

每条主记录的各明细节点分别按 `detail_offset`（默认 0）和 `detail_limit`（默认 20、范围 0–200）截断；设为0仅输出主表、空明细数组及偏移后剩余数，next_offset为null，如需明细须设为正数并指定偏移。仅主表模式仍需接收OA全量明细，不能规避上游响应大小上限；`detail_pages` 逐节点报告主记录下标、返回数、剩余数、`next_offset`。续取时显式带上 applied_filters 的日期并固定主表页码、筛选条件和明细限制，传入对应节点的 `next_offset`；不同节点使用相同偏移，须按需分别续取。每次续取都重新请求上游，数据可能变化。超过上游响应硬上限时无法读取或计算数量，减小主表页大小或使用主表条件收窄；page_size=2 超限时，框架会向模型返回明确错误和拆页提示：原第 N 页可按相同条件以 page_size=1 查询第 2N−1、2N 页；跨页大小排序一致性尚未验证，数据变化时可能重复或遗漏，不自动重试。单条主记录超限需管理员处理。

审批记录中的技术标识 `source_approval_id`、`source_process_id` 仅用于校验上游，输出中省略；审批人 `approver` 和业务内容保留；流水节点的 `source_process_id` 和其他新增业务 ID 按文档返回，但不能用审批节点输出 ID 关联流水。数字金额保持精确字符串。错误返回保留错误码并提供处理建议；参数校验错误由 MCP SDK 报告字段路径和约束。

## 配置与启动

从仓库提供的模板准备本地配置：

- [config.example.toml](config.example.toml) → config.local.toml：api_origin、发现/查询凭据文件及统一 operator。api_origin 只含 origin，不含 /papi/openapi 后缀。
- [app-credentials.example.json](app-credentials.example.json) → 私密应用 JSON：同一获批应用的 corpid、app_key、app_secret。不要使用模板值或导出 Demo 的认证值。
- 发现和统一查询 MCP 凭据分别保存为独立随机字符串文件（16–4096 个非空白可打印 ASCII 字符）。应用 JSON 与凭据文件均须为私密常规文件，权限 0600，入口凭据文件路径为绝对路径；应用 JSON 路径可以相对于服务进程工作目录。

独立服务读取两个环境变量：

```dotenv
FINANCIAL_BUDGET_CONFIG=services/financial_budget_mcp/config.local.toml
FINANCIAL_BUDGET_APP_CREDENTIALS_FILE=services/financial_budget_mcp/app-credentials.json
```

上述相对路径以仓库根目录作为进程工作目录；第二项仅在开启业务时必需；只提供路径，不在环境中放 OA 秘密或 Token。服务不自动加载根 `.env`，需由部署者把上述变量注入独立进程。本地已填写的 `FINANCIAL_MCP_DISCOVERY_TOKEN` / `FINANCIAL_MCP_USER_TOKEN` 分别对应发现/统一查询文件；后者沿用既有变量名，不再表示个人绑定。后续宿主静态 headers 使用查询凭据完成发现和调用，不配置 user_auth；专用发现凭据仅供只读目录诊断；它们不是 OA 凭据。既有 `FANWEI_OIDC_*` 用于登录，不复用。

完整来源、配置归属与待填项见 [环境录入清单](../../.trellis/research/11-23-fanwei-rest-mcp/research/environment.md)。本地准备好依赖与配置后，在项目根目录执行：

```bash
make financial-budget
```

该命令从根目录 `.env` 加载配置，使用服务已有的虚拟环境前台运行；看到 `Uvicorn running on ...` 才表示监听成功，按 Ctrl+C 停止。默认可另开终端运行 `curl --noproxy '*' http://127.0.0.1:8766/health`，`status: ok` 仅表示服务存活，`business_queries_enabled` 反映业务开关；健康检查不访问 OA。自定义监听地址以启动日志为准。它不启动 Gateway 和前端，也不自动安装依赖。

默认 `business_queries_enabled=false`，只提供元数据且不会连接 OA。受控联调前核实应用及统一 OA 身份权限，再在本地 TOML 显式设置 true 并重启。缺少应用文件或 operator 时启动失败。不会自动启用宿主连接或修改角色。

默认监听 127.0.0.1:8766；`allow_remote_bind=true` 只允许非回环监听，不配置 TLS 或 SDK Host/Origin 规则。远程部署另需受控反代及验证。`GET /health` 无需认证，仅返回存活及配置启用状态，不请求 OA、不表示业务就绪。其余 `/mcp` 始终要求唯一 X-MCP-Auth-Token。

## 限额、验证与回滚

默认每页 1 条，参数最大 2 条；实际可返回数受 OA 数据大小和超时限制，不保证每页10条成功；默认响应硬上限 512KiB，超限返回 RESULT_TOO_LARGE，若响应超限则报错，无法计算未读取数据的数量。全局并发 4；连接预算 5 秒、每个 HTTP 请求总预算 30 秒、含排队和认证的工具网络预算 45 秒。配置可收紧。HTTP 不跟随重定向、不使用环境代理、不开启请求体日志，也不自动重试。上游压缩响应被拒绝，避免绕过响应限额。

```bash
uv run --locked --no-sync ruff check src tests
uv run --locked --no-sync ruff format --check src tests
uv run --locked --no-sync pytest -q
uv build --no-sources
```

真实本机 MCP SDK 测试需要本机临时端口；OA 测试使用 MockTransport，不连接真实网络、不读取开发者凭据。G1 独立探测及上线验收见 [API_CONTRACT.md](docs/API_CONTRACT.md)。

撤回查询时将本地 business_queries_enabled 设为 false 并重启；未来宿主接入后，还须禁用该精确 MCP 条目并按现有规则刷新目录。凭据轮换/撤销需更新两端并重启；不承诺外部重放会自动查询 Gateway 账户状态。停止服务不影响 OA 数据。

## 当前验证与运行状态（2026-11-27）

已按用户确认恢复缺失的OA专用eth0路由，并校验、隐藏实际OA附带的五个明细技术id。默认HTTPX/MSS关闭时计划和执行均可取得非空结果；实际运行MCP直连的两路查询、明细续取、第2页空页、金额与报告一致性及发现凭据拒绝通过。196项离线测试和Ruff/格式检查通过。网页错误展示和工具提升恢复为独立宿主问题；浏览器复验、OA页面逐项核账、真实无权限账户反例和路由丢失原因尚未确认。完整对照、条数、限制与恢复方式见[本轮网络及响应验收](docs/NETWORK_ACCEPTANCE.md#2026-11-27-超时复发与新版响应修复)。

## 历史新版验证状态（2026-11-25）

新版源码已有 183 项离线测试通过，含直接读取两份新 HTML 核对全部查询/返回字段、精确金额、节点枚举、旧字段拒绝及真实 MCP SDK。新版 OA 条件匹配/返回明细语义和运行服务的新 Schema 尚待验收；以下历史调用结果不能代替新版验收。

2026-11-25 运行核对：本机 8766 无监听；使用现有配置直接运行新版计划空筛选检查返回 `UPSTREAM_TIMEOUT`，未取得可用响应，执行接口未继续实测。本轮未启动服务或改网络配置；源码/离线 SDK 合同已完成，真实 OA 与运行服务验收未完成。

## 历史联调状态（2026-11-24，旧版字段）

修正应用凭据后，authorize / access_token 均 HTTP 200、errcode="0"，随机 state、字符串 accessToken、整数 expires_in 和缓存复用通过。两条接口使用 accessToken Header 与合成 id=0 均成功返回布尔 status=true、datas=[]。没有持久化 Token 或财务记录。

空筛选超时已定位到当前执行环境的 TCP 分段条件：同一客户端默认 MSS=8948 超时，建连前指定 MSS=536 或 1460 后成功。Header 与 Query 两种方式在两项接口均 HTTP 200、status=true；计划 1 条主表及 170/1 条明细，执行 1 条主表及 436/44/45 条明细。五个明细节点的平台 id 已补入严格模型并通过真实响应解析；133 项离线测试、Ruff/格式检查通过。

用户确认 A 后已新增仅针对 OA 的临时路由（MTU 1500、advmss 1460），正式 HTTPX 的两路空筛选/第 2 页/组织/ID 查询以及临时真实 MCP 验收均通过。正式客户端仍使用 Header，不添加 Query 回退，正式超时不变；路由验收阶段的临时 MCP 已停止。用户随后确认宿主启用，本地业务现已开启，预算 MCP 在回环 8766 后台运行。此为历史路由修复；当前已启用连接级MSS并撤除该路由，预算查询不再依赖临时路由，证据见 [网络验收](docs/NETWORK_ACCEPTANCE.md)。

根示例保持默认关闭；实际 extensions_config.json 已启用 financial_budget，finance/admin 可调用，其他现有角色拒绝。磁盘实际角色/连接与运行服务已通过宿主工具发现和主/子 Agent 中间件真实调用验证；测试角色上下文不等于真实登录验收。用户独立确认迁移后，现有数据库已升级0058，Gateway健康检查200；前端和Nginx也按既有配置启动，入口为 http://localhost:8009 。[升级与验收记录](docs/GATEWAY_STARTUP.md)区分已验证的真实调用链和未代验的浏览器登录/模型对话。详见[宿主接入状态](docs/HOST_INTEGRATION.md)。

2026-11-27 曾再次缺失 OA 专用路由，走 eth4/MTU9000 时两路超时；用户确认后已恢复既有路由。当前正式网络：OA静态路由走eth0的真实网关（当前192.168.20.254、MTU1500），安装脚本及WSL boot.command已持久配置；当前tcp_max_segment_size=None，已关闭连接级补偿并用标准HTTPX/真实MCP复验。路由恢复命令和幂等性已验证，整机冷启动自动执行尚未实测。详情以[网络验收](docs/NETWORK_ACCEPTANCE.md)当前部署段为准，历史eth4临时路由不再使用。

# make financial-budget
