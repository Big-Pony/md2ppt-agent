#!/usr/bin/env bash
set -euo pipefail

trap 'echo "清理中..."; docker compose down' EXIT

echo "=== Docker 集成测试 ==="

# 1. 构建镜像
echo "[1/5] 构建镜像..."
docker compose build

# 2. 启动服务（使用 config.yaml 挂载模式）
echo "[2/5] 启动服务..."
docker compose up -d

# 3. 等待健康检查就绪（最多 60 秒）
echo "[3/5] 等待服务就绪..."
READY=0
for i in $(seq 1 20); do
    if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
        echo "服务已就绪！"
        READY=1
        break
    fi
    echo "  等待中... ($i/20)"
    sleep 3
done

if [ "$READY" -eq 0 ]; then
    echo "服务启动超时！" >&2
    docker compose logs
    docker compose down
    exit 1
fi

# 验证健康检查
HEALTH=$(curl -sf http://localhost:8000/health)
echo "健康检查响应: $HEALTH"
echo "$HEALTH" | grep -q '"status":"ok"' || (echo "健康检查失败！" && docker compose down && exit 1)

# 4. 测试异步接口（只验证接口响应，不等待 LLM 完成）
echo "[4/5] 测试异步接口..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASYNC_RESP=$(curl -sf -X POST http://localhost:8000/generate/async \
    -F "file=@${SCRIPT_DIR}/fixtures/mini.md" \
    -F "prompt=测试" \
    -F "mode=parallel")
echo "异步接口响应: $ASYNC_RESP"
echo "$ASYNC_RESP" | grep -q '"task_id"' || (echo "异步接口测试失败！" && docker compose down && exit 1)
TASK_ID=$(echo "$ASYNC_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin)['task_id'])")
echo "Task ID: $TASK_ID"

# 5. 查询任务状态
echo "[5/5] 查询任务状态..."
STATUS_RESP=$(curl -sf "http://localhost:8000/tasks/$TASK_ID")
echo "任务状态响应: $STATUS_RESP"
echo "$STATUS_RESP" | grep -q '"task_id"' || (echo "任务状态查询失败！" && docker compose down && exit 1)

echo ""
echo "=== 所有 Docker 集成测试通过 ==="
