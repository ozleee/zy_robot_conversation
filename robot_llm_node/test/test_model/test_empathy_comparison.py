import time
from openai import OpenAI

# ==================== 模型配置 ====================

# 豆包配置
DOUBAO_CONFIG = {
    "name": "豆包 doubao-seed-2-0-mini",
    "base_url": "https://ark.cn-beijing.volces.com/api/v3",
    "api_key": "fa90bcad-8c9d-442e-a67a-5a1a3935acc7",
    "model": "doubao-seed-2-0-mini-260215"
}

# Qwen3.5-9B 本地配置
QWEN_CONFIG = {
    "name": "Qwen3.5-9B (本地)",
    "base_url": "http://192.168.150.2:8003/v1",
    "api_key": "token_vlm",
    "model": "Qwen3.5-9B"
}

# ==================== 共情提示词 ====================

EMPATHETIC_SYSTEM_PROMPT = """你是一位温暖、有共情能力的AI助手。请遵循：
1. 先情感共鸣，认可用户感受
2. 用亲切自然的语气交流
3. 真诚回应，不过度热情
4. 提供有建设性的支持

让用户感到被理解、被接纳。回复尽可能简短，不超过100字"""

# ==================== 单轮测试用例 ====================

SINGLE_TURN_TEST_CASES = [
    {
        "name": "工作压力",
        "input": "最近工作压力好大，感觉有点累"
    },
    {
        "name": "情绪低落",
        "input": "今天心情不太好，有点难过"
    },
    {
        "name": "焦虑担忧",
        "input": "明天要面试了，我好紧张啊"
    }
]

# ==================== 多轮测试用例 ====================

MULTI_TURN_TEST_CASES = [
    {
        "name": "工作委屈 - 3轮对话",
        "turns": [
            {"role": "user", "content": "今天在公司被领导批评了，好委屈"},
            {"role": "user", "content": "我明明已经很努力了，可他还是不满意"},
            {"role": "user", "content": "唉，可能我真的不适合这份工作吧"}
        ]
    },
    {
        "name": "失恋痛苦 - 4轮对话",
        "turns": [
            {"role": "user", "content": "我和女朋友分手了，心里好难受"},
            {"role": "user", "content": "我们在一起三年了，怎么说散就散了呢"},
            {"role": "user", "content": "现在看什么都提不起劲，饭也吃不下"},
            {"role": "user", "content": "你说我该怎么走出来？"}
        ]
    },
    {
        "name": "学业焦虑 - 3轮对话",
        "turns": [
            {"role": "user", "content": "研究生快毕业了，论文还没写出来，好焦虑"},
            {"role": "user", "content": "导师给的修改意见太多了，不知道从哪下手"},
            {"role": "user", "content": "看着同学都答辩完了，我压力好大"}
        ]
    }
]

# ==================== 测试函数 ====================

def create_client(config):
    """创建OpenAI客户端"""
    return OpenAI(
        base_url=config["base_url"],
        api_key=config["api_key"]
    )


def extract_final_response(text):
    """从可能包含思考过程的回复中提取最终回答"""
    # 尝试找到常见的思考结束标记后的内容
    markers = [
        "</think>",
        "Thinking Process:",
        "Final Answer:",
        "最终回答：",
        "Answer:",
        "回复：",
    ]

    for marker in markers:
        if marker in text:
            parts = text.split(marker)
            if len(parts) > 1:
                # 取最后一个部分作为最终回复
                final = parts[-1].strip()
                if final and len(final) > 10:
                    return final

    # 如果没有找到标记，尝试提取最后的实质性内容
    lines = text.strip().split('\n')
    # 过滤掉思考相关的行
    filtered = []
    skip_patterns = ['thinking', 'process', 'analyze', 'step', '1.', '2.', '3.', 'draft']
    for line in lines:
        lower = line.lower()
        if not any(p in lower for p in skip_patterns) and len(line.strip()) > 5:
            filtered.append(line)

    if filtered:
        # 取最后几行作为回复
        return '\n'.join(filtered[-3:]).strip()

    return text.strip()


def test_single_turn_empathy(client, model_config, test_case):
    """单轮共情能力测试（流式）"""
    print(f"\n  测试场景: {test_case['name']}")
    print(f"  用户输入: {test_case['input']}")
    print("-" * 40)

    start_time = time.time()
    first_token_time = None
    full_response = ""

    try:
        stream = client.chat.completions.create(
            model=model_config["model"],
            messages=[
                {"role": "system", "content": EMPATHETIC_SYSTEM_PROMPT},
                {"role": "user", "content": test_case["input"]}
            ],
            max_tokens=150,
            temperature=0.7,
            stream=True,
                extra_body={"thinking": {"type": "disabled"}} if "doubao" in model_config["model"] else {
    "chat_template_kwargs": {"enable_thinking": False}
}
        )

        print(f"  {model_config['name']} 回答: ", end="", flush=True)
        for chunk in stream:
            if chunk.choices[0].delta.content:
                content = chunk.choices[0].delta.content
                full_response += content
                print(content, end="", flush=True)
                if first_token_time is None:
                    first_token_time = time.time()

        end_time = time.time()

        # 提取最终回复（处理可能的思考过程）
        final_response = extract_final_response(full_response)

        print(f"\n\n  首包延迟: {(first_token_time - start_time) * 1000:.2f} ms")
        print(f"  完整延迟: {(end_time - start_time) * 1000:.2f} ms")
        print(f"  总字符数: {len(full_response)}")
        if final_response != full_response:
            print(f"  提取后字符数: {len(final_response)}")

        return {
            "success": True,
            "first_token_ms": (first_token_time - start_time) * 1000,
            "total_ms": (end_time - start_time) * 1000,
            "response": full_response,
            "final_response": final_response
        }

    except Exception as e:
        print(f"\n  错误: {e}")
        import traceback
        traceback.print_exc()
        return {"success": False, "error": str(e)}


def test_multi_turn_empathy(client, model_config, test_case):
    """多轮共情能力测试（流式）"""
    print(f"\n  测试场景: {test_case['name']}")
    print("-" * 40)

    # 构建对话历史
    messages = [{"role": "system", "content": EMPATHETIC_SYSTEM_PROMPT}]

    turn_results = []

    for i, turn in enumerate(test_case["turns"]):
        print(f"\n  第 {i+1} 轮:")
        print(f"  用户: {turn['content']}")

        # 添加用户消息到历史
        messages.append({"role": "user", "content": turn["content"]})

        start_time = time.time()
        first_token_time = None
        full_response = ""

        try:
            stream = client.chat.completions.create(
                model=model_config["model"],
                messages=messages,
                max_tokens=150,
                temperature=0.7,
                stream=True,
                extra_body={"thinking": {"type": "disabled"}} if "doubao" in model_config["model"] else {
    "chat_template_kwargs": {"enable_thinking": False}
}
            )

            print(f"  {model_config['name']}: ", end="", flush=True)
            for chunk in stream:
                if chunk.choices[0].delta.content:
                    content = chunk.choices[0].delta.content
                    full_response += content
                    print(content, end="", flush=True)
                    if first_token_time is None:
                        first_token_time = time.time()

            end_time = time.time()

            # 提取最终回复
            final_response = extract_final_response(full_response)

            # 添加AI回复到历史，继续下一轮
            messages.append({"role": "assistant", "content": final_response})

            print(f"\n  首包延迟: {(first_token_time - start_time) * 1000:.2f} ms")
            print(f"  完整延迟: {(end_time - start_time) * 1000:.2f} ms")

            turn_results.append({
                "turn": i + 1,
                "success": True,
                "first_token_ms": (first_token_time - start_time) * 1000,
                "total_ms": (end_time - start_time) * 1000,
                "response": final_response
            })

        except Exception as e:
            print(f"\n  错误: {e}")
            import traceback
            traceback.print_exc()
            turn_results.append({"turn": i + 1, "success": False, "error": str(e)})

    return turn_results


def run_comparison():
    """运行对比测试"""
    print("=" * 70)
    print("共情能力对比测试: 豆包 vs Qwen3.5-9B")
    print("=" * 70)

    # 创建客户端
    doubao_client = create_client(DOUBAO_CONFIG)
    qwen_client = create_client(QWEN_CONFIG)

    results = {
        "doubao": {"single": [], "multi": []},
        "qwen": {"single": [], "multi": []}
    }

    # ========== 单轮测试 ==========
    print("\n" + "=" * 70)
    print("第一部分: 单轮共情能力测试")
    print("=" * 70)

    for test_case in SINGLE_TURN_TEST_CASES:
        print("\n" + "=" * 70)
        print(f"测试场景: {test_case['name']}")
        print("=" * 70)

        # 测试豆包
        print("\n[豆包 doubao-seed-2-0-mini]")
        doubao_result = test_single_turn_empathy(doubao_client, DOUBAO_CONFIG, test_case)
        if doubao_result["success"]:
            results["doubao"]["single"].append(doubao_result)

        # 测试Qwen
        print("\n[Qwen3.5-9B 本地]")
        qwen_result = test_single_turn_empathy(qwen_client, QWEN_CONFIG, test_case)
        if qwen_result["success"]:
            results["qwen"]["single"].append(qwen_result)

    # ========== 多轮测试 ==========
    print("\n" + "=" * 70)
    print("第二部分: 多轮共情能力测试")
    print("=" * 70)

    for test_case in MULTI_TURN_TEST_CASES:
        print("\n" + "=" * 70)
        print(f"测试场景: {test_case['name']}")
        print("=" * 70)

        # 测试豆包
        print("\n[豆包 doubao-seed-2-0-mini]")
        doubao_turns = test_multi_turn_empathy(doubao_client, DOUBAO_CONFIG, test_case)
        results["doubao"]["multi"].extend(doubao_turns)

        # 测试Qwen
        print("\n[Qwen3.5-9B 本地]")
        qwen_turns = test_multi_turn_empathy(qwen_client, QWEN_CONFIG, test_case)
        results["qwen"]["multi"].extend(qwen_turns)

    # ========== 汇总结果 ==========
    print("\n" + "=" * 70)
    print("测试结果汇总")
    print("=" * 70)

    # 单轮结果
    print("\n【单轮测试】")
    if results["doubao"]["single"]:
        avg_first_doubao = sum(r["first_token_ms"] for r in results["doubao"]["single"]) / len(results["doubao"]["single"])
        avg_total_doubao = sum(r["total_ms"] for r in results["doubao"]["single"]) / len(results["doubao"]["single"])
        print(f"\n[豆包 doubao-seed-2-0-mini]")
        print(f"  平均首包延迟: {avg_first_doubao:.2f} ms")
        print(f"  平均完整延迟: {avg_total_doubao:.2f} ms")

    if results["qwen"]["single"]:
        avg_first_qwen = sum(r["first_token_ms"] for r in results["qwen"]["single"]) / len(results["qwen"]["single"])
        avg_total_qwen = sum(r["total_ms"] for r in results["qwen"]["single"]) / len(results["qwen"]["single"])
        print(f"\n[Qwen3.5-9B 本地]")
        print(f"  平均首包延迟: {avg_first_qwen:.2f} ms")
        print(f"  平均完整延迟: {avg_total_qwen:.2f} ms")

    # 多轮结果
    print("\n【多轮测试】")
    if results["doubao"]["multi"]:
        doubao_success = [r for r in results["doubao"]["multi"] if r["success"]]
        if doubao_success:
            avg_first_doubao = sum(r["first_token_ms"] for r in doubao_success) / len(doubao_success)
            avg_total_doubao = sum(r["total_ms"] for r in doubao_success) / len(doubao_success)
            print(f"\n[豆包 doubao-seed-2-0-mini]")
            print(f"  成功轮次: {len(doubao_success)}/{len(results['doubao']['multi'])}")
            print(f"  平均首包延迟: {avg_first_doubao:.2f} ms")
            print(f"  平均完整延迟: {avg_total_doubao:.2f} ms")

    if results["qwen"]["multi"]:
        qwen_success = [r for r in results["qwen"]["multi"] if r["success"]]
        if qwen_success:
            avg_first_qwen = sum(r["first_token_ms"] for r in qwen_success) / len(qwen_success)
            avg_total_qwen = sum(r["total_ms"] for r in qwen_success) / len(qwen_success)
            print(f"\n[Qwen3.5-9B 本地]")
            print(f"  成功轮次: {len(qwen_success)}/{len(results['qwen']['multi'])}")
            print(f"  平均首包延迟: {avg_first_qwen:.2f} ms")
            print(f"  平均完整延迟: {avg_total_qwen:.2f} ms")

    print("\n" + "=" * 70)
    print("共情能力评价:")
    print("  【单轮】观察初次接触的共情反应速度和温度")
    print("  【多轮】观察对话上下文的理解和一致性")
    print("  【综合】哪个模型更能持续提供温暖、理解和支持？")
    print("=" * 70)


if __name__ == "__main__":
    run_comparison()
