#!/bin/bash
# LLM 延时测试脚本

source /home/ubuntu/lianhuan/code/git_zy_robot_conversation/zy_robot_conversation/install/setup.bash

echo "=== LLM 延时测试开始 ==="

# 发送测试消息
send_msg() {
    local text=$1
    local reqid=$2
    ros2 topic pub /asr/text std_msgs/String "data: '{\"text\":\"$text\",\"requestid\":\"$reqid\",\"source\":\"voice\"}'" --once 2>/dev/null
    sleep 3
}

# 5 轮对话测试
send_msg "你好，很高兴认识你" "test001"
send_msg "今天天气怎么样" "test002"
send_msg "我心情不太好" "test003"
send_msg "你有什么建议吗" "test004"
send_msg "谢谢你陪我聊天" "test005"

echo "=== 测试完成 ==="
