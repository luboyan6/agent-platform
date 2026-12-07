# 资金预算接口 Apipost 调试说明

本文记录两个 e-builder 自定义查询接口在 Apipost 中已跑通的填写方式。第 1、2 步取得令牌后，第 3 步查资金预算计划，第 4 步查资金预算执行明细。前一步的返回值是后一步的输入；两个业务接口可以共用同一次 `accessToken`。

| 接口 | 导出文档 | 路径后缀 |
| --- | --- | --- |
| 1.1 资金预算计划 | `F:\downloads\output\RestfulDocumentation` | `zjysjh` |
| 1.1 资金预算执行明细 | `F:\downloads\output\RestfulDocumentation1` | `zjyszxmx` |

两个接口的数据处理类型都是**获取数据**（查询），不是新建。

## 环境

文档和开放平台后台可以从 `http://58.58.113.220:20601` 打开。该地址上的开放平台域名信息把接口主机写成了内网 `192.168.8.230:10600`，但从当前调试环境访问这个内网地址时，端口能连上，HTTP 没有响应体，Apipost 会报错且实时响应为空。

下面请求的主机都用：

`http://58.58.113.220:20601/papi/openapi`

Apipost 的 Body 只有 `none`、`form-data`、`urlencoded`、`binary`、`msgpack`、`raw`。下面三个请求都选 **raw**，右侧格式选 **JSON**。选中 JSON 后会自动带上 `Content-Type: application/json`。不要选 form-data。认证页保持「无需认证」，令牌只放在本文写明的位置。

## 固定参数

| 参数 | 本次使用的值 | 从哪里来 |
| --- | --- | --- |
| corpid | `8aaf86a8ba9737fde308dd96235cc02a` | 后台管理中心 → 开放平台 → 开发者资料。本次授权已用这个值成功 |
| app_key | 开放平台里该应用审核通过后的 app_key | 后台管理中心 → 开放平台 → 应用 |
| app_secret | 同上，应用的 app_secret | 与 app_key 同一页 |
| operator | `1312675660963291137` | 人员 sysadmin 的 userid。导出文档里的 `5112849484828049659` 在本系统不存在 |

导出 Demo 里的 `corpid=6caeb52680ecddf055e83508c2f84371`、`app_key=c31767f0f4700bf6b098cdaafe2b5ac6` 是另一组示例，和上表不是同一套，不要混用。

`code` 有效 10 分钟，只能用一次。`accessToken` 默认有效 2 小时。到期后从第 1 步重做。对接说明写明不使用返回里的 `refreshToken` 续期。

## 1. 获取 code

- 方法：`POST`
- URL：`http://58.58.113.220:20601/papi/openapi/oauth2/authorize`
- Query、Path、认证、Cookie：不填
- Body：raw / JSON

```json
{
  "corpid": "8aaf86a8ba9737fde308dd96235cc02a",
  "response_type": "code",
  "state": ""
}
```

成功时 `errcode` 为 `"0"`。复制 `code` 的值。例如：

```json
{
  "errcode": "0",
  "errmsg": "success",
  "code": "这里是一次性授权码"
}
```

## 2. 换 accessToken

- 方法：`POST`
- URL：`http://58.58.113.220:20601/papi/openapi/oauth2/access_token`
- Body：raw / JSON

```json
{
  "app_key": "应用的app_key",
  "app_secret": "应用的app_secret",
  "grant_type": "authorization_code",
  "code": "第1步返回的code"
}
```

也可以把 Body 改成 **urlencoded**，参数名仍是 `app_key`、`app_secret`、`grant_type`、`code`。两种格式开放平台都接受。

成功时读取字段 **`accessToken`**（驼峰），不是 `access_token`。`expires_in` 为 `7200` 表示 7200 秒。

```json
{
  "errcode": "0",
  "errmsg": "success",
  "accessToken": "复制这一段",
  "refreshToken": "不要用它续期",
  "expires_in": 7200
}
```

## 3. 查询资金预算计划

- 方法：`POST`
- URL：`http://58.58.113.220:20601/papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList/zjysjh`
- Query 增加一行：参数名 `access_token`，参数值填第 2 步的 `accessToken`
- 也可以把令牌放到 Header，名称用 `accessToken`。Query 和 Header 只放一处
- Body：raw / JSON

查第一页、不加筛选条件时，Body 填：

```json
{
  "datajson": {
    "header": {
      "operator": "1312675660963291137"
    },
    "pageInfo": {
      "pageNo": "1",
      "pageSize": "10"
    },
    "mainTable": {}
  }
}
```

`mainTable` 必须保留，并且写成空对象 `{}`。不要按导出示例把每个字段写成 `""`。

成功时 `datajson.status` 为 `true`，记录在 `datajson.datas`。每条包含：

- `mainTable`：主表。已核对能查到的一条是「资金预算计划-sysadmin 2026-11-20 16:50」，`creator` 为 sysadmin，`data_status` 为 `1`（已提交），`group_name` 为泰安市东岳工程劳务有限公司，`b_money_total` 为上报金额合计
- `detail1`：计划明细，例如科目、项目名称、上报金额
- `detail2`：调整金额、留存金额等。没有调整数据时可能不出现

不要改用标准接口 `/api/ebuilder/form/dataset/v2/getAllData`。那是另一套参数（顶层 `userid`、`header.objId`），不是这次发布的 `zjysjh` 接口。

## 筛选怎么填

发布文档里，「传入字段」的「是否主键」全部为「是」。这些字段是查询条件，多个条件同时生效（并且关系）。只填写要筛选的字段。

只查已提交：

```json
"mainTable": {
  "data_status": "1"
}
```

`data_status`：`0` 暂存，`1` 提交。

`time_type_label`：`1` 年，`2` 季，`3` 月，`4` 周，`5` 天。

日期：`begin_date`、`end_date` 用 `yyyy-MM-dd`；`update_time` 用 `yyyy-MM-dd HH:mm:ss`。

主表还能按这些主键筛选：`id`、`group_code`、`source_id`。

明细条件放在 `datajson` 下，和 `mainTable` 同级：

- `detail1`：`time_type_label`、`item_code`、`plan_item`、`cur_id`
- `detail2`：`budget_id`

`pageNo` 默认 1，`pageSize` 默认 10。

## 返回字段（主表）

`id`、`name`、`creator`、`create_time`、`update_time`、`updater`、`data_status`、`group_code`、`group_name`、`source_id`、`corp_name`、`begin_date`、`end_date`、`time_type_label`、`b_money_total`、`budget_man_dept`、`bz`。

人员字段按显示名称返回，例如 `creator` 为 `sysadmin`。下拉字段按选项值返回。

明细 `detail1` 常见字段：`item_code`、`item_name`、`plan_item`、`project_name`、`vesting_date`、`cur_id`、`b_money`、`project_contact`、`budget_money_year`、`project_limit`、`proj_budget_total`、`source_detail_id`，以及 `is_check_label`、`funds_nature_label`、`project_type_label`、`acq_type_label`、`is_addassets_label`。

选项值：是否类 `1` 是、`0` 否；资金性质 `1` 本级资金、`2` 上级资金、`3` 政府专债资金、`4` 贷款资金、`5` 其他资金；项目性质 `1` 经常性项目、`2` 一次性项目；采购方式 `1` 非采购、`2` 公开招标、`3` 单一来源采购、`4` 竞争性谈判、`5` 竞争性磋商、`6` 自行采购（询价采购）、`7` 直接采购。

## 已遇到的错误

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 发送失败，实时响应空白 | URL 使用了 `192.168.8.230:10600` | 主机改为 `58.58.113.220:20601`，路径保持 `/papi/openapi/...` |
| `HeaderError:operator在系统中无相应人员` | `operator` 用了导出示例 `5112849484828049659` | 改为 `1312675660963291137` |
| HTTP 200，`status` 为 `true`，`datas` 为 `[]` | `mainTable` 里的 `""` 被当成查询条件，要求这些主键字段同时为空 | `mainTable` 改为 `{}`，或只保留有值的条件 |
| `mainTable解析异常,请参照文档修正数据格式` | 请求里没有 `mainTable` 节点 | 加上 `"mainTable": {}` |
| code 换 token 失败 | code 已用过，或超过 10 分钟 | 重新调用第 1 步，用新的 `code` |
| 令牌失效 | `accessToken` 超过约 2 小时 | 从第 1 步重做 |

人员 ID 若以后换了账号，用当前 `access_token` 调用：

`GET http://58.58.113.220:20601/papi/openapi/user/v3/findAllUsers?access_token=令牌&page=1`

在返回的 `data` 里按 `name` 找到对应人，将其 `userid` 填入 `header.operator`。本次 sysadmin 的 `userid` 就是 `1312675660963291137`。

## 4. 查询资金预算执行明细

令牌用第 2 步的 `accessToken`，`operator` 与第 3 步相同。

- 方法：`POST`
- URL：`http://58.58.113.220:20601/papi/openapi/api/ebuilder/form/formdata/v2/getFormDataList/zjyszxmx`
- Query：参数名 `access_token`，参数值填 `accessToken`
- Body：raw / JSON

调试时 `pageSize` 用 `1`。这条接口会把每条主表下的三层明细一次返回，一条主表大约 180KB。Apipost 响应查看选 **原生**。用「美化」渲染时，界面会长时间转圈，看起来像没有返回。

```json
{
  "datajson": {
    "header": {
      "operator": "1312675660963291137"
    },
    "pageInfo": {
      "pageNo": "1",
      "pageSize": "1"
    },
    "mainTable": {}
  }
}
```

`header` 必须写在 `datajson` 里面。写到 `datajson` 外面时，大约 100 毫秒就返回 `HeaderError:header节点未找到`，不会带出明细。`mainTable` 仍然写成 `{}`，不要按导出示例把 `jhkssj`、`jtshxym` 等字段填成 `""`。

已核对的结果：当前一共 2 条主表。`pageSize` 为 `1` 时约 0.6 秒、约 181KB；`pageSize` 为 `10` 时两条都会返回，约 1.3 秒、约 339KB。

| 主表 id | 标题 | detail1 | detail2 | detail3 |
| --- | --- | --- | --- | --- |
| `1338638716816130054` | 资金预算执行明细-sysadmin 2026-11-20 17:06 | 约 436 行 | 44 行 | 45 行 |
| `1338681803735105542` | 资金预算执行明细-sysadmin 2026-11-20 17:06 | 约 433 行 | 5 行 | 5 行 |

返回结构：

- `mainTable`：主表。`data_status` 为 `1` 表示已提交
- `detail1`：科目执行汇总，例如科目代码、上报金额、剩余额度、执行比例
- `detail2`：执行流水，例如执行日期、执行金额、单据号、收款人
- `detail3`：审批记录，例如审批人、审批时间、审批意见

### 执行明细的筛选字段

传入字段的「是否主键」都是「是」，多个条件同时生效。只填有值的字段。

主表 `mainTable`：`id`、`update_time`（`yyyy-MM-dd HH:mm:ss`）、`data_status`（`0` 暂存，`1` 提交）、`jtshxym`（集团社会信用码）、`time_type_label`（`1` 年，`2` 季，`3` 月，`4` 周，`5` 天）、`zjid`（主键 ID）、`jhkssj`（计划开始时间）、`jhjssj`（计划结束时间）。后两个在本接口里是字符串，不是日期类型。

和 `mainTable` 同级的明细条件：

- `detail1`：`kmdm`（科目代码）、`bb`（币别）
- `detail2`：`inner_sign_label`（`1` 内转，`0` 非内转）、`status_label`（`0` 暂存，`11` 待审批，`95` 审批通过）、`source_process_id`（执行流水 ID）、`zxrq`（执行日期）、`djh`（单据号）

按某一条主表缩小结果时：

```json
"mainTable": {
  "id": "1338638716816130054"
}
```

### 执行明细的返回字段

主表：`id`、`name`、`creator`、`create_time`、`update_time`、`updater`、`data_status`、`jtshxym`、`jtmc`、`time_type_label`、`zjid`、`dw`、`jhkssj`、`jhjssj`。

`detail1`：`source_detail_id`、`kmdm`、`kmmc`、`bb`、`kmxsjb`、`sbje`、`zjjeyzj`、`zjjezt`、`nbzx`、`nbzxzt`、`wbzx`、`wbzxzt`、`jhsbhjje`、`syed`、`syedzb`、`zxbl`、`wcl`、`bz`。

`detail2`：`inner_sign_label`、`status_label`、`acq_type_label`、`funds_nature_label`、`source_process_id`、`zxrq`、`zxje`、`djh`、`skr`、`xjlxm`、`kmyermb`、`sjkmye`、`dkmye`、`zxjermb`、`hl`。采购方式和资金性质的选项值与第 3 步相同。

`detail3`：`approve_type_label`（`1` 审批通过，`2` 打回上一级，`3` 打回制单）、`source_approval_id`、`source_process_id`、`spr`、`spsj`、`spyj`。

### 执行明细已遇到的问题

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 发送后长时间没有明细，或很快返回 `HeaderError:header节点未找到` | `header` 写在 `datajson` 外面 | 把 `header` 移进 `datajson`，与 `mainTable`、`pageInfo` 同级 |
| Apipost 一直转圈，像没有响应 | `pageSize` 为 10，再叠加响应「美化」。每条主表含 400 行以上科目明细 | `pageSize` 改为 `1`，响应查看改为「原生」 |
| `status` 为 `true` 但 `datas` 为 `[]` | 主键字段填了 `""` | `mainTable` 改为 `{}` |
