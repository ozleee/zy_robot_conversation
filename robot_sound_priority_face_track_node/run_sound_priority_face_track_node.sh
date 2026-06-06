#!/usr/bin/env bash
set -euo pipefail

export ROS_DOMAIN_ID=15

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PACKAGE_DIR="${SCRIPT_DIR}"
BUILD_BASE="${PACKAGE_DIR}/.colcon/build"
INSTALL_BASE="${PACKAGE_DIR}/.colcon/install"
LOG_BASE="${PACKAGE_DIR}/.colcon/log"
LAUNCH_FILE="sound_priority_face_track.launch.py"

echo "[INFO] WORKSPACE_DIR=${WORKSPACE_DIR}"
echo "[INFO] PACKAGE_DIR=${PACKAGE_DIR}"
echo "[INFO] BUILD_BASE=${BUILD_BASE}"
echo "[INFO] INSTALL_BASE=${INSTALL_BASE}"
echo "[INFO] LOG_BASE=${LOG_BASE}"
echo "[INFO] ROS_DOMAIN_ID=${ROS_DOMAIN_ID}"

mkdir -p "${BUILD_BASE}" "${INSTALL_BASE}" "${LOG_BASE}"

cd "${WORKSPACE_DIR}"

set +u
source /opt/ros/humble/setup.bash
source /home/zy0049-lr/cshen/code/zy_upper_body_ctrl_bare.new/zy_upper_body_ctrl_bare/install/setup.bash
set -u

echo "[INFO] 执行独立构建 robot_sound_priority_face_track_node"
colcon --log-base "${LOG_BASE}" build \
    --packages-up-to robot_sound_priority_face_track_node \
    --build-base "${BUILD_BASE}" \
    --install-base "${INSTALL_BASE}"

set +u
source "${INSTALL_BASE}/setup.bash"
set -u

echo "[INFO] 启动 robot_sound_priority_face_track_node/${LAUNCH_FILE}"
ros2 launch robot_sound_priority_face_track_node "${LAUNCH_FILE}"
