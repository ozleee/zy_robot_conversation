#!/usr/bin/env python3
"""
陪伴机器人记忆功能测试 - ROS2 版本
通过 ROS2 topic /asr/text 触发 llm_streamer_node，获取完整的记忆检索流程
"""

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
import json
import time
import threading
from typing import Dict, Optional, List
from datetime import datetime
import os

# 测试用例
MEMORY_TEST_CASES = [
    {"name": "首轮问候", "input": "你好呀", "expected_memory": "MEMORY_SKIPPED"},
    {"name": "呼唤", "input": "在吗", "expected_memory": "MEMORY_SKIPPED"},
    {"name": "分享开心", "input": "今天收到礼物了，好开心！", "expected_memory": "CLOUD_FOUND"},
    {"name": "表达难过", "input": "今天心情不太好", "expected_memory": "CLOUD_FOUND"},
    {"name": "询问偏好", "input": "你还记得我喜欢吃什么吗", "expected_memory": "CLOUD_FOUND"},
    {"name": "重复 query", "input": "今天心情不太好", "expected_memory": "CACHE_HIT"},
]

class MemoryTestClient(Node):
    def __init__(self):
        super().__init__('memory_test_client')

        # 发布器
        self.pub = self.create_publisher(String, '/asr/text', 10)

        # 订阅器 - 监听 monitor 事件
        self.monitor_sub = self.create_subscription(
            String,
            '/monitor/events',
            self.monitor_callback,
            10
        )

        # 订阅器 - 监听 TTS 输出
        self.tts_sub = self.create_subscription(
            String,
            '/tts/text',
            self.tts_callback,
            10
        )

        # 测试结果
        self.current_test = None
        self.start_time = None
        self.memory_type = None
        self.reply = None
        self.test_results = []
        self.result_ready = threading.Event()
        self.first_turn = True  # 标记是否首轮对话

    def monitor_callback(self, msg):
        """监听 monitor 事件，获取记忆类型"""
        try:
            data = json.loads(msg.data)
            event_type = data.get('event_type', '')
            if event_type == 'llm_response':
                self.memory_type = data.get('memory_type')
                self.get_logger().info(f"[Monitor] 记忆类型：{self.memory_type}")
        except Exception as e:
            pass

    def tts_callback(self, msg):
        """监听 TTS 输出，获取回复内容"""
        self.reply = msg.data
        self.get_logger().info(f"[TTS] 回复：{self.reply[:50]}...")

        # 测试完成
        if self.current_test:
            elapsed_ms = (time.time() - self.start_time) * 1000
            result = {
                "name": self.current_test["name"],
                "input": self.current_test["input"],
                "expected_memory": self.current_test["expected_memory"],
                "actual_memory": self.memory_type,
                "latency_ms": elapsed_ms,
                "reply": self.reply
            }
            self.test_results.append(result)
            self.result_ready.set()

    def run_test(self, test_case: Dict) -> Dict:
        """执行单个测试"""
        self.current_test = test_case
        self.memory_type = None
        self.reply = None
        self.start_time = time.time()
        self.result_ready.clear()

        self.get_logger().info(f"\n[测试] {test_case['name']}")
        self.get_logger().info(f"  输入：{test_case['input']}")
        self.get_logger().info(f"  期望记忆：{test_case['expected_memory']}")

        # 发送请求
        msg = String()
        msg.data = test_case['input']
        self.pub.publish(msg)

        # 等待结果
        if self.result_ready.wait(timeout=30):
            result = self.test_results[-1]
            status = "PASS" if result["actual_memory"] == result["expected_memory"] else "FAIL"
            self.get_logger().info(f"  实际记忆：{result['actual_memory']}")
            self.get_logger().info(f"  延时：{result['latency_ms']:.1f}ms")
            self.get_logger().info(f"  状态：{status}")
            return result
        else:
            self.get_logger().error(f"  超时！")
            result = {
                "name": test_case["name"],
                "input": test_case["input"],
                "expected_memory": test_case["expected_memory"],
                "actual_memory": "TIMEOUT",
                "latency_ms": 30000,
                "reply": ""
            }
            self.test_results.append(result)
            return result

    def run_all_tests(self):
        """运行所有测试"""
        print("="*70)
        print("陪伴机器人记忆功能测试")
        print("="*70)

        for i, test_case in enumerate(MEMORY_TEST_CASES, 1):
            print(f"\n[{i}/{len(MEMORY_TEST_CASES)}] {test_case['name']}")
            self.run_test(test_case)
            time.sleep(1)  # 等待下一轮

        # 生成报告
        self.generate_report()

    def generate_report(self):
        """生成测试报告"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        print("\n" + "="*70)
        print("测试报告")
        print("="*70)

        passed = sum(1 for r in self.test_results if r["actual_memory"] == r["expected_memory"])
        total = len(self.test_results)

        print(f"\n通过率：{passed}/{total} ({passed/total*100:.1f}%)")

        print("\n详细结果:")
        print("| 用例 | 输入 | 期望记忆 | 实际记忆 | 延时 (ms) |")
        print("|------|------|----------|----------|-----------|")
        for r in self.test_results:
            status = "✓" if r["actual_memory"] == r["expected_memory"] else "✗"
            print(f"| {status} {r['name']} | {r['input'][:20]} | {r['expected_memory']} | {r['actual_memory']} | {r['latency_ms']:.1f} |")

        # 生成 Markdown 报告
        report = f"""# 陪伴机器人记忆功能测试报告 (ROS2)

## 测试时间

{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## 测试概况

| 项目 | 值 |
|------|-----|
| 总用例数 | {total} |
| 通过 | {passed} |
| 失败 | {total - passed} |
| 通过率 | {passed/total*100:.1f}% |

## 详细结果

| 用例 | 输入 | 期望记忆 | 实际记忆 | 延时 (ms) | 状态 |
|------|------|----------|----------|-----------|------|
"""
        for r in self.test_results:
            status = "PASS" if r["actual_memory"] == r["expected_memory"] else "FAIL"
            report += f"| {r['name']} | `{r['input']}` | {r['expected_memory']} | {r['actual_memory']} | {r['latency_ms']:.1f} | {status} |\n"

        report += """
## 测试时间线

| # | 用例 | 输入 | 实际记忆 | 延时 (ms) |
|---|------|------|----------|-----------|
"""
        for i, r in enumerate(self.test_results, 1):
            report += f"| {i} | {r['name']} | `{r['input'][:30]}` | {r['actual_memory']} | {r['latency_ms']:.1f} |\n"

        report_file = f"memory_ros2_test_report_{timestamp}.md"
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"\n测试报告已保存至：{report_file}")

        data_file = f"memory_ros2_test_results_{timestamp}.json"
        with open(data_file, "w", encoding="utf-8") as f:
            json.dump(self.test_results, f, ensure_ascii=False, indent=2)
        print(f"测试数据已保存至：{data_file}")


def main():
    rclpy.init()
    client = MemoryTestClient()

    # 等待节点初始化
    time.sleep(2)

    try:
        client.run_all_tests()
    except KeyboardInterrupt:
        pass
    finally:
        client.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
