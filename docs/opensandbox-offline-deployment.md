# OpenSandbox 离线部署与本机连接

服务器无法访问外网时，可以在可联网机器上准备 Docker 镜像，使用 `docker save` 打包并传输到服务器，再使用 `docker load` 导入。本机 DeerFlow 直接连接服务器上的 OpenSandbox，当前客户端地址见第 4 节。

以下步骤以 Linux 服务器和 Docker runtime 为例，部署前应在目标环境验证镜像架构、版本兼容性和网络配置。

## 1. 确认服务器架构

在服务器执行：

```bash
uname -m
docker version
```

常见映射：`x86_64` 对应 `linux/amd64`，`aarch64` 对应 `linux/arm64`。以下以 `linux/amd64` 为例；如果是 ARM，先确认所有镜像均提供 ARM 版本，再把平台参数改为 `linux/arm64`。

## 2. 在可联网的机器下载并打包

[OpenSandbox 官方 Compose 示例](https://github.com/opensandbox-group/OpenSandbox/blob/main/server/docker-compose.example.yaml)使用以下服务和运行组件版本。`python:3.11` 是 DeerFlow 创建沙箱时使用的基础镜像。

```bash
docker pull --platform linux/amd64 opensandbox/server:release-1.1.0
docker pull --platform linux/amd64 opensandbox/execd:v1.1.0
docker pull --platform linux/amd64 opensandbox/egress:v1.1.7
docker pull --platform linux/amd64 python:3.11
```

打包：

```bash
docker save -o opensandbox-images.tar \
  opensandbox/server:release-1.1.0 \
  opensandbox/execd:v1.1.0 \
  opensandbox/egress:v1.1.7 \
  python:3.11
```

通过允许的文件传输方式，将 `opensandbox-images.tar` 复制到服务器。镜像名称和标签需要与后续配置完全一致。

## 3. 在服务器导入并配置

```bash
docker load -i opensandbox-images.tar
docker image ls
```

创建部署目录，在其中创建 `config.toml`。将 `publish_host` 换成服务器 Docker 默认 bridge 的网关 IP；常见值为 `172.17.0.1`，应先运行 `docker network inspect bridge` 确认。

```toml
[server]
host = "0.0.0.0"
port = 8090
api_key = "替换为独立生成的强密钥"

[proxy]
resolve_internal = false

[runtime]
type = "docker"
execd_image = "opensandbox/execd:v1.1.0"

[egress]
image = "opensandbox/egress:v1.1.7"
readiness_timeout_seconds = 30.0

[docker]
network_mode = "bridge"
host_ip = "host.docker.internal"
publish_host = "172.17.0.1"
port_range_min = 40000
port_range_max = 60000
drop_capabilities = ["AUDIT_WRITE", "MKNOD", "NET_ADMIN", "NET_RAW", "SYS_ADMIN", "SYS_MODULE", "SYS_PTRACE", "SYS_TIME", "SYS_TTY_CONFIG"]
no_new_privileges = true
pids_limit = 4096

[ingress]
mode = "direct"
```

`publish_host` 用于将沙箱端口限制在 Docker 网桥地址；服务端口将在下面只绑定服务器回环地址。设置配置文件权限：

```bash
chmod 600 config.toml
```

同目录创建 `compose.yaml`：

```yaml
services:
  opensandbox-server:
    image: opensandbox/server:release-1.1.0
    restart: unless-stopped
    extra_hosts:
      - "host.docker.internal:host-gateway"
    ports:
      - "127.0.0.1:8090:8090"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ./config.toml:/etc/opensandbox/config.toml:ro
      - opensandbox-data:/root/.opensandbox
    environment:
      SANDBOX_CONFIG_PATH: /etc/opensandbox/config.toml

volumes:
  opensandbox-data:
```

启动并检查：

```bash
docker compose up -d
docker compose logs --tail=100 opensandbox-server
curl http://127.0.0.1:8090/health
```

Docker socket 赋予 OpenSandbox 服务对服务器 Docker 的高权限；请仅让可信管理员控制配置和 API key。首次部署时，结合镜像确认容器数据目录的实际位置，以保证服务重建后的状态持久化。

## 4. 当前部署与本机连接（2026-12-02）

用户最终确认：本机运行 DeerFlow 代码，直接连接 `http://192.168.1.202:18090` 上的 OpenSandbox，替换本机 AIO 沙箱，不建立 SSH 隧道。本次只调整 DeerFlow 客户端配置及 Gateway 环境，不修改服务器 `/opt/opensandbox` 的部署文件。

用户提供的服务器信息：SSH 用户为 `weiyingchen`，容器名为 `opensandbox-opensandbox-server-1`；服务镜像为 `opensandbox/server:release-1.1.0`，execd 为 `opensandbox/execd:v1.1.0`，egress 为 `opensandbox/egress:v1.1.7`。沙箱基础镜像 `python:3.11` 已在服务器本地，创建时应使用本地镜像，不主动拉取。`use_server_proxy` 为 `true`，服务器 Docker `publish_host` 为 `172.17.0.1`。先前提供的回环端口映射已不作为当前直连限制；本机直连健康检查已通过，服务器具体监听配置未检查。前面的部署步骤仅为参考模板。

本机 DeerFlow 的 `config.yaml` 已改为：

```yaml
sandbox:
  use: deerflow.community.opensandbox:OpenSandboxProvider
  image: python:3.11
  domain: 192.168.1.202:18090
  protocol: http
  api_key: $OPEN_SANDBOX_API_KEY
  use_server_proxy: true
```

密钥保存在本项目根目录实际启用的 `.env` 中，以 `OPEN_SANDBOX_API_KEY=...` 形式配置；无需手工 `export`，不在文档或配置 YAML 中保存密钥明文。`scripts/serve.sh` 启动时读取根目录 `.env` 并注入 Gateway 环境。

此前直连检查：配置文件与 env 解析通过；`http://192.168.1.202:18090/health` 返回 `{"status":"healthy"}`。SDK 创建 `python:3.11` 临时沙箱、执行命令、文件写入和读回均通过，测试沙箱已销毁。当时未启动 Gateway。当前状态和后续验收见下节；项目适配器说明见 [OpenSandbox 适配器文档](../backend/packages/harness/deerflow/community/opensandbox/README.md)。

### 技能隔离阻塞修复（2026-12-02）

本次错误发生在 `SandboxMiddleware._prepare_agent_skill_projection`：Agent 有明确技能策略，但 OpenSandbox 适配器未声明支持隔离，也未实现技能投影同步。问候消息同样会走该检查，因此在模型和预算 MCP 调用前失败。

已在适配器补齐严格的 `sync_agent_skills`，只上传当前线程准备好的技能投影；复用时替换旧技能树，校验用户/线程归属，与 acquire/release 共用串行锁。超限或传输失败中止运行并移除、销毁该沙箱，避免后续较窄策略读取残留文件。没有关闭中间件校验。传输限制及镜像命令要求见适配器文档。

首次检查时实际 `backend/.venv` 缺少 SDK；当时经用户确认只补装了 `opensandbox==0.1.15`，没有处理启动依赖同步，随后再次出现 ImportError。当前修复和运行状态见下面的“SDK 重启丢失修复”。

已验证：

- OpenSandbox provider、中间件与技能同步取消相关测试：292 项通过；修改文件 Ruff 和格式检查通过。
- 真实远端预算技能上传、中文文件读取、Python CLI 执行、输出文件回传 Gateway 本地线程目录、复用后移除旧技能均通过，临时远端沙箱已销毁。
- 使用独立测试用户、`finance` 角色及明确的 `budget-analysis` 策略执行实际异步 `before_agent`，成功完成远端技能同步与读取。此验证没有执行预算取数。
- 阻塞 I/O 检查：478 通过、1 跳过、2 失败；失败为未修改的钉钉和 HubSpot TLS 上下文数量断言（预期 1，实际 4）。
- 完整后端测试已启动，出现多项失败后中止，未完成全量检查。其中本地 nginx 端口断言预期 2026、实际 8009；其他失败尚未逐项诊断，不计作本次已修复内容。

仍未验证：浏览器桥没有已连接标签页，未使用实际 finance 登录会话重跑 SSE；预算取数、完整报告生成和浏览器下载仍待端到端验收。远端输出回传成功不能替代这些验收。

### SDK 重启丢失修复（2026-12-02）

已确认启动依赖链缺口：`serve.sh` 启动前执行精确 `uv sync`，依赖检测器此前不识别 OpenSandbox；本机 `.env` 又显式设置 `UV_EXTRAS=postgres`，覆盖配置检测。单独 `pip` / `uv pip` 安装 SDK 不能使它成为启动所选依赖，后续同步会移除它。

已补齐 `detect_uv_extras.py` 对 OpenSandbox 包级及具体模块 provider 路径的识别，并在 Gateway 的 `backend/pyproject.toml` 增加转发到 harness 的 `opensandbox` extra，更新 `backend/uv.lock` 元数据；没有升级包版本。用户确认后，仅将本机 `.env` 的 `UV_EXTRAS` 改为 `postgres,opensandbox`，保留其他配置。显式 `UV_EXTRAS` 继续覆盖配置自动检测，不改变已有优先级。

使用与启动脚本相同的锁定依赖同步参数：

```bash
uv sync --project backend --locked --all-packages --extra postgres --extra opensandbox
```

实际仅安装 `opensandbox==0.1.15`；随后再次 dry-run 为 `Would make no changes`，SDK 导入成功。本次后台启动曾报告成功，但后续检查三个服务均已退出，退出原因未确认；随后改用持续的前台启动会话运行 Gateway、前端及 nginx。Gateway `/health` 为 healthy，`http://localhost:8009/` 跟随重定向后登录页返回 HTTP 200。依赖恢复后实际 finance 异步 `before_agent` 远端技能读取再次通过；测试临时远端沙箱已销毁。启动相关回归为 120 通过、4 跳过，修改 Python 文件的 Ruff 与格式检查通过。本轮未重复此前已出现其他失败的全量测试；实际登录会话的 SSE、预算取数和报告下载仍未验收。

## 5. 验收

在 DeerFlow 中执行简单命令，再测试上传文件、读取文件和生成下载文件；同时查看服务器上的沙箱容器和服务日志。服务器离线条件下，还需确认创建沙箱时没有因镜像拉取策略或缺失镜像而失败。`/health` 成功只说明服务可达，不能证明这些功能已经可用。

服务器及其沙箱无法访问外网，因此沙箱里的 `pip install`、`apt`、访问公网等操作也需要提前准备镜像或配置内网源。

以上服务端代理数据路径目前处于上游维护模式；长期部署可结合实际网络考虑 ingress gateway 方案，详见 [OpenSandbox 服务配置](https://github.com/opensandbox-group/OpenSandbox/blob/main/server/configuration.md)。
