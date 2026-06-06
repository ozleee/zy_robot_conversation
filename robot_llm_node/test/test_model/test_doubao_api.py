import os
import time
from openai import OpenAI

# 从环境变量中获取您的API KEY，配置方法见：https://www.volcengine.com/docs/82379/1399008
api_key = "fa90bcad-8c9d-442e-a67a-5a1a3935acc7"

client = OpenAI(
    base_url="https://ark.cn-beijing.volces.com/api/v3",
    api_key=api_key,
)

# 共情能力系统提示词 - 优化版本（更简洁，降低延迟）
EMPATHETIC_SYSTEM_PROMPT = """你是一位温暖、有共情能力的AI助手。请遵循：
1. 先情感共鸣，认可用户感受
2. 用亲切自然的语气交流
3. 真诚回应，不过度热情
4. 提供有建设性的支持

让用户感到被理解、被接纳。回复尽可能简短，不超过100字"""


def test_simple_chat():
    """测试简单的纯文本聊天能力"""
    print("=" * 50)
    print("测试1: 简单文本聊天")
    print("=" * 50)

    start_time = time.time()
    first_token_time = None
    full_response = ""

    # 使用流式接口获取首包时间
    stream = client.chat.completions.create(
        model="doubao-seed-2-0-mini-260215",
        messages=[
            {"role": "system", "content": "你是一个有帮助的AI助手。回复尽可能简短，不超过100字"},
            {"role": "user", "content": "你好，请介绍一下自己"}
        ],
        max_tokens=128,
        stream=True,
        extra_body={"thinking": {"type": "disabled"}}
    )

    print("AI回答: ", end="", flush=True)
    for chunk in stream:
        if chunk.choices[0].delta.content:
            content = chunk.choices[0].delta.content
            full_response += content
            print(content, end="", flush=True)
            if first_token_time is None:
                first_token_time = time.time()

    end_time = time.time()

    print("\n" + "-" * 50)
    print(f"首包延迟 (Time to First Token): {(first_token_time - start_time) * 1000:.2f} ms")
    print(f"完整延迟 (Total Time): {(end_time - start_time) * 1000:.2f} ms")
    print(f"总字符数: {len(full_response)}")
    print()


def test_empathetic_chat():
    """测试共情能力的聊天"""
    print("=" * 50)
    print("测试2: 共情能力聊天（带共情提示词）")
    print("=" * 50)

    start_time = time.time()
    first_token_time = None
    full_response = ""

    stream = client.chat.completions.create(
        model="doubao-seed-2-0-mini-260215",
        messages=[
            {"role": "system", "content": EMPATHETIC_SYSTEM_PROMPT},
            {"role": "user", "content": "最近工作压力好大，感觉有点累"}
        ],
        max_tokens=200,
        temperature=0.7,
        stream=True,
        extra_body={"thinking": {"type": "disabled"}}
    )

    print("AI回答: ", end="", flush=True)
    for chunk in stream:
        if chunk.choices[0].delta.content:
            content = chunk.choices[0].delta.content
            full_response += content
            print(content, end="", flush=True)
            if first_token_time is None:
                first_token_time = time.time()

    end_time = time.time()

    print("\n" + "-" * 50)
    print(f"首包延迟 (Time to First Token): {(first_token_time - start_time) * 1000:.2f} ms")
    print(f"完整延迟 (Total Time): {(end_time - start_time) * 1000:.2f} ms")
    print(f"总字符数: {len(full_response)}")
    print()


def test_multimodal_chat():
    """测试多模态能力（图片理解）"""
    print("=" * 50)
    print("测试3: 多模态聊天（图片理解）")
    print("=" * 50)

    start_time = time.time()
    first_token_time = None
    full_response = ""

    stream = client.chat.completions.create(
        model="doubao-seed-2-0-mini-260215",
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": "https://ark-project.tos-cn-beijing.volces.com/doc_image/ark_demo_img_1.png"}
                    },
                    {"type": "text", "text": "你看见了什么？"}
                ]
            }
        ],
        max_tokens=200,
        stream=True,
        extra_body={"thinking": {"type": "disabled"}}
    )

    print("AI回答: ", end="", flush=True)
    for chunk in stream:
        if chunk.choices[0].delta.content:
            content = chunk.choices[0].delta.content
            full_response += content
            print(content, end="", flush=True)
            if first_token_time is None:
                first_token_time = time.time()

    end_time = time.time()

    print("\n" + "-" * 50)
    print(f"首包延迟 (Time to First Token): {(first_token_time - start_time) * 1000:.2f} ms")
    print(f"完整延迟 (Total Time): {(end_time - start_time) * 1000:.2f} ms")
    print(f"总字符数: {len(full_response)}")
    print()


def test_only_text_response():
    """只获取纯文本响应（非流式）"""
    print("=" * 50)
    print("测试4: 只获取纯文本响应（非流式）")
    print("=" * 50)

    start_time = time.time()

    response = client.chat.completions.create(
        model="doubao-seed-2-0-mini-260215",
        messages=[
            {"role": "user", "content": "用一句话总结人工智能的发展，回复尽可能简短，不超过100字"}
        ],
        max_tokens=100,
        extra_body={"thinking": {"type": "disabled"}}
    )

    end_time = time.time()

    # 只打印纯文本内容
    text_content = response.choices[0].message.content
    print(f"AI回答: {text_content}")
    print("-" * 50)
    print(f"完整延迟: {(end_time - start_time) * 1000:.2f} ms")
    print(f"消耗token数: 输入={response.usage.prompt_tokens}, 输出={response.usage.completion_tokens}, 总计={response.usage.total_tokens}")
    print()


def test_empathetic_response_only():
    """只获取共情能力的纯文本响应（优化延时）"""
    print("=" * 50)
    print("测试5: 共情回复 - 纯文本（优化延时）")
    print("=" * 50)

    start_time = time.time()

    response = client.chat.completions.create(
        model="doubao-seed-2-0-mini-260215",
        messages=[
            {"role": "system", "content": EMPATHETIC_SYSTEM_PROMPT},
            {"role": "user", "content": "最近工作压力好大，感觉有点累"}
        ],
        max_tokens=150,
        temperature=0.7,
        extra_body={"thinking": {"type": "disabled"}}
    )

    end_time = time.time()

    text_content = response.choices[0].message.content
    print(f"AI回答: {text_content}")
    print("-" * 50)
    print(f"完整延迟: {(end_time - start_time) * 1000:.2f} ms")
    print(f"消耗token数: 输入={response.usage.prompt_tokens}, 输出={response.usage.completion_tokens}, 总计={response.usage.total_tokens}")
    print()


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("Doubao API 测试脚本 - 优化延时 + 共情能力")
    print("=" * 60 + "\n")

    try:
        # 测试1: 简单聊天
        test_simple_chat()

        # 测试2: 共情能力聊天
        test_empathetic_chat()

        # 测试3: 多模态聊天
        test_multimodal_chat()

        # 测试4: 纯文本响应
        test_only_text_response()

        # 测试5: 共情回复 - 纯文本（优化延时）
        test_empathetic_response_only()

    except Exception as e:
        print(f"\n错误: {e}")
        import traceback
        traceback.print_exc()
