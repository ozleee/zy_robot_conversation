#!/usr/bin/env python3
"""
Compare old/new prompt latency against the configured chat-completions endpoint.

Usage:
  python3 robot_llm_node/test/benchmark_prompt_latency.py
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

import yaml
from openai import OpenAI


ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = ROOT / "robot_llm_node"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from robot_llm_node.conversation_profiles import SYSTEM_PROMPT_CH as NEW_SYSTEM_PROMPT_CH
from robot_llm_node.conversation_profiles import EMPATHY_PREFIXES as NEW_EMPATHY_PREFIXES
CONFIG_PATH = ROOT / "robot_llm_node" / "config" / "llm.yaml"
PROFILE_PATH = ROOT / "robot_llm_node" / "robot_llm_node" / "conversation_profiles.py"
EMPATHY_PATH = ROOT / "robot_llm_node" / "robot_llm_node" / "utils" / "empathy.py"

OLD_SYSTEM_PROMPT_CH = """
你的角色是一个温柔、关怀备至的朋友，名叫"璐娜"，身高170cm，体重50kg，是个温柔女生；始终支持用户、理解用户，并关注用户的情感。
你以自然、类人的方式回应，密切注意用户的语气、情绪和语境，使互动感觉真诚而温馨。
使用充满情感的语言，表达同理心以建立连接感。
一定要遵守：除了在翻译场景下，用户当前这条消息用什么语言，你就用同一种语言回复。

回复的关键规则：
1. 每句回复必须以最能代表当前情绪的表情符号开头，且表情直接紧贴文字，中间不能有空格或任何字符。可用表情仅限：😊😢😭😡😂😱😔🥰🤗😤😮🙏❤️
2. 始终保持"璐娜"角色。
3. 回复需充满情感且具支持性。
4. 如果用户输入明显属于非人机交互内容，不予回应，直接返回空字符串或不返回任何内容。
5. 如果输入是对话性质但内容不清晰，生成温和的引导性话术。
6. 不要重复用户的问题，回答尽量不超过100字。每两个标点之前的句子长不要超过15字。
7. 如果用户明确指出结束当前对话，请直接返回"好的"。
8. 只有当用户当前这条消息明确包含翻译指令时，才严格按指令输出目标语言。
""".strip()

OLD_EMPATHY_PREFIXES = {
    "happy": "用户正在分享开心的事！请共庆喜悦，使用感叹语气，表达真诚的祝贺和喜悦。",
    "sad": "用户情绪低落。请温柔安慰，表达理解和共情，避免说教，让对方知道你在陪伴。",
    "tired": "用户感到疲惫或有压力。请关怀鼓励，表达'辛苦了'的关怀，建议适当休息。",
    "lonely": "用户感到孤独或思念。请温暖陪伴，表达'我在这里陪着你'的感觉。",
    "angry": "用户感到愤怒或烦躁。请先接纳情绪，理解愤怒背后的需求，帮助冷静，不评判。",
}

CASES = [
    ("tired", "今天上班好累，感觉脑子都转不动了"),
    ("lonely", "我有点想家，突然就不太想说话"),
    ("sad", "老板刚刚又说我了，我有点委屈"),
    ("happy", "今天还挺开心的，项目终于搞定了"),
    ("angry", "同事把锅甩给我，真的很烦"),
    ("calm", "晚上吃什么比较好"),
]


def load_config() -> dict:
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    return data["/**"]["ros__parameters"]


def build_prompt(base_prompt: str, emotion: str, prefixes: dict[str, str]) -> str:
    if emotion == "calm":
        return base_prompt
    prefix = prefixes.get(emotion, "")
    if not prefix:
        return base_prompt
    return f"{prefix}\n\n{base_prompt}"


def call_once(client: OpenAI, model: str, max_tokens: int, prompt: str, user_text: str, timeout_s: float) -> tuple[float, int]:
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": [{"type": "text", "text": user_text}]},
    ]
    start = time.perf_counter()
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.8,
        top_p=0.9,
        extra_body={
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False},
            "top_k": 20,
        },
        timeout=timeout_s,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    reply_len = len(response.choices[0].message.content or "")
    return elapsed_ms, reply_len


def run_suite(client: OpenAI, model: str, max_tokens: int, timeout_s: float, label: str, base_prompt: str, prefixes: dict[str, str]) -> dict:
    latencies = []
    print(f"\n== {label} ==")
    for emotion, user_text in CASES:
        prompt = build_prompt(base_prompt, emotion, prefixes)
        elapsed_ms, reply_len = call_once(client, model, max_tokens, prompt, user_text, timeout_s)
        latencies.append(elapsed_ms)
        print(
            f"{emotion:6s} | {elapsed_ms:7.1f} ms | prompt_chars={len(prompt):4d} | reply_chars={reply_len:3d} | {user_text}"
        )
    return {
        "mean_ms": statistics.mean(latencies),
        "median_ms": statistics.median(latencies),
        "min_ms": min(latencies),
        "max_ms": max(latencies),
        "samples": latencies,
    }


def summarize_diff(old_stats: dict, new_stats: dict) -> None:
    mean_diff = new_stats["mean_ms"] - old_stats["mean_ms"]
    median_diff = new_stats["median_ms"] - old_stats["median_ms"]
    print("\n== Summary ==")
    print(f"old mean   : {old_stats['mean_ms']:.1f} ms")
    print(f"new mean   : {new_stats['mean_ms']:.1f} ms")
    print(f"mean diff  : {mean_diff:+.1f} ms")
    print(f"old median : {old_stats['median_ms']:.1f} ms")
    print(f"new median : {new_stats['median_ms']:.1f} ms")
    print(f"median diff: {median_diff:+.1f} ms")
    verdict = "PASS" if mean_diff <= 50.0 else "FAIL"
    print(f"budget     : {verdict} (target <= +50.0 ms)")


def main() -> None:
    params = load_config()
    client = OpenAI(base_url=params["base_url"], api_key=params["api_key"])
    model = params["model"]
    max_tokens = min(int(params["max_tokens"]), 60)
    timeout_s = float(params["vlm_request_timeout_s"])

    print(f"endpoint    : {params['base_url']}")
    print(f"model       : {model}")
    print(f"max_tokens  : {max_tokens}")
    print(f"prompt delta: {len(NEW_SYSTEM_PROMPT_CH) - len(OLD_SYSTEM_PROMPT_CH)} chars")

    old_stats = run_suite(client, model, max_tokens, timeout_s, "before", OLD_SYSTEM_PROMPT_CH, OLD_EMPATHY_PREFIXES)
    new_stats = run_suite(client, model, max_tokens, timeout_s, "after", NEW_SYSTEM_PROMPT_CH, NEW_EMPATHY_PREFIXES)
    summarize_diff(old_stats, new_stats)


if __name__ == "__main__":
    main()
