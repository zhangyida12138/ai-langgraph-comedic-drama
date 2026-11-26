# Langfuse / LiteLLM / Nacos 在本项目中的角色与接入方式

> 状态：**约定文档（v1）**。本文只定义"应该怎么接"，代码尚未落地。
> 适用范围：`services/*`（FastAPI + LangGraph）与 `apps/web`（React）。
> 与 `steps.md` 的关系：观测部分对应**卷 B（Langfuse）**，本文不重复其 T0–T20；LiteLLM 与 Nacos 为新增组件，建议在 `steps.md` 增开**卷 D（模型网关）**与**卷 E（Nacos AI 资源）**。

---

## 0. 一句话结论

| 组件 | 一句话职责 | 唯一事实源 |
| --- | --- | --- |
| **LiteLLM** | 所有模型调用的**唯一出口**：模型别名、provider 密钥收敛、重试/回退、按 key 的配额与成本 | 模型路由与凭据 |
| **Langfuse** | 所有生成任务的**唯一观测面板**：一次生成 = 一个 trace，节点与 LLM 调用成树 | trace / 成本 / 质量数据 |
| **Nacos** | AI 资源的**唯一注册中心**：MCP Server 端点、tool 描述、Prompt 模板（版本 + 标签） | Prompt 与 MCP/tool 元数据 |

三者互不越界：**LiteLLM 不存 prompt、Langfuse 不做模型路由、Nacos 不存 trace。**

---

## 1. 现状（本轮已验证）

| 事实 | 证据 |
| --- | --- |
| 仓库内**不存在** Langfuse / LiteLLM / Nacos 的任何依赖、配置或代码 | 全仓 `**/*.md` 检索 `LiteLLM\|litellm\|Nacos\|nacos\|MCP\|prompt` 无命中；`packages/python-common/pyproject.toml:6-10`、`services/orchestrator/pyproject.toml:6-11` 依赖清单中均无相关项 |
| 配置统一走 `pydantic-settings`，`.env` 文件，`extra="ignore"` | `packages/python-common/src/cdrama_common/config.py:18-29` |
| 环境变量约定：通用变量无前缀，服务专属用 `<SERVICE>_` 前缀 | `config.py:3-6` |
| `.env` 是**相对当前工作目录**的路径 | `config.py:15`（`ENV_FILE = ".env"`）→ 多服务各自 CWD 不同，见 §8.2 |
| 已有 Langfuse 接入规划（T0–T20）、trace 粒度与降级要求 | `steps.md:114-193` |
| 前端是 React 19 + Vite 8 + TS 7，**纯 CSS**（无 Tailwind / 无 UI 库 / 无 CSS-in-JS） | `apps/web/package.json:12-23`、`apps/web/src/index.css`、`apps/web/src/main.tsx:5` |
| orchestrator 目前是最小两节点图 `plan → draft` | `services/orchestrator/src/orchestrator/graph.py:30-38` |

结论：三个组件全部是**从零接入**，不存在需要迁移的旧实现；本文的所有代码片段都是"待新增"。

---

## 2. 职责边界

### 2.1 谁负责什么（按能力切，不按组件切）

| 能力 | 归属 | 说明 |
| --- | --- | --- |
| provider API Key、模型别名（`cdrama-script-large` 等） | LiteLLM | 业务代码**只认别名**，不认 `gpt-*` / `qwen-*`，换模型不改业务代码 |
| 重试、超时、上下文超限回退、限流 | LiteLLM | `litellm_settings.request_timeout` / `context_window_fallbacks` / `default_fallbacks` |
| 按租户 / 按服务的成本与配额 | LiteLLM | 每个服务 + 每个租户一个 virtual key，成本落在 key 维度 |
| 图节点 span、节点耗时、状态流转 | 应用侧（LangGraph callback） | 只有应用知道节点语义 |
| LLM 调用明细（model / tokens / 成本 / 完整消息） | LiteLLM → Langfuse（或应用侧，见 §7.1） | 二选一，**不可双报** |
| Prompt 模板、变量、版本、灰度标签 | Nacos | Prompt 的唯一事实源 |
| MCP Server 端点与 tool 描述 | Nacos | 注册 + 订阅 + 端点发现 |
| 业务数据（剧本、分镜、任务） | PostgreSQL（业务库） | 与 Langfuse 存储**物理隔离**（`steps.md:141`） |

### 2.2 组件拓扑

```mermaid
flowchart LR
    subgraph Web["apps/web (React 19 + Vite)"]
        UI["UI / 分镜编辑器"]
    end

    subgraph Edge["services/gateway"]
        GW["FastAPI 网关<br/>鉴权 / 租户 / SSE"]
    end

    subgraph Core["生成链路"]
        ORC["orchestrator<br/>LangGraph"]
        SVC["script / image / tts / video"]
    end

    subgraph AI["AI 基础设施"]
        LLM["LiteLLM Proxy<br/>:4000 /v1"]
        NACOS["Nacos 3.1+<br/>AI Registry"]
        LF["Langfuse<br/>自托管 / 独立库"]
    end

    UP["模型 provider<br/>(OpenAI / 通义 / …)"]

    UI -->|"HTTP / SSE"| GW
    GW --> ORC
    ORC --> SVC
    SVC -->|"OpenAI 兼容调用<br/>model = 别名"| LLM
    LLM --> UP
    SVC -->|"get_prompt / get_mcp_server"| NACOS
    ORC -->|"trace: 图节点"| LF
    LLM -.->|"可选：LLM 明细回传"| LF
```

---

## 3. 一次生成任务的完整链路（目标态）

```mermaid
sequenceDiagram
    participant U as 前端
    participant G as gateway
    participant O as orchestrator
    participant N as Nacos
    participant L as LiteLLM
    participant F as Langfuse
    participant P as provider

    U->>G: POST /api/v1/tasks  (tenant_id, user_id, 题材)
    G->>O: 转发 + trace 上下文
    O->>F: 开 trace（session_id=task_id, user_id=user_id）
    O->>N: get_prompt("cdrama.orchestrator.plan", label="stable")
    N-->>O: 模板 + 变量定义
    O->>L: POST /v1/chat/completions (model="cdrama-plan")
    L->>P: 实际 provider 调用
    P-->>L: 结果 + usage
    L-->>O: OpenAI 兼容响应
    O->>F: 节点 span 结束（耗时 / 状态）
    O-->>G: 进度事件（SSE）
    G-->>U: 分镜 / 进度
```

关键约束：**`task_id` 必须在 gateway 生成并透传到 orchestrator**，否则 Langfuse 的 `session_id` 无法与业务对账（`steps.md:140` 已定此规则）。

---

## 4. Langfuse

### 4.1 角色

- 一次生成任务 = 1 个 trace；每个图节点 = 1 个 observation；LLM 调用 = 子 observation（`steps.md:139`）。
- `session_id` = 任务 ID，`user_id` = 用户 ID，`tags` = 服务名 / 题材 / 模型（`steps.md:140`）。
- 自托管，存储与业务 PostgreSQL 隔离（`steps.md:141`）。

### 4.2 接入点：只接两处，别铺开

| 接入点 | 做什么 | 代码位置（待新增） |
| --- | --- | --- |
| `packages/python-common/src/cdrama_common/observability.py` | 读配置、构造 `CallbackHandler`、key 缺失时返回 no-op、提供 `@observe` | 对应 `steps.md` T6 / T7 |
| `services/orchestrator` 图调用入口 | 把 handler 注入 `config["callbacks"]` | `services/orchestrator/src/orchestrator/main.py` 调用 `build_graph()` 处 |

Langfuse 官方 LangChain/LangGraph 集成方式为构造 `CallbackHandler` 后注入调用配置：

```python
from langfuse.langchain import CallbackHandler

handler = CallbackHandler()
result = graph.invoke(state, config={"callbacks": [handler]})
```

> 导入路径随 SDK 大版本变化（`langfuse.langchain` 为当前文档写法），落地时按实际安装版本核对——`steps.md:129` 已把这一点标为待实测。

### 4.3 no-op 降级（硬要求）

```python
def get_langfuse_handler(settings) -> list:
    """未配置 key 或显式关闭时返回空列表，调用侧写法不变。"""
    if not settings.langfuse_tracing_enabled or not settings.langfuse_public_key:
        return []
    from langfuse.langchain import CallbackHandler  # 延迟导入：未启用时不加载 SDK
    return [CallbackHandler()]
```

调用侧永远是 `config={"callbacks": get_langfuse_handler(settings)}`，不写 `if`——这样"没配 key"和"配了 key"走同一条代码路径，测试才覆盖得住（`steps.md` T7 / T16 验收）。

### 4.4 隐私红线

剧本、人设、prompt 都含创作内容，属用户资产。上报前必须明确：

- 上报字段白名单（`steps.md` T18 待产品决策）：`model` / `tokens` / `latency` / `status` / `task_id` **必报**；`messages` 全文**默认不报**。
- LiteLLM 侧对应开关：`litellm_settings.turn_off_message_logging: true`（只记 metadata，不记消息体）、`redact_user_api_key_info: true`。
- 保留期与删除策略需在 ADR 里定死（`steps.md` T17）。

---

## 5. LiteLLM

### 5.1 角色

模型访问的**唯一出口**。业务代码只依赖 OpenAI 兼容协议 + 模型别名，provider 变更、key 轮换、限流都收敛在网关。

### 5.2 `config.yaml` 结构（仅本项目需要的部分）

```yaml
# infra/docker/litellm/config.yaml（待新增）
model_list:
  - model_name: cdrama-plan            # 业务代码用的别名
    litellm_params:
      model: openai/qwen-max           # provider 真实模型
      api_base: os.environ/QWEN_BASE_URL
      api_key: os.environ/QWEN_API_KEY
    model_info:
      mode: chat
  - model_name: cdrama-image
    litellm_params:
      model: openai/wanx-v1
      api_base: os.environ/WANX_BASE_URL
      api_key: os.environ/WANX_API_KEY

litellm_settings:
  request_timeout: 120
  default_fallbacks: ["cdrama-plan-backup"]
  context_window_fallbacks: [{ "cdrama-plan": ["cdrama-plan-long"] }]
  turn_off_message_logging: true        # 隐私：不把消息体写进 callback
  redact_user_api_key_info: true
  # 观测开关见 §7.1：默认关闭下方两行，由应用侧统一上报
  # success_callback: ["langfuse"]
  # failure_callback: ["langfuse"]

general_settings:
  disable_spend_logs: false             # 保留：成本按 key 归因需要它
```

> 字段名以官方 `config_settings` 文档为准（`model_list` / `litellm_settings` / `general_settings` 三组顶层键，`success_callback` / `failure_callback` / `callbacks` / `langfuse_default_tags` / `turn_off_message_logging` / `redact_user_api_key_info` / `default_fallbacks` / `context_window_fallbacks` 均在官方索引内）。

### 5.3 凭据纪律（重要）

- **业务服务不得持有 master key。** master key 只给运维在管理面签发/回收 virtual key。
- 每个服务一个 virtual key；需要按租户计费时，用 key 的 `user_id` / `team_id` 维度挂租户，而不是在业务库另算一遍。
- 服务侧配置项叫 `litellm_api_key`（virtual key），不叫 `litellm_master_key`——命名本身就防止误用。

### 5.4 与 Nacos 的边界

LiteLLM 支持 `mcp_aliases`（把 MCP server 别名映射给网关代理工具调用），但**本项目不采用**：

- MCP 的注册与发现归 Nacos（唯一事实源），网关再做一层别名等于双注册中心；
- 工具调用的租户隔离、权限校验必须在应用层（`steps.md` 卷 A 的租户模型），网关代理会把这一步挪到错误的位置。

例外：若后续需要"模型 + 工具"统一计费，再评估 `mcp_aliases`，且必须同步写 ADR。

---

## 6. Nacos

### 6.1 版本与能力前提（已验证）

- Python SDK：`nacos-sdk-python` v3，支持 Nacos **3.x**，要求 Python **3.10+**（本项目 `requires-python = ">=3.11"`，兼容）。
- **AI Client 功能要求 Nacos 服务端 ≥ 3.1.0**，低于该版本只能做配置中心，不能用 MCP / Prompt / Agent Card。
- 传输模式：Prompt 支持 gRPC + HTTP（gRPC 不可达时自动回退 HTTP）；MCP Server 与 Agent Card 管理**只走 gRPC**。
- 使用 `NacosAIService.create_ai_service(client_config)` 取得 AI 客户端。

### 6.2 存什么、怎么命名

| 资源 | 命名规范 | 用途 |
| --- | --- | --- |
| Prompt | `cdrama.{service}.{purpose}`，如 `cdrama.script.outline` | 模板 + `{{variable}}` + 默认值 |
| Prompt 标签 | `stable`（生产读取）/ `latest`（服务端维护）/ `canary`（灰度） | 生产读 `stable` 或显式版本，本地读 `latest` |
| MCP Server | `cdrama-{capability}`，如 `cdrama-image-gen` | `release_mcp_server` 存元数据 + `tool_spec`；`register_mcp_server_endpoint` 存地址 |
| 命名空间 | `cdrama-dev` / `cdrama-prod` | 环境隔离（不是租户隔离——Prompt 与 MCP 是全局资源） |
| Group | `DEFAULT_GROUP` | 不额外分层，避免 data_id 与 group 语义打架 |

**Prompt 版本策略（硬约束）**：生产环境禁止读 `latest`。`latest` 由服务端在发布时自动指向新版本，生产跟 `latest` 等于把"上线即变更"变成默认行为，与灰度/审核流程冲突（Nacos 官方对 `latest` 的说明亦如此）。生产用显式版本号或 `stable` 标签。

### 6.3 读取 Prompt

```python
from v2.nacos import ClientConfigBuilder, NacosAIService
from v2.nacos.ai.model.ai_param import GetPromptParam

client_config = (ClientConfigBuilder()
                 .server_address(settings.nacos_server_addr)
                 .namespace_id(settings.nacos_namespace)
                 .username(settings.nacos_username)
                 .password(settings.nacos_password)
                 .build())
ai_client = await NacosAIService.create_ai_service(client_config)

prompt = await ai_client.get_prompt(
    GetPromptParam(prompt_key="cdrama.script.outline", label="stable")
)
text = prompt.render({"genre": genre, "episode_count": str(n)})
```

`render` 会先用 `PromptVariable.defaultValue` 填充，再用传入值覆盖；占位符是 `{{variableName}}`。

### 6.4 发现 MCP Server 与 tool

```python
from v2.nacos.ai.model.ai_param import GetMcpServerParam

mcp = await ai_client.get_mcp_server(GetMcpServerParam(mcp_name="cdrama-image-gen"))
# mcp 为 McpServerDetailInfo：端点 + 版本 + tool_spec
```

- **tool 清单不单独存储**：tool 由 MCP Server 自描述，Nacos 里只保存 server 级元数据与可选的 `tool_spec`。应用拿到端点后用 MCP client 连上去 `tools/list`，不要维护第二份 tool 名单。
- **订阅变更**：`subscribe_mcp_server` / `subscribe_prompt` 注册回调，避免轮询；本项目的图节点是短生命周期，**首次读取 + 进程内缓存**即可，订阅留给常驻服务（gateway）可选使用。

### 6.5 不可用时的降级（硬要求）

Nacos 是配置中心，**不能成为生成链路的单点**：

1. Prompt：仓库内保留 `packages/python-common/src/cdrama_common/prompts/{prompt_key}.jinja` 作为 fallback；Nacos 读失败 → 记 WARN 日志 + 用本地版本，**不抛异常**。
2. MCP 端点：读失败 → 该能力降级为"不可用"，返回明确的业务错误码，不重试到超时。
3. 启动：Nacos 不通时服务**照常启动**（与 `config.py:36-38` 对 `database_url` 的处理一致——骨架阶段缺失不阻断启动）。

---

## 7. 三者交叉点：三个必须先定死的冲突

### 7.1 冲突一：trace 会被上报两次

LiteLLM 配 `success_callback: ["langfuse"]` 时会**自己建 trace**；应用侧 `CallbackHandler` 也会建 trace。两边同时开 = 一次生成两条互不相干的 trace 树，看板直接失真。

| 方案 | 做法 | 优点 | 缺点 | 结论 |
| --- | --- | --- | --- | --- |
| **A（默认）** | 应用侧统一上报，LiteLLM 不配 langfuse callback | 图节点与 LLM 调用天然在同一棵树；只需一套配置 | 网关级限流/多 provider 对比指标要看 LiteLLM 自己的 spend log | ✅ **采用** |
| B | LiteLLM 上报，应用侧只传 task_id 关联 | 网关指标与 trace 合并 | 需要把 trace 上下文通过请求 metadata 透传进网关，链路更长；`langfuse_enable_update_trace_keys` 一类开关的版本兼容性待实测 | 后续优化项，须先写 ADR |

选 A 的理由很简单：LangGraph 的 callback 机制本来就产出完整树（`steps.md:127-129`），再让网关上报一次只会制造噪声。成本数据由 LiteLLM 的 spend log 按 virtual key 归因，和 Langfuse 的 trace 各管一段，**不做强行合并**。

### 7.2 冲突二：Prompt 会有两个源

Langfuse 也有 Prompt Management。本项目里 **Prompt 的唯一事实源是 Nacos**，禁止在 Langfuse 另建一份——两份 prompt 一旦漂移，线上行为无法复现。

Langfuse 只接收"渲染后的文本"作为观测数据（且在隐私白名单允许时），不承担版本管理职责。

### 7.3 冲突三：Langfuse 自带的 LLM 网关不要开

`steps.md:141` 已确认 Langfuse 官方 compose 中存在 `langfuse-ai-gateway` 组件。本项目已有自建 LiteLLM 网关，两者叠加会形成两跳代理（延迟 + 计费口径不一致）。

**结论：自托管 Langfuse 时禁用内置 LLM 网关，只保留 web / worker / 存储三件套。** 部署时在 compose 里显式关闭该服务（具体服务名与开关以所锁定版本的自托管部署文档为准，列为待实测）。

---

## 8. 配置改造点（`packages/python-common/src/cdrama_common/config.py`）

### 8.1 新增字段（最小改动：平铺，保持现有风格）

`ServiceSettings` 现有字段命名与 `extra="ignore"` 决定了新增字段无需改任何加载逻辑，只要加字段名（`langfuse_host` ↔ `LANGFUSE_HOST`）。

```python
class ServiceSettings(BaseSettings):
    ...
    # —— Langfuse（steps.md 卷 B）——
    langfuse_tracing_enabled: bool = False
    langfuse_host: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None

    # —— LiteLLM 模型网关 ——
    litellm_base_url: str | None = None      # 例 http://127.0.0.1:4000/v1
    litellm_api_key: str | None = None       # virtual key，非 master key

    # —— Nacos AI Registry ——
    nacos_server_addr: str | None = None     # 例 127.0.0.1:8848
    nacos_namespace: str | None = None       # cdrama-dev / cdrama-prod
    nacos_username: str | None = None
    nacos_password: str | None = None
    nacos_ai_enabled: bool = False
```

默认值全部为 `None` / `False`：**没配 = 不用**，与 `steps.md` 的"未配置即 no-op"降级要求一致。

### 8.2 一个真实坑：`.env` 是相对 CWD 的

`config.py:15` 用的是 `ENV_FILE = ".env"`。`make dev-backend` 从仓库根启动时能读到，但从 `services/orchestrator` 目录直接 `uvicorn` 启动就读不到——两边行为不一致，且**不报错**（`extra="ignore"` + 全默认值），表现为"本地配了 key 但 trace 没出来"。

三种解法，按侵入性排序：

1. **（推荐）** 保持现状，把"必须从仓库根启动"写进 README/Makefile 约束，并加一条启动自检：`app_env=local` 且 `langfuse_tracing_enabled=true` 但 `langfuse_public_key is None` 时，启动打 WARN。
2. 改为 `Path(__file__).resolve().parents[4] / ".env"` —— 硬编码层级，包被安装到 site-packages 后失效。
3. 由部署层注入真实环境变量，`.env` 只服务本地开发 —— 生产正解，但需改 infra。

选 1，成本最低且不引入新故障模式。

---

## 9. 环境变量总表

| 变量 | 归属 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- | --- |
| `LANGFUSE_TRACING_ENABLED` | 应用 | 否 | `false` | 总开关；`false` 时全链路 no-op |
| `LANGFUSE_HOST` | 应用 | 是（启用时） | — | 自托管地址，如 `http://langfuse:3000` |
| `LANGFUSE_PUBLIC_KEY` | 应用 | 是（启用时） | — | Langfuse project public key |
| `LANGFUSE_SECRET_KEY` | 应用 | 是（启用时） | — | Langfuse project secret key（只进 `.env`，不入库） |
| `LITELLM_BASE_URL` | 应用 | 是 | — | 网关 OpenAI 兼容入口，**带 `/v1`** |
| `LITELLM_API_KEY` | 应用 | 是 | — | virtual key（**不是** master key） |
| `NACOS_SERVER_ADDR` | 应用 | 是（启用时） | — | `host:8848`；本项目自定义名，SDK 初始化时显式传入 |
| `NACOS_NAMESPACE` | 应用 | 否 | `""`（public） | 用 `cdrama-dev` / `cdrama-prod` 隔离环境 |
| `NACOS_USERNAME` / `NACOS_PASSWORD` | 应用 | 否 | — | Nacos 开启鉴权时必须给 |
| `NACOS_AI_ENABLED` | 应用 | 否 | `false` | 本项目自定义开关；`false` 时跳过 AI Client 初始化（只读配置中心） |

真实值只写仓库根 `.env`（`config.py:6` 的约定），仓库内只提交键名。

---

## 10. 失败与降级矩阵

| 故障 | 表现（若不处理） | 处理策略 | 用户可见结果 |
| --- | --- | --- | --- |
| Langfuse 不可达 | 生成请求被观测 SDK 拖慢或抛错 | handler 内部异步批量上报；异常吞掉并计数；`tracing_enabled=false` 全关 | 生成正常，观测缺失 |
| 未配置 Langfuse key | 启动报错 | `get_langfuse_handler()` 返回 `[]` | 生成正常 |
| LiteLLM 不可达 | 全链路 5xx | 单次重试 + 明确错误码 `MODEL_GATEWAY_UNAVAILABLE`；不静默切直连 provider（会把密钥散回业务服务） | 明确失败，可重试 |
| LiteLLM 别名不存在 | 500 且原因晦涩 | 启动时校验：本服务用到的别名是否在 `/v1/models` 中，缺失则启动 WARN + 首个请求即明确报错 | 启动即暴露 |
| Nacos 不可达（Prompt） | 启动失败或生成中断 | 本地 fallback 模板 + WARN | 生成正常（可能用旧 Prompt） |
| Nacos 不可达（MCP） | 能力缺失 | 该工具能力标记不可用 | 明确报错，不超时 |
| Nacos 版本 < 3.1.0 | AI Client 初始化失败 | 启动时探测版本，低于则 `nacos_ai_enabled` 强制降级 | Prompt 走本地文件 |
| Prompt 变量缺失 | 渲染出 `{{x}}` 残留 | `render` 后断言无 `{{` 残留，有则 WARN 并回退上一版本 | 生成正常 |

---

## 11. 落地顺序

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| P0 | 本文评审通过；`docs/README.md` 索引更新 | 链接可达 |
| P1 | Langfuse：compose（`--profile obs`）+ `observability.py` + orchestrator 注入 | 跑一次 `preview`，Langfuse 中看到 `plan → draft` 两节点 trace；无 key 时启动不报错 |
| P2 | LiteLLM：compose + `config.yaml` + 两个别名 + 服务侧改用 `LITELLM_BASE_URL` | 现有 orchestrator 的 LLM 调用（待实现）全部经网关；业务代码无 provider 名 |
| P3 | Nacos：部署 3.1+ + 建命名空间 + 迁 1 个真实 Prompt + `get_prompt` 接入 + 本地 fallback | 改 Nacos 里 Prompt 后无需重启即生效；断开 Nacos 仍能生成 |
| P4 | Nacos MCP：注册 1 个 MCP Server + 服务侧发现并 `tools/list` | 端点变更后（重启服务）能拿到新地址 |
| P5 | 隐私与成本：字段白名单、`turn_off_message_logging`、virtual key 按服务签发 | 审计一次真实 trace，确认无创作正文外泄 |

P1 与 P2 可并行；P3 依赖 P2（Prompt 里的模型别名要与网关别名一致）。

---

## 12. 未核实 / 待实测清单（诚实标注）

| 项 | 状态 | 怎么验证 |
| --- | --- | --- |
| `langfuse.langchain.CallbackHandler` 的导入路径（SDK 大版本差异） | 官方文档当前写法，未在本机安装验证 | 装完 SDK 后 `python -c "from langfuse.langchain import CallbackHandler"` |
| LangGraph `graph.invoke` 注入 callbacks 是否自动成树 | 按 LangChain callback 通用机制推断（`steps.md:129` 同结论） | P1 在 Langfuse UI 看树形结构 |
| Nacos 3.x 具体小版本（`3.1.0` 为 AI Client 下限） | 官方 SDK README 明确要求 ≥3.1.0；本项目未部署 | 部署后 `GET /nacos/v1/console/server/state` 看 version |
| Langfuse 自托管 compose 中关闭 `langfuse-ai-gateway` 的具体开关 | `steps.md:141` 只确认该组件存在，未确认关闭方式 | 拉取锁定的 compose 版本后核对服务定义 |
| LiteLLM 把 request metadata 写入已有 trace 的字段名 | 未验证，本文未使用该能力（见 §7.1 方案 B） | 若启用方案 B 再实测 |
| Nacos Prompt 的 `stable` 标签是否需要在控制台手工创建 | 官方文档称自定义标签可创建，`latest` 由服务端维护 | 建库时在控制台创建 |

---

## 13. 参考

- LiteLLM `config_settings`（`model_list` / `litellm_settings` / `general_settings` 全量字段）：https://docs.litellm.ai/docs/proxy/config_settings
- LiteLLM ↔ Langfuse 回调（`success_callback: ["langfuse"]`，需要 `LANGFUSE_PUBLIC_KEY/SECRET_KEY/HOST`）：同上，Logging/Callback 段
- Nacos Python SDK v3 README（AI Client、MCP Server、Prompt、Agent Card 的完整参数）：https://github.com/nacos-group/nacos-sdk-python
- Nacos Prompt 管理（promptKey / 版本 / 标签 / `latest` 语义）：https://nacos.io/ （文档中心 → AI → Prompt 管理；具体路径随版本文档调整，以站点当前为准）
- Langfuse LangChain/LangGraph 集成（`CallbackHandler` + `config={"callbacks": [...]}`）：https://langfuse.com/docs/integrations/frameworks/langchain （与 `steps.md:128` 记录的官方路径一致）
- 项目内：`steps.md` 卷 B（Langfuse T0–T20）、`packages/python-common/src/cdrama_common/config.py`、`apps/web/README.md`
