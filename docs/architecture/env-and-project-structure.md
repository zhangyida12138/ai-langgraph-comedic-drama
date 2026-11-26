# 环境变量与项目结构

面向「本地起环境 / 新成员接手 / Agent 改配置」的单一参考文档。
事实来源：`packages/python-common/src/cdrama_common/config.py`、根 `pyproject.toml`、`Makefile`、各服务 `pyproject.toml`、`.env.example`（受策略限制只能按键名核对，见 §5）。

---

## 1. 配置加载机制（已核实）

| 事实 | 依据 |
| --- | --- |
| 配置类为 `ServiceSettings`，基于 `pydantic-settings` | `config.py:18` |
| `.env` 文件名写死为相对路径 `.env`，**相对进程 CWD 解析** | `config.py:15` |
| `extra="ignore"`：`.env` 里多写的键不会报错，也不会被读到 | `config.py:28` |
| 字段名与环境变量**大小写不敏感**对应（`database_url` ← `DATABASE_URL`） | `config.py:20-22` |
| 通用配置不带前缀；服务专属配置用 `<SERVICE>_` 前缀 | `config.py:3-6` |
| `get_settings()` 是 `lru_cache` 单例，进程内只读一次 | `config.py:44-47` |

### 由此产生的三条硬约束

1. **后端必须从仓库根启动**。从 `services/orchestrator` 里跑 `uvicorn` 会读不到 `.env`，且因为所有字段都有默认值，**不会报错**——表现为「明明配了 key 却不起作用」。
2. **新增变量必须同时进入 `ServiceSettings`**，否则写进 `.env` 也读不到（`extra="ignore"` 会静默丢弃）。当前类里只有 7 个字段：`service_name` / `version` / `app_env` / `log_level` / `database_url` / `redis_url` / `cors_origins`（`config.py:31-41`）。
3. **改名即破坏**。环境变量是跨进程契约，`.env.example` 的键名一旦确定就不要改；确需改必须同步所有 `.env`、compose 文件与文档。

---

## 2. 基础设施与端口约定

### 2.1 两类进程必须分开看

| 类别 | 谁启动 | 端口来源 |
| --- | --- | --- |
| **应用进程**（gateway / orchestrator / web） | `make dev` / `uvicorn` / Vite | `Makefile:8-10` |
| **基础设施**（Postgres / MinIO / Langfuse / LiteLLM / Nacos） | Docker Compose（**仓库内尚无编排文件**） | `.env.example` 变量 + compose 端口映射 |

> 已核实：`**/*compose*` 在仓库内零命中，但 `.env.example:52` 已存在注释「以下配置仅用于基础设施启动的环境变量」。即**这批变量目前没有消费者**——要么补 `docker-compose.yml`，要么它们来自仓库外的启动脚本。这是当前结构上最大的一个缺口。

### 2.2 端口分配表

| 端口 | 组件 | 归属 | 说明 |
| --- | --- | --- | --- |
| 5173 | `apps/web` Vite dev server | 应用 | 仅开发期；Vite 8 默认只绑 IPv6 回环，用 `localhost` 不用 `127.0.0.1` |
| 8000 | `gateway` | 应用 | 唯一对外入口 / BFF（`gateway/main.py:7`） |
| 8001 | `orchestrator` | 应用 | LangGraph 编排（`Makefile:9`） |
| 8002–8006 | `script` / `image` / `tts` / `video` / `media` | 应用 | **约定值，尚未落地**：这 5 个目录只有 README，未进 uv workspace，也未定义端口 |
| 5432 | PostgreSQL | 基础设施 | 业务库 |
| 6379 | Redis | 基础设施 | `redis_url` 已在 `config.py:38` 预留，当前无用例 |
| 9000 | MinIO S3 API | 基础设施 | 产物上传 / 预签名下载走这里 |
| 9001 | MinIO Console | 基础设施 | 运维界面，不对公网暴露 |
| 3000 | Langfuse Web | 基础设施 | 官方 compose 默认端口 |
| 4000 | LiteLLM Proxy | 基础设施 | 官方默认端口；**唯一模型出口** |
| 8848 | Nacos HTTP | 基础设施 | 与 `.env.example:3` 一致 |
| 9848 / 9849 | Nacos gRPC / gRPC-TLS | 基础设施 | Nacos 2.x 客户端必需，端口固定为 `8848+1000` / `8848+1001`；漏映射会导致客户端连接超时 |

**端口冲突预案**：5432 / 6379 常与本机已装服务冲突。约定用变量覆盖映射（如 `POSTGRES_PORT=15432`），并且**只改宿主侧端口，不改容器内端口**，否则 `DATABASE_URL` 要跟着改。

### 2.3 从容器访问宿主机

`.env.example:56` 的 `LANGFUSE_WEBHOOK_WHITELISTED_HOST=host.docker.internal` 暴露了一个贯穿全项目的问题：**容器里的 `localhost` 不是宿主机的 `localhost`**。

| 场景 | 写什么 |
| --- | --- |
| 应用（宿主机）→ 基础设施（容器映射端口） | `localhost:5432` / `localhost:9000` / `localhost:4000` |
| 容器 → 容器（同一 compose 网络） | 服务名：`postgres:5432` / `minio:9000` / `litellm:4000` |
| 容器 → 宿主机上的应用 | `host.docker.internal`（Windows / macOS 内置；Linux 需 `extra_hosts`） |

MinIO 的预签名 URL 会把 **签名时的 host** 编进 URL，所以这个区分不是风格问题，是功能问题——见 §4.3。

---

## 3. 环境变量清单（逐条注释）

图例：**必填** = 缺失则功能不可用；**预留** = 代码已声明但当前无用例；**待核** = 键名存在但我未读到其值/上下文（策略限制）。

### 3.1 Nacos（MCP / Tool / Prompt 注册中心）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `NACOS_SERVER_ADDRESS` | 是 | `http://localhost:8848/` | Nacos 服务端地址，**必须以 `/` 结尾** |
| `NACOS_USERNAME` | 待核 | — | 登录用户名。`.env.example:8` 有「用户密码」注释，按 Nacos 鉴权成对出现推断上一行是用户名，**未核实** |
| `NACOS_PASSWORD` | 待核 | `123456` | 登录密码；本地默认值，生产必须改 |
| `NACOS_NAMESPACE` | 待核 | `public` | 环境隔离用命名空间；多环境共用一套 Nacos 时必填 |
| `NACOS_GROUP` | 待核 | `DEFAULT_GROUP` | 配置分组，建议按 `MCP` / `TOOL` / `PROMPT` 分组建键 |
| `NACOS_TTL` | 否 | `5` | 本地缓存 TTL（秒）。调小→变更生效快但请求多；调大→Nacos 抖动时更耐故障 |

**为什么用 Nacos 存 MCP / Tool / Prompt**：这三类都是「运行时可变、不想重启服务」的配置。约定：**Nacos 是唯一事实源**，Langfuse 的 prompt management 不启用（双源必然漂移）。

### 3.2 MinIO（漫剧生产产物存储）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `MINIO_ACCESS_KEY` | 是 | `minioadmin` | 应用侧访问密钥（S3 Access Key） |
| `MINIO_SECRET_KEY` | 是 | `minioadmin` | 应用侧私钥；与 ACCESS_KEY 成对，泄露等于桶被完全控制 |
| `MINIO_ENDPOINT` | 是 | `localhost:9000` | **内网**端点，服务端 SDK 用它上传/签发，不带协议头 |
| `MINIO_PUBLIC_ENDPOINT` | 是 | `localhost:9000` | **对外**端点，浏览器实际访问的地址；与上一项分开才能让预签名 URL 在容器内外都可用 |
| `MINIO_SECURE` | 否 | `false` | 是否 HTTPS。`true` 时上一项不能带 `http://` |
| `MINIO_BUCKET_ARTIFACTS` | 是 | `cdrama-artifacts` | 生产产物桶（成片、配音、分镜图）；**私有桶** |
| `MINIO_REGION` | 否 | `us-east-1` | 部分 SDK 强校验，缺省即可 |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | 待核 | — | 这是 **MinIO 服务端容器**的变量名，与 `MINIO_ACCESS_KEY/SECRET_KEY`（应用侧）不是一回事。若 compose 里用后者映射前者，必须显式写 `MINIO_ROOT_USER: ${MINIO_ACCESS_KEY}` |

### 3.3 Langfuse（追踪与调试）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `LANGFUSE_HOST` | 是 | `http://localhost:3000` | SDK 上报地址。**待核**：未在已读区间确认该键，但 SDK 必需，且 `LANGFUSE_PUBLIC_KEY/SECRET_KEY` 已存在（`.env.example:36-37`） |
| `LANGFUSE_PUBLIC_KEY` | 是 | `pk-lf-...` | 项目公钥，可出现在前端/日志 |
| `LANGFUSE_SECRET_KEY` | 是 | `sk-lf-...` | 项目私钥，**只允许服务端持有** |
| `LANGFUSE_WEBHOOK_WHITELISTED_HOST` | 否 | `host.docker.internal` | 容器内回调宿主机时的白名单，`.env.example:56` 已有 |
| `LANGFUSE_SMTP_CONNECTION_URL` | 否 | — | 事务邮件；不填则不发邮件（`.env.example:59`） |
| `LANGFUSE_EMAIL_FROM_ADDRESS` | 否 | — | 发件人地址，需与上一项配套 |
| `LANGFUSE_OPENAI_API_KEY` | 否 | `${OPENAI_API_KEY}` | Langfuse「Ask AI」功能复用项目模型配置（`.env.example:63`）；**变量引用语法取决于加载器**，pydantic-settings 不解析 `${}`，容器侧才解析 |
| `LANGFUSE_OPENAI_BASE_URL` | 否 | `${OPENAI_BASE_URL}` | 同上，指向 LiteLLM 才能让用量记到同一处 |

**不要启用**：自托管 Langfuse 官方 compose 内含 `langfuse-ai-gateway`，与本项目自建 LiteLLM 职责重叠，应在 compose 中移除或禁用该服务。

### 3.4 LiteLLM（模型网关）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `LITELLM_MASTER_KEY` | 是 | `sk-...` | 网关管理密钥，**仅用于签发/吊销 virtual key**，不进应用 |
| `LITELLM_BASE_URL` | 是 | `http://localhost:4000` | 应用侧调用地址（OpenAI 兼容） |
| `LITELLM_VIRTUAL_KEY` | 是 | `sk-...` | 各服务实际持有的**虚拟密钥**，可限模型、限额度、可吊销 |
| `LITELLM_CONFIG_PATH` | 否 | `./infra/litellm/config.yaml` | 模型路由与 fallback 配置文件路径（容器内挂载） |
| `LITELLM_LOG` | 否 | `INFO` | 网关日志级别；排查 4xx/5xx 映射时用 `DEBUG` |

**约定**：应用代码只认 OpenAI 兼容协议 + `LITELLM_BASE_URL` + virtual key，不直连任何厂商。换模型只改网关配置。

### 3.5 模型与检索（OpenAI 兼容侧）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | 待核 | — | 由 `.env.example:63-64` 的 `${OPENAI_API_KEY}` 反推存在；**内容未核实**。接 LiteLLM 后可填 virtual key |
| `OPENAI_BASE_URL` | 待核 | `http://localhost:4000/v1` | 同上 |
| `TAVILY_API_KEY` | 待核 | — | 检索工具密钥（`.env.example:33`，空值）。工具若改由 Nacos 下发配置，此变量应迁移到 Nacos |

### 3.6 PostgreSQL（本次新增预留段）

| 变量 | 必填 | 示例 | 用途 |
| --- | --- | --- | --- |
| `POSTGRES_HOST` | 是 | `localhost` | 容器内互访写服务名 `postgres` |
| `POSTGRES_PORT` | 是 | `5432` | **宿主映射端口**；冲突时改这里，不要改容器内端口 |
| `POSTGRES_USER` | 是 | `cdrama` | 业务库账号，不使用超级用户 |
| `POSTGRES_PASSWORD` | 是 | — | 本地随意，生产走密钥管理，**不得提交真实值** |
| `POSTGRES_DB` | 是 | `cdrama` | 业务库名 |
| `DATABASE_URL` | 是 | `postgresql+asyncpg://cdrama:密码@localhost:5432/cdrama` | 应用侧连接串（`config.py:37` 已声明该字段）。**改 `POSTGRES_*` 后要同步改这里**，两处不联动 |
| `POSTGRES_POOL_SIZE` | 否 | `10` | 连接池上限。多进程 × 每进程池大小 ≤ 数据库 `max_connections`，否则高峰期报 `too many clients` |
| `POSTGRES_ECHO` | 否 | `false` | 打印 SQL；仅本地排障开 |
| `LANGFUSE_DATABASE_URL` | 否 | `postgresql://.../langfuse` | **Langfuse 用独立库**（甚至独立实例），不与业务表混放，避免 Langfuse 升级迁移影响业务数据 |

> 为什么同时保留 `POSTGRES_*` 和 `DATABASE_URL`：前者给 `docker-compose` 初始化容器用，后者给应用用。二者是两份事实，**必须人工保持一致**——这是本方案已知的摩擦点，写在这里而不是留给下一个人踩。

### 3.7 应用通用（`config.py` 已声明）

| 变量 | 必填 | 默认 | 用途 |
| --- | --- | --- | --- |
| `SERVICE_NAME` | 否 | `service` | 日志与 `/health` 里显示的服务名；各服务在 `create_app` 里显式传入 |
| `VERSION` | 否 | `0.1.0` | 构建版本，`/health` 返回 |
| `APP_ENV` | 否 | `local` | 环境标识；生产必须设为非 `local` 才能关掉调试开关 |
| `LOG_LEVEL` | 否 | `INFO` | 结构化日志级别（`config.py:24` 消费） |
| `DATABASE_URL` | 否 | `None` | 见 §3.6；骨架阶段为空不阻断启动 |
| `REDIS_URL` | 否 | `None` | 预留，当前无用例 |
| `CORS_ORIGINS` | 否 | `["http://localhost:5173","http://127.0.0.1:5173"]` | 允许的前端来源。**列表型字段**：`.env` 中写 JSON 数组 `["http://a"]`，pydantic-settings 不认逗号分隔 |

---

## 4. MinIO 产物下载链路

### 4.1 两种方案

| 维度 | A. 预签名直连（推荐） | B. 网关流式转发 |
| --- | --- | --- |
| 数据路径 | 浏览器 → MinIO，不经应用 | 浏览器 → 网关 → MinIO |
| 应用带宽 | 不占用 | 占用，大文件（成片）会拖垮网关 |
| 鉴权 | 签名即鉴权，TTL 内有效 | 每次请求都过一遍 JWT |
| 撤销 | 只能等过期（TTL 要短） | 立即生效 |
| 审计/限流 | 需依赖 MinIO 日志 | 网关内可控 |
| 适用 | 漫剧成片、配音、分镜图（大文件、下载为主） | 极小文件、必须强制水印或强制审计的场景 |

**结论**：主力走 A。B 只作为「必须立即撤销」的兜底，不默认启用。

### 4.2 对象键规范

```
artifacts/{tenant_id}/{project_id}/{episode_id}/{stage}/{artifact_id}.{ext}
例：artifacts/t_01/p_88/ep_03/video/art_7f3a.mp4
```

- `stage` ∈ `script` / `image` / `tts` / `video` / `final`。
- `artifact_id` 用**内容哈希前缀**而非自增 ID：重跑同一镜头不覆盖旧产物，可回滚、可对比。
- 桶按产物类型拆或不拆都可，但**不要按租户建桶**（桶数量有上限，且权限策略会爆炸）。

### 4.3 签名 host 陷阱（最容易踩的一个）

预签名 URL 的 host 参与签名计算。若服务端用 `MINIO_ENDPOINT=minio:9000`（compose 内网名）签发，浏览器拿到的 URL 指向 `minio:9000`——**DNS 解析失败**。反之用 `localhost:9000` 签发，容器内上传又会失败。

**解法**：两个变量分离（§3.2），并且明确规则——
- **上传**用 `MINIO_ENDPOINT`（内网，快、不过公网）。
- **签发下载 URL** 用 `MINIO_PUBLIC_ENDPOINT`（浏览器可达）。

若 MinIO 在反向代理之后，代理必须透传 `Host` 头，否则签名校验失败。

### 4.4 时序

```mermaid
sequenceDiagram
    participant FE as 前端 (React)
    participant GW as gateway :8000
    participant OR as orchestrator :8001
    participant MI as MinIO :9000
    participant LL as LiteLLM :4000
    participant LF as Langfuse :3000

    FE->>GW: POST /api/v1/projects/{id}/episodes/{ep}/generate
    GW->>OR: 转发（内部鉴权）
    OR->>LF: 创建 trace（一次生成任务 = 一个 trace）
    OR->>LL: 模型调用（virtual key）
    LL-->>OR: 结果 + spend log
    OR->>MI: put_object(artifacts/...)
    MI-->>OR: ETag
    OR->>LF: 结束 trace（记录 artifact 元数据）
    OR-->>FE: SSE 进度 / 完成事件（仅元数据）

    Note over FE,MI: 下载走第二条链路，不经应用
    FE->>GW: GET /api/v1/artifacts/{artifact_id}/download-url
    GW->>MI: presigned_get_object(PUBLIC_ENDPOINT, TTL=300s)
    GW-->>FE: { url, expires_at }
    FE->>MI: GET url（直接下大文件）
    MI-->>FE: 200 视频流
```

### 4.5 实现要点

- **桶必须私有**。公开桶 = 任何人拿到 key 就能遍历全部租户产物。
- **TTL 取 5–15 分钟**：够浏览器开始下载，又不至于链接被转发后长期可用。大文件用 `Range` 续传，不靠长 TTL。
- **下载 URL 接口本身要鉴权**，且校验 artifact 归属当前租户——这是唯一的授权点，签名 URL 本身不带身份。
- **前端不要用 `fetch` 下大文件再转 blob**（会把整个视频读进内存）；用 `<a href download>` 或 `location.href`。
- 若前端需要 `fetch`（比如要进度），MinIO 桶需配 CORS 允许前端来源；`<a download>` 方式不需要。
- **产物先落库再返 URL**：`artifact` 表存 `bucket / object_key / size / content_type / checksum`，下载接口只接受 `artifact_id`，不接受客户端传 `object_key`（否则等于任意文件读取）。
- 生成失败时不留孤儿对象：对象写在「元数据提交成功」之前，则失败重试会残留；约定由定时任务按 `object_key` 前缀对账清理。

---

## 5. `.env.example` 目标形态

### 5.1 现状与限制（必须先看）

- `.env.example` 受策略 `file` 拦截，**全文未能读取**。已核实的键名来自精确检索：`NACOS_SERVER_ADDRESS` / `NACOS_PASSWORD` / `NACOS_TTL` / `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` / `TAVILY_API_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_WEBHOOK_WHITELISTED_HOST` / `LANGFUSE_SMTP_CONNECTION_URL` / `LANGFUSE_EMAIL_FROM_ADDRESS` / `LANGFUSE_OPENAI_API_KEY` / `LANGFUSE_OPENAI_BASE_URL`。
- **未覆盖区间**：行 4–7、12–13、17–32、38–51、65 之后。其中 17–32 与 38–51 两段较长，很可能含 `MINIO_ENDPOINT` / `OPENAI_API_KEY` / `OPENAI_BASE_URL` / LiteLLM 相关键——**未核实，不作断言**。
- 因此本文**不直接覆盖** `.env.example`（盲写会丢失未读到区间的键，属不可逆破坏）。下面是**合并目标**，落地时逐段替换、保留未覆盖区间的原有键。

### 5.2 目标模板

```dotenv
# =============================================================================
# 漫剧平台环境变量模板
# 用法：复制为 .env 后填真实值（.env 已被 .gitignore 忽略，禁止提交真实密钥）
# 规则：通用变量无前缀；服务专属变量用 <SERVICE>_ 前缀；键名一经确定不要改名
# 注意：后端必须从仓库根启动，否则 .env 读不到且不报错（config.py:15）
# =============================================================================

# ---------------------------- 应用通用 ---------------------------------------
# 运行环境：local / staging / production。生产必须非 local
APP_ENV="local"
# 日志级别：DEBUG / INFO / WARNING / ERROR
LOG_LEVEL="INFO"
# 服务名与版本，由各服务 create_app 覆盖，通常无需手改
SERVICE_NAME="gateway"
VERSION="0.1.0"
# 允许的前端来源，JSON 数组格式（不是逗号分隔）
CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173"]

# ---------------------------- PostgreSQL ------------------------------------
# 业务库。POSTGRES_* 供容器初始化，DATABASE_URL 供应用连接，二者需人工保持一致
POSTGRES_HOST="localhost"
# 宿主映射端口；与已有服务冲突时改这里，不要改容器内 5432
POSTGRES_PORT=5432
POSTGRES_USER="cdrama"
# 生产环境请走密钥管理注入，不要写在此处
POSTGRES_PASSWORD=""
POSTGRES_DB="cdrama"
# 应用连接串，驱动用 asyncpg；改上面任一项都要同步改这里
DATABASE_URL="postgresql+asyncpg://cdrama:CHANGE_ME@localhost:5432/cdrama"
# 连接池上限：单进程池 × 进程数 <= 数据库 max_connections
POSTGRES_POOL_SIZE=10
# 打印 SQL，仅本地排障开启
POSTGRES_ECHO="false"
# Langfuse 使用独立库/独立实例，不与业务表混放
LANGFUSE_DATABASE_URL="postgresql://langfuse:CHANGE_ME@localhost:5432/langfuse"

# ---------------------------- Redis（预留） ----------------------------------
# 当前无用例，config.py 已声明字段；留空不阻断启动
REDIS_URL=""

# ---------------------------- MinIO 对象存储 ---------------------------------
# 应用侧访问密钥（S3 Access Key / Secret Key），成对使用，泄露等于桶完全暴露
MINIO_ACCESS_KEY=""
MINIO_SECRET_KEY=""
# 内网端点，服务端 SDK 上传/签发用，不带 http:// 前缀
MINIO_ENDPOINT="localhost:9000"
# 对外端点，浏览器实际访问地址；预签名 URL 的 host 参与签名，必须填浏览器可达地址
MINIO_PUBLIC_ENDPOINT="localhost:9000"
# 是否启用 HTTPS；true 时上面两项不要带协议头
MINIO_SECURE="false"
# 生产产物桶（成片/配音/分镜图），必须为私有桶
MINIO_BUCKET_ARTIFACTS="cdrama-artifacts"
MINIO_REGION="us-east-1"
# MinIO 服务端容器专用变量名；若 compose 内映射自上面两个键，需显式写
# MINIO_ROOT_USER: ${MINIO_ACCESS_KEY}
# MINIO_ROOT_PASSWORD: ${MINIO_SECRET_KEY}

# ---------------------------- Nacos 配置中心 ---------------------------------
# MCP / Tool / Prompt 的唯一事实源（Langfuse prompt management 不启用，避免双源漂移）
# API 服务地址，必须以 / 结尾
NACOS_SERVER_ADDRESS="http://localhost:8848/"
# 登录用户名
NACOS_USERNAME="nacos"
# 用户密码；123456 仅为本地默认，生产必须修改
NACOS_PASSWORD="123456"
# 命名空间：多环境共用一套 Nacos 时用于隔离（public 为默认）
NACOS_NAMESPACE="public"
# 配置分组：建议按 MCP / TOOL / PROMPT 分组管理
NACOS_GROUP="DEFAULT_GROUP"
# TTL：Nacos 服务端资源在本地缓存的时间，单位秒。调小变更生效快，调大更耐抖动
NACOS_TTL=5

# ---------------------------- LiteLLM 模型网关 -------------------------------
# 模型流量的唯一出口；应用只认 OpenAI 兼容协议，不直连厂商
# 管理密钥：仅用于签发/吊销 virtual key，不进业务代码
LITELLM_MASTER_KEY=""
# 应用侧调用地址
LITELLM_BASE_URL="http://localhost:4000"
# 虚拟密钥：各服务实际持有，可限模型/限额度/可吊销；生产用这个而非 master key
LITELLM_VIRTUAL_KEY=""
# 模型路由与 fallback 配置（容器内挂载路径）
LITELLM_CONFIG_PATH="./infra/litellm/config.yaml"
# 网关日志级别：排查 4xx/5xx 映射时用 DEBUG
LITELLM_LOG="INFO"

# ---------------------------- OpenAI 兼容 / 检索 -----------------------------
# 接 LiteLLM 后可填 virtual key；用于 Langfuse Ask AI 等功能
OPENAI_API_KEY=""
OPENAI_BASE_URL="http://localhost:4000/v1"
# 检索工具密钥；若工具配置改由 Nacos 下发，此变量应迁移
TAVILY_API_KEY=""

# ---------------------------- Langfuse 观测 ----------------------------------
# SDK 上报地址
LANGFUSE_HOST="http://localhost:3000"
# 项目公钥（可出现在日志/前端）
LANGFUSE_PUBLIC_KEY=""
# 项目私钥（仅服务端持有，泄露等于可伪造/读取全部 trace）
LANGFUSE_SECRET_KEY=""

# =============================================================================
# 以下配置仅用于基础设施（docker compose）启动，应用进程不读取
# =============================================================================

# ------langfuse-----
# 容器内回调宿主机时的白名单
LANGFUSE_WEBHOOK_WHITELISTED_HOST=host.docker.internal
# [可选]Langfuse 事务邮件（不要在示例文件中填写真实邮箱或 SMTP 安全密码）
LANGFUSE_SMTP_CONNECTION_URL=
LANGFUSE_EMAIL_FROM_ADDRESS=
# [可选]Langfuse Ask AI（复用文件上方的 OpenAI 兼容模型配置）
LANGFUSE_OPENAI_API_KEY=${OPENAI_API_KEY}
LANGFUSE_OPENAI_BASE_URL=${OPENAI_BASE_URL}
```

### 5.3 合并时的四个检查点

1. **不改名**：`MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` 等既有键名保持原样，只在其上方/行尾加注释。
2. **不删键**：未覆盖区间（17–32、38–51）里的键原样保留，缺注释的按 §3 补。
3. **同名冲突**：若原文件已有 `MINIO_ENDPOINT` 之类，以原文件为准，不要被本文模板覆盖成不同默认值。
4. **`${}` 引用**：`LANGFUSE_OPENAI_API_KEY=${OPENAI_API_KEY}` 是 compose 的变量插值语法。`pydantic-settings` **不解析** `${}`，若同键被应用读取会得到字面量 `${OPENAI_API_KEY}`。

---

## 6. 项目结构

### 6.1 目录与职责

```
ai-langgraph-comedic-drama/
├── apps/web/                     React 19 + Vite 8 + TS，纯前端 SPA
├── services/                     每个服务 = 一个 uv workspace 成员（可独立部署）
│   ├── gateway/                  :8000 唯一对外入口 / BFF，挂 /api/v1，校验令牌
│   ├── orchestrator/             :8001 LangGraph StateGraph 编排、检查点、HITL
│   ├── script/  image/  tts/  video/  media/   仅 README，待补骨架
├── packages/python-common/       横切能力：配置、日志、/health 路由（不放业务模型）
├── docs/                         事实与决策（架构、契约、ADR）
├── skills/                       做法与标准（前端视觉等），与 docs 不混放
├── infra/                        预留：docker-compose、litellm 配置、初始化 SQL
├── AGENTS.md                     Agent / 人的入口约定与验收标准
├── Makefile                      setup / dev / build / test / lint / clean
└── pyproject.toml                uv workspace 聚合根（package = false）
```

### 6.2 已落地 vs 未落地（别被目录骗了）

| 项 | 状态 | 依据 |
| --- | --- | --- |
| gateway / orchestrator / python-common | **已落地** | 根 `pyproject.toml:15` 的 members 只列这三个 |
| script / image / tts / video / media | **仅 README** | 目录存在但未进 workspace，`uv sync` 不会装 |
| 前端 `App.tsx` / `main.tsx` / `index.css` | 3 个文件的最小骨架 | `apps/web/src/**` 仅此 3 个 |
| docker-compose | **不存在** | `**/*compose*` 零命中 |
| `.env.example` 中的基础设施变量 | **无消费者** | 同上 |
| MinIO / Langfuse / LiteLLM / Nacos 代码接入 | **零** | 全仓检索仅命中文档与 `.env.example` |

### 6.3 依赖方向（与 AGENTS.md 一致）

```
apps/web ──HTTP──> gateway ──HTTP──> orchestrator / script / image / tts / video / media
                     │                          │
                     └────── 共用 packages/python-common（仅横切）
所有后端 ──> LiteLLM（模型） / Nacos（配置） / MinIO（产物） / Langfuse（trace） / PostgreSQL（业务）
```

禁止：服务间直接 import 对方代码；前端直连内部服务；应用直连模型厂商。

### 6.4 新增服务时必须同步的 5 处

1. 根 `pyproject.toml` 的 `[tool.uv.workspace] members`（`pyproject.toml:15`）
2. `Makefile` 的端口变量与 `dev-backend`
3. `.env.example` 的 `<SERVICE>_` 段
4. `README.md` 的目录职责表与端口表
5. 本文 §2.2 端口分配表

---

## 7. 待办与风险

| 级别 | 项 | 影响 |
| --- | --- | --- |
| 高 | 无 compose 编排文件 | `.env.example:52` 之后的基础设施变量无处生效，本地起不来整套环境 |
| 高 | `config.py` 只有 7 个字段 | MinIO / Langfuse / LiteLLM / Nacos / Postgres 变量写了也读不到（`extra="ignore"` 静默丢弃） |
| 高 | `.env` 相对 CWD | 非仓库根启动 → 配置静默失效 |
| 中 | `POSTGRES_*` 与 `DATABASE_URL` 双份事实 | 改一处忘另一处，连到错误库 |
| 中 | 预签名 host 与内网/公网端点混淆 | 下载 URL 在浏览器侧解析失败 |
| 中 | `.env.example` 未覆盖区间未知 | 合并模板可能重复或冲突，需人工逐行比对 |
| 低 | 5 个服务目录无端口约定 | 补骨架时端口可能撞车 |

---

## 8. 自检清单（改配置时逐条过）

- [ ] 新变量已加入 `ServiceSettings`，否则 `.env` 里写了也不生效
- [ ] 新变量在 `.env.example` 中有**一行中文用途注释**
- [ ] 既有键名未改名（`git diff .env.example` 只应出现新增行与注释行）
- [ ] MinIO 段含 `ENDPOINT` + `PUBLIC_ENDPOINT` 两项
- [ ] Postgres 段含 `POSTGRES_*` + `DATABASE_URL`，且两处值一致
- [ ] 无真实密钥写入任何被 git 跟踪的文件
- [ ] 端口变更已同步 `Makefile` / `README.md` / 本文 §2.2
- [ ] 从仓库根启动过一次服务，确认配置真的读到了（看日志里的 host/端口）
