# 认证子系统交付说明（登录 / 注册 / 忘记密码）

> 本轮交付的完整落点：后端接口 + 数据表迁移 + 前端四个页面 + 测试 + 安全设计。
> 设计与选型理由见 [`docs/auth-design.md`](./auth-design.md)，本文只讲「交付了什么、怎么验、怎么回滚」。

---

## 1. 交付物清单

| 类别 | 文件 | 说明 |
| --- | --- | --- |
| 后端接口 | `services/gateway/src/gateway/interfaces/http/auth_router.py` | 7 个路由，前缀 `/api/v1/auth` |
| 后端用例 | `services/gateway/src/gateway/application/auth.py` | 注册 / 登录 / 刷新 / 登出 / 找回 / 重置 / 取当前用户 |
| 安全策略 | `services/gateway/src/gateway/application/policy.py` | TTL、限流阈值、锁定窗口集中一处 |
| 领域模型 | `services/gateway/src/gateway/domain/{user,session,reset,values,errors,audit}.py` | 口令策略、会话状态机、一次性令牌 |
| 仓储 | `.../infrastructure/persistence/{postgres,memory}.py` | Postgres 生产实现 + 内存实现（测试用，语义一致） |
| 哈希/令牌 | `.../infrastructure/security.py` | argon2id 哈希 + PyJWT 签发校验 |
| 邮件 | `.../infrastructure/mailer.py` | 日志邮件 + 本地开发信箱 `/_dev/mailbox` |
| 迁移 | `services/gateway/migrations/versions/0001_auth_schema.py` | 5 张表 + 索引 + 外键，含 `downgrade` |
| 前端页面 | `apps/web/src/pages/{Login,Register,ForgotPassword,ResetPassword,Home,NotFound}Page.tsx` | 空态 / 错误态 / 边界态齐全 |
| 前端网关 | `apps/web/src/api/{http,auth}.ts`、`apps/web/src/auth/AuthProvider.tsx` | 单飞刷新、内存 token、路由守卫 |
| 测试 | `tests/test_auth.py`、`tests/test_auth_hardening.py`、`tests/test_auth_postgres_e2e.py`、`apps/web/src/**/*.test.ts` | 见第 4 节 |
| 构建 | `Makefile`（`db-migrate` / `db-current` / `db-revision` / `test` / `lint`） | 迁移与联调入口 |

---

## 2. 接口清单

前缀 `/api/v1/auth`，错误体统一为 `{"code", "message", "details"}`。

| 方法 | 路径 | 鉴权 | 成功 | 主要失败 |
| --- | --- | --- | --- | --- |
| POST | `/register` | 无 | `202 {"status":"accepted","message":...}` | 422 `invalid_email` / `weak_password`；429 限流 |
| POST | `/login` | 无 | `200 {access_token, token_type, expires_in, user}` + `Set-Cookie: cdrama_refresh` | 401 `invalid_credentials`；429 `too_many_attempts`（带 `Retry-After`） |
| POST | `/refresh` | refresh cookie + 同源校验 | `200` 同上（并轮换 cookie） | 401 `unauthenticated`；403 `forbidden_origin` |
| POST | `/logout` | refresh cookie + 同源校验 | `204` | 401 / 403 |
| POST | `/forgot-password` | 无 | `202` 恒定文案 | 429 静默限流（**仍返回 202**） |
| POST | `/reset-password` | 一次性 token | `204` | 400 `reset_token_invalid`；422 `weak_password` |
| GET | `/me` | `Authorization: Bearer` | `200 User` | 401 `unauthenticated` |
| GET | `/_dev/mailbox?email=` | 仅 `APP_ENV=local` | `200 [mail]` | 非本地不存在该路由 |

`User`：`{id, email, email_verified, created_at}`。

---

## 3. 安全控制说明（逐条对应验收要求）

| 要求 | 实现 | 位置 |
| --- | --- | --- |
| 口令哈希 | argon2id（64 MiB / 3 轮 / 4 并行），`needs_rehash` 平滑升级 | `infrastructure/security.py` |
| 登录限流与锁定 | 双维度：IP+账号 5 次/15 分钟→锁 15 分钟；纯 IP 50 次/15 分钟→锁 5 分钟；超限 429 + `Retry-After` | `application/auth.py`、`policy.py:22-29` |
| 业务拒绝也要落库 | `DomainError` 走 commit，其余异常 rollback；否则 401 会把限流计数与审计一起回滚（审计发现的 Critical） | `infrastructure/persistence/postgres.py:SqlSessionFactory` |
| 防账号枚举 | 注册/找回恒定 202 与恒定文案；登录一律 401 `invalid_credentials`；账号不存在时做虚拟哈希等时；注册重复分支也付一次哈希成本 | `application/auth.py` |
| 会话方案 | 内存 access token（15 分钟）+ HttpOnly/SameSite=Lax refresh cookie（7 天）+ 服务端会话表可撤销 | `AuthProvider.tsx`、`auth_router.py` |
| 会话固定 / 重放 | refresh 一次性轮换；已轮换令牌被再用 → 撤销该用户全部会话 + 审计 `auth.refresh_reuse` | `application/auth.py:refresh_session` |
| CSRF | `SameSite=Lax` + refresh/logout 强制 Origin/Referer 校验 | `interfaces/http/deps.py:require_same_origin` |
| 重置 token | 32 字节随机、库中只存 SHA-256、30 分钟有效、用后即废、申请新链接作废旧链接 | `application/auth.py`、`infrastructure/security.py` |
| 响应头 | `nosniff` / `no-referrer` / `X-Frame-Options` / `Permissions-Policy` / 认证响应 `Cache-Control: no-store` | `main.py` |
| 日志脱敏 | 邮件地址打码（`di***@example.com`），不记录口令与 token 明文；审计表记录动作、结果、IP、UA | `infrastructure/mailer.py`、`domain/audit.py` |
| 密钥管理 | 生产环境缺 `JWT_SECRET` 直接启动失败；本地才生成临时密钥并告警 | `container.py` |

---

## 4. 验证证据（本轮实际执行结果）

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 迁移升/降/再升（真实 PostgreSQL 17） | `uv run alembic -c services/gateway/alembic.ini upgrade head` / `downgrade base` / `upgrade head` | ✅ 建表 5 张（`users`/`auth_sessions`/`password_reset_tokens`/`throttle_counters`/`audit_logs`）→ 降到只剩 `alembic_version` → 再次建表成功 |
| 后端测试（含真实 DB） | `uv run pytest -q`（带 `DATABASE_URL`） | ✅ 29 passed，含 Postgres 端到端与事务语义回归 |
| 后端静态检查 | `uv run ruff check .` | ✅ All checks passed |
| 前端类型 | `pnpm --filter @cdrama/web typecheck` | ✅ `tsc --noEmit` 无错误 |
| 前端单测 | `pnpm --filter @cdrama/web test` | ✅ 2 文件 11 例通过（错误归一化 4 + 口令规则 7） |
| 前端构建 | `pnpm --filter @cdrama/web build` | ✅ `dist/assets/index-*.js` 275.40 kB（gzip 87.52 kB）、CSS 3.97 kB |
| 未验证 | 浏览器级 E2E（Playwright）、真实 SMTP 投递 | ⚠️ 见第 7 节 |

测试覆盖的关键路径（`tests/test_auth.py`）：
注册→可登录、弱口令带明细拒绝、重复注册不泄露、登录成功下发 cookie、错误口令统一 401、连续失败锁定并返回 `Retry-After`、锁定到期恢复、refresh 轮换后旧令牌失效、**重放旧 refresh 撤销全会话**、登出撤销会话、找回恒定 202、重置成功并踢掉旧会话、重置令牌一次性、找回限流仍 202。

加固回归（`tests/test_auth_hardening.py`）：Postgres 下业务拒绝后限流计数仍落库、`X-Forwarded-For` 取最右且校验 IP（3 例）。
真实联调（`tests/test_auth_postgres_e2e.py`）：Postgres + 真实 HTTP 层跑通 注册→登录→me→refresh→登出。

---

## 5. 本地联调步骤

```bat
make docker-core                 :: 起 Postgres / Redis 等依赖
make db-migrate                  :: 建认证表（读 DATABASE_URL）
make dev                         :: 网关 :8000 + 前端 :5173
```

- 前端 `vite.config.ts` 已把 `/api` 代理到 `:8000`，浏览器同源，cookie 不跨站。
- 本地未接 SMTP：找回密码后调用 `GET /api/v1/auth/_dev/mailbox?email=you@example.com` 取重置链接。
- 必填环境变量（生产）：`DATABASE_URL`、`JWT_SECRET`（≥32 字符）、`PUBLIC_WEB_URL`、`TRUST_PROXY_HEADERS=true`（在反向代理之后时）。

---

## 6. 回滚方式

| 层次 | 操作 | 影响 |
| --- | --- | --- |
| 代码 | `git revert <本轮提交>`，重新部署 | 前端页面与接口一起消失，无残留 |
| 数据库 | `uv run alembic -c services/gateway/alembic.ini downgrade base` | 删除本轮 5 张表（`users` 等），**会丢账号数据**；已在本轮实测通过 |
| 仅关认证 | 不配 `JWT_SECRET`（生产会拒绝启动）或把 `AUTH_REPOSITORY=memory` 只用于本地 | 生产必须走前者，避免误用内存仓储 |
| 前端单独回滚 | 用上一版 `apps/web/dist` 静态产物覆盖 | 旧页面调用新接口会 404，需同步回滚后端 |

> 回滚顺序建议：先回滚前端 → 再回滚后端 → 最后按需降库；降库前务必导出 `users` 表。

---

## 7. 已知限制（明确未做，非遗漏）

1. **邮件真实投递**：仅实现 `LogMailer` + 本地开发信箱，生产需接 SMTP/SES（接口已抽象为 `Mailer` Protocol）。
2. **邮箱验证闭环**：表结构有 `email_verified_at`，注册暂不发验证邮件、也没有验证接口。
3. **改密 / 注销账号接口**：领域方法已具备，HTTP 层未开放。
4. **验证码 / 人机校验**：未接入，公网高流量场景建议在注册与找回前加。
5. **并发压测**：限流原子 UPSERT 只有代码审查与等价实现，未做真实并发压测。
6. **浏览器级 E2E**：本轮以 `tsc` + `vitest` + `vite build` + HTTP 层集成测试作为证据。
