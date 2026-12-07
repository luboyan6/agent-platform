# 财务资金预算 MCP 当前合同

## 实现与来源

2026-11-27：返回列按新版 REST 文档更新，计划 31 项、执行 44 项。用户确认两个接口各仅开放四个主表查询条件：source_id、corp_name、begin_date、end_date；不开放明细查询条件。真实 OA 仍附带五个明细节点的技术 id，用户确认改为校验并隐藏：仅各 detail 节点允许该额外字段，按字符串/精确整数校验，工具输出及输出 Schema 均省略；主表 id 和其他旧字段仍拒绝，不提供别名兼容。本轮真实验收见 [NETWORK_ACCEPTANCE.md](NETWORK_ACCEPTANCE.md)。

2026-11-25 运行核对：本机 8766 无监听；使用现有配置直接运行新版计划空筛选检查返回 `UPSTREAM_TIMEOUT`，未取得可用响应，执行接口未继续实测。本轮未启动服务或改网络配置；源码/离线 SDK 合同已完成，真实 OA 与运行服务验收未完成。

字段来源为当前导航下的 [计划接口页](../../../docs/RestfulDocumentation/html/1339861962030907392.html) 与 [执行接口页](../../../docs/RestfulDocumentation1/html/1339861068669321221.html)，完整逐列清单与调用示例见 [api-inventory.md](../../../.trellis/research/11-23-fanwei-rest-mcp/research/api-inventory.md)。不复制原文凭据或人员数据，不使用通用 getAllData 参数与包装。

| 工具 | 上游路径（均 POST） | 启用条件 |
| --- | --- | --- |
| get_budget_api_metadata | 不请求 OA | 始终注册，统一查询凭据可调用 |
| search_budget_plans | /papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList/zjysjh | 本地 TOML business_queries_enabled=true |
| search_budget_executions | /papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList/zjyszxmx | 同上 |

开启查询要求应用私密 JSON 与统一数字 operator。元数据与 `/health` 报告的是配置启用状态，不是 OA 在线健康。health 不主动查财务数据，元数据不暴露地址、operator 或凭据。

## 请求、响应与类型

### 2026-12-02 中文展示投影

两个业务工具的模型可见 JSON 和结构化结果新增 `presentation`，由 `presentation.py` 统一生成：中文查询条件、北京时间、业务提示、主表字段、明细表（中文标题、说明、表头、单元格和剩余条数）及简短数据说明。原始 `records/full_records/page/source/applied_filters/detail_pages/warnings/scan` 保留现有含义与精度，仍用于关联、续取和追溯。该字段不添加 OA 请求、权限或汇总能力。

补全改造另增加结构化附件专用的 `full_presentation`，覆盖本次主记录的完整中文明细，和 `full_records` 一起排除在模型文本之外。预算扩展可经宿主获准 MCP 调用读取完整附件，在用户与当前对话隔离的有限缓存中，按各明细独立续查、精确排序/筛选并直接回答中文结果；它不贡献浏览器页面、actions 或结果卡片，报告仍使用已有 skill 和对话附件流程；不要求模型看到或转写完整附件。它不是跨主表全量取数，也不代表一致快照。

两路查询新增可选 `detail_offsets`：节点名称到非负整数偏移的映射，计划允许 detail1/detail2，执行另允许 detail3；未知节点和非法值拒绝。指定节点覆盖 `detail_offset`，未指定节点仍沿用原偏移；既有调用方不传此项时行为不变。逐节点 `detail_pages` 继续回显实际偏移、返回/剩余数及续取位置，不新增上游明细筛选或突破 512 KiB 上限。

展示投影不含 `id/source_id/source_detail_id/source_process_id/source_approval_id/budget_id`。表头复用当前响应模型的中文说明，已知选项从同一模型的 OA 字典说明取得，包括返回数字代码的 `*_label`；计划主表周期复用执行主表已知周期字典。周期显示年度、季度等计划名称，科目显示级别为“第几级”，不当作状态枚举。未知数字/ASCII 选项显示“待核对”，OA 已返回的中文标签保留。当前预算集成的 CN/CNY 依用户确认统一显示人民币（CNY），未知币别显示待核对；原始码值不变。

金额以 Decimal 四舍五入显示千分位、两位小数，不经 float；仅展示舍入，不改变原始字符串。比例沿用 OA 原值，不假设其单位。null/未返回值显示“—”，空字符串显示“未提供”，零金额显示“0.00”。空数组、未展示明细、偏移已到末尾、缺失节点、OA 返回全空白业务行分别提示，不把空字段推断为权限不足或无记录。单位总执行额和总体执行率仍因多级科目加总口径未核实而不计算；局部零值不表示没有执行。

明细节点显示“预算科目明细”“预算调整信息”或“科目执行汇总”“执行流水”“审批记录”。当前切片使用 OA 返回顺序，明确不是金额排名。展示仅投影模型实际可见行；10,000 字符预算包含原始切片与中文展示，裁减任一行后同时重建中文投影并更新续取元数据，不从 `full_records` 偷取被裁行。增加中文展示可能减少单次可见行数，现有采集器继续自适应续取。

工具描述要求普通答案使用中文投影；可选[预算对话分析扩展](../../../examples/deerflow-extension-budget/README.md)通过获准的内部模型工具直接返回中文明细与范围；没有预算页面或结果卡片，普通查询已完成真实 finance 对话验收，完整年度报告模型采集与 OA 页面核账仍待验证。原始技术 JSON 留在工具详情、隐藏追溯及已有报告路径，不增加正文替换过滤器。权限拒绝/目录缺失的业务提示由预算技能与扩展区分，服务无法转换根本没有到达本工具的调用。2026-12-02 用户确认单位级指标暂不汇总、没有单位映射资料；不猜公式、简称或流水科目关系。实施范围与证据见[展示改进记录](../../../.trellis/research/11-27-budget-analysis/display-improvements.md)。

### 原始查询合同（未指定 detail_offsets 时的兼容行为）

工具参数为 filters（可省略）、page_no（默认 1）、page_size（默认 1，最大 2）。filters 使用文档原节点，节点与字段均严格限制：

| 工具 | filters 节点 | 允许字段 |
| --- | --- | --- |
| search_budget_plans | mainTable | source_id、corp_name、begin_date、end_date |
| search_budget_executions | mainTable | source_id、corp_name、begin_date、end_date |

四个条件及 mainTable 均可省略，计划与执行均不接受 detail1/detail2 明细查询条件。未知字段、旧平铺条件、身份、自由 URL、显式 null、空字符串与非法输入枚举拒绝。source_id 是非空字符串，最多 200 字符，不推定仅含数字；计划日期严格 yyyy-MM-dd，执行日期为 String，不推定范围；计划与执行均无明细筛选。

请求固定 Content-Type: application/json，body 的 datajson 为对象，header/operator、mainTable、pageInfo 同级。未提供的 begin_date 和 end_date 分别填入北京时间当年 01-01 和 12-31；已提供的日期原样使用，source_id 和 corp_name 缺省不发送，分页转字符串。operator 只取服务配置的统一 OA 查询身份，令牌只放 accessToken Header。

响应固定顶层 datajson.status 为 JSON 布尔值：true 解析 datas 数组，false 报业务错误；字符串 "true" 或未知包络拒绝。每条记录有 mainTable；计划有 detail1、可缺失的 detail2；执行必须有 detail1/detail2/detail3。缺失、显式 null、空字符串、零保持区别；未知字段、字段包装或畸形明细显式失败，不递归寻找 datas 或丢弃字段。

上游响应模型覆盖新版计划 31、执行 44 业务字段（按节点计数），另校验并隐藏实测存在的五个明细技术 id；执行审批节点中的 source_approval_id/source_process_id 校验后从输出中省略，执行流水节点的 source_process_id 保留。计划 detail2.budget_id 为返回字段，不是查询条件；计划 mainTable.time_type 为 String，执行 mainTable.time_type 为 Select。金额精确转字符串，JSON 小数以 Decimal 解析，禁止 float 中转；String/Select 字段接收字符串或精确整数，布尔值和嵌套包装拒绝。未知返回枚举按节点模型保留原代码并给警告；未知输入枚举拒绝。字段名按原文保留，包括 remaining_quata、item_natual_bal、process_natual_money。

结构化输出为 records、page、source、applied_filters、detail_pages、warnings。普通查询的主表 total/has_more 为 null；后台扫描完成后仅提供该次扫描集合的计数；可递增 page_no 到空页，但上游未保证快照稳定。各主记录每个明细节点按 detail_offset（默认 0）、detail_limit（默认 20、范围 0–200）分别返回切片；detail_limit=0 为仅主表输出，明细数组为空、remaining 是当前偏移后的剩余数量、next_offset 为 null；如需明细须设置正数 limit 并明确 offset；detail_pages 列明 record_index、node、offset、returned、remaining 和 next_offset。续取须保持主表页码、筛选条件与 detail_limit，按目标节点 next_offset 再次查询；重新请求上游的数据可能变化。每次各节点共用一个偏移，超过当前节点总数时 returned 和 remaining 均为 0。MCP 文本和 structuredContent.applied_filters 均展示实际使用的日期。续页或续取明细时显式传入 applied_filters 中的日期，避免跨年后默认值变化。日期为计划开始/结束字段的等值条件，不是区间上下界；本轮全年命中、改任一日期为月份日期即为空的对照见网络验收。空页不自动重试、翻页或放宽条件，先展示 applied_filters 并向用户确认。

上游 HTTP 响应在解析前仍有硬上限，超限报 RESULT_TOO_LARGE，无法给出准确剩余数量；detail_offset/limit 包括0不能缩小上游响应。page_size 最大2是参数上限，不保证数据量、响应大小或请求时间满足限额。当 page_size=2 超限时，经框架错误通道报告 RESULT_TOO_LARGE，并提示用户原页 N 可按相同条件、page_size=1 依次查询 2N−1 与 2N；页码换算依赖上游排序及数据稳定；跨页大小排序尚未验证，拆分可能重复或遗漏，不自动查询、不返回部分数据。省略日期时跨年应先确认实际日期。单条主记录超限提示联系管理员，减少 detail_limit 无效。

## 模型可见结果

查询成功时，结构化结果 `records` 包含本次模型可见的主表和明细切片，`full_records` 保留本页主表的完整子表；`content` 只包含摘要和不含 `full_records` 的有界 JSON。普通查询及未完成扫描的主表总数、剩余主表条数、剩余页数未知，不推断为零；完成扫描后只展示该次扫描集合的计数。`detail_pages` 记录模型可见切片的返回数、剩余数和续取偏移。

模型 JSON 最多 10,000 字符，超出时逐行缩减切片并同步更新分页信息；结构化 `full_records` 仍完整。若没有明细行可缩减仍超限，显式报 `MODEL_CONTENT_TOO_LARGE`。单节点未能展示任何明细时 `next_offset` 为 null，提示缩小其他输出或联系管理员，不用同一参数无限重试。模型不能声称看过只存在于附件的明细。字符限制不等同严格 token 限制，宿主仍有自己的上下文和输出预算；单条上游响应超过 512 KiB 时仍明确报错，不承诺任意记录都能返回。

## 按需后台扫描（B 模式）

普通查询不增加全量读取。需要统计时，仍调用原计划或执行工具，首次使用 `start_scan=true,page_no=1,page_size=1`：先读取并返回首条主表及原有小明细切片，返回 `scan.scan_id`，后台按固定条件和已补全日期逐页读取。无需新增MCP工具或角色权限。

后续同一工具带 `scan_id`、`page_size=1` 读取该扫描的缓存；可省略filters，若提供则必须与扫描条件一致。`count_only=true` 只返回统计和分页信息，不返回记录；不循环轮询，用户下次需要时再查看；当前没有主动推送完成通知。`page_no` 指本次扫描集合中的第几条，已扫描到的记录可立即读取；尚未扫描到时返回空切片和running，不能解释为OA无数据。

`scan.status=running/failed` 只有 `scanned_records` 和已扫描子表 `detail_counts`，`page.total` 仍为空；失败的error_code说明上游超限/超时、重复或缺失主表ID、缓存容量或页数限制。只有读到终止空页才标complete，返回本次扫描集合的total、has_more和当前page_no之后的remaining_records/remaining_pages。计数查询也按指定page_no计算其后的剩余量，不追踪用户是否真的看过记录。OA无一致快照，扫描期间变动仍可能遗漏，`snapshot_consistent=false`；重复主表ID会停止统计，不能据去重后的部分记录宣称扫描完成。

后台每次读取1条主表并统计全部子表，原512 KiB单响应上限、30/45秒请求/工具预算不变；同时最多1个后台OA读取。单扫描最长120秒（含排队）、最多200个上游页；最多保留4个扫描，所有缓存序列化记录合计最多8 MiB，10分钟后过期，服务重启丢失。该字节上限不是整个进程RSS上限；解析时仍有有界临时开销。快照仅保存在服务内存，不写磁盘或业务日志；HTTP无状态请求共享ASGI进程生命周期中的查询客户端，服务关闭时取消并等待扫描后再关闭HTTP资源。

快照编号是随机引用而非个人权限，仍要求现有统一查询凭据及Gateway角色准入；当前统一OA身份模式不提供按个人账户隔离的缓存，不能把编号交给无预算权限用户。今后若切换个人OA授权，必须同步调整快照归属。

示例：首次 `{ "filters":{"mainTable":{"corp_name":"示例单位"}}, "start_scan":true }`；查看进度 `{ "scan_id":"返回的编号", "count_only":true }`；读取下一条 `{ "scan_id":"返回的编号", "page_no":2 }`。

## 认证与授权边界

应用凭据从 `FINANCIAL_BUDGET_APP_CREDENTIALS_FILE` 指向的 0600 私密 JSON 读取，含同一应用的 corpid/app_key/app_secret；这与 Gateway 登录 OIDC、MCP 入口凭据分别管理。

1. POST JSON /papi/openapi/oauth2/authorize，corpid、response_type=code、随机 state；校验字符串 errcode="0" 和 code。
2. POST JSON /papi/openapi/oauth2/access_token，app_key、app_secret、grant_type=authorization_code、code；校验 errcode="0"、accessToken、正有效期 expires_in。本服务将有效期上限限制为 86400 秒，拒绝布尔、字符串及非有限有效期。
3. Token 仅缓存在内存，以单调时钟计时并预留最多 60 秒（不超过有效期 10%）余量。单进程锁合并并发成功交换，到期重新取 code；不请求 refresh_token，不使用返回的 refreshToken。
4. code 交换传输结果不确定时报告 AUTH_STATE_UNCERTAIN，不重放 code。无已确认的提前失效业务码，因此不自动重试或因任意业务失败换 Token；401/403 明确报认证错误，排查后可重启清空缓存。

Gateway 通过现有原生 RBAC 对精确工具名控制目录和执行权限：financial_budget_get_budget_api_metadata、financial_budget_search_budget_plans、financial_budget_search_budget_executions。用户于 2026-11-24 明确改为角色准入、统一 OA 查询身份，取代此前按个人 OA 权限的方案。MCP 不配置 principal、allowed_groups 或 user_auth，不额外限制组织；实际可见数据由 OA 应用和配置中的 operator 决定。单位字段可作为可选业务筛选，不做返回组织白名单核验。

发现凭据只允许初始化、ping、tools/list，不能调用元数据或查询；统一查询凭据允许工具调用。后续 Gateway 的静态 X-MCP-Auth-Token 使用查询凭据完成目录与调用，角色检查在 Gateway 内执行。持有查询凭据可直接调用桥接服务，因此仅交给可信 Gateway/运维，不能发送给前端或模型；回环监听保持不变。撤销或轮换凭据需同步两端并重启。用户随后确认启用：实际连接、角色策略和预算后台进程已接入；用户随后单独确认数据库升级，Gateway现已健康启动，见文末。

## 模块与错误

| 模块 | 责任 |
| --- | --- |
| config.py | 严格 TOML、私密文件、应用及统一 operator、限额与启动校验 |
| auth.py | 请求级 caller、发现身份隔离、入口请求体上限/超时、查询身份准入 |
| upstream.py | 固定 origin HTTP 客户端、禁代理/重定向、响应上限、精确 JSON 与安全错误 |
| tokens.py | code 交换、到期重取、单进程并发合并，无刷新接口 |
| client.py | 预算固定路由、分页编码、完整模型解析 |
| models.py | 分节点输入与新版返回列、Decimal 金额、分页输出 |
| server.py | 按配置注册工具、请求 Context 身份、lifespan 关闭连接、有界摘要 |
| probe.py | 独立单页结构探测，不负责业务认证或生产解析 |

| 失败路径 | 安全结果 |
| --- | --- |
| 非法配置/秘密文件/重复入口凭据；启用业务却没有应用文件或 operator | 启动失败 ConfigError，不显示原值 |
| 缺失、重复、未知入口凭据 | HTTP 401 IDENTITY_UNMAPPED |
| 发现身份 tools/call | HTTP 403 FORBIDDEN |
| 畸形 JSON/batch；超过 64KiB 请求体；读取超过 5 秒 | HTTP 400 / 413 / 408 |
| 单页超过配置最大值 | INVALID_PAGE_SIZE |
| 网络/HTTP 失败、429、401/403、超时 | UPSTREAM_UNAVAILABLE / RATE_LIMITED / AUTH_REAUTHORIZATION_REQUIRED / UPSTREAM_TIMEOUT |
| HTTP 200 业务拒绝；包络或字段类型不符 | UPSTREAM_BUSINESS_ERROR / INVALID_UPSTREAM_RESPONSE |
| 上游响应超限 | RESULT_TOO_LARGE，不截断 |

默认上游响应限额 512KiB，全局并发 4，连接 5 秒、单次 HTTP 总预算 30 秒、含排队和认证的工具网络预算 45 秒。超时取消网络、释放许可。响应压缩被拒绝以限制解压风险；不自动重试、不跟随重定向、不使用环境代理。日志与异常不输出 URL 查询串、请求/响应体、Token 或人员/财务值。上游超时仅记录等待响应头/读取响应体阶段、耗时、已接收字节数及 MSS 配置，不能仅凭主页可达或空结果快速返回就归因 OA 处理慢。detail_offset/limit 是收到完整上游响应后的本地切片，不减少 OA 取数。

## G1 只读联调

从预计部署网络运行，使用获准应用的短期 Token 文件、统一 OA 查询身份。以下均为占位符，保存为 0600 的 probe.local.toml：

```toml
api_origin = "https://oa-test.example.invalid"
access_token_file = "/run/secrets/fanwei-test-access-token"
interface = "zjysjh"
operator = "10001"
corp_name = "示例单位"
datajson_encoding = "json-object"
pagination_encoding = "string"
page_no = 1
page_size = 1
```

```bash
uv run --locked --no-sync python -m financial_budget_mcp.probe probe.local.toml
```

当前基线固定 json-object/string。probe 保留 json-string/form/number 仅供显式诊断，不是生产自动兼容路线。每次仅发一个固定路由请求，Header 认证；最大页大小 10、响应上限 512KiB、网络总预算 20 秒，不重试、不跟随重定向、不读取环境代理、不执行 OAuth2。

报告只包含 HTTP/业务状态、节点类型、计数、单位匹配统计；不输出记录值。unit.scalar_match/wrapped_match 仅是结构观察，生产解析不接受包装；mismatch/unverifiable 非零必须排查。退出码 0 仅表示生成报告（也可能是业务拒绝），不能作为接口成功或授权验收证明。

上线前仍需：

1. 核实获批 origin/TLS 或受控网络，从独立服务部署环境验连通性；Apipost 的公网 HTTP 入口不能直接证明生产传输安全。
2. 验证随机 state、code 单次交换/过期、Token 类型/有效期、到期重取，分别验证两路 accessToken Header。保留脱敏完整成功/失败响应。
3. 核对直接字段、布尔 status、空值、缺失 detail2、日期、分页；若不符，按证据修订严格解析，不能静默兼容未知结构。
4. 使用统一 OA operator 验证空筛选及四个主表条件（含 source_id），并与 OA 页面核对金额和完整明细。
5. 后续宿主使用静态查询凭据及原生 RBAC，验收真实 Gateway 登录、精确三个前缀工具名、主/子 Agent 的角色准入正反例；不配置个人 user_auth。

环境录入与配置归属见 [environment.md](../../../.trellis/research/11-23-fanwei-rest-mcp/research/environment.md)。依赖沿用已锁定 MCP 1.x，不升级依赖或迁移 v2。

## 历史验收（截至 2026-11-24，旧版字段）

下列旧组织/ID 筛选和平台明细 id 验收不适用于新版查询合同；认证/路由操作保留为追溯。

2026-11-24 修正凭据后的实测：authorize / access_token 均 HTTP 200、errcode="0"；随机 state、code 交换、Token 类型与缓存复用通过。两条业务接口使用 accessToken Header 和合成 id=0 筛选，均返回布尔 status=true、datas=[]；无 header 节点的受控错误请求可立即返回结构化业务拒绝。

随后用户确认 Apipost 的 Query 方式能返回数据；本机对照 Header/Query，默认 HTTPX/curl 均超时。同一 stdlib 客户端默认协商 MSS=8948 时超时，建连前指定 MSS=536（有效 524）后，两种认证在两路均 HTTP 200、status=true；指定 MSS=1460（有效 1448）的 Header 也成功。计划一页 1 条主表、170/1 明细，响应 81262 字节；执行一页 1 条主表、436/44/45 明细，响应 181142 字节。真实 JSON 使用 Decimal 解析，补齐五个节点平台 id 后完整严格模型通过，未存储真实记录。

证据指向当前执行环境的 TCP 分段/路径 MTU，具体中间跳未定位。用户确认 A 后已新增仅针对 OA 地址的 MTU1500/advmss1460 临时路由。未修改的正式 HTTPX 两路第 1/2 页、组织与 ID 筛选均通过；两页记录不同。使用真实 OA 的临时回环 MCP 目录、两路结构化查询、发现凭据 403 和缺少凭据 401 均通过，临时服务已停止。正式 Header、30/45 秒预算和磁盘业务关闭状态不变，不加入 Query 回退。已执行网络修复及回滚见 [NETWORK_ACCEPTANCE.md](NETWORK_ACCEPTANCE.md)。真实 Gateway 登录/角色接入、更多边界条件与 OA 页面金额核对仍待验收。

根示例保持默认关闭；实际连接和角色规则已按用户确认启用，budget MCP 监听127.0.0.1:8766。宿主真实工具发现和主/子 Agent 中间件链已用实际磁盘配置、真实 MCP/OA验证：finance/admin 放行，其他现有/未知/缺失角色在传输前拒绝。测试使用显式角色上下文，真实 Gateway 登录待验收；没有修改账户角色。详见 [HOST_INTEGRATION.md](HOST_INTEGRATION.md)。

Gateway启动前预检发现数据库0053→0058待升级；用户独立确认迁移后，正常bootstrap已完成升级，8张新表和projects.memory存在，Gateway健康检查200。前端3100和Nginx8009按现有.env启动，统一入口 http://localhost:8009/login 为200，匿名MCP/用户信息访问401。真实浏览器登录/模型对话、OA页面金额核对仍未代验，见 [GATEWAY_STARTUP.md](GATEWAY_STARTUP.md)。

## 连接级 MSS 选项

默认tcp_max_segment_size=None；当前本地经2026-11-29用户确认已启用1460，以应对eth0失效后eth4/MTU9000导致的超时；2026-11-30路由再次走eth0，MSS仍启用。开启时在每次TCP建连前设置MSS，仅支持numeric-IP origin和TCP_MAXSEG平台，边界值536–1460，拒绝布尔/越界值。自定义传输仍通过HTTPX/httpcore池管理连接，保留TLS证书校验、超时、取消、关闭与响应上限；MockTransport测试覆盖保持可注入。transport.py只负责网络分段，不改变工具、身份或业务字段。证据见[最新网络验收](NETWORK_ACCEPTANCE.md#当前部署与预算分析恢复2026-11-30)。

此前临时OA路由曾丢失导致两次真实对话超时；现已撤除专用路由并通过真实查询链复验，预算查询不再依赖它。详情见 [NETWORK_ACCEPTANCE.md](NETWORK_ACCEPTANCE.md)，当前完整离线回归139 passed。

当前网络验收更新：标准HTTPX、tcp_max_segment_size=None、真实OA接口的分页/筛选与运行服务主子角色链均通过；生产网络配置资产位于deploy/wsl-oa-route.sh，系统安装及冷启动验收边界见NETWORK_ACCEPTANCE.md当前部署段。此前连接级补偿保留为可选能力，当前未启用。
