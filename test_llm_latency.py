#!/usr/bin/env python3
"""
LLM 节点延时测试脚本
发送多轮对话请求，收集延时数据
"""

import requests
import json
import time
import sys

# Agent Chat 服务地址
AGENT_CHAT_URL = "http://127.0.0.1:8000/chat"

# 测试对话列表
TEST_CONVERSATIONS = [
    "你好，很高兴认识你",
    "今天天气怎么样？",
    "我最近心情不太好",
    "你有什么建议吗？",
    "谢谢你的建议，我感觉好多了",
    "对了，你喜欢什么颜色？",
    "为什么喜欢这个颜色？",
    "你觉得我是什么样的人？",
    "能多说说你的看法吗？",
    "和你聊天真开心",
]

def send_message(message, session_id):
    """发送消息并记录延时"""
    payload = {
        "message": message,
        "session_id": session_id
    }

    start_time = time.time()
    try:
        resp = requests.post(AGENT_CHAT_URL, json=payload, timeout=30)
        elapsed_ms = (time.time() - start_time) * 1000

        if resp.status_code == 200:
            data = resp.json()
            return {
                "status": "success",
                "elapsed_ms": elapsed_ms,
                "reply": data.get("reply", ""),
                "mode": data.get("mode", "chat")
            }
        else:
            return {
                "status": "error",
                "elapsed_ms": elapsed_ms,
                "error": f"HTTP {resp.status_code}"
            }
    except Exception as e:
        elapsed_ms = (time.time() - start_time) * 1000
        return {
            "status": "error",
            "elapsed_ms": elapsed_ms,
            "error": str(e)
        }

def main():
    session_id = f"test_session_{int(time.time())}"
    print(f"=" * 60)
    print(f"LLM 延时测试开始")
    print(f"Session ID: {session_id}")
    print(f"测试轮数：{len(TEST_CONVERSATIONS)}")
    print(f"=" * 60)

    results = []

    for i, msg in enumerate(TEST_CONVERSATIONS, 1):
        print(f"\n[{i}/{len(TEST_CONVERSATIONS)}] 用户：{msg}")
        result = send_message(msg, session_id)
        results.append(result)

        if result["status"] == "success":
            print(f"      延时：{result['elapsed_ms']:.1f}ms")
            print(f"      回复：{result['reply'][:50]}...")
        else:
            print(f"      错误：{result.get('error', 'Unknown')}")

    # 统计分析
    success_results = [r for r in results if r["status"] == "success"]

    print("\n" + "=" * 60)
    print("延时统计报告")
    print("=" * 60)

    if success_results:
        latencies = [r["elapsed_ms"] for r in success_results]
        avg_latency = sum(latencies) / len(latencies)
        min_latency = min(latencies)
        max_latency = max(latencies)
        p50_latency = sorted(latencies)[len(latencies) // 2]
        p99_latency = sorted(latencies)[int(len(latencies) * 0.99)] if len(latencies) > 1 else max_latency

        print(f"成功请求：{len(success_results)}/{len(results)}")
        print(f"平均延时：{avg_latency:.1f}ms")
        print(f"最小延时：{min_latency:.1f}ms")
        print(f"最大延时：{max_latency:.1f}ms")
        print(f"P50 延时：{p50_latency:.1f}ms")
        print(f"P99 延时：{p99_latency:.1f}ms")
    else:
        print("没有成功的请求")

    print("=" * 60)

    # 输出详细数据（用于后续分析）
    print("\n详细数据:")
    for i, result in enumerate(results, 1):
        status_icon = "✓" if result["status"] == "success" else "✗"
        if result["status"] == "success":
            print(f"  {i}. {status_icon} {result['elapsed_ms']:.1f}ms - {TEST_CONVERSATIONS[i-1][:20]}...")
        else:
            print(f"  {i}. {status_icon} ERROR: {result.get('error', 'Unknown')}")

if __name__ == "__main__":
    main()
