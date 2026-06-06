from __future__ import annotations

import sys
from pathlib import Path


ROBOT_LLM_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = ROBOT_LLM_ROOT.parent
for path in (ROBOT_LLM_ROOT, REPO_ROOT / "robot_conversation_common"):
    path_text = str(path)
    if path_text not in sys.path:
        sys.path.insert(0, path_text)

import robot_llm_node.llm_streamer_node as llm_streamer_module


class _FakeEmpathyManager:
    def build_prompt(self, emotion: str, base_prompt: str) -> str:
        return f"[{emotion}] {base_prompt}"


class _FixedDatetime:
    @classmethod
    def now(cls):
        return cls()

    def strftime(self, fmt: str) -> str:
        mapping = {
            "%Y-%m-%d %H:%M:%S": "2026-04-21 09:08:07",
            "%A": "Tuesday",
        }
        return mapping[fmt]


def test_build_vlm_messages_injects_current_system_time(monkeypatch):
    monkeypatch.setattr(llm_streamer_module, "datetime", _FixedDatetime)

    node = object.__new__(llm_streamer_module.LLMStreamerNode)
    node.system_prompt = "你是陪伴机器人。"
    node.empathy_manager = _FakeEmpathyManager()
    node.history_max_context = 2
    node.history = [
        {"role": "system", "content": "old system"},
        {"role": "assistant", "content": "上一句"},
    ]

    messages = node._build_vlm_messages("现在几点了", "calm")

    assert messages[0]["role"] == "system"
    assert "当前系统时间：2026-04-21 09:08:07" in messages[0]["content"]
    assert "星期二" in messages[0]["content"]
    assert messages[-1] == {
        "role": "user",
        "content": [{"type": "text", "text": "现在几点了"}],
    }
