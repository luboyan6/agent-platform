# 202 基础版发布

应用以开发工作区为准。镜像从相同的前后端源码、Dockerfile 和锁文件构建。运行配置直接复制根目录的 `config.yaml`、`extensions_config.json`、`.env`，不另写模板、不筛选功能或修改配置值。配置变化本身无需重建应用镜像。

在仓库根目录运行 `bash deploy/internal-base/package.sh`。生成的私密包包含真实凭据，仅通过受控通道传输到受限目录。禁止提交、公开分享或输出渲染后的 Compose 配置。包内的 runtime/.env 供应用加载，服务器项目根目录的 .env 只用于 Compose 插值。两者不可互相覆盖。

## 已运行的 202 项目

将私密包放在 /data/project-deployment/agent/internal-base。由能读取现有项目 .env 的部署用户操作。保留原项目、原数据库、原有端口和密钥，不运行 prepare.py。下面的 RELEASE 替换为该包的 release-日期-时间 目录名。

```sh
cd /data/project-deployment/agent/internal-base
umask 077
RELEASE=release-YYYYMMDD-HHMMSS
test ! -e "$RELEASE" && tar -xzf "xiaoe-internal-$RELEASE.tar.gz"
docker compose -f docker-compose.yml -f "$RELEASE/upgrade.yml" config --quiet
```

覆盖文件保留原 Compose 为数据库、Redis、Langfuse 和内部服务设置的连接信息。应用原始文件保持不变。旧的模型、沙箱和前端认证变量不再覆盖应用文件。本次 202 部署保留泛微 OIDC 原配置，跳过回调登记核对及单点登录验收。普通登录仍需验证公开地址与可信来源。开发配置中的 MCP 状态一并保留。发布前核对当前分支功能要求及浏览器运行依赖。

仅在确认切换后执行下列命令。运行期间始终带上相同的两个 -f 参数，避免下次重建恢复旧配置。

```sh
docker compose -f docker-compose.yml -f "$RELEASE/upgrade.yml" up -d --no-deps --wait gateway frontend
docker compose -f docker-compose.yml -f "$RELEASE/upgrade.yml" ps
```

首次从旧版回滚时在原项目目录仅用原 docker-compose.yml 重建这两个服务。不要删除卷。后续版本回滚应指定此前的 upgrade.yml。

## 新建独立环境

仅在全新项目目录使用包内 docker-compose.yml、init.sql 和 prepare.py。prepare.py 只生成独立基础设施凭据，需填写 Langfuse 管理员邮箱。不要在已有 202 项目中执行新装流程。首次启动会初始化数据库，须先确认。前端沿用 2026.12.16-01，Gateway 使用 2026.12.17-01。


## Gateway 浏览器运行环境

在仓库根目录执行以下命令。基础镜像须已在本机。浏览器版本由该镜像的 Playwright 指定，构建过程包含断网启动及交互检查。

```sh
docker build -t xiaoe/internal-gateway:2026.12.17-01 - < deploy/internal-base/Gateway.Dockerfile
docker save xiaoe/internal-gateway:2026.12.17-01 | gzip -1 > dist/xiaoe-internal-gateway-2026.12.17-01.tar.gz
```

仅升级浏览器时，将镜像包和 gateway-image.yml 放在目标项目目录。保留当前所有 Compose 参数和已使用的覆盖文件，在其后追加 `-f gateway-image.yml`。以下示例适用于只使用 docker-compose.yml 的项目。经批准后执行，重建 Gateway 会中断在途任务。

```sh
docker load -i xiaoe-internal-gateway-2026.12.17-01.tar.gz
docker compose -f docker-compose.yml -f gateway-image.yml config --quiet
docker compose -f docker-compose.yml -f gateway-image.yml up -d --no-deps --wait gateway
```

后续启动时保留相同参数。回退到升级前的版本时，使用升级前的 Compose 文件组合单独重建 gateway。
