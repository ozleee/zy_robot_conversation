#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
TEN Turn Detector
~~~~~~~~~~~~~~~~~

封装轮次检测为可复用模块，提供简单的 Python 接口：

- ``TurnDetector.detect(text)``：返回模型的原始输出字符串，
  常见包括 ``"unfinished"`` 等状态。

`llm_streamer_node` 会在进入拒识逻辑前调用该模块。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from openai import OpenAI


DEFAULT_MODEL_NAME = "turn-detection"
DEFAULT_BASE_URL = "http://192.168.150.2:8009/v1"
DEFAULT_API_KEY = "test"


@dataclass
class TurnDetectorConfig:
    model_name: str = DEFAULT_MODEL_NAME
    base_url: str = DEFAULT_BASE_URL
    api_key: str = DEFAULT_API_KEY
    system_prompt: str = ""


class TurnDetector:
    def __init__(self, config: Optional[TurnDetectorConfig] = None) -> None:
        if config is None:
            config = TurnDetectorConfig()
        self._config = config
        self._client = OpenAI(base_url=config.base_url, api_key=config.api_key)

    def detect(self, text: str, system_prompt: Optional[str] = None) -> str:
        if not text:
            return ""

        text = text.rstrip("。！？…,.!?;；：:")
        sp = system_prompt if system_prompt is not None else self._config.system_prompt

        messages = []
        if sp:
            messages.append({"role": "system", "content": sp})
        messages.append({"role": "user", "content": text})

        try:
            response = self._client.chat.completions.create(
                model=self._config.model_name,
                messages=messages,
            )
            content = response.choices[0].message.content
            return (content or "").strip()
        except Exception:
            return ""
