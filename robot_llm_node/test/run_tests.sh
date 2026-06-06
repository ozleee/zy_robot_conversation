#!/usr/bin/env bash
# 陪伴机器人自动化测试脚本
# 使用方法：./run_tests.sh
#
# 测试脚本会自动启动 Agent Chat 服务，无需手动启动。

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "============================================================"
echo "陪伴机器人自动化测试"
echo "============================================================"

# 运行端到端测试套件（自动启动 Agent Chat 服务）
echo "[1/1] 运行端到端测试套件..."
python3 "${SCRIPT_DIR}/test_companion_e2e.py"

echo ""
echo "============================================================"
echo "测试完成！"
echo "============================================================"
echo ""
echo "报告文件:"
echo "  - ${SCRIPT_DIR}/companion_e2e_test_report_*.md (综合报告)"
echo "  - ${SCRIPT_DIR}/companion_e2e_test_results_*.json (原始数据)"
echo ""
