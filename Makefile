# 漫剧生成平台 · 一键开发与构建入口
# Windows 下由 GnuWin32 make + cmd.exe 执行：recipe 里不要用 POSIX 专用命令。

SHELL := cmd.exe
.SHELLFLAGS := /c
.DEFAULT_GOAL := help

GATEWAY_PORT ?= 8000
ORCHESTRATOR_PORT ?= 8001
WEB_PORT ?= 5173

.PHONY: help setup dev dev-backend dev-frontend build test lint clean \
        env docker docker-up docker-core docker-config docker-ps docker-logs docker-down \
        docker-restart docker-check docker-reset

help:
	@echo Targets:
	@echo   setup          安装依赖（uv sync --all-packages + pnpm install）
	@echo   dev            启动 gateway :$(GATEWAY_PORT) / orchestrator :$(ORCHESTRATOR_PORT) + web :$(WEB_PORT)
	@echo   dev-backend    只启动两个后端服务（各自新窗口）
	@echo   dev-frontend   只启动 Vite dev server
	@echo   build          构建 apps/web 到 apps/web/dist
	@echo   test           uv run pytest
	@echo   lint           ruff + tsc 类型检查
	@echo   clean          清理 .venv / node_modules / dist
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

dev-backend:
	start "gateway" cmd /c "uv run uvicorn gateway.main:app --reload --port $(GATEWAY_PORT)"
	start "orchestrator" cmd /c "uv run uvicorn orchestrator.main:app --reload --port $(ORCHESTRATOR_PORT)"

dev-frontend:
	pnpm --filter @cdrama/web dev --port $(WEB_PORT)

dev: dev-backend
	pnpm --filter @cdrama/web dev --port $(WEB_PORT)

build:
	pnpm --filter @cdrama/web build

test:
	uv run pytest -q

lint:
	uv run ruff check .
	pnpm --filter @cdrama/web typecheck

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
