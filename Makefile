# 漫剧生成平台 · 一键开发与构建入口
# Windows 下由 GnuWin32 make + cmd.exe 执行：recipe 里不要用 POSIX 专用命令。

SHELL := cmd.exe
.SHELLFLAGS := /c
.DEFAULT_GOAL := help

GATEWAY_PORT ?= 8000
ORCHESTRATOR_PORT ?= 8001
WEB_PORT ?= 5173

.PHONY: help setup dev dev-backend dev-backend-stop dev-frontend dev-free-web build test lint clean \
        env docker docker-up docker-core docker-config docker-ps docker-logs docker-down \
        db-migrate db-current db-revision \
        docker-restart docker-check docker-reset

help:
	@echo Targets:
	@echo   setup          安装依赖（uv sync --all-packages + pnpm install）
	@echo   dev            启动 gateway :$(GATEWAY_PORT) / orchestrator :$(ORCHESTRATOR_PORT) + web :$(WEB_PORT)
	@echo   dev-backend    在当前终端启动两个后端服务（不弹新窗口，日志同窗口输出）
	@echo   dev-backend-stop  停止 dev-backend 启动的两个后端进程
	@echo   dev-frontend   只启动 Vite dev server（会先清理占用 $(WEB_PORT) 的旧 vite）
	@echo   dev-free-web   释放 $(WEB_PORT)：只清理本仓库的旧 vite 实例，非 vite 占用则报错不误杀
	@echo   build          构建 apps/web 到 apps/web/dist
	@echo   test           后端 pytest + 前端 vitest
	@echo   lint           ruff + tsc 类型检查
	@echo   clean          清理 .venv / node_modules / dist
	@echo ----
	@echo 数据库迁移（需先 make docker-core）:
	@echo   db-migrate     应用迁移到 head（建 users / auth_sessions 等表）
	@echo   db-current     查看当前迁移版本
	@echo   db-revision    根据 ORM 模型生成新迁移：make db-revision m="说明"
	@echo ----
	@echo 基础设施（Docker）:
	@echo   env            按 .env.example 生成/补齐 .env（幂等，不覆盖已有值）
	@echo   docker         一键启动 MinIO / Langfuse / LiteLLM / Nacos / Postgres
	@echo   docker-core    只起核心四项，跳过需要外网拉镜像的 OpenSandbox
	@echo   docker-check   从宿主机探测各端口，验证是否真的可用
	@echo   docker-config  只做 compose 语法与变量校验，不启动
	@echo   docker-ps      查看容器状态
	@echo   docker-logs    跟踪全部日志
	@echo   docker-down    停止并移除容器（保留数据卷）
	@echo   docker-reset   危险：连数据卷一起删除

# --all-packages 必需：根目录是 uv 虚拟聚合根（package = false），不带该参数会跳过各服务的依赖
setup:
	uv sync --all-packages
	pnpm install

# vite.config.ts 是 strictPort: true —— 旧实例没退，新实例必然 "Port 5173 is already in use"
# 并让 make 退出码 1（dev 目标就此中断）。所以 dev / dev-frontend 先过 dev-free-web：
#   只杀「node.exe + 命令行含 vite + 路径属于本仓库」的占用者；其它程序报错退出，不误杀。
dev-free-web:
	@powershell -NoProfile -Command "$$c = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $$_.LocalPort -eq $(WEB_PORT) }); if ($$c.Count -eq 0) { Write-Host '端口 $(WEB_PORT) 空闲'; exit 0 }; $$root = (Get-Location).Path; $$stale = @(); foreach ($$x in $$c) { $$p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $$x.OwningProcess); if ($$p.Name -eq 'node.exe' -and $$p.CommandLine -like '*vite*' -and $$p.CommandLine -like ('*' + $$root + '*')) { $$stale += $$x.OwningProcess } else { Write-Host ('端口 $(WEB_PORT) 被非本仓库 vite 进程占用：PID=' + $$x.OwningProcess + ' ' + $$p.Name + '，不自动清理，请手动处理'); exit 1 } }; foreach ($$t in ($$stale | Select-Object -Unique)) { taskkill /F /T /PID $$t 2>&1 | Out-Null }; Start-Sleep -Milliseconds 600; $$left = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $$_.LocalPort -eq $(WEB_PORT) }); if ($$left.Count) { Write-Host ('端口 $(WEB_PORT) 仍被占用：PID=' + ((@($$left).OwningProcess) -join ',')); exit 1 }; Write-Host ('已清理本仓库旧 vite 实例 PID=' + ((@($$stale) | Select-Object -Unique) -join ','))"

# 两个后端都在**当前终端**跑，不新开窗口：start /b 让子进程复用当前控制台。
# 坑一：cmd.exe 里行尾的 & 只是命令分隔符（等价顺序执行），并不会后台化。
#       写成 `uvicorn ... &` 会前台阻塞在第一行，orchestrator 和 dev 目标里的 vite 都跑不到，
#       现象就是只有 :8000 有监听、:8001 与 :5173 全空，前端报 net::ERR_CONNECTION_REFUSED。
# 坑二：start /b 拉起的 uvicorn --reload 需要有效 stdin，否则 reloader 子进程不 bind；
#       因此显式 `< nul` 兜底（实测：不加时进程存在但端口不监听）。
# 代价：make 会立刻返回、两个服务日志交织且无前缀；停止用 make dev-backend-stop。
# 坑三：重复执行会再起一套 reloader，日志里刷一堆 "address already in use"。
#       故先用 netstat 探端口：已在监听就复用现有进程。
#       注意不能写成 `powershell ... && start ...`：powershell -Command 会把后面的 && start 当成
#       自己的脚本参数（实测报“字符串缺少终止符”），所以探端口用 cmd 自带命令。
dev-backend:
	@echo 正在当前终端启动 gateway :$(GATEWAY_PORT) 与 orchestrator :$(ORCHESTRATOR_PORT)（已在监听则复用）
	@netstat -ano | findstr /r /c:":$(GATEWAY_PORT) .*LISTENING" >nul && echo   gateway :$(GATEWAY_PORT) 已在监听，复用现有进程 || start "" /b cmd /c "uv run uvicorn gateway.main:app --reload --port $(GATEWAY_PORT) < nul"
	@netstat -ano | findstr /r /c:":$(ORCHESTRATOR_PORT) .*LISTENING" >nul && echo   orchestrator :$(ORCHESTRATOR_PORT) 已在监听，复用现有进程 || start "" /b cmd /c "uv run uvicorn orchestrator.main:app --reload --port $(ORCHESTRATOR_PORT) < nul"
	@echo 已提交两个后端进程，日志直接输出到当前窗口。停止：make dev-backend-stop

# start /b 起的子进程不随 make 退出而结束，也不是 make 的子孙，故按特征清理。
# 坑：uvicorn --reload 的实际 worker 是 multiprocessing 子进程，命令行里**没有** main:app，
# 所以单靠命令行匹配会漏杀，worker 会继续占着端口。因此做两轮：
#   1) 按命令行匹配 uv / uvicorn / python 并用 /T 连子孙一起杀；
#   2) 再按监听端口收尾，杀掉漏网的 worker；最后回读端口确认真的释放了。
dev-backend-stop:
	@powershell -NoProfile -Command "$$ports = $(GATEWAY_PORT),$(ORCHESTRATOR_PORT); $$procs = Get-CimInstance Win32_Process | Where-Object { ($$_.Name -in 'python.exe','uv.exe','uvicorn.exe') -and ($$_.CommandLine -like '*gateway.main:app*' -or $$_.CommandLine -like '*orchestrator.main:app*') }; foreach ($$p in $$procs) { taskkill /F /T /PID $$($$p.ProcessId) 2>&1 | Out-Null }; Start-Sleep -Milliseconds 800; foreach ($$c in (Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $$_.LocalPort -in $$ports })) { taskkill /F /T /PID $$($$c.OwningProcess) 2>&1 | Out-Null }; Start-Sleep -Milliseconds 400; $$still = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $$_.LocalPort -in $$ports }; if ($$still) { Write-Host ('警告：端口仍被占用，PID=' + ((@($$still).OwningProcess) -join ',')) } else { Write-Host '后端开发进程已停止，端口已释放' }"

dev-frontend: dev-free-web
	pnpm --filter @cdrama/web dev --port $(WEB_PORT)

# 先 dev-free-web 再 dev-backend：make 按书写顺序执行前置目标，端口先腾出来再起服务。
# 注意别用 make -j：并发执行会让先后顺序失效。
dev: dev-free-web dev-backend
	pnpm --filter @cdrama/web dev --port $(WEB_PORT)

build:
	pnpm --filter @cdrama/web build

test:
	uv run pytest -q
	pnpm --filter @cdrama/web test

lint:
	uv run ruff check .
	pnpm --filter @cdrama/web typecheck

# 迁移的连接串只从环境变量 DATABASE_URL 读，不写进 alembic.ini（避免口令入库）
db-migrate:
	uv run alembic -c services/gateway/alembic.ini upgrade head

db-current:
	uv run alembic -c services/gateway/alembic.ini current

db-revision:
	uv run alembic -c services/gateway/alembic.ini revision --autogenerate -m "$(m)"

clean:
	if exist .venv rmdir /s /q .venv
	if exist apps\web\node_modules rmdir /s /q apps\web\node_modules
	if exist apps\web\dist rmdir /s /q apps\web\dist

# =============================================================================
# 基础设施：docker compose
# =============================================================================

# 幂等：.env 缺失或为空时由 .env.example 生成，并为空白密钥填随机开发值。
# 已填写的值一律保留，因此可以反复执行。
env:
	powershell -NoProfile -ExecutionPolicy Bypass -File infra\scripts\init-env.ps1

# 一键启动。--remove-orphans 清掉改名/删除后遗留的旧容器。
docker: env
	@echo ----
	@echo 启动基础设施（首次拉镜像可能需要数分钟，进度见下）...
	docker compose up -d --remove-orphans
	@echo ----
	@echo 等待约 30-60 秒后执行 make docker-check 验证
	@echo   Langfuse      http://localhost:3000
	@echo   LiteLLM       http://localhost:4000
	@echo   Nacos 控制台  http://localhost:8080
	@echo   MinIO 控制台  http://localhost:9003

docker-up: docker

# 只起核心四项 + 业务 Postgres，跳过 opensandbox-server。
# 用途：外网拉不到 opensandbox/server 镜像时，先让主链路可用。
docker-core: env
	docker compose up -d --remove-orphans postgres shared-minio minio-init nacos litellm langfuse-web langfuse-worker

docker-config:
	docker compose config -q
	@echo compose 校验通过

docker-ps:
	docker compose ps

docker-logs:
	docker compose logs -f --tail=100

docker-down:
	docker compose down

docker-restart:
	docker compose restart

docker-check:
	powershell -NoProfile -ExecutionPolicy Bypass -File infra\scripts\check-stack.ps1

# 破坏性操作：会删除 Langfuse trace、Nacos 配置、MinIO 产物、业务库数据
docker-reset:
	@echo 危险：本操作将删除全部容器与数据卷，数据不可恢复。
	@echo 5 秒内 Ctrl+C 可取消...
	@ping -n 6 127.0.0.1 >nul
	docker compose down -v --remove-orphans
