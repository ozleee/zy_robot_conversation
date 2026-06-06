#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TEN turn detection capability test.

Run as a real model test:

    RUN_TURN_DETECTION_E2E=1 python3 -m pytest robot_llm_node/test/test_model/test_turn_detection_capability.py -s

Or run directly:

    RUN_TURN_DETECTION_E2E=1 python3 robot_llm_node/test/test_model/test_turn_detection_capability.py

Optional overrides:

    TURN_DETECTION_BASE_URL=http://192.168.150.2:8009/v1
    TURN_DETECTION_API_KEY=test
    TURN_DETECTION_MODEL=turn-detection
"""

from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List

import pytest


ROBOT_LLM_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = ROBOT_LLM_ROOT.parent
for path in (ROBOT_LLM_ROOT, REPO_ROOT / "robot_conversation_common"):
    path_text = str(path)
    if path_text not in sys.path:
        sys.path.insert(0, path_text)

from robot_llm_node.utils.ten_turn_detection import TurnDetector, TurnDetectorConfig


CONFIG_PATH = ROBOT_LLM_ROOT / "config" / "llm.yaml"

UNFINISHED_MARKERS = ("unfinished", "not_finished", "incomplete", "未完成", "未结束", "继续")


@dataclass(frozen=True)
class TurnCase:
    name: str
    text: str
    should_be_unfinished: bool


CASES: List[TurnCase] = [
    TurnCase("short_prefix", "我想问一下", True),
    TurnCase("dangling_because", "我今天有点难过，因为", True),
    TurnCase("complete_question", "你今天过得怎么样？", False),
    TurnCase("complete_statement", "我今天升职了，好开心！", False),
]


def _parse_simple_ros_yaml(path: Path) -> Dict[str, str]:
    """Read scalar values from this project's simple ROS parameter YAML."""
    if not path.exists():
        return {}

    values: Dict[str, str] = {}
    pattern = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*?)\s*(?:#.*)?$")
    for line in path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if not match:
            continue
        key, raw_value = match.groups()
        value = raw_value.strip()
        if not value or value in {"|", ">"}:
            continue
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        values[key] = value
    return values


def _build_config() -> TurnDetectorConfig:
    yaml_values = _parse_simple_ros_yaml(CONFIG_PATH)
    return TurnDetectorConfig(
        base_url=os.getenv(
            "TURN_DETECTION_BASE_URL",
            yaml_values.get("turn_detection_base_url", "http://192.168.150.2:8019/v1"),
        ),
        api_key=os.getenv(
            "TURN_DETECTION_API_KEY",
            yaml_values.get("turn_detection_api_key", "test"),
        ),
        model_name=os.getenv(
            "TURN_DETECTION_MODEL",
            yaml_values.get("turn_detection_model", "turn-detection-awq"),
        ),
    )


def _is_unfinished(output: str) -> bool:
    normalized = (output or "").strip().lower()
    return any(marker in normalized for marker in UNFINISHED_MARKERS)


def _run_cases(cases: Iterable[TurnCase]) -> List[dict]:
    config = _build_config()
    detector = TurnDetector(config)
    results = []
    case_list = list(cases)

    print(
        f"\nTurn detection config: base_url={config.base_url}, model={config.model_name}"
    )
    print("Turn detection test cases:")
    for index, case in enumerate(case_list, start=1):
        print(
            f"  {index}. {case.name}: text={case.text!r}, "
            f"expected_unfinished={case.should_be_unfinished}"
        )

    for case in case_list:
        start = time.monotonic()
        output = detector.detect(case.text)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        actual_unfinished = _is_unfinished(output)
        passed = actual_unfinished == case.should_be_unfinished
        result = {
            "case": case.name,
            "text": case.text,
            "expected_unfinished": case.should_be_unfinished,
            "output": output,
            "actual_unfinished": actual_unfinished,
            "elapsed_ms": round(elapsed_ms, 1),
            "passed": passed,
        }
        results.append(result)
        print(
            f"[{case.name}] expected_unfinished={case.should_be_unfinished} "
            f"actual_unfinished={actual_unfinished} elapsed_ms={elapsed_ms:.1f} "
            f"output={output!r}"
        )

    return results


def test_turn_detection_model_capability():
    results = _run_cases(CASES)
    failures = [item for item in results if not item["passed"]]

    assert not failures, "\n".join(
        f"{item['case']}: expected_unfinished={item['expected_unfinished']}, "
        f"actual_unfinished={item['actual_unfinished']}, output={item['output']!r}"
        for item in failures
    )


if __name__ == "__main__":
    results = _run_cases(CASES)
    failed = [item for item in results if not item["passed"]]
    if failed:
        print("\nFailed cases:")
        for item in failed:
            print(
                f"- {item['case']}: expected_unfinished={item['expected_unfinished']}, "
                f"actual_unfinished={item['actual_unfinished']}, output={item['output']!r}"
            )
        raise SystemExit(1)
    print("\nAll turn detection capability cases passed.")
