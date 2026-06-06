#!/usr/bin/env bash
set -euo pipefail

export ROS_DOMAIN_ID=15
export ENABLE_WEB_MONITOR_UI="${ENABLE_WEB_MONITOR_UI:-true}"
export WEB_MONITOR_HOST="${WEB_MONITOR_HOST:-0.0.0.0}"
export WEB_MONITOR_PORT="${WEB_MONITOR_PORT:-8011}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

echo "[INFO] ENABLE_WEB_MONITOR_UI=${ENABLE_WEB_MONITOR_UI}"
echo "[INFO] WEB_MONITOR_HOST=${WEB_MONITOR_HOST}"
echo "[INFO] WEB_MONITOR_PORT=${WEB_MONITOR_PORT}"

echo "[INFO] 清理 build install log"
rm -rf build install log

set +u
source /opt/ros/humble/setup.bash
source /home/zy0049-lr/cshen/code/zy_upper_body_ctrl_bare.new/zy_upper_body_ctrl_bare/install/setup.bash
set -u

echo "[INFO] 执行 colcon build --packages-up-to robot_conversation_bringup"
colcon build --packages-up-to robot_conversation_bringup

set +u
source "${SCRIPT_DIR}/install/setup.bash"
set -u

# 启动 Agent Chat 服务（后台进程，用于记忆/共情 LLM 桥接）
if ! ss -tlnp 2>/dev/null | grep -q ':8000 '; then
    echo "[INFO] 启动 Agent Chat 服务 (port 8000)..."
    python3 "${SCRIPT_DIR}/run_agent_chat_server.py" &
    AGENT_CHAT_PID=$!
    # 等待服务就绪
    for i in $(seq 1 20); do
        if curl -s http://127.0.0.1:8000/chat -X POST -H "Content-Type: application/json" -d '{"text":"ping","session_id":"ping","message":"ping"}' > /dev/null 2>&1; then
            echo "[INFO] Agent Chat 服务已就绪 (PID: ${AGENT_CHAT_PID})"
            break
        fi
        sleep 0.5
    done
else
    echo "[INFO] Agent Chat 服务已运行 (port 8000)"
fi

echo "[INFO] 启动 robot_conversation_bringup/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py"
ros2 launch robot_conversation_bringup pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py
