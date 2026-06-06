#!/usr/bin/env bash
# Memory Management Dashboard 启动脚本
#
# 用法:
#   ./start_memory_server.sh              # 默认端口 8080
#   ./start_memory_server.sh 8888         # 自定义端口
#   ./start_memory_server.sh --no-daemon  # 前台运行（方便调试）

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${1:-8080}"

if [ "$2" = "--no-daemon" ]; then
    echo "启动记忆管理面板 (前台模式)..."
    cd "$SCRIPT_DIR"
    python3 memory_server.py --port "$PORT" --host 0.0.0.0
else
    echo "启动记忆管理面板 (后台模式)..."
    cd "$SCRIPT_DIR"
    nohup python3 memory_server.py --port "$PORT" --host 0.0.0.0 > /tmp/memory_server.log 2>&1 &
    PID=$!
    sleep 1

    if kill -0 $PID 2>/dev/null; then
        echo "✓ 记忆管理面板已启动 (PID: $PID)"
        echo "  访问地址: http://127.0.0.1:$PORT"
        echo "  日志文件: /tmp/memory_server.log"
        echo ""
        echo "停止服务: kill $PID"
    else
        echo "✗ 启动失败，查看日志: /tmp/memory_server.log"
        cat /tmp/memory_server.log
    fi
fi
