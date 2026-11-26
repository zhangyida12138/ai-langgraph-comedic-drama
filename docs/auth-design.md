# 认证设计（登录 / 注册 / 找回密码）

> 适用范围：`gateway` 服务的 `/api/v1/auth/*` 与 `apps/web` 的登录、注册、忘记密码、重置密码页面。
> 本文是**契约**：代码与本文不一致时，以本文为需求、以代码为现状，二者必须同步修正。

## 1. 仓库现状调研（带证据）

| 关注点 | 结论 | 证据 |
| --- | --- | --- |
| 前端框架 | React 19 + Vite 8 + TypeScript（`strict`、`verbatimModuleSyntax`），本轮新增 `react-router-dom` 7 | `apps/web/package.json:13-17`、`apps/web/tsconfig.json:1-20` |
| 前端如何访问后端 | 只访问同源 `/api`、`/health`，由 Vite dev server 代理到 gateway（`:8000`） | `apps/web/vite.config.ts:9-16` |
| 后端语言/框架 | Python ≥3.11 + FastAPI，`gateway` 是唯一对外入口 | `services/gateway/src/gateway/main.py:40`、`pyproject.toml` |
| 原鉴权入口 | 无（`create_app` 原先只挂 `/health`），因此认证是从零新增，不是改造存量 | `services/gateway/src/gateway/main.py:40-106` |
| 分层约定 | `interfaces → application → domain`，infrastructure 实现 application 端口 | `AGENTS.md`「DDD 分层与依赖方向」 |
| 数据库 | 业务 PostgreSQL 17，独立实例（与 langfuse / litellm 的库互不复用），只绑回环 | `docker-compose.yml:273-291` |
| ORM / 迁移 | 原仓库无 SQLAlchemy / Alembic，本轮新增 `sqlalchemy[asyncio]`、`asyncpg`、`alembic` | `services/gateway/pyproject.toml` |
| 表结构定义 | 迁移是权威 DDL，ORM 只做映射 | `services/gateway/migrations/versions/0001_auth_schema.py`、`infrastructure/persistence/tables.py:21` |
| 认证策略参数 | 集中一处、可审计 | `services/gateway/src/gateway/application/policy.py` |
| 配置来源 | `DATABASE_URL` / `JWT_SECRET` 等全部走环境变量，`.env` 不入库 | `services/gateway/src/gateway/settings.py:18-40`、`.env.example` |

## 2. 技术选型与理由

### 2.1 会话方案：短期 JWT + 一次性轮换的 refresh cookie + 服务端会话表

| 方案 | 撤销能力 | 水平扩展 | XSS 风险 | 结论 |
| --- | --- | --- | --- | --- |
| 纯 JWT（无状态） | ❌ 无法撤销，改密/登出后仍有效 | ✅ | 中（token 存哪都危险） | 不采用 |
| 纯 Session Cookie | ✅ | 需共享存储 | 低（HttpOnly） | 可用但每次请求都查库 |
| **JWT access（15 分钟）+ 不透明 refresh（7 天）+ 会话表** | ✅ 撤销会话即可让 access 失效（每次请求校验会话状态） | ✅ 读多写少 | 低（refresh 在 HttpOnly cookie） | **采用** |

实现要点：

- access token：HS256，`typ=access`、`iss`/`aud` 固定，TTL 15 分钟（`security.py:JwtAccessTokenIssuer`）。
- refresh token：32 字节随机串，**只把 SHA-256 存库**（`domain/values.py:hash_token`），明文只出现在 cookie 里。
- 轮换：每次 refresh 先 `revoke` 旧会话再 `add` 新会话，旧 token 立即失效；旧令牌被再次使用视为泄露重放，撤销该用户全部会话（`application/auth.py:refresh_session`）。
- access token 校验同时查会话：会话被撤销（登出、改密、管理员操作）后，未过期的 access token 也立刻失效（`application/auth.py:authenticate`）。
- 改密后额外用 `password_updated_at` 卡住更早签发的 token（`domain/user.py:invalidates_token_issued_at`）。

### 2.2 口令哈希：argon2id

- 参数：`memory_cost=64MiB`、`time_cost=3`、`parallelism=4`、`hash_len=32`（`infrastructure/security.py:24-48`）。
- 选型理由：OWASP 推荐的首选算法；内存硬（memory-hard）显著抬高 GPU/ASIC 离线爆破成本。
- 平滑升级：登录成功时 `needs_rehash` 为真则重算并落库。
- 账号不存在时用**固定的虚拟哈希**做一次等时校验（`AuthServices.dummy_hash`），避免用响应时间枚举账号。
- 哈希/校验放在线程池执行（`asyncio.to_thread`），不阻塞事件循环。

### 2.3 找回渠道：邮件一次性链接

- 令牌：32 字节随机串，库里存 SHA-256；有效期 **30 分钟**；`used_at` 标记一次性消费。
- 申请新链接即作废该用户所有未用链接（`resets.invalidate_for_user`），缩小旧邮件泄露的窗口。
- 重置成功后撤销该用户全部会话并作废剩余重置令牌，强制重新登录。
- **当前实现**：`LogMailer` 写结构化日志（收件人打码，如 `di***@example.com`），本地可通过 `/_dev/mailbox` 取链接联调；**生产 SMTP 供应商尚未接入**（见 §7）。

## 3. 接口契约

前缀：`/api/v1/auth`。除 `me` 外都不需要 access token。

| 方法 | 路径 | 成功 | 说明 |
| --- | --- | --- | --- |
| POST | `/register` | 202 | 幂等；无论邮箱是否已存在都返回同一文案 |
| POST | `/login` | 200 | 返回 access token，同时下发 refresh cookie |
| POST | `/refresh` | 200 | 轮换 refresh token；要求同源（Origin/Referer 校验） |
| POST | `/logout` | 204 | 幂等撤销当前会话并清 cookie；要求同源 |
| POST | `/forgot-password` | 202 | 恒等文案，防账号枚举 |
| POST | `/reset-password` | 204 | 消费一次性 token，撤销全部会话 |
| GET | `/me` | 200 | `Authorization: Bearer <access_token>` |
| GET | `/_dev/mailbox?email=` | 200 | **仅 `APP_ENV=local` 注册**，生产环境该路由不存在 |

### 3.1 请求 / 响应

```http
POST /api/v1/auth/register
{"email": "director@example.com", "password": "Violet-Harbor-2026"}

HTTP/1.1 202 Accepted
{"status": "accepted", "message": "若该邮箱可用，账号已创建并发送欢迎邮件；若已注册则不会重复创建，请直接登录。"}
```

```http
POST /api/v1/auth/login
{"email": "director@example.com", "password": "Violet-Harbor-2026"}

HTTP/1.1 200 OK
Set-Cookie: cdrama_refresh=<opaque>; Path=/api/v1/auth; Max-Age=604800; HttpOnly; SameSite=lax
Cache-Control: no-store

{"access_token": "<jwt>", "token_type": "bearer", "expires_in": 900,
 "user": {"id": "<uuid>", "email": "director@example.com", "created_at": "...", "email_verified": false}}
```

```http
POST /api/v1/auth/forgot-password
{"email": "director@example.com"}

HTTP/1.1 202 Accepted
{"status": "accepted", "message": "若该邮箱已注册，重置链接已发送，请查收邮件（30 分钟内有效）。"}
```

```http
POST /api/v1/auth/reset-password
{"token": "<32+ 字符>", "new_password": "New-Violet-2026"}

HTTP/1.1 204 No Content
```

### 3.2 错误响应（统一结构）

```json
{"code": "invalid_credentials", "message": "邮箱或密码不正确", "details": []}
```

| HTTP | code | 触发场景 | 前端处理 |
| --- | --- | --- | --- |
| 400 | `reset_token_invalid` | 重置令牌不存在/已用/过期 | 提示重新申请 |
| 401 | `invalid_credentials` | 邮箱不存在 / 口令错误 / 账号禁用（**同一文案**） | 提示「邮箱或密码不正确」 |
| 401 | `unauthenticated` | access token 缺失、过期、伪造、会话已撤销 | 重新登录 |
| 403 | `forbidden_origin` | refresh/logout 的 Origin/Referer 不在白名单 | 刷新页面重试 |
| 422 | `invalid_email` | 邮箱格式不合法 | 字段级提示 |
| 422 | `weak_password` | 口令不满足强度策略，`details` 列出全部不满足项 | 一次性列出全部原因 |
| 422 | `validation_error` | 请求体结构/长度不合法（pydantic） | 逐条提示 |
| 429 | `too_many_attempts` | 触发登录限流/锁定，带 `Retry-After` 秒数 | 显示剩余秒数 |
| 503 | `auth_not_configured` | 未配置数据库且非本地环境，认证能力未启用 | 提示联系管理员 |
| 500 | `internal_error` | 未预期异常（堆栈只进日志，不回显） | 通用错误 |

### 3.3 登录 / 刷新时序

```mermaid
sequenceDiagram
    participant U as 浏览器
    participant G as gateway
    participant DB as PostgreSQL
    U->>G: POST /login {email, password}
    G->>DB: 查 users；锁定计数检查（IP+账号）
    G->>G: argon2id 校验（账号不存在则用虚拟哈希等时校验）
    G->>DB: INSERT auth_sessions（只存 refresh 的 SHA-256）
    G-->>U: 200 access_token + Set-Cookie: refresh（HttpOnly, SameSite=Lax）
    U->>G: POST /refresh（cookie 自动携带, 带 Origin）
    G->>G: Origin 白名单校验
    G->>DB: 按 SHA-256 查会话 → 校验未撤销/未过期
    G->>DB: 撤销旧会话 + 插入新会话（一次性轮换）
    G-->>U: 200 新 access_token + 新 refresh cookie
```

## 4. 数据模型

迁移：`services/gateway/migrations/versions/0001_auth_schema.py`；ORM 映射：`infrastructure/persistence/tables.py`。

| 表 | 关键列 | 约束 / 索引 | 说明 |
| --- | --- | --- | --- |
| `users` | `id`、`email`（已 casefold）、`password_hash`、`status`、`email_verified_at`、`password_updated_at` | PK `id`；唯一 `email` | 不启用 `citext` 扩展，避免要求 `CREATE EXTENSION` 权限 |
| `auth_sessions` | `id`、`user_id`、`refresh_hash`、`issued_at`、`expires_at`、`revoked_at`、`ip`、`user_agent` | PK；唯一 `refresh_hash`；索引 `user_id`；FK→`users` ON DELETE CASCADE | 存哈希不存明文 |
| `password_reset_tokens` | `id`、`user_id`、`token_hash`、`expires_at`、`used_at`、`requested_ip` | PK；唯一 `token_hash`；索引 (`user_id`,`used_at`)；FK→`users` CASCADE | 一次性消费 |
| `throttle_counters` | `key`、`count`、`window_start`、`locked_until`、`updated_at` | PK `key`（如 `login:pair:<sha256>`、`login:ip:<ip>`） | 限流跨实例一致 |
| `audit_logs` | `actor_user_id`、`action`、`result`、`ip`、`target_type`、`target_id`、`created_at` | PK；索引 `created_at`；FK→`users` ON DELETE SET NULL | 审计留痕，用户注销后仍保留 |

约定：时间列统一 `timestamptz`，应用侧只写 UTC 的 tz-aware `datetime`；约束名由命名约定生成（`uq_` / `fk_` / `ix_`），保证 ORM 与迁移一致，`--autogenerate` 不会误报差异。

执行迁移：

```bash
make docker-core      # 启动 PostgreSQL（:5432，仅回环）
make db-migrate       # alembic upgrade head
make db-current       # 查看版本
```

## 5. 安全控制清单（威胁 → 措施）

| 威胁 | 措施 | 代码位置 |
| --- | --- | --- |
| 账号枚举（注册/找回/登录） | 注册与找回恒返 202 + 固定文案；登录三种失败原因共用 401 与同一句；账号不存在时做等时虚拟哈希 | `application/auth.py`、`interfaces/http/auth_router.py:46-47` |
| 在线暴力破解 | 双维度限流：IP+账号 5 次/15 分钟→锁 15 分钟；纯 IP 50 次/15 分钟→锁 5 分钟（故意短于账号锁：IP 锁只是防分布式喷洒，设太长会被「匿名刷满阈值锁死整条 NAT 出口」利用成 DoS）；超限 429 + `Retry-After` | `application/auth.py:_record_failure`、`application/policy.py:22-29` |
| 离线爆破 | argon2id（64MiB/3 轮/4 并行），失败日志不含口令 | `infrastructure/security.py:24` |
| 会话被窃取后长期有效 | refresh 一次性轮换 + **重放检测**（已轮换的旧令牌被再用→撤销该用户全部会话）+ 服务端会话表可撤销 + access 仅 15 分钟 | `application/auth.py:refresh_session` |
| 数据库泄露即会话被接管 | 库中只存 refresh / reset 令牌的 SHA-256 | `domain/values.py:hash_token` |
| XSS 窃取凭据 | access token 只存内存（不落 localStorage）；refresh 放 `HttpOnly` cookie，JS 读不到 | `apps/web/src/auth/AuthProvider.tsx:24-33` |
| CSRF | refresh/logout 校验 Origin/Referer 白名单 + `SameSite=Lax` + cookie `Path=/api/v1/auth` | `interfaces/http/deps.py:require_same_origin` |
| 重置链接被复用/长期有效 | 30 分钟 TTL、`used_at` 一次性、申请新链接即作废旧链接、重置后撤销全部会话 | `application/auth.py:reset_password` |
| 时间侧信道 | 等时哈希校验；比较逻辑不短路用户名 | `application/auth.py:login` |
| 日志泄露敏感信息 | 邮件收件人打码；审计只记动作/结果/IP；不记录口令、令牌明文 | `infrastructure/mailer.py`、`domain/audit.py` |
| 缓存泄露令牌 | `/api/v1/auth/*` 响应统一 `Cache-Control: no-store`；安全响应头 `nosniff` / `X-Frame-Options: DENY` / `Referrer-Policy: no-referrer` | `main.py:security_headers` |
| 生产误用不安全 cookie | `app_env != "local"` 时强制 `Secure`，不受配置覆盖 | `settings.py:effective_cookie_secure` |
| 密钥误提交 | `JWT_SECRET` 只从环境变量读；未配置时**仅本地**生成临时密钥并告警，生产启动即拒绝 | `container.py:_resolve_secret` |
| IP 限流被伪造头绕过 | 只有 `TRUST_PROXY_HEADERS=true` 才读 `X-Forwarded-For`；读取时取**最右**一跳（代理追加的地址，客户端无法伪造）并校验必须是合法 IP | `interfaces/http/deps.py:client_ip` |

## 6. 关键配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 空 | 为空且 `APP_ENV=local` 时退化为内存仓储（仅供演示/测试） |
| `JWT_SECRET` | 空 | ≥32 字符随机串；`python -c "import secrets;print(secrets.token_urlsafe(48))"` |
| `JWT_ISSUER` / `JWT_AUDIENCE` | `cdrama-gateway` / `cdrama-web` | 防同一密钥跨服务混用 |
| `ACCESS_TOKEN_TTL_SECONDS` | 900 | access 有效期 |
| `REFRESH_TOKEN_TTL_SECONDS` | 604800 | refresh 有效期 |
| `PASSWORD_RESET_TTL_SECONDS` | 1800 | 重置链接有效期 |
| `LOGIN_MAX_FAILURES` / `LOGIN_WINDOW_SECONDS` / `LOGIN_LOCK_SECONDS` | 5 / 900 / 900 | 账号维度锁定 |
| `IP_MAX_FAILURES` / `IP_WINDOW_SECONDS` / `IP_LOCK_SECONDS` | 50 / 900 / 300 | IP 维度限流（锁定期刻意短于账号锁，降低 NAT 共享出口被锁死的 DoS 面） |
| `AUTH_COOKIE_SECURE` | false | 本地 http 调试可关；非 local 强制 true |
| `PUBLIC_WEB_URL` | `http://localhost:5173` | 重置链接域名 + Origin 白名单 |
| `TRUST_PROXY_HEADERS` | false | 仅在反向代理之后才开 |
| `AUTH_REPOSITORY` | `postgres` | `memory` 仅本地演示 |
| `AUTH_DEV_MAILBOX` | true | 本地信箱开关（非 local 不注册该路由） |

## 7. 已知边界（未做，别当成已做）

1. **邮件未真实投递**：`LogMailer` 只写日志、`DevMailbox` 只在本地存在；生产需接 SMTP/SES 并在 CI 里做一次真实投递验证。
2. **邮箱验证未闭环**：表里有 `email_verified_at`，但没有验证邮件与验证接口，`email_verified` 恒为 `false`。
3. **没有找回密码的频率上限之外的保护**：未接验证码/人机校验，公网部署建议加。
4. **没有改密/注销账号接口**：`change_password` 领域方法已具备，接口未开放。
5. **refresh 重放检测的后续动作**：已实现「重放即撤销该用户全部会话」（`application/auth.py:refresh_session`），但还没有配套的用户通知与告警联动。
6. **前端无浏览器级 E2E**：本轮以 `tsc` + `vitest` + `vite build` 作为证据，未做 Playwright 真实浏览器回归。
7. **Postgres 事务语义只有可跳过测试**：`tests/test_auth_hardening.py::test_throttle_counter_survives_business_rejection` 需要真实 PostgreSQL，未设 `DATABASE_URL` 时自动 skip。

## 8. 评审修正记录（安全审计 + 质量评估后）

第一轮审计（`audit-security` / `assess-quality`）指出 4 个阻断/高危问题，均已修复并有回归测试或明确标注：

| 级别 | 问题 | 根因 | 修复 | 证据 |
| --- | --- | --- | --- | --- |
| Critical | 生产环境登录爆破防护完全失效 | 限流计数与审计写在请求事务内，随后 `raise InvalidCredentials`，`SqlSessionFactory` 对**所有**异常一律 rollback，401 把计数一起回滚了 | `SqlSessionFactory.__call__` 区分异常类型：`DomainError`（业务性拒绝）→ **commit**；其余异常 → rollback（`infrastructure/persistence/postgres.py`） | `tests/test_auth_hardening.py::test_throttle_counter_survives_business_rejection`（需 `DATABASE_URL`，否则 skip） |
| High | refresh 轮换非原子、无重放检测 | 先查后改，且 `revoke` 不返回是否真的撤销成功 | `revoke` 改为返回 `bool`（`UPDATE ... WHERE revoked_at IS NULL` 的行数）；已轮换的旧令牌被再次使用 → 撤销该用户**全部**会话 + 审计 `auth.refresh_reuse` + 401（`application/auth.py:refresh_session`） | `tests/test_auth.py::test_refresh_replay_revokes_all_sessions` |
| Critical（真实 PostgreSQL 联调才发现） | 正常 refresh 被判成重放，直接 401 | `SqlSessionRepository.revoke` 当时仍是 `-> None`，`if not None` 恒为真 | 与 Protocol 对齐，按 `UPDATE` 影响行数返回 `bool` | `tests/test_auth_postgres_e2e.py::test_full_auth_flow_against_postgres`（真实 PG17） |
| High | 限流计数丢更新 / 首次插入撞主键 500 | 读-改-写 + `session.get` 后 `add`，并发失败登录互相覆盖 | 改为单条 `INSERT ... ON CONFLICT DO UPDATE ... RETURNING count` 原子 UPSERT（窗口过期判定放进 `CASE`）（`infrastructure/persistence/postgres.py:SqlThrottleRepository`） | 代码审查 + 内存仓储等价实现；并发场景无自动化测试（见第 7 节） |
| Medium | IP 硬锁可被匿名请求利用成 DoS | 20 次失败即可锁 15 分钟，锁的是出口 IP | 阈值 20→50、锁定期 15 分钟→5 分钟；`app_env != local` 且未开 `TRUST_PROXY_HEADERS` 时启动告警 | `application/policy.py`、`settings.py`、`main.py` |
| Medium | `X-Forwarded-For` 取最左值可伪造 | 最左值是客户端自己写的 | 改取**最右**一跳（可信代理追加），并用 `ipaddress` 校验必须是合法 IP | `tests/test_auth_hardening.py::test_client_ip_*`（3 例） |
| Medium | 注册接口存在时间侧信道 | 邮箱已存在时提前 return，跳过了 argon2（约几十毫秒） | 已存在分支也做一次等价哈希 | `application/auth.py:register` |
| Low | ORM 索引名与迁移不一致 | `tables.py` 用 `ix_password_reset_user`，迁移建的是 `ix_password_reset_tokens_user_id` | 以迁移为准对齐 `tables.py` | `python -c` 逐行比对 + 迁移脚本 |

**未修（明确留作后续，不是遗漏）**：限流的并发压测、邮件真实投递、邮箱验证闭环、验证码/人机校验、浏览器级 E2E。
