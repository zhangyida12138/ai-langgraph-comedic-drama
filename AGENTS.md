# AGENTS.md

给在此仓库工作的 AI agent / 自动化工具的入口约定。人也可以按这张表找文档。

## 按任务类型必读

| 任务涉及 | 先读 | 性质 |
| --- | --- | --- |
| 任何前端页面、组件、样式、配色、布局、动效、空态 | `skills/frontend-glass-ui/SKILL.md` + 本文「前端规范」 | **强制**：SKILL 的「硬约束」「自检清单」+ 本文「前端规范」「交付前自检」即验收标准 |
| 新增 / 修改前端功能模块、页面拆分、跨模块复用 | 本文「前端规范」 | **强制** |
| 新增 / 修改后端服务、领域模型、用例、仓储、外部适配 | 本文「DDD 分层与依赖方向」 | **强制** |
| 模型调用、观测、prompt、MCP / tool 接入 | `docs/architecture/langfuse-litellm-nacos.md` | **强制**：含环境变量、降级与待实测清单 |
| 认证 / 多租户 / 待办编号 | `steps.md` | 参考 |

## 硬约定（违反即需在 PR/说明里给出理由）

1. **前端依赖白名单**：允许 `shadcn/ui`（源码复制式，落 `apps/web/src/components/ui/`）及其底座 `radix-ui`、样式引擎 `tailwindcss`、工具 `clsx` / `tailwind-merge` / `class-variance-authority`、图标 `lucide-react`。白名单外新增依赖（运行时或构建）须先说明理由并确认。设计令牌仍以 `skills/frontend-glass-ui/tokens.css` 为唯一来源，不另起一套色值。
2. **前端只访问 gateway**：`apps/web` 经 Vite 代理访问 `/api` 与 `/health`，不直连内部微服务（`apps/web/vite.config.ts:12-16`）。
3. **Python 配置只走 `ServiceSettings`**：`from cdrama_common.config import get_settings`，不在业务代码里直接读 `os.environ`。
4. **密钥只进 `.env`**：仓库内只提交键名说明，不提交真实值。
5. **新增 Python 服务**：同步更新根 `pyproject.toml` 的 `[tool.uv.workspace] members`，否则 `uv sync` 不会装它。
6. **文档与技能不混放**：`docs/` 放事实与决策（架构 / 接口 / ADR / 部署），`skills/` 放做法与标准。
7. **分层目录不得绕过**：业务代码不写在 `main.py` / `App.tsx` 里。入口文件只做装配（注册路由、注入依赖、挂载根组件），出现业务逻辑即视为违规。
8. **依赖方向单向，不得回指**：详见「前端规范」「DDD 分层与依赖方向」的依赖矩阵，反向 import 一律视为结构缺陷，不因"只是暂时这样"而放行。
9. **单文件规模阈值**：前端组件 / 后端模块单文件 > 200 行，或单函数 > 50 行，必须先给出拆分理由，否则拆开。
10. **冲突时的优先级**：本文规则 > `skills/*/SKILL.md` > 其他文档。SKILL 与本文冲突处（例如 SKILL 写"不引入任何 UI 库"）以本文为准，并应提 issue 同步修订 SKILL。

## 前端规范

### shadcn/ui 的定位（只做底座，不做视觉）

- **是什么**：源码复制式组件集合（不是运行时组件包），落在 `apps/web/src/components/ui/`，可读可改。
- **负责**：可访问性原语、键盘交互、焦点管理、表单控件的无样式行为（基于 Radix）。
- **不负责**：本项目的视觉。玻璃层级、令牌、间距、圆角、动效**全部**由 `skills/frontend-glass-ui/` 决定。
- **令牌映射是硬要求**：shadcn 的语义变量（`--background` / `--foreground` / `--primary` / `--border` / `--ring` / `--radius`）必须**映射到**本项目令牌，不允许两套色值并行维护：

  ```css
  /* apps/web/src/index.css，接在 tokens.css 之后 */
  :root {
    --background: var(--bg-base);
    --foreground: var(--fg-default);
    --primary: var(--accent);
    --border: var(--hairline);
    --ring: var(--accent);
    --radius: var(--radius-md);
  }
  ```

- **改组件的方式**：优先在调用处传 `className` 覆盖；确需改内部时改 `components/ui/` 里的源码并在文件头注释原因。**不要** `fork` 出第二份同名组件。
- **不引入**：完整设计体系（MUI / AntD / Chakra 等）与 shadcn 并存；任何"再来一套主题系统"的做法。

### 目录结构（新增功能的默认落位）

```text
apps/web/src/
├── app/                    路由表、全局 Provider、错误边界、布局骨架
├── pages/<page>/           页面级组件：只做「取数 → 组装 feature → 布局」
├── features/<feature>/     业务功能模块（见下方内部结构）
├── components/
│   ├── ui/                 shadcn/ui 生成物，禁止放业务逻辑
│   └── <domain>/           跨 feature 复用的展示组件（无业务状态）
├── lib/                    api client、cn()、格式化、类型工具；不 import 上层
└── styles/                 tokens.css、globals.css、components.css
```

`features/<feature>/` 内部固定分层：

```text
features/<feature>/
├── components/   该功能专属的展示组件（可含状态，但不含取数细节）
├── hooks/        该功能的组合逻辑（useXxx）
├── api/          该功能的请求函数与 DTO 映射（只经 lib/apiClient）
├── model/        该功能的类型、schema（zod）、状态机、纯函数
└── index.ts      对外唯一出口：只导出页面/其他 feature 真正需要的东西
```

### 可扩展性判据（写新功能前先回答，答不出就说明设计没想清）

| 判据 | 通过条件 |
| --- | --- |
| 新增一个同类页面 | 只加 `pages/<page>/` + 复用已有 feature，**不改**既有页面代码 |
| 新增一个数据源 / 后端变体 | 只加 `features/<f>/api/` 的一个实现 + 在装配处切换，不动组件 |
| 新增一个展示形态（列表 ↔ 卡片 ↔ 表格） | 组件接受数据与回调，形态差异通过 props / 组合实现，不复制业务逻辑 |
| 换掉第三方能力（地图、编辑器、上传） | 收敛在 `lib/` 或 `features/<f>/api/` 的一个适配文件内，替换点唯一 |
| 需求变更只影响一处 | 同一业务概念只有一个定义位置（类型、常量、文案、校验规则不重复） |

任一条做不到，先重构再开发，不要"先堆上再说"。

### 解耦判据（违反即拆分）

- **页面不取数**：`pages/` 不出现 `fetch` / `useEffect` 取数，数据一律来自 `features/<f>/hooks/` 或 `app/` 提供的 loader。
- **组件不直连网络**：`components/` 下不出现 URL 字面量与 `fetch`，请求只在 `api/`。
- **feature 之间不互相 import 内部文件**：只能 `import { X } from "@/features/other"`（走 `index.ts`）。需要共享时提升到 `components/` 或 `lib/`。
- **无环**：`features/a → features/b → features/a` 视为缺陷；用提升共享层或事件/回调打破。
- **`components/ui/` 不 import `features/`、`pages/`、`lib/api`**，保持可移植。
- **跨层不跳层**：`pages` 不直接调 `api/` 里的请求函数（要经 hook 或 model），保证换数据源时改动点唯一。
- **路径别名统一**：目标是 `@/` 指向 `apps/web/src`，不写 `../../../` 形式的深层相对路径。**该别名当前尚未配置**（`apps/web/tsconfig.json` 无 `paths`，`apps/web/vite.config.ts` 无 `resolve.alias`），启用前需两处同步添加：

  ```jsonc
  // apps/web/tsconfig.json → compilerOptions 内
  "baseUrl": ".",
  "paths": { "@/*": ["src/*"] }
  ```

  ```ts
  // apps/web/vite.config.ts → 与 plugins 同级
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } }
  ```

  两处必须同时改（TS 只做类型解析、Vite 才做真实打包解析，只改一处会 typecheck 通过但 build 失败）。未配置前一律用相对路径，不要假定别名可用。

### 样式与视觉

- 玻璃层级、令牌、对比度、回退策略：全部依 `skills/frontend-glass-ui/SKILL.md`，本文不重复。
- Tailwind 只作为 shadcn 组件的工具类引擎；**业务布局与视觉优先用令牌 + 语义 class**，不在 JSX 里写任意值（`bg-[#1a1a1a]`、`rounded-[13px]` 这类）。
- 图标统一 `lucide-react`；自定义品牌图标才用内联 SVG。同一界面不混用图标来源。

## DDD 分层与依赖方向

适用于所有 `services/*` 与 `packages/*` 的 Python 代码。目标不是照搬教科书，而是**让领域逻辑不依赖框架、可单测、可替换外部设施**。

### 每个服务的标准分层

```text
services/<svc>/src/<pkg>/
├── domain/          实体、值对象、聚合、领域服务、领域事件、仓储接口（纯 Python：不 import fastapi/pydantic-ORM/langgraph）
├── application/     用例编排、命令/查询处理、DTO、事务边界、端口（Port）声明
├── infrastructure/  仓储实现（DB/ORM）、外部适配（LLM 网关、Nacos、Langfuse、对象存储、消息）
├── interfaces/      HTTP 路由、请求/响应 schema、依赖注入装配（FastAPI 路由只做协议转换）
└── main.py          仅进程装配：读配置、建连接、挂路由
```

现状说明：`services/gateway`、`services/orchestrator` 目前只有 `main.py`（+ `orchestrator/graph.py`），尚未分层。**新代码按上述结构落位**；改造存量按"本次需求触及的文件"逐步迁移，不做无需求的大规模搬迁。

### 依赖方向（唯一允许的方向）

```text
interfaces ──▶ application ──▶ domain
                    ▲              ▲
                    │              │
              infrastructure ──────┘   （实现 application 声明的 Port / domain 的仓储接口）
```

| 允许 | 禁止 |
| --- | --- |
| `interfaces → application` | `domain →` 任何外层（application / infrastructure / interfaces / 框架库） |
| `application → domain` | `application → infrastructure`（必须经 Port 接口，构造函数注入） |
| `infrastructure → domain`、`infrastructure → application`（仅实现 Port） | `interfaces → infrastructure` 直接取连接/会话 |
| 任意层 → `cdrama_common`（config / logging / health 等横切关注点） | `packages/python-common` 放业务模型（它只放横切基础设施） |
| 跨服务 → 走 HTTP / 消息（gateway 为对外唯一入口） | 跨服务 import 对方的 `domain` 或 `application` 包 |

### 聚合边界规则

- **聚合根是唯一入口**：外部只能通过聚合根操作内部实体，不直接改内部实体状态。
- **一个事务只改一个聚合**：需要同时改两个聚合，用领域事件或应用层补偿（Saga），不要塞进同一事务。
- **跨聚合只存 ID**：聚合间用标识引用，不持有对方对象引用。
- **不变量在聚合内强制**：领域对象自己保证合法性（构造时校验），不依赖数据库约束或路由层校验兜底。
- **领域对象不碰 I/O**：无网络、无文件、无数据库、无 `datetime.now()` 直接调用（时间作为参数注入）。
- **LangGraph 图的归属**：图结构与节点编排属 `application`（用例编排）；节点内调用的 LLM/HTTP 客户端属 `infrastructure`，以 Port 注入。

### 落地要求

- 依赖注入在 `main.py` / `interfaces` 装配，不用模块级全局单例隐式获取连接。
- 新增外部依赖（DB、LLM、Nacos、Langfuse）先在 `application` 定义 Port（`Protocol`），再在 `infrastructure` 实现；先写实现再去调用处引用，视为方向错误。
- 领域层测试不依赖数据库与网络；用内存仓储实现 Port 即可跑。

## 交付前自检（完成代码后必跑，逐条勾选）

**A. 结构合理性**

- [ ] 新代码在约定分层目录内；`main.py` / `App.tsx` 只做装配，无业务逻辑。
- [ ] 依赖方向单向：`domain/` 无外层 import；`application/` 无 `infrastructure/` import；前端无反向 import。
- [ ] 前端无跨 feature 深引用（无 `features/a/...` 直接指到 `features/b/` 内部文件）；对外只经 `index.ts`。
- [ ] 无重复实现：写之前搜过同名类型 / 常量 / 请求函数 / 校验规则。
- [ ] 文件与函数规模在阈值内（> 200 行 / > 50 行已给出理由）。
- [ ] 同一业务概念只有一个定义位置（类型、文案、枚举、校验不散落）。
- [ ] 命名与既有代码一致；无 `utils2` / `helpers` / `common` 这类语义为空的容器。

**B. 风险项**

- [ ] 所有外部调用（LLM、HTTP、DB、存储）有**超时**、重试上限、失败降级路径。
- [ ] 密钥只从 `.env` / 环境变量读取；无硬编码；日志与错误信息不打印密钥、token、用户隐私。
- [ ] 边界处完成输入校验（后端 pydantic、前端 zod），不靠下游兜底。
- [ ] async 路径内无阻塞调用（同步 SDK / 重 CPU 放到线程池或队列）。
- [ ] 新增依赖在白名单内或已获批准；版本已锁定；理由已记录。
- [ ] 数据库 / 协议变更具备迁移与回滚方案，或明确声明无状态。
- [ ] 前端未直连内部服务（只经 `/api`、`/health`）。
- [ ] 失败路径有用户可见反馈，不静默失败、不空 `catch`。
- [ ] 权限与多租户边界未被绕过（越权读写他人数据）。

**C. 生产可用性**

- [ ] 验证命令全绿：`uv run pytest`、`uv run ruff check .`、`pnpm --filter @cdrama/web typecheck`、`pnpm --filter @cdrama/web build`。
- [ ] 新增配置项有默认值、进入 `ServiceSettings`、并写进对应文档表格。
- [ ] 日志结构化、级别合理；主路径无 `TODO` / `FIXME` / `print` 调试残留。
- [ ] 新链路可观测：至少有关键节点日志，接入 Langfuse 的链路由 trace 覆盖（见架构文档）。
- [ ] 外部依赖不可用时的降级行为明确（谁降级、降级后用户看到什么）。
- [ ] 本次变更的影响面已说明：需重启 / 重部署哪些服务、是否需要数据迁移、是否有不兼容变更。
- [ ] 影响性能的改动（新增同步网络调用、大列表渲染、N+1 查询）已评估并说明。

自检结果与未通过项的理由，必须写进 PR 描述 / 交付说明，不允许"我觉得没问题"。

### 结构自检命令（PowerShell，仓库根执行）

```powershell
# 1) domain 层是否误引外层 / 框架
Select-String -Path services\*\src\*\domain\*.py -Pattern "fastapi|sqlalchemy|infrastructure|application|langgraph"
# 2) application 是否直接依赖 infrastructure
Select-String -Path services\*\src\*\application\*.py -Pattern "from .*infrastructure|import .*infrastructure"
# 3) 前端是否跨 feature 深引用（应无输出）
Get-ChildItem apps\web\src\features -Recurse -Include *.ts,*.tsx | Select-String -Pattern 'from\s+.*features/'
# 4) 组件层是否直接发请求（应无输出）
Get-ChildItem apps\web\src\components -Recurse -Include *.tsx | Select-String -Pattern 'fetch\(|http://|/api/'
# 5) 前端单文件行数 Top10
Get-ChildItem apps\web\src -Recurse -Include *.ts,*.tsx | ForEach-Object { [pscustomobject]@{ Lines=(Get-Content $_).Count; Path=$_.FullName } } | Sort-Object Lines -Descending | Select-Object -First 10
```

## 验证命令

| 范围 | 命令 |
| --- | --- |
| 后端 | `uv run pytest`（仓库根）；`uv run ruff check .` |
| 前端 | `pnpm --filter @cdrama/web typecheck`；`pnpm --filter @cdrama/web build` |
| 全链路 | `make dev`（后端 8000 + 前端 5173） |

## 已知环境陷阱

- `.env` 是**相对当前工作目录**解析的（`packages/python-common/src/cdrama_common/config.py:15`）：后端必须从仓库根启动，否则配了 key 也不生效且不报错。
- Vite 8 默认只绑 IPv6 回环：用 `http://localhost:5173`，`127.0.0.1:5173` 连不上。
- **shadcn CLI 会重写样式入口**：`npx shadcn@latest init` 会改写 `src/index.css` 并注入自己的 CSS 变量与 Tailwind 指令，可能覆盖令牌与现有样式。执行前先备份 `index.css` 与 `tokens.css`，执行后按上文「令牌映射」合并，并用 `git diff` 逐行确认没有丢令牌。
- **Tailwind preflight 会重置基础样式**：启用后需复核 `body` 底色、字号、边距是否被重置，必要时关闭 preflight 或在 `globals.css` 中重新声明。
- **shadcn 组件默认视觉与本项目不符**：生成后必须走「玻璃 + 令牌」改造，直接使用默认 `bg-white` / `shadow-md` 会破坏视觉一致性，也会触发对比度检查失败。
