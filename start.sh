#!/usr/bin/env bash
# EduFlow-Agent 一键启动脚本 (Linux / macOS / Git Bash)
# 用法: ./start.sh [infra|backend|frontend|all|video|all-video]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"

MODE="${1:-all}"

START_INFRA=false
START_BACKEND=false
START_FRONTEND=false
START_VIDEO=false
case "$MODE" in
    infra) START_INFRA=true ;;
    backend) START_BACKEND=true ;;
    frontend) START_FRONTEND=true ;;
    all) START_INFRA=true; START_BACKEND=true; START_FRONTEND=true ;;
    video) START_INFRA=true; START_BACKEND=true; START_VIDEO=true ;;
    all-video) START_INFRA=true; START_BACKEND=true; START_FRONTEND=true; START_VIDEO=true ;;
    *) echo "Usage: $0 [infra|backend|frontend|all|video|all-video]" >&2; exit 2 ;;
esac

echo -e "\033[36m========================================\033[0m"
echo -e "\033[36m  EduFlow-Agent 启动\033[0m"
echo -e "\033[36m========================================\033[0m"

# ── 1. 检查 .env ──────────────────────────────────────────
if [ ! -f ".env" ]; then
    echo -e "\033[33m[!] 未找到 .env 文件，从 .env.example 复制...\033[0m"
    cp .env.example .env
    echo -e "\033[33m[!] 请编辑 .env 配置基础设施；模型连接在前端配置，然后重新运行\033[0m"
    exit 1
fi

# ── 2. 启动基础设施（Docker）────────────────────────────────
if $START_INFRA; then
    echo -e "\n\033[32m[1/3] 启动基础设施 (PostgreSQL + Redis + MinIO)...\033[0m"
    docker compose up -d postgres redis minio
    echo "  -> PostgreSQL: localhost:5432"
    echo "  -> Redis: localhost:6379"
    echo "  -> MinIO: localhost:9000 (Console: :9001)"

    echo "  等待 PostgreSQL 就绪..."
    for i in $(seq 1 15); do
        if docker compose exec -T postgres pg_isready -U agent -d eduflow >/dev/null 2>&1; then
            break
        fi
        sleep 2
    done
    echo "  -> PostgreSQL 已就绪"
fi

# ── 3. 启动隔离视频服务（可选）──────────────────────────
if $START_VIDEO; then
    echo -e "\n\033[32m[2/4] 启动视频 Worker + 隔离渲染沙箱...\033[0m"
    docker compose --profile video up -d --build render-worker render-sandbox
    sleep 2
    VIDEO_SERVICES="$(docker compose --profile video ps --status running --services)"
    grep -qx "render-worker" <<<"$VIDEO_SERVICES"
    grep -qx "render-sandbox" <<<"$VIDEO_SERVICES"
    export MANIM_EXECUTION_MODE=queue
    export ARTIFACT_STORE_BACKEND=minio
    export MINIO_ENDPOINT=localhost:9000
    echo "  -> 视频任务准备器与无网络渲染沙箱已运行"
fi

# ── 4. 启动后端 ──────────────────────────────────────────
if $START_BACKEND; then
    echo -e "\n\033[32m[2/3] 启动后端 (FastAPI)...\033[0m"
    cd "$PROJECT_ROOT/agent"

    # 检查虚拟环境
    if [ -f ".venv/bin/activate" ]; then
        echo "  -> 激活虚拟环境 .venv"
        source .venv/bin/activate
    fi

    # 检查依赖
    python -c "import fastapi" 2>/dev/null || pip install -r requirements.lock.txt

    echo "  -> FastAPI 启动在 http://localhost:8000"
    echo "  -> API 文档: http://localhost:8000/docs"

    echo "  -> 检查并升级数据库迁移..."
    python -m scripts.adopt_legacy_database --apply

    export ARTIFACT_STORE_BACKEND=minio
    export MINIO_ENDPOINT=localhost:9000
    cd "$PROJECT_ROOT"
    docker compose run --rm --no-deps material-volume-init
    docker compose up -d --build --no-deps task-worker material-sandbox
    mkdir -p "$PROJECT_ROOT/.cache/module-smoke"
    docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build --no-deps module-smoke
    export MODULE_SMOKE_DIR="$PROJECT_ROOT/.cache/module-smoke"
    cd "$PROJECT_ROOT/agent"

    # 后台启动
    python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload --reload-dir agents --reload-dir api --reload-dir adapters --reload-dir db --reload-dir generators --reload-dir plugins --reload-dir schema --reload-dir services --reload-dir tools --reload-dir alembic --reload-dir scripts --reload-dir main.py --log-level info &
    BACKEND_PID=$!
    echo "  -> 后端 PID: $BACKEND_PID"
fi

# ── 5. 启动前端 ──────────────────────────────────────────
if $START_FRONTEND; then
    echo -e "\n\033[32m[3/3] 启动前端 (Vite)...\033[0m"
    cd "$PROJECT_ROOT/web"

    # 检查依赖
    [ -d "node_modules" ] || npm install

    echo "  -> Vite 启动在 http://localhost:5173"

    # 前台启动（Ctrl+C 停止）
    npm run dev &
    FRONTEND_PID=$!
    echo "  -> 前端 PID: $FRONTEND_PID"
fi

echo -e "\n\033[36m========================================\033[0m"
echo -e "\033[36m  启动完成!\033[0m"
echo -e "\033[32m  前端: http://localhost:5173\033[0m"
echo -e "\033[32m  后端: http://localhost:8000\033[0m"
echo -e "\033[32m  API文档: http://localhost:8000/docs\033[0m"
if $START_VIDEO; then
    echo -e "\033[32m  视频: Worker + 隔离沙箱已启用\033[0m"
fi
echo -e "\033[36m========================================\033[0m"
echo -e "\n\033[90m提示: 登录后在模型接入页面配置自己的模型连接\033[0m"

# 等待后台进程
if [[ -n "${FRONTEND_PID:-}" ]] || [[ -n "${BACKEND_PID:-}" ]]; then
    wait
fi
