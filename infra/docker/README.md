# 基础设施编排（Docker Compose）

本文覆盖：怎么起、起了什么、端口怎么分、漫剧产物怎么从 MinIO 安全地送到前端、出问题怎么查。

---

## 1. 一分钟上手

```powershell
make docker        # = infra/scripts/init-env.ps1 + docker compose up -d
make docker-check  # 从宿主机探测各端口，确认真的可用
```

`make docker` 做两件事：

1. 跑 `infra/scripts/init-env.ps1`——`.env` 不存在或为空时由 `.env.example` 生成，并为空白密钥填随机开发值；**已填写的值一律保留**，可反复执行。
2. `docker compose up -d --remove-orphans`。

首次执行会拉 ~10 个镜像，视网络需要数分钟。

辅助目标：

| 目标 | 作用 |
| --- | --- |
| `make docker-config` | 只校验 compose 与变量，不启动（改完 compose 先跑这个） |
| `make docker-ps` | 容器状态 |
| `make docker-logs` | 跟踪全部日志 |
| `make docker-down` | 停止并移除容器，**保留数据卷** |
| `make docker-reset` | 危险：连数据卷一起删，数据不可恢复 |

---

## 2. 项目结构

编排相关文件都在这几处，**不要另起一套**：

```
.
├─ docker-compose.yml          # 唯一编排入口
├─ litellm-config.yaml         # LiteLLM 路由配置（只读挂载进容器）
├─ opensandbox_config.toml     # 沙箱配置（只读挂载进容器）
├─ .env.example                # 键名 + 用途说明，环境变量的唯一事实源
├─ .env                        # 本地实际值，已被 .gitignore 忽略，绝不提交
├─ Makefile                    # make docker / docker-check / docker-logs ...
└─ infra/
   ├─ docker/README.md         # ← 本文件
   ├─ scripts/init-env.ps1     # .env 生成与补齐（幂等、无 BOM 写入）
   ├─ scripts/check-stack.ps1  # 宿主机侧端口自检
   └─ nginx/                   # 反向代理，预留（当前 compose 未使用）
```

`.env` 里的键与 `packages/python-common/src/cdrama_common/config.py` 的字段一一对应（大小写不敏感，多余键会被 `extra="ignore"` 静默忽略）。

---

## 3. 服务与端口

| 服务 | 镜像 | 宿主机端口 | 用途 |
| --- | --- | --- | --- |
| `langfuse-web` / `langfuse-worker` | `docker.langfuse.com/langfuse/langfuse:4` | 3000 | 观测 UI 与异步 worker |
| `langfuse-clickhouse` | `clickhouse/clickhouse-server:25.12` | 不暴露 | trace 存储 |
| `langfuse-postgres` | `postgres:17` | 不暴露 | Langfuse 元数据 |
| `langfuse-redis` | `redis:7` | 不暴露 | 队列/缓存 |
| `langfuse-minio` | `cgr.dev/chainguard/minio` | **9000 / 9001** | Langfuse 自己的事件/媒体桶 |
| `litellm` | `litellm/litellm-database:v1.101.0` | 4000 | 模型网关 |
| `litellm_postgres` / `litellm_redis` | `postgres:17` / `redis:7` | 不暴露 | 网关的 key 与 spend log |
| `nacos` | `nacos/nacos-server:v3.2.4-slim` | **8080 / 8848 / 9848** | 配置中心（MCP / Tool / Prompt） |
| `shared-minio` | `cgr.dev/chainguard/minio` | **9002 / 9003** | **业务对象存储：漫剧产物** |
| `minio-init` | 同上（复用镜像内自带的 `mc`） | 一次性 | 建桶 + 置为私有 |
| `postgres` | `postgres:17` | **5432** | **业务库** |
| `opensandbox-server` | `opensandbox/server:release-1.1.0` | 8090 | 代码沙箱 |

**9000/9001 被 Langfuse 自带的 minio 占用，业务 MinIO 因此用 9002/9003。这不是笔误，不要改回 9000。**
`MINIO_ENDPOINT=localhost:9002`、`MINIO_ENDPOINT_IN_SANDBOX=host.docker.internal:9002` 都依赖这个约定。

内部服务（langfuse/litellm 的 pg、redis、clickhouse）**一律不发布端口**，只走 compose 内网 `cdrama-net`。

---

## 4. Langfuse 的依赖形态

**自带一套依赖，不复用业务库**：

- 自带 `langfuse-postgres` / `langfuse-clickhouse` / `langfuse-redis` / `langfuse-minio`；
- 业务库是另一个 `postgres` 服务（5432），两者**不共享实例**；
- 理由：Langfuse 升级会跑自己的迁移，与业务 schema 放在同一库会互相牵连；且删 trace 的清理任务不该碰业务数据。

两个不可逆点，改之前想清楚：

| 变量 | 一旦有数据后修改的后果 |
| --- | --- |
| `LANGFUSE_SALT`（默认值内联在 compose） | 已有 API key 的哈希全部失效 |
| `LANGFUSE_ENCRYPTION_KEY` | 已加密存储的集成凭据无法解密 |

同理 `LITELLM_SALT_KEY` 与三个 Postgres 的 `POSTGRES_PASSWORD`：**库已经初始化过之后改口令，容器里的库仍是旧口令**，会直接连不上。

---

## 5. 追踪链路：为什么网关不配 Langfuse

`litellm` 服务里**故意没有** `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`，只设了 `LANGFUSE_TRACING_ENVIRONMENT=gateway`。

- trace 由**应用侧**（LangGraph callback）统一上报，一次生成任务 = 一个 trace，天然是一棵树；
- 若网关再上报一遍，同一次调用会出现两条 trace，且网关那侧丢失图的父子关系；
- 网关这里只保留 spend log（`litellm_postgres`），用于算钱。

需要合并两边时，先解决 trace 关联（用同一个 `trace_id` 透传），再开网关侧上报。

---

## 6. MinIO 与前端下载（重点）

### 6.1 结论：私有桶 + 后端签发预签名 URL

```
orchestrator / media 服务                     MinIO(9002)              前端
        │                                          │                     │
        │ 1. put_object(bucket, object_key)        │                     │
        ├─────────────────────────────────────────>│                     │
        │ 2. 只在业务库存 object_key，不存 URL       │                     │
        │                                          │                     │
        │ 3. GET /api/artifacts/{id}/download      │                     │
        │<─────────────────────────────────────────────── 4. 用户点下载    │
        │ 5. presigned_get_object(expires=15m)      │                     │
        ├─────────────────────────────────────────>│                     │
        │ 6. 返回 { url }                           │                     │
        ├──────────────────────────────────────────────────────────────>  │
        │                                          │ 7. 浏览器直连下载    │
        │                                          │<────────────────────│
```

**为什么不用「公开读桶 + 直链」**：漫剧产物是用户私有内容，公开桶等于把文件永久暴露在公网，且无法撤回、无法限流、无法统计。

**为什么不默认走「网关代理文件流」**：成片是几十到几百 MB 的视频，代理会占满网关带宽并把网关变成单点；只在需要「必须鉴权后才能内嵌播放」的场景做兜底。

### 6.2 三个必须遵守的细节

1. **签名的 host 必须是浏览器能解析的地址**——用 `MINIO_PUBLIC_ENDPOINT`（默认 `localhost:9002`），不要用容器内的 `shared-minio:9000`。签名参与 host 计算，签错的表现是"上传成功、下载 403"。
2. **有效期要短**：建议 15 分钟，够用户点一次下载；不要签一天。
3. **bucket 必须私有**：`minio-init` 会执行 `mc anonymous set none`，把桶置为私有。不要手工改成 `download`。

### 6.3 对象键约定

```
{task_id}/{artifact_type}/{artifact_id}.{ext}

例：20261126-1f3a/script/8c21.md
    20261126-1f3a/video/9d02.mp4
```

按 `task_id` 前缀组织，便于按任务批量清理与生命周期策略（如临时中间产物 7 天过期）。**不要用扁平命名**，否则按任务删对象只能扫全桶。

### 6.4 落地位置

- 上传/签名的代码属于 `services/<svc>/infrastructure/`（Port + MinIO 适配器），不写在 domain 里；
- 配置字段来自 `cdrama_common.config`：`MINIO_ENDPOINT` / `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` / `MINIO_SECURE` / `MINIO_BUCKET_ARTIFACTS` / `MINIO_PUBLIC_ENDPOINT`；
- 当前仓库里**还没有**这层实现（无 minio 客户端依赖），本节是接入契约，不是现状描述。

---

## 7. compose 用到的环境变量

| compose 中 | `.env` 键 | 缺省行为 |
| --- | --- | --- |
| `shared-minio` 的 `MINIO_ROOT_USER/PASSWORD` | `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` | 空则回落 `root` / `12345678` |
| `minio-init` 的桶名 | `MINIO_BUCKET_ARTIFACTS` | 空则回落 `cdrama-artifacts` |
| `postgres` 的库/账号 | `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` / `POSTGRES_PORT` | 回落 `cdrama` / `cdrama` / `cdrama` / `5432` |
| `litellm` 的 master/salt | `LITELLM_MASTER_KEY` / `LITELLM_SALT_KEY` | 空则回落镜像内置开发值 |
| `litellm` 的库连接 | 固定容器内地址 | 不读 `.env` |
| `langfuse-web` 的登录密钥 | `LANGFUSE_NEXTAUTH_SECRET` | 由 `init-env.ps1` 生成 |
| `opensandbox-server` | `OPEN_SANDBOX_API_KEY` | **`:?` 强制校验，缺它 `up` 直接失败** |

`init-env.ps1` 会自动生成/补齐上表里所有「空」或「仍是 `***` 占位符」的键。

---

## 8. 验证清单

```powershell
make docker-config     # 1. compose 语法与变量校验
make docker-ps         # 2. 全部 Up / healthy
make docker-check      # 3. 宿主机端口探活
```

手工验证业务桶（一次性容器，用完即删）：

```powershell
docker run --rm --network cdrama-net --entrypoint sh cgr.dev/chainguard/minio -c "mc alias set l http://shared-minio:9000 <ACCESS> <SECRET> >/dev/null && mc ls l/"
```

预期看到 `cdrama-artifacts`（名字取自 `MINIO_BUCKET_ARTIFACTS`）。

---

## 9. 故障排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `required variable OPEN_SANDBOX_API_KEY is missing a value` | `.env` 为空 | `make env` |
| `failed to read .env: unexpected character` | `.env` 里混入了说明文字 | `make env` 会自动清理；也可删掉 `.env` 重生成 |
| `port is already allocated` | 5432 / 8080 / 4000 被占 | 改 `.env` 的 `POSTGRES_PORT` 或对应端口变量 |
| langfuse 起来但登录 500 | 缺 `NEXTAUTH_SECRET` 或数据库未就绪 | `docker compose logs langfuse-web` |
| 上传成功、下载 403 | 签名用了内网 host | 检查 `MINIO_PUBLIC_ENDPOINT` |
| 内存吃紧 / 机器卡顿 | clickhouse + langfuse 约需 4GB 空闲内存 | 关掉不用的服务或用 `docker compose up -d <svc>` 只起需要的 |
| 改了密码后连不上库 | 数据卷里还是旧口令 | 改回旧口令，或 `make docker-reset`（丢数据） |
| `make docker` 报 `dockerDesktopLinuxEngine` 找不到 | Docker Desktop 未启动 | 先启动 Docker Desktop |

### 两个已知的、有意为之的行为

- 启动时会刷 3 行 `The "OPENAI_BASE_URL" variable is not set` 告警——来自 `.env` 里 `LANGFUSE_OPENAI_BASE_URL=${OPENAI_BASE_URL}` 这类引用。`init-env.ps1` 会把 `OPENAI_BASE_URL` 填成网关地址，填好即消失。
- 项目名固定为 `deal-pilot`（`docker-compose.yml` 第 1 行 `name:`）。它决定数据卷前缀 `deal-pilot_*`，**改名等于换一套全新的空卷**，等于丢 Langfuse 历史、LiteLLM 虚拟密钥、Nacos 配置。

---

## 10. 安全提醒

- `opensandbox-server` 挂载了 `/var/run/docker.sock`，等于拥有宿主机 root 能力。它的 `OPEN_SANDBOX_API_KEY` **不要**用弱口令，也不要把它暴露到非本机网卡。
- `langfuse-minio` 与 `shared-minio` 都发布了端口且仅用默认口令，这是**本地开发**配置。上生产前必须：换强口令、只监听 `127.0.0.1`、前置 nginx + TLS。
- `.env` 只在本地存在，不要提交；`.env.example` 里只放键名与说明。

---

## 10. 实测记录（2026-11-26，本机 Docker 29.8.2 / Compose v5.6.0）

| 步骤 | 命令 | 结果 |
| --- | --- | --- |
| 语法与变量校验 | `make docker-config` | 通过，exit 0，无 warning |
| 一键启动 | `make docker` | 12 个容器启动，1 个镜像拉取失败（见下） |
| 就绪自检 | `make docker-check` | 核心 7 项全绿 |
| 建桶 | `minio-init` 日志 | `Bucket created successfully local/cdrama-artifacts` + `private`，退出码 0 |
| 桶私有性 | `GET http://localhost:9002/cdrama-artifacts/`（匿名） | **403** —— 私有生效，前端必须走签名 URL |
| LiteLLM 路由 | 启动日志 | `LiteLLM: Proxy initialized with Config, Set models: cdrama-chat` |

### 10.1 唯一未起来的服务：OpenSandbox

```
failed to resolve reference "docker.io/opensandbox/server:release-1.1.0":
dialing registry-1.docker.io:443 ... connection attempt failed
```

- 原因：本机到 `registry-1.docker.io` 不通，且 Docker Desktop **未配置 HTTPS 代理 / registry mirror**（`docker info` 的 Mirrors 为空）。
- 影响面：仅 `opensandbox-server`。其余镜像本机已有缓存，所以 4 个目标服务照常启动。
- 处理（三选一）：
  1. 恢复外网或给 Docker Desktop 配代理，然后 `docker compose up -d opensandbox-server`；
  2. 配一个 registry mirror 后重试；
  3. 暂时不用沙箱：直接 `make docker-core`（只起核心四项，跳过 opensandbox-server）
- 应用启动不依赖沙箱服务，`make dev` 不受影响。

### 10.2 已知的启动时序

- `langfuse-web` / `langfuse-worker` 首次启动要跑 ClickHouse/Postgres 迁移，**30-60 秒内访问 3000 会 502**，属正常。
- `litellm` 约 30-40 秒后 `/health/liveliness` 才 200；`make docker-check` 已内置 3 次重试，刚起就失败先等一分钟再跑。
- `nacos` 无 healthcheck（slim 镜像缺 curl/wget，写错探活会永久 unhealthy），启动约 20 秒；用 `make docker-check` 的 8848 端口探测确认。

### 10.3 变量对照

`docker-compose.yml` 里出现的 `${...}` 变量共 31 个，**全部在 `.env.example` 有对应键**（含容器内部参数段）。留空的键由 compose 的 `:-` 默认值兜底，所以 `make docker` 在 `.env` 未填任何值时也能起来。

> 注意：`LANGFUSE_SALT` / `LANGFUSE_ENCRYPTION_KEY` / `*_POSTGRES_PASSWORD` 这四项**一旦有数据就不能改**——改 salt 会让已签发的 API key 全部失效，改库口令不会同步改库里的口令，容器直接连不上。
