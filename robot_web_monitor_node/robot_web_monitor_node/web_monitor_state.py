from __future__ import annotations

from collections import deque
from copy import deepcopy
from datetime import datetime
from threading import Lock


def _parse_ts_ms(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp() * 1000.0
    except Exception:
        return None


class MonitorStateStore:
    def __init__(self, max_events: int = 300, max_turns: int = 100):
        self.max_turns = max_turns
        self.events = deque(maxlen=max_events)
        self.turns: dict[str, dict] = {}
        self.devices = {"input": None, "output": None}
        self.lock = Lock()

    def add_event(self, event: dict) -> None:
        requestid = str(event.get("requestid", "")).strip()
        if not requestid:
            return

        payload = event.get("payload") or {}
        ts = _parse_ts_ms(event.get("ts"))
        event_type = event.get("type")

        with self.lock:
            self.events.append(deepcopy(event))
            if event_type == "audio_input_device":
                self.devices["input"] = deepcopy(payload)
            elif event_type == "audio_output_device":
                self.devices["output"] = deepcopy(payload)
            else:
                turn = self.turns.setdefault(
                    requestid,
                    {
                        "requestid": requestid,
                        "source": "voice",
                        "input_text": "",
                        "reply_text": "",
                        "turn_input": "",
                        "turn_result": "",
                        "turn_raw_result": "",
                        "reject_input": "",
                        "gate_status": "",
                        "intent_input": "",
                        "intent": "",
                        "llm_input": "",
                        "llm_mode": "",
                        "asr_elapsed_ms": None,
                        "gate_elapsed_ms": None,
                        "llm_elapsed_ms": None,
                        "tts_first_packet_ms": None,
                        "dualtalk_window_ready_ms": None,
                        "dualtalk_request_first_packet_ms": None,
                        "dualtalk_first_packet_ms": None,
                        "flashhead_first_packet_ms": None,
                        "request_to_play_start_ms": None,
                        "request_to_first_audio_evt_ms": None,
                        "request_to_first_pose_evt_ms": None,
                        "asr_to_playback_ms": None,
                        "tts_published": None,
                        "created_ts_ms": ts,
                        "updated_ts_ms": ts,
                    },
                )
                if ts is not None:
                    if turn["created_ts_ms"] is None:
                        turn["created_ts_ms"] = ts
                    turn["updated_ts_ms"] = ts

                if event_type in ("asr_result", "conversation_input"):
                    turn["input_text"] = payload.get("text", turn["input_text"])
                    turn["source"] = payload.get("source", turn["source"])
                    if payload.get("asr_elapsed_ms") is not None:
                        turn["asr_elapsed_ms"] = payload.get("asr_elapsed_ms")
                    if ts is not None and turn.get("asr_ts_ms") is None:
                        turn["asr_ts_ms"] = ts
                elif event_type == "turn_check":
                    turn["turn_input"] = payload.get("input_text", turn["turn_input"])
                    turn["turn_result"] = payload.get("result", turn["turn_result"])
                    turn["turn_raw_result"] = payload.get("raw_result", turn["turn_raw_result"])
                elif event_type == "llm_gate_result":
                    turn["turn_result"] = payload.get("turn", turn["turn_result"])
                    turn["reject_input"] = payload.get("reject_input", turn["reject_input"])
                    turn["gate_status"] = payload.get("status", turn["gate_status"])
                    turn["intent_input"] = payload.get("intent_input", turn["intent_input"])
                    turn["intent"] = payload.get("intent", turn["intent"])
                    turn["gate_elapsed_ms"] = payload.get("elapsed_ms", turn["gate_elapsed_ms"])
                elif event_type == "llm_request_input":
                    turn["llm_input"] = payload.get("input_text", turn["llm_input"])
                elif event_type == "llm_response":
                    turn["reply_text"] = payload.get("text", turn["reply_text"])
                    turn["llm_elapsed_ms"] = payload.get("elapsed_ms", turn["llm_elapsed_ms"])
                    turn["llm_mode"] = payload.get("mode", turn["llm_mode"])
                    if payload.get("status"):
                        turn["gate_status"] = payload.get("status")
                elif event_type == "tts_publish":
                    turn["tts_published"] = payload.get("published")
                elif event_type == "tts_first_packet":
                    turn["tts_first_packet_ms"] = payload.get(
                        "elapsed_ms", turn["tts_first_packet_ms"]
                    )
                elif event_type == "dualtalk_window_ready":
                    turn["dualtalk_window_ready_ms"] = payload.get(
                        "elapsed_ms", turn["dualtalk_window_ready_ms"]
                    )
                elif event_type == "dualtalk_first_packet":
                    turn["dualtalk_request_first_packet_ms"] = payload.get(
                        "request_elapsed_ms",
                        turn["dualtalk_request_first_packet_ms"],
                    )
                    turn["dualtalk_first_packet_ms"] = payload.get(
                        "elapsed_ms", turn["dualtalk_first_packet_ms"]
                    )
                elif event_type == "flashhead_first_packet":
                    turn["flashhead_first_packet_ms"] = payload.get(
                        "elapsed_ms", turn["flashhead_first_packet_ms"]
                    )
                elif event_type == "playback_started":
                    turn["request_to_play_start_ms"] = payload.get(
                        "request_to_play_start_ms",
                        turn["request_to_play_start_ms"],
                    )
                    turn["request_to_first_audio_evt_ms"] = payload.get(
                        "request_to_first_audio_evt_ms",
                        turn["request_to_first_audio_evt_ms"],
                    )
                    turn["request_to_first_pose_evt_ms"] = payload.get(
                        "request_to_first_pose_evt_ms",
                        turn["request_to_first_pose_evt_ms"],
                    )
                    if ts is not None and turn.get("asr_ts_ms") is not None:
                        turn["asr_to_playback_ms"] = round(ts - turn["asr_ts_ms"], 1)

            if len(self.turns) > self.max_turns:
                oldest_requestid = sorted(
                    self.turns.items(),
                    key=lambda item: item[1].get("updated_ts_ms") or 0,
                )[0][0]
                self.turns.pop(oldest_requestid, None)

    def snapshot(self) -> dict:
        with self.lock:
            turns = sorted(
                (deepcopy(turn) for turn in self.turns.values()),
                key=lambda item: item.get("updated_ts_ms") or 0,
                reverse=True,
            )
            events = list(self.events)
        return {"turns": turns, "events": events, "devices": deepcopy(self.devices)}
