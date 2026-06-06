import asyncio
import base64
import json
import queue
import threading
import time
from collections import deque
from typing import Any, Optional

import numpy as np
import requests
import rclpy
import websockets
from rclpy.node import Node
from std_msgs.msg import Int16MultiArray, String
from robot_conversation_common.monitor_protocol import build_monitor_event


WINDOW_FRAMES = 50
FUSE_FRAMES = 10
BOOTSTRAP_FRAMES = 25
FPS = 25
SAMPLE_RATE = 16000
PCM16_SAMPLE_WIDTH = 2
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS
FRAME_BYTES = SAMPLES_PER_FRAME * PCM16_SAMPLE_WIDTH
WS_INTERRUPT = object()
WS_DONE = object()


def fuse_pose_windows(
    prev_tail: list[list[float]], current_head: list[list[float]]
) -> list[list[float]]:
    if len(prev_tail) != len(current_head):
        raise ValueError("overlap windows must have the same length")
    fuse_len = len(prev_tail)
    if fuse_len == 0:
        return []

    fused: list[list[float]] = []
    for idx, (prev_row, current_row) in enumerate(zip(prev_tail, current_head)):
        if len(prev_row) != len(current_row):
            raise ValueError("pose row dimensions must match")
        alpha = float(idx + 1) / float(fuse_len + 1)
        fused.append(
            [
                float(prev_value) * (1.0 - alpha) + float(current_value) * alpha
                for prev_value, current_value in zip(prev_row, current_row)
            ]
        )
    return fused


class SlidingWindowPlanner:
    def __init__(self, window_frames: int, fuse_frames: int) -> None:
        if window_frames <= 0:
            raise ValueError("window_frames must be positive")
        if fuse_frames < 0 or fuse_frames >= window_frames:
            raise ValueError("fuse_frames must be in [0, window_frames)")
        self.window_frames = window_frames
        self.fuse_frames = fuse_frames
        self.emit_frames = window_frames - fuse_frames

    def merge_response(
        self,
        pose_window: list[list[float]],
        prev_tail: Optional[list[list[float]]],
    ) -> tuple[list[list[float]], list[list[float]]]:
        if len(pose_window) != self.window_frames:
            raise ValueError(
                f"expected {self.window_frames} pose frames, got {len(pose_window)}"
            )

        if prev_tail is None:
            emitted = pose_window[: self.emit_frames]
        else:
            if len(prev_tail) != self.fuse_frames:
                raise ValueError(
                    f"expected previous tail of {self.fuse_frames} frames, got {len(prev_tail)}"
                )
            fused = fuse_pose_windows(prev_tail, pose_window[: self.fuse_frames])
            emitted = fused + pose_window[self.fuse_frames : self.emit_frames]
        next_tail = pose_window[self.emit_frames :]
        return emitted, next_tail


class SegmentStreamWorker:
    def __init__(
        self,
        node: "MergedStreamPoseFromPCMNode",
        *,
        request_id: str,
        request_token: int,
        text: str,
        request_ts: float,
    ) -> None:
        self.node = node
        self.request_id = request_id
        self.request_token = request_token
        self.text = text
        self.request_ts = request_ts

        self.stop_event = threading.Event()
        self.finished_event = threading.Event()
        self.frame_cond = threading.Condition()
        self.ws_queue: queue.Queue[Any] = queue.Queue()
        self.frame_bytes: list[bytes] = []
        self.partial_frame_bytes = bytearray()
        self.pose_frames: dict[int, dict] = {}
        self.dualtalk_frames: dict[int, list[float]] = {}
        self.publish_lock = threading.Lock()
        self.next_publish_frame_idx = 0
        self.segment_done = False
        self.ws_done = False
        self.dualtalk_done = False
        self.final_event_sent = False
        self.error_message = ""
        self.ws_frame_seq = 0
        self.threads: list[threading.Thread] = []
        self.first_flashhead_evt_ts = 0.0
        self.first_pcm_in_ts = 0.0
        self.first_dualtalk_evt_ts = 0.0
        self.first_dualtalk_window_ready_ts = 0.0
        self.first_dualtalk_request_sent_ts = 0.0
        self.pcm_chunk_count = 0
        self.pcm_sample_count = 0
        self.published_frame_count = 0
        self.dualtalk_window_count = 0

    def start(self) -> None:
        self.node.get_logger().info(
            "[pcm_worker] "
            f"start request_id={self.request_id} token={self.request_token} text_len={len(self.text)}"
        )
        self.node._publish_stream_event(
            {
                "type": "request",
                "request_id": self.request_id,
                "request_token": self.request_token,
                "text": self.text,
                "request_ts": self.request_ts,
            }
        )
        self.node._feedback(
            "new_request",
            f"switch to request: {self.request_id}, token={self.request_token}",
        )

        ws_thread = threading.Thread(target=self._run_ws_bridge, daemon=True)
        dualtalk_thread = threading.Thread(target=self._run_dualtalk_loop, daemon=True)
        ws_thread.start()
        dualtalk_thread.start()
        self.threads = [ws_thread, dualtalk_thread]

    def feed_pcm(self, pcm_bytes: bytes) -> None:
        if self.stop_event.is_set() or not pcm_bytes:
            return

        if self.first_pcm_in_ts == 0.0:
            self.first_pcm_in_ts = time.time()

        self.pcm_chunk_count += 1
        self.pcm_sample_count += len(pcm_bytes) // PCM16_SAMPLE_WIDTH
        if self.pcm_chunk_count <= 3 or (self.pcm_chunk_count % 20) == 0:
            self.node.get_logger().info(
                "[pcm_worker] "
                f"feed request_id={self.request_id} chunk={self.pcm_chunk_count} "
                f"bytes={len(pcm_bytes)} total_samples={self.pcm_sample_count}"
            )
        self.ws_queue.put(pcm_bytes)
        with self.frame_cond:
            self.partial_frame_bytes.extend(pcm_bytes)
            while len(self.partial_frame_bytes) >= FRAME_BYTES:
                frame = bytes(self.partial_frame_bytes[:FRAME_BYTES])
                del self.partial_frame_bytes[:FRAME_BYTES]
                self.frame_bytes.append(frame)
            self.frame_cond.notify_all()

    def finish_segment(self) -> None:
        if self.stop_event.is_set():
            return
        self.segment_done = True
        self.node.get_logger().info(
            "[pcm_worker] "
            f"finish_segment request_id={self.request_id} chunks={self.pcm_chunk_count} "
            f"frames={len(self.frame_bytes)} partial_bytes={len(self.partial_frame_bytes)}"
        )
        self.ws_queue.put(WS_DONE)
        with self.frame_cond:
            if self.partial_frame_bytes:
                padded = bytes(self.partial_frame_bytes) + b"\x00" * (
                    FRAME_BYTES - len(self.partial_frame_bytes)
                )
                self.frame_bytes.append(padded)
                self.partial_frame_bytes.clear()
            self.frame_cond.notify_all()

    def interrupt(self) -> None:
        if self.stop_event.is_set():
            return
        self.stop_event.set()
        self.node.get_logger().info(
            "[pcm_worker] "
            f"interrupt request_id={self.request_id} chunks={self.pcm_chunk_count} "
            f"frames={len(self.frame_bytes)} published_frames={self.published_frame_count}"
        )
        self.ws_queue.put(WS_INTERRUPT)
        with self.frame_cond:
            self.frame_cond.notify_all()
        self._finalize(interrupted=True)

    def _request_dualtalk_window(
        self, session: requests.Session, pcm_bytes: bytes
    ) -> list[list[float]]:
        payload = {
            "sample_rate": SAMPLE_RATE,
            "pcm16_base64": base64.b64encode(pcm_bytes).decode("ascii"),
        }
        response = session.post(
            self.node.dualtalk_url,
            json=payload,
            timeout=(
                self.node.request_timeout_connect_s,
                self.node.request_timeout_read_s,
            ),
        )
        response.raise_for_status()
        body = response.json()
        pose = body.get("pose")
        if not isinstance(pose, list):
            raise RuntimeError("dualtalk response missing pose")
        return pose

    def _build_window_pcm(self, start_frame: int, end_frame: int) -> bytes:
        actual_frames = self.frame_bytes[start_frame:end_frame]
        if not actual_frames:
            raise ValueError("window must contain at least one frame")
        padded_frames = list(actual_frames)
        pad_template = actual_frames[-1]
        while len(padded_frames) < self.node.window_frames:
            padded_frames.append(pad_template)
        return b"".join(padded_frames)

    def _build_bootstrap_window_pcm(self, actual_frames: int) -> bytes:
        if actual_frames <= 0:
            raise ValueError("bootstrap window must contain at least one frame")
        if actual_frames > len(self.frame_bytes):
            raise ValueError("bootstrap window exceeds buffered frames")

        bootstrap_frames = self.frame_bytes[:actual_frames]
        if not bootstrap_frames:
            raise ValueError("bootstrap window missing buffered frames")

        pad_frame = bootstrap_frames[0]
        pad_count = self.node.window_frames - actual_frames
        if pad_count < 0:
            raise ValueError("bootstrap actual frames exceed window size")
        return b"".join(([pad_frame] * pad_count) + list(bootstrap_frames))

    def _store_dualtalk_frame(self, frame_idx: int, pose: list[float]) -> None:
        if self.first_dualtalk_evt_ts == 0.0:
            self.first_dualtalk_evt_ts = time.time()
            request_elapsed_ms = None
            if self.first_dualtalk_request_sent_ts > 0.0:
                request_elapsed_ms = round(
                    (self.first_dualtalk_evt_ts - self.first_dualtalk_request_sent_ts) * 1000.0,
                    1,
                )
            self.node._publish_monitor_event(
                "dualtalk_first_packet",
                self.request_id,
                elapsed_ms=round((self.first_dualtalk_evt_ts - self.request_ts) * 1000.0, 1),
                request_elapsed_ms=request_elapsed_ms,
                frame_idx=int(frame_idx),
                window_frames=int(self.node.window_frames),
                fuse_frames=int(self.node.fuse_frames),
                dualtalk_url=self.node.dualtalk_url,
            )
        with self.publish_lock:
            self.dualtalk_frames[frame_idx] = [float(v) for v in pose[:8]]
            while len(self.dualtalk_frames[frame_idx]) < 8:
                self.dualtalk_frames[frame_idx].append(0.0)
        self._flush_ready_frames()

    def _store_pose_frame(self, evt: dict) -> None:
        frame_idx = evt.get("frame_idx")
        if frame_idx is None:
            frame_idx = self.ws_frame_seq
        self.ws_frame_seq = max(self.ws_frame_seq + 1, int(frame_idx) + 1)

        if self.first_flashhead_evt_ts == 0.0:
            self.first_flashhead_evt_ts = time.time()
            pcm_elapsed_ms = None
            if self.first_pcm_in_ts > 0.0:
                pcm_elapsed_ms = round(
                    (self.first_flashhead_evt_ts - self.first_pcm_in_ts) * 1000.0, 1
                )
            self.node._publish_monitor_event(
                "flashhead_first_packet",
                self.request_id,
                elapsed_ms=pcm_elapsed_ms,
                text_elapsed_ms=round(
                    (self.first_flashhead_evt_ts - self.request_ts) * 1000.0, 1
                ),
                first_pcm_in_elapsed_ms=round(
                    (self.first_pcm_in_ts - self.request_ts) * 1000.0, 1
                )
                if self.first_pcm_in_ts > 0.0
                else None,
                frame_idx=int(frame_idx),
                pose_ws_url=self.node.pose_ws_url,
            )

        merged_evt = dict(evt)
        merged_evt["type"] = "frame"
        merged_evt["frame_idx"] = int(frame_idx)
        merged_evt["request_id"] = self.request_id
        merged_evt["request_token"] = self.request_token
        merged_evt["sample_rate"] = SAMPLE_RATE
        if "image_base64" not in merged_evt and merged_evt.get("raw_image_base64"):
            merged_evt["image_base64"] = merged_evt["raw_image_base64"]

        with self.publish_lock:
            self.pose_frames[int(frame_idx)] = merged_evt
        self._flush_ready_frames()

    def _flush_ready_frames(self) -> None:
        ready_payloads: list[dict] = []
        with self.publish_lock:
            while (
                self.next_publish_frame_idx in self.pose_frames
                and self.next_publish_frame_idx in self.dualtalk_frames
            ):
                evt = self.pose_frames.pop(self.next_publish_frame_idx)
                if self.next_publish_frame_idx < len(self.frame_bytes):
                    evt["audio_pcm16_base64"] = base64.b64encode(
                        self.frame_bytes[self.next_publish_frame_idx]
                    ).decode("ascii")
                evt["dualtalk_pose"] = self.dualtalk_frames.pop(self.next_publish_frame_idx)
                ready_payloads.append(evt)
                self.next_publish_frame_idx += 1

        for payload in ready_payloads:
            if not self.node._is_request_current(self.request_token) or self.stop_event.is_set():
                return
            self.node._publish_stream_event(payload)
            self.published_frame_count += 1
            if self.published_frame_count <= 3 or (self.published_frame_count % 25) == 0:
                self.node.get_logger().info(
                    "[pcm_worker] "
                    f"publish request_id={self.request_id} frame={payload.get('frame_idx')} "
                    f"published_frames={self.published_frame_count}"
                )

        self._try_finish_done()

    def _try_finish_done(self) -> None:
        should_finish = False
        with self.publish_lock:
            should_finish = (
                self.segment_done
                and self.ws_done
                and self.dualtalk_done
                and not self.pose_frames
                and not self.dualtalk_frames
                and not self.final_event_sent
            )
            if should_finish:
                self.final_event_sent = True

        if should_finish:
            self.node.get_logger().info(
                "[pcm_worker] "
                f"done request_id={self.request_id} chunks={self.pcm_chunk_count} "
                f"frames={len(self.frame_bytes)} published_frames={self.published_frame_count} "
                f"ws_done={self.ws_done} dualtalk_done={self.dualtalk_done}"
            )
            self.node._publish_stream_event(
                {
                    "type": "done",
                    "request_id": self.request_id,
                    "request_token": self.request_token,
                }
            )
            self.node._feedback("done", f"{self.request_id} segment done")
            self.finished_event.set()
            self.node._on_worker_finished(self)

    def _finalize(self, *, interrupted: bool = False, error: str = "") -> None:
        with self.publish_lock:
            if self.final_event_sent:
                return
            self.final_event_sent = True

        if interrupted:
            self.node.get_logger().info(
                "[pcm_worker] "
                f"finalize interrupted request_id={self.request_id} "
                f"published_frames={self.published_frame_count}"
            )
            self.node._publish_stream_event(
                {
                    "type": "interrupt",
                    "request_id": self.request_id,
                    "request_token": self.request_token,
                }
            )
            self.node._feedback(
                "cleared", f"interrupted current stream token={self.request_token}"
            )
        elif error:
            self.node.get_logger().error(
                "[pcm_worker] "
                f"finalize error request_id={self.request_id}: {error}"
            )
            self.node._publish_stream_event(
                {
                    "type": "error",
                    "request_id": self.request_id,
                    "request_token": self.request_token,
                    "message": error,
                }
            )
            self.node._feedback("error", error)

        self.finished_event.set()
        self.node._on_worker_finished(self)

    async def _ws_sender(self, ws) -> None:
        self.node.get_logger().info(f"[pcm_worker] ws_sender start request_id={self.request_id}")
        await ws.send(
            json.dumps(
                {
                    "type": "start",
                    "include_image": self.node.include_image,
                    "visualize": self.node.visualize,
                },
                ensure_ascii=False,
            )
        )
        while not self.stop_event.is_set():
            item = await asyncio.to_thread(self.ws_queue.get)
            if item is WS_INTERRUPT:
                self.node.get_logger().info(
                    f"[pcm_worker] ws_sender interrupt request_id={self.request_id}"
                )
                await ws.close()
                return
            if item is WS_DONE:
                self.node.get_logger().info(f"[pcm_worker] ws_sender done request_id={self.request_id}")
                await ws.send(json.dumps({"type": "done"}, ensure_ascii=False))
                return
            if not isinstance(item, (bytes, bytearray)) or not item:
                continue
            await ws.send(
                json.dumps(
                    {
                        "type": "audio_chunk",
                        "sample_rate": SAMPLE_RATE,
                        "pcm16_base64": base64.b64encode(bytes(item)).decode("ascii"),
                    },
                    ensure_ascii=False,
                )
            )

    async def _ws_receiver(self, ws) -> None:
        self.node.get_logger().info(f"[pcm_worker] ws_receiver start request_id={self.request_id}")
        async for raw_message in ws:
            if self.stop_event.is_set():
                return
            message = json.loads(raw_message)
            msg_type = str(message.get("type", "")).strip()
            if msg_type == "frame":
                self._store_pose_frame(message)
            elif msg_type == "done":
                self.node.get_logger().info(f"[pcm_worker] ws_receiver done request_id={self.request_id}")
                self.ws_done = True
                self._try_finish_done()
                return
            elif msg_type == "error":
                raise RuntimeError(str(message.get("message", "pcm pose ws error")))

    async def _run_ws_async(self) -> None:
        async with websockets.connect(self.node.pose_ws_url, max_size=None) as ws:
            sender = asyncio.create_task(self._ws_sender(ws))
            receiver = asyncio.create_task(self._ws_receiver(ws))
            done, pending = await asyncio.wait(
                {sender, receiver}, return_when=asyncio.FIRST_EXCEPTION
            )
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc is not None:
                    raise exc

    def _run_ws_bridge(self) -> None:
        try:
            self.node.get_logger().info(
                f"[pcm_worker] ws_bridge connect request_id={self.request_id} url={self.node.pose_ws_url}"
            )
            asyncio.run(self._run_ws_async())
        except Exception as exc:  # noqa: BLE001
            if self.stop_event.is_set():
                return
            self._finalize(error=f"{type(exc).__name__}: {exc}")

    def _run_dualtalk_loop(self) -> None:
        planner = SlidingWindowPlanner(
            window_frames=self.node.window_frames,
            fuse_frames=self.node.fuse_frames,
        )
        prev_tail: Optional[list[list[float]]] = None
        start_frame = 0
        bootstrap_done = self.node.bootstrap_frames <= 0

        try:
            with requests.Session() as session:
                while not self.stop_event.is_set():
                    with self.frame_cond:
                        while True:
                            total_frames = len(self.frame_bytes)
                            enough_for_window = total_frames >= (start_frame + self.node.window_frames)
                            enough_for_bootstrap = (
                                not bootstrap_done and total_frames >= self.node.bootstrap_frames
                            )
                            final_window_ready = self.segment_done and total_frames > start_frame
                            if (
                                enough_for_window
                                or enough_for_bootstrap
                                or final_window_ready
                                or self.stop_event.is_set()
                            ):
                                break
                            self.frame_cond.wait(timeout=0.1)

                        if self.stop_event.is_set():
                            return
                        total_frames = len(self.frame_bytes)
                        if total_frames <= start_frame:
                            if self.segment_done:
                                break
                            continue
                        end_frame = min(start_frame + self.node.window_frames, total_frames)
                        should_run_bootstrap = (
                            not bootstrap_done
                            and start_frame == 0
                            and total_frames >= self.node.bootstrap_frames
                        )
                        if (
                            (enough_for_window or should_run_bootstrap)
                            and self.first_dualtalk_window_ready_ts == 0.0
                        ):
                            self.first_dualtalk_window_ready_ts = time.time()
                            self.node._publish_monitor_event(
                                "dualtalk_window_ready",
                                self.request_id,
                                elapsed_ms=round(
                                    (self.first_dualtalk_window_ready_ts - self.request_ts)
                                    * 1000.0,
                                    1,
                                ),
                                frame_count=int(total_frames),
                                window_frames=int(self.node.window_frames),
                                bootstrap_frames=int(self.node.bootstrap_frames),
                                bootstrap=bool(should_run_bootstrap),
                            )
                        if should_run_bootstrap:
                            actual_frames = min(self.node.bootstrap_frames, total_frames)
                            end_frame = actual_frames
                            window_pcm = self._build_bootstrap_window_pcm(actual_frames)
                        else:
                            window_pcm = self._build_window_pcm(start_frame, end_frame)

                    if self.first_dualtalk_request_sent_ts == 0.0:
                        self.first_dualtalk_request_sent_ts = time.time()
                    pose_window = self._request_dualtalk_window(session, window_pcm)
                    self.dualtalk_window_count += 1
                    if self.dualtalk_window_count <= 3 or (self.dualtalk_window_count % 10) == 0:
                        self.node.get_logger().info(
                            "[pcm_worker] "
                            f"dualtalk request_id={self.request_id} window={self.dualtalk_window_count} "
                            f"start_frame={start_frame} end_frame={end_frame} "
                            f"bootstrap={should_run_bootstrap}"
                        )
                    if should_run_bootstrap:
                        actual_frames = end_frame - start_frame
                        emit_count = min(actual_frames, len(pose_window))
                        tail_pose = pose_window[-emit_count:] if emit_count > 0 else []
                        bootstrap_commit_count = max(0, emit_count - self.node.fuse_frames)
                        for pose_offset, pose in enumerate(tail_pose[:bootstrap_commit_count]):
                            self._store_dualtalk_frame(start_frame + pose_offset, pose)
                        prev_tail = tail_pose[bootstrap_commit_count:emit_count] or None
                        start_frame = max(0, self.node.bootstrap_frames - self.node.fuse_frames)
                        bootstrap_done = True
                    else:
                        emitted_pose, prev_tail = planner.merge_response(pose_window, prev_tail)
                        actual_frames = end_frame - start_frame
                        emit_count = min(actual_frames, len(emitted_pose))
                        for pose_offset, pose in enumerate(emitted_pose[:emit_count]):
                            self._store_dualtalk_frame(start_frame + pose_offset, pose)
                        start_frame += planner.emit_frames
                        bootstrap_done = True
                    if self.segment_done and start_frame >= len(self.frame_bytes):
                        break

            self.dualtalk_done = True
            self.node.get_logger().info(
                "[pcm_worker] "
                f"dualtalk_done request_id={self.request_id} windows={self.dualtalk_window_count}"
            )
            self._try_finish_done()
        except Exception as exc:  # noqa: BLE001
            if self.stop_event.is_set():
                return
            self._finalize(error=f"{type(exc).__name__}: {exc}")


class MergedStreamPoseFromPCMNode(Node):
    def __init__(self) -> None:
        super().__init__("merged_stream_pose_from_pcm_publisher_node")

        self.declare_parameter("pose_ws_url", "ws://127.0.0.1:20001/v1/stream_pose_from_pcm_ws")
        self.declare_parameter("dualtalk_url", "http://127.0.0.1:20002/v1/dualtalk_window")
        self.declare_parameter("window_frames", WINDOW_FRAMES)
        self.declare_parameter("fuse_frames", FUSE_FRAMES)
        self.declare_parameter("bootstrap_frames", BOOTSTRAP_FRAMES)
        self.declare_parameter("sample_rate", SAMPLE_RATE)
        self.declare_parameter("include_image", False)
        self.declare_parameter("visualize", False)
        self.declare_parameter("text_topic", "/tts/text")
        self.declare_parameter("pcm_topic", "tts_data")
        self.declare_parameter("interrupt_topic", "/vlm/interrupt")
        self.declare_parameter("stream_topic", "/avatar/stream")
        self.declare_parameter("feedback_topic", "player_feedback")
        self.declare_parameter("request_timeout_connect_s", 5.0)
        self.declare_parameter("request_timeout_read_s", 300.0)

        self.pose_ws_url = str(self.get_parameter("pose_ws_url").value).strip()
        self.dualtalk_url = str(self.get_parameter("dualtalk_url").value).strip()
        self.window_frames = max(1, int(self.get_parameter("window_frames").value))
        self.fuse_frames = max(0, int(self.get_parameter("fuse_frames").value))
        self.bootstrap_frames = max(0, int(self.get_parameter("bootstrap_frames").value))
        self.sample_rate = int(self.get_parameter("sample_rate").value)
        self.include_image = bool(self.get_parameter("include_image").value)
        self.visualize = bool(self.get_parameter("visualize").value)
        self.request_timeout_connect_s = float(
            self.get_parameter("request_timeout_connect_s").value
        )
        self.request_timeout_read_s = float(
            self.get_parameter("request_timeout_read_s").value
        )

        text_topic = str(self.get_parameter("text_topic").value).strip()
        pcm_topic = str(self.get_parameter("pcm_topic").value).strip()
        interrupt_topic = str(self.get_parameter("interrupt_topic").value).strip()
        stream_topic = str(self.get_parameter("stream_topic").value).strip()
        feedback_topic = str(self.get_parameter("feedback_topic").value).strip()

        if self.sample_rate != SAMPLE_RATE:
            raise ValueError(f"sample_rate must be {SAMPLE_RATE}, got {self.sample_rate}")
        if self.bootstrap_frames >= self.window_frames:
            raise ValueError(
                f"bootstrap_frames must be in [0, {self.window_frames}), got {self.bootstrap_frames}"
            )
        if 0 < self.bootstrap_frames <= self.fuse_frames:
            raise ValueError(
                f"bootstrap_frames must be 0 or > fuse_frames ({self.fuse_frames}), "
                f"got {self.bootstrap_frames}"
            )

        self.pending_segments = deque()
        self.segment_lock = threading.Lock()
        self.request_state_lock = threading.Lock()
        self.current_request_id = ""
        self.current_request_token = 0
        self.active_worker: Optional[SegmentStreamWorker] = None

        self.text_sub = self.create_subscription(String, text_topic, self.on_text, 50)
        self.pcm_sub = self.create_subscription(Int16MultiArray, pcm_topic, self.on_pcm, 50)
        self.interrupt_sub = self.create_subscription(String, interrupt_topic, self.on_interrupt, 10)
        self.stream_pub = self.create_publisher(String, stream_topic, 100)
        self.feedback_pub = self.create_publisher(String, feedback_topic, 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)

        self.get_logger().info(
            f"ready: text={text_topic}, pcm={pcm_topic}, interrupt={interrupt_topic}, "
            f"stream_topic={stream_topic}, pose_ws={self.pose_ws_url}, dualtalk={self.dualtalk_url}"
        )

    def _feedback(self, status: str, message: str) -> None:
        msg = String()
        msg.data = json.dumps(
            {
                "node": "merged_stream_pose_from_pcm_publisher",
                "status": status,
                "message": message,
            },
            ensure_ascii=False,
        )
        self.feedback_pub.publish(msg)
        if status != "frame":
            self.get_logger().info(msg.data)

    def _publish_stream_event(self, payload: dict) -> None:
        msg = String()
        msg.data = json.dumps(payload, ensure_ascii=False)
        self.stream_pub.publish(msg)

    def _publish_monitor_event(self, event_type: str, request_id: str, **payload) -> None:
        if not request_id:
            return
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(event_type, request_id, **payload),
                    ensure_ascii=False,
                )
            )
        )

    def _is_request_current(self, request_token: int) -> bool:
        with self.request_state_lock:
            return request_token == self.current_request_token

    def _parse_pcm_meta(self, msg: Int16MultiArray) -> tuple[str, str]:
        request_id = ""
        status = "chunk"
        for dim in msg.layout.dim:
            label = str(getattr(dim, "label", "") or "")
            if label.startswith("request_id:"):
                request_id = label.split(":", 1)[1].strip()
            elif label.startswith("status:"):
                status = label.split(":", 1)[1].strip() or "chunk"
        return request_id, status

    def _on_worker_finished(self, worker: SegmentStreamWorker) -> None:
        self.get_logger().info(
            "[pcm_node] "
            f"worker_finished request_id={worker.request_id} token={worker.request_token} "
            f"chunks={worker.pcm_chunk_count} published_frames={worker.published_frame_count}"
        )
        with self.segment_lock:
            if self.active_worker is worker:
                self.active_worker = None

    def _start_next_worker_locked(self) -> SegmentStreamWorker:
        meta = self.pending_segments.popleft() if self.pending_segments else None
        if meta is None:
            request_ts = time.time()
            request_id = f"tts-{int(request_ts * 1000)}"
            text = ""
        else:
            request_ts = float(meta.get("request_ts", time.time()))
            request_id = str(meta.get("request_id", "")).strip() or f"tts-{int(request_ts * 1000)}"
            text = str(meta.get("text", "")).strip()

        with self.request_state_lock:
            self.current_request_id = request_id
            self.current_request_token += 1
            request_token = self.current_request_token

        worker = SegmentStreamWorker(
            self,
            request_id=request_id,
            request_token=request_token,
            text=text,
            request_ts=request_ts,
        )
        self.active_worker = worker
        worker.start()
        return worker

    def on_text(self, msg: String) -> None:
        request_id = ""
        text = ""
        data = None
        try:
            data = json.loads(msg.data)
        except Exception:
            text = msg.data.strip()

        if isinstance(data, dict):
            request_id = str(data.get("requestid", "")).strip()
            text = str(data.get("text", "")).strip()

        if not text:
            return

        if not request_id:
            request_id = str(hash(text))

        self.get_logger().info(
            "[pcm_node] "
            f"on_text request_id={request_id} text_len={len(text)} active_request_id="
            f"{self.active_worker.request_id if self.active_worker is not None else ''}"
        )
        worker_to_interrupt: Optional[SegmentStreamWorker] = None
        with self.segment_lock:
            # Keep only the latest request metadata so upcoming PCM cannot bind to an older turn.
            self.pending_segments.clear()
            self.pending_segments.append(
                {
                    "request_id": request_id,
                    "text": text,
                    "request_ts": time.time(),
                }
            )
            if self.active_worker is not None and self.active_worker.request_id != request_id:
                worker_to_interrupt = self.active_worker
                self.active_worker = None

        if worker_to_interrupt is not None:
            worker_to_interrupt.interrupt()

    def on_pcm(self, msg: Int16MultiArray) -> None:
        chunk_request_id, chunk_status = self._parse_pcm_meta(msg)
        data = list(msg.data)
        if data:
            self.get_logger().info(
                "[pcm_node] "
                f"on_pcm request_id={chunk_request_id or 'none'} status={chunk_status} "
                f"samples={len(data)}"
            )
        else:
            self.get_logger().info(
                "[pcm_node] "
                f"on_pcm request_id={chunk_request_id or 'none'} status={chunk_status} samples=0"
            )
        with self.segment_lock:
            worker = self.active_worker
            if worker is not None and chunk_request_id and worker.request_id != chunk_request_id:
                self.get_logger().warn(
                    f"dropping pcm for stale request_id={chunk_request_id}, "
                    f"active_request_id={worker.request_id}, status={chunk_status}"
                )
                return

            if not data:
                if (
                    worker is not None
                    and (
                        not chunk_request_id
                        or worker.request_id == chunk_request_id
                    )
                ):
                    self.get_logger().info(
                        "[pcm_node] "
                        f"forward finish_segment request_id={worker.request_id} status={chunk_status}"
                    )
                    worker.finish_segment()
                return

            if worker is None:
                if not self.pending_segments:
                    self.get_logger().warn("dropping pcm chunk without pending request metadata")
                    return
                if chunk_request_id:
                    pending_request_id = str(self.pending_segments[0].get("request_id", "")).strip()
                    if pending_request_id and pending_request_id != chunk_request_id:
                        self.get_logger().warn(
                            f"dropping pcm before worker start for stale request_id={chunk_request_id}, "
                            f"pending_request_id={pending_request_id}, status={chunk_status}"
                        )
                        return
                worker = self._start_next_worker_locked()

        pcm = np.asarray(data, dtype=np.int16)
        worker.feed_pcm(pcm.tobytes())

    def on_interrupt(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except Exception:
            return

        if data.get("status") != "interrupt":
            return

        with self.request_state_lock:
            interrupted_request_id = self.current_request_id
            interrupted_token = self.current_request_token
            self.current_request_token += 1

        with self.segment_lock:
            self.pending_segments.clear()
            worker = self.active_worker
            self.active_worker = None

        if worker is not None:
            worker.interrupt()
        else:
            self._publish_stream_event(
                {
                    "type": "interrupt",
                    "request_id": interrupted_request_id,
                    "request_token": interrupted_token,
                }
            )
            self._feedback(
                "cleared",
                f"interrupted current stream token={interrupted_token}",
            )

    def destroy_node(self) -> bool:
        with self.segment_lock:
            worker = self.active_worker
            self.active_worker = None
            self.pending_segments.clear()
        if worker is not None:
            worker.interrupt()
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MergedStreamPoseFromPCMNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
