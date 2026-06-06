#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

import yaml
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = ROOT / "robot_llm_node"
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from robot_llm_node.conversation_profiles import EMPATHY_PREFIXES, SYSTEM_PROMPT_CH
from robot_llm_node.utils.prompt_replay_eval import (
    REPLAY_CASES,
    analyze_reply,
    format_summary_report,
    summarize_analyses,
)

CONFIG_PATH = ROOT / "robot_llm_node" / "config" / "llm.yaml"


def load_config() -> dict:
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    return data["/**"]["ros__parameters"]


def build_prompt(emotion: str) -> str:
    if emotion == "calm":
        return SYSTEM_PROMPT_CH
    prefix = EMPATHY_PREFIXES.get(emotion, "")
    return f"{prefix}\n\n{SYSTEM_PROMPT_CH}" if prefix else SYSTEM_PROMPT_CH


def call_once(client: OpenAI, model: str, max_tokens: int, timeout_s: float, prompt: str, user_text: str) -> str:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": [{"type": "text", "text": user_text}]},
        ],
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
    return response.choices[0].message.content or ""


def main() -> None:
    params = load_config()
    client = OpenAI(base_url=params["base_url"], api_key=params["api_key"])
    model = params["model"]
    max_tokens = min(int(params["max_tokens"]), 60)
    timeout_s = float(params["vlm_request_timeout_s"])

    print(f"endpoint: {params['base_url']}")
    print(f"model   : {model}")
    print(f"cases   : {len(REPLAY_CASES)}")

    analyses = []
    for case in REPLAY_CASES:
        prompt = build_prompt(case["emotion"])
        reply = call_once(client, model, max_tokens, timeout_s, prompt, case["user_input"]).strip()
        analysis = analyze_reply(case["emotion"], case["user_input"], reply)
        analyses.append(analysis)
        flags = []
        if analysis["question_ending"]:
            flags.append("question_end")
        if analysis["comfort_cliche_hit"]:
            flags.append("comfort_cliche")
        if analysis["flat_happy_hit"]:
            flags.append("flat_happy")
        if analysis["emoji_spacing_hit"]:
            flags.append("emoji_spacing")
        if analysis["calm_mismatch_hit"]:
            flags.append("calm_mismatch")
        flag_text = ", ".join(flags) if flags else "ok"
        print(f"[{case['id']}] {case['emotion']} | flags={flag_text}")
        print(f"  user : {case['user_input']}")
        print(f"  reply: {reply}")

    print()
    print(format_summary_report(summarize_analyses(analyses)))


if __name__ == "__main__":
    main()
