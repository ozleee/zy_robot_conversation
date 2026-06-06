import base64
import json
import math
import mimetypes
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

import numpy as np
import requests
import rclpy
import sounddevice as sd
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from scipy.signal import resample_poly
from std_msgs.msg import Float32, String

from head_interface.msg import ServoArrayCommand
from neck_interface.msg import NeckControlCommand
from robot_avatar_player_node.control_specs import control_list
from robot_conversation_common.monitor_protocol import build_monitor_event


class Text2PoseStreamPlayerNode(Node):
    """
    单节点替代 tts_forward_node + audio_player_node:
    /tts/text -> text2pose 流式服务 -> 音频播放 + 头部运动(25fps)
    """

    def __init__(self):
        super().__init__("text2pose_stream_player_node")

        # -------- text2pose 请求参数 --------
        self.declare_parameter("service_url", "http://127.0.0.1:8010")
        self.declare_parameter("cond_image", "")
        self.declare_parameter("cached_audio_duration", 4.0)
        self.declare_parameter("freeze_head_pose", False)
        self.declare_parameter("spk_id", "")
        self.declare_parameter("facexformer_stride", 3)
        self.declare_parameter("tts_stream_url", "")
        self.declare_parameter("output_dir", "output/text2pose_stream_player")
        self.declare_parameter("return_image", False)
        self.declare_parameter("facexformer_disable_landmark", False)
        self.declare_parameter("request_timeout_connect_s", 10.0)
        self.declare_parameter("request_timeout_read_s", 120.0)
        self.declare_parameter("interrupt_grace_s", 0.0)

        # -------- 播放参数 --------
        self.declare_parameter("output_sample_rate", 48000)
        # self.declare_parameter("output_channels", 2)
        self.declare_parameter("output_channels", 1)
        # self.declare_parameter("output_device", -1)
        self.declare_parameter("output_device", 9)
        self.declare_parameter("audio_frame_ms", 40)
        self.declare_parameter("warmup_ms", 200)

        # -------- 运动参数 --------
        self.declare_parameter("pose_fps", 25.0)
        self.declare_parameter("idle_timeout_s", 0.6)
        self.declare_parameter("debug_pose_log", False)
        self.declare_parameter("debug_pose_log_every_n", 25)
        self.declare_parameter("use_sound_yaw_override", False)
        self.declare_parameter("sound_yaw_topic", "/sound_yaw/target_yaw_deg")

        # -------- 话题 --------
        self.declare_parameter("in_topic", "/tts/text")
        self.declare_parameter("interrupt_topic", "vlm/interrupt")
        self.declare_parameter("feedback_topic", "player_feedback")

        self.service_url = self.get_parameter("service_url").value
        self.cond_image = self._resolve_cond_image(self.get_parameter("cond_image").value)
        self.cached_audio_duration = float(self.get_parameter("cached_audio_duration").value)
        self.freeze_head_pose = bool(self.get_parameter("freeze_head_pose").value)
        self.default_spk_id = str(self.get_parameter("spk_id").value).strip()
        self.facexformer_stride = max(1, int(self.get_parameter("facexformer_stride").value))
        self.tts_stream_url = str(self.get_parameter("tts_stream_url").value).strip()
        self.output_dir = str(self.get_parameter("output_dir").value).strip()
        self.return_image = bool(self.get_parameter("return_image").value)
        self.facexformer_disable_landmark = bool(
            self.get_parameter("facexformer_disable_landmark").value
        )
        self.req_timeout_connect_s = float(self.get_parameter("request_timeout_connect_s").value)
        self.req_timeout_read_s = float(self.get_parameter("request_timeout_read_s").value)
        self.interrupt_grace_s = max(0.0, float(self.get_parameter("interrupt_grace_s").value))

        self.output_sample_rate = int(self.get_parameter("output_sample_rate").value)
        self.output_channels = int(self.get_parameter("output_channels").value)
        self.output_device = int(self.get_parameter("output_device").value)
        self.audio_frame_ms = int(self.get_parameter("audio_frame_ms").value)
        self.warmup_ms = int(self.get_parameter("warmup_ms").value)

        self.pose_fps = float(self.get_parameter("pose_fps").value)
        self.idle_timeout_s = float(self.get_parameter("idle_timeout_s").value)
        self.debug_pose_log = bool(self.get_parameter("debug_pose_log").value)
        self.debug_pose_log_every_n = max(1, int(self.get_parameter("debug_pose_log_every_n").value))
        self.use_sound_yaw_override = bool(self.get_parameter("use_sound_yaw_override").value)
        self.sound_yaw_topic = str(self.get_parameter("sound_yaw_topic").value).strip()
        expected_fps = 1000.0 / max(1, self.audio_frame_ms)
        if abs(self.pose_fps - expected_fps) > 1e-6:
            self.get_logger().warn(
                f"pose_fps({self.pose_fps}) != 1000/audio_frame_ms({expected_fps:.2f}); "
                "实际同步频率以 audio_frame_ms 为准。"
            )

        in_topic = self.get_parameter("in_topic").value
        interrupt_topic = self.get_parameter("interrupt_topic").value
        feedback_topic = self.get_parameter("feedback_topic").value

        # -------- 状态 --------
        self.stop_event = threading.Event()
        self.worker_lock = threading.Lock()
        self.worker_thread: Optional[threading.Thread] = None
        self.active_response_lock = threading.Lock()
        self.active_response = None

        self.queue_lock = threading.Lock()
        self.text_queue = deque()  # [(requestid, text, opts), ...]
        self.current_request_id: Optional[str] = None
        self.interrupt_lock = threading.Lock()
        self.interrupt_grace_deadline = 0.0

        self.audio_lock = threading.Lock()
        self.audio_frame_queue = deque()  # deque[np.ndarray[N, C]]
        self.pose_frame_queue = deque()   # deque[dict]
        self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
        self.audio_started = False
        self.audio_blocksize = int(self.output_sample_rate * self.audio_frame_ms / 1000)
        self.audio_warmup_units = max(1, int(self.warmup_ms / self.audio_frame_ms))
        self._seen_frame_events = 0

        self.last_pose_ts = 0.0
        self.time_index = 0
        self.face_init = [int(control_list[i]["init"]) for i in range(1, 38)]
        self.face_current = list(self.face_init)
        self.device_name = "unknown"
        self.output_device_info = None
        self.output_device_index = None
        self.output_device_selection_tag = "unknown"
        self.playback_primed = False
        self.last_underrun_log_ts = 0.0
        self.current_request_active = False
        self.sound_yaw_override_deg: Optional[float] = None

        # 请求链路时延统计
        self.req_start_ts = 0.0
        self.first_audio_evt_ts = 0.0
        self.first_pose_evt_ts = 0.0
        self.first_pair_ts = 0.0
        self.first_play_ts = 0.0

        # text2pose 流内的 A/V 配对缓存（40ms/帧）
        self.src_sample_rate = 16000
        # -------- ROS 通信 --------
        self.text_sub = self.create_subscription(String, in_topic, self.on_text, 10)
        self.interrupt_sub = self.create_subscription(String, interrupt_topic, self.on_interrupt, 10)
        if self.use_sound_yaw_override:
            transient_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.sound_yaw_sub = self.create_subscription(
                Float32, self.sound_yaw_topic, self.on_sound_yaw_override, transient_qos
            )
        else:
            self.sound_yaw_sub = None
        self.feedback_pub = self.create_publisher(String, feedback_topic, 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)
        self.neck_pub = self.create_publisher(NeckControlCommand, "/neck/neck_ctrl_command", 10)
        self.face_pub = self.create_publisher(ServoArrayCommand, "/head/face_command", 10)

        # -------- 音频输出 --------
        self.stream = self._setup_output_stream()
        self.device_info_timer = self.create_timer(5.0, self._republish_output_device_info)

        self._publish_neck(0.0, 0.0, 0.0)
        self._publish_face(self.face_init)
        self._feedback("initialized", "text2pose stream player ready")
        self.get_logger().info(
            f"ready: in={in_topic}, interrupt={interrupt_topic}, service={self.service_url}, "
            f"pose_fps={self.pose_fps}, spk_id={self.default_spk_id or '<empty>'}, "
            f"facexformer_stride={self.facexformer_stride}, "
            f"interrupt_grace_s={self.interrupt_grace_s}, "
            f"output_dir={self.output_dir or '<empty>'}, "
            f"debug_pose_log={self.debug_pose_log}, "
            f"debug_pose_log_every_n={self.debug_pose_log_every_n}, "
            f"use_sound_yaw_override={self.use_sound_yaw_override}, "
            f"sound_yaw_topic={self.sound_yaw_topic}"
        )

    def _resolve_cond_image(self, cond_image: str) -> str:
        value = (cond_image or "").strip()
        if not value:
            self.get_logger().warning("cond_image is empty; text2pose service may reject requests")
            return value

        p = Path(value).expanduser()
        if not p.is_file():
            return value

        mime, _ = mimetypes.guess_type(str(p))
        if not mime:
            mime = "application/octet-stream"
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"

    @staticmethod
    def _deg_to_int16(angle_deg: float) -> int:
        try:
            angle = float(angle_deg)
        except Exception:
            angle = 0.0
        if not math.isfinite(angle):
            angle = 0.0
        value = int(round(angle * 100.0))
        return max(min(value, 32767), -32768)

    @staticmethod
    def _ratio_to_servo(servo_id: int, ratio: float) -> int:
        ratio = max(0.0, min(1.0, float(ratio)))
        min_v = control_list[servo_id]["min"]
        max_v = control_list[servo_id]["max"]
        raw = min_v + ratio * (max_v - min_v)
        return int(max(min_v, min(max_v, round(raw))))

    @staticmethod
    def _safe_float(value, default: float) -> float:
        try:
            parsed = float(value)
        except Exception:
            return float(default)
        if not math.isfinite(parsed):
            return float(default)
        return parsed

    @staticmethod
    def _float_or_nan(value) -> float:
        try:
            parsed = float(value)
        except Exception:
            return float("nan")
        return parsed

    def on_sound_yaw_override(self, msg: Float32) -> None:
        yaw_deg = self._safe_float(msg.data, float("nan"))
        if not math.isfinite(yaw_deg):
            return
        self.sound_yaw_override_deg = yaw_deg

    def _resolve_outgoing_yaw_deg(self, yaw_deg: float) -> float:
        if not self.use_sound_yaw_override:
            return float(yaw_deg)
        if self.sound_yaw_override_deg is None:
            return float(yaw_deg)
        return float(self.sound_yaw_override_deg)

    def _publish_neck(self, pitch_deg: float, roll_deg: float, yaw_deg: float):
        yaw_deg = self._resolve_outgoing_yaw_deg(yaw_deg)
        msg = NeckControlCommand()
        msg.time = self.time_index % 256
        msg.action = 0
        msg.neck_pitch = self._deg_to_int16(pitch_deg)
        msg.neck_roll = self._deg_to_int16(roll_deg)
        msg.neck_yaw = self._deg_to_int16(yaw_deg)
        msg.x = 0
        msg.y = 0
        msg.z = 0
        self.neck_pub.publish(msg)
        self.time_index += 1

    def _publish_face(self, positions):
        msg = ServoArrayCommand()
        msg.positions = positions
        self.face_pub.publish(msg)

    def _setup_output_stream(self):
        """
        尽量对齐 audio_player_node._setup_audio_device 的行为：
        - output_device=-1 时自动挑设备
        - 失败后回退默认设备
        - 再失败回退单声道
        """
        if self.output_device == -1:
            device = self.find_best_output_device()
        else:
            device = int(self.output_device)

        try:
            stream = sd.OutputStream(
                device=device,
                samplerate=self.output_sample_rate,
                channels=self.output_channels,
                dtype="int16",
                blocksize=self.audio_blocksize,
                latency="low",
                callback=self._play_audio_callback,
            )
            stream.start()
            self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
            self._log_audio_device_info(device, "requested")
            self.get_logger().info(
                f"Output stream open: device={device}, "
                f"name={self.device_name}, "
                f"{self.output_sample_rate} Hz, {self.output_channels} ch, "
                f"blocksize={self.audio_blocksize}, warmup_units={self.audio_warmup_units}"
            )
            return stream
        except Exception as e:  # noqa: BLE001
            self.get_logger().warn(f"Failed to use device {device}: {e}")

            try:
                self.get_logger().info("Trying to use default device")
                stream = sd.OutputStream(
                    device=None,
                    samplerate=self.output_sample_rate,
                    channels=self.output_channels,
                    dtype="int16",
                    blocksize=self.audio_blocksize,
                    latency="low",
                    callback=self._play_audio_callback,
                )
                stream.start()
                self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
                self._log_audio_device_info(None, "default")
                self.get_logger().info(
                    f"Output stream open: default device, "
                    f"name={self.device_name}, "
                    f"{self.output_sample_rate} Hz, {self.output_channels} ch, "
                    f"blocksize={self.audio_blocksize}, warmup_units={self.audio_warmup_units}"
                )
                return stream
            except Exception as e2:  # noqa: BLE001
                self.get_logger().warn(f"Failed to use default device: {e2}")

                try:
                    self.get_logger().info("Trying to use mono output")
                    self.output_channels = 1
                    stream = sd.OutputStream(
                        device=None,
                        samplerate=self.output_sample_rate,
                        channels=self.output_channels,
                        dtype="int16",
                        blocksize=self.audio_blocksize,
                        latency="low",
                        callback=self._play_audio_callback,
                    )
                    stream.start()
                    self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
                    self._log_audio_device_info(None, "default_mono")
                    self.get_logger().info(
                        f"Output stream open: default device, "
                        f"name={self.device_name}, "
                        f"{self.output_sample_rate} Hz, {self.output_channels} ch (mono), "
                        f"blocksize={self.audio_blocksize}, warmup_units={self.audio_warmup_units}"
                    )
                    return stream
                except Exception as e3:  # noqa: BLE001
                    self.get_logger().error(f"All audio device attempts failed: {e3}")
                    raise RuntimeError("Cannot initialize audio output device")

    def find_best_output_device(self):
        """
        参考 audio_player_node 的自动设备策略，优先关键词设备。
        """
        try:
            devices = sd.query_devices()
            best_device = None
            best_score = 0

            for i, dev in enumerate(devices):
                if int(dev.get("max_output_channels", 0)) > 0:
                    score = 0
                    name = str(dev.get("name", "")).lower()
                    if "dov" in name:
                        score += 10
                    if score > best_score:
                        best_score = score
                        best_device = i

            return best_device if best_device is not None else None
        except Exception as e:  # noqa: BLE001
            self.get_logger().warn(f"find_best_output_device failed: {e}")
            return None

    def _log_audio_device_info(self, device, tag: str):
        try:
            info = sd.query_devices(device=device, kind="output")
            idx = None
            try:
                idx = sd.default.device[1] if device is None else device
            except Exception:
                idx = device
            self.get_logger().info(
                f"Audio output device ({tag}): index={idx}, "
                f"name={info.get('name')}, max_output_channels={info.get('max_output_channels')}, "
                f"default_samplerate={info.get('default_samplerate')}"
            )
            self.device_name = str(info.get("name", "unknown"))
            self._publish_output_device_info(info, idx, tag)
        except Exception as e:  # noqa: BLE001
            self.get_logger().warn(f"query output device info failed: {e}")

    def _play_audio_callback(self, outdata, frames, _time_info, status):
        if status:
            pass
        try:
            outdata[:] = 0
            if not self.audio_started:
                return

            need = frames
            pos = 0
            with self.audio_lock:
                if self.audio_tail.shape[0] > 0 and need > 0:
                    take = min(need, self.audio_tail.shape[0])
                    outdata[pos: pos + take, :] = self.audio_tail[:take]
                    self.audio_tail = self.audio_tail[take:]
                    pos += take
                    need -= take

                while need > 0:
                    if not self.audio_frame_queue or not self.pose_frame_queue:
                        break
                    blk = self.audio_frame_queue.popleft()
                    pose_row = self.pose_frame_queue.popleft()
                    self._publish_pose_row(pose_row)
                    self.last_pose_ts = time.monotonic()

                    take = min(need, blk.shape[0])
                    outdata[pos: pos + take, :] = blk[:take]
                    pos += take
                    need -= take

                    if take < blk.shape[0]:
                        self.audio_tail = blk[take:]
                        break

                if self.current_request_active and self.audio_tail.shape[0] == 0:
                    now = time.monotonic()
                    if now - self.last_underrun_log_ts >= 0.5:
                        self.last_underrun_log_ts = now
                        self.get_logger().info(
                            "playback underrun: "
                            f"audio_queue={len(self.audio_frame_queue)}, "
                            f"pose_queue={len(self.pose_frame_queue)}"
                        )
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"audio callback error: {e}")
            outdata[:] = 0

    def _configure_source_audio(self, src_sr: int):
        src_sr = int(src_sr)
        if src_sr <= 0:
            src_sr = 16000
        self.src_sample_rate = src_sr

    def _convert_audio_frame(self, pcm_src: np.ndarray) -> np.ndarray:
        pcm = pcm_src
        if self.src_sample_rate != self.output_sample_rate:
            g = np.gcd(self.src_sample_rate, self.output_sample_rate)
            up = self.output_sample_rate // g
            down = self.src_sample_rate // g
            pcm_f = resample_poly(pcm.astype(np.float32), up, down)
            pcm = np.clip(pcm_f, -32768, 32767).astype(np.int16)

        if self.output_channels == 1:
            blk = pcm.reshape(-1, 1)
        else:
            blk = np.repeat(pcm.reshape(-1, 1), self.output_channels, axis=1)
        return blk

    def _try_start_playback(self):
        with self.audio_lock:
            a_len = len(self.audio_frame_queue)
            p_len = len(self.pose_frame_queue)
            if self.first_pair_ts == 0.0 and a_len > 0 and p_len > 0:
                self.first_pair_ts = time.time()
                if self.req_start_ts > 0:
                    self.get_logger().info(
                        f"[timing] request_to_first_pair_ms="
                        f"{(self.first_pair_ts - self.req_start_ts) * 1000.0:.1f}"
                    )

            if not self.playback_primed:
                if a_len >= self.audio_warmup_units and p_len >= self.audio_warmup_units:
                    self.audio_started = True
                    self.playback_primed = True
                    self.first_play_ts = self.first_play_ts or time.time()
                    request_to_play_start_ms = None
                    if self.req_start_ts > 0:
                        request_to_play_start_ms = (
                            self.first_play_ts - self.req_start_ts
                        ) * 1000.0
                    self.get_logger().info(
                        f"playback start: audio_queue={a_len}, pose_queue={p_len}, "
                        f"warmup_units={self.audio_warmup_units} (~{self.warmup_ms}ms)"
                    )
                    if self.req_start_ts > 0:
                        self.get_logger().info(
                            f"[timing] request_to_play_start_ms="
                            f"{request_to_play_start_ms:.1f}"
                        )
                    self._publish_monitor_event(
                        "playback_started",
                        str(self.current_request_id or ""),
                        request_to_play_start_ms=request_to_play_start_ms,
                        request_to_first_audio_evt_ms=(
                            (self.first_audio_evt_ts - self.req_start_ts) * 1000.0
                            if self.first_audio_evt_ts > 0.0 and self.req_start_ts > 0.0
                            else None
                        ),
                        request_to_first_pose_evt_ms=(
                            (self.first_pose_evt_ts - self.req_start_ts) * 1000.0
                            if self.first_pose_evt_ts > 0.0 and self.req_start_ts > 0.0
                            else None
                        ),
                    )
            else:
                if a_len > 0 and p_len > 0:
                    self.audio_started = True

    def _ingest_frame_pose(self, evt: dict):
        pcm_b64 = evt.get("audio_pcm16_base64") or evt.get("pcm16_base64")
        if not pcm_b64:
            raise ValueError("frame_pose missing audio_pcm16_base64")

        pcm_bytes = base64.b64decode(pcm_b64)
        if not pcm_bytes:
            return
        src_sr = int(evt.get("sample_rate", evt.get("audio_sample_rate", 16000)))
        if int(src_sr) != self.src_sample_rate:
            self.get_logger().info(
                f"source sample rate update: {self.src_sample_rate} -> {int(src_sr)}"
            )
            self._configure_source_audio(int(src_sr))

        if self.first_audio_evt_ts == 0.0:
            self.first_audio_evt_ts = time.time()
            if self.req_start_ts > 0:
                self.get_logger().info(
                    f"[timing] request_to_first_audio_evt_ms="
                    f"{(self.first_audio_evt_ts - self.req_start_ts) * 1000.0:.1f}"
                )

        if self.first_pose_evt_ts == 0.0:
            self.first_pose_evt_ts = time.time()
            if self.req_start_ts > 0:
                self.get_logger().info(
                    f"[timing] request_to_first_pose_evt_ms="
                    f"{(self.first_pose_evt_ts - self.req_start_ts) * 1000.0:.1f}"
                )

        src_frame = np.frombuffer(pcm_bytes, dtype="<i2")
        blk = self._convert_audio_frame(src_frame)
        raw_pitch = self._float_or_nan(evt.get("pitch", 0.0))
        raw_roll = self._float_or_nan(evt.get("roll", 0.0))
        raw_yaw = self._float_or_nan(evt.get("yaw", 0.0))
        raw_eye = self._float_or_nan(evt.get("eye_open_norm", 1.0))
        raw_mouth = self._float_or_nan(evt.get("mouth_open_norm", 0.0))
        pose_row = {
            "pitch": self._safe_float(raw_pitch, 0.0),
            "roll": self._safe_float(raw_roll, 0.0),
            "yaw": self._safe_float(raw_yaw, 0.0),
            "eye_open_norm": self._safe_float(raw_eye, 1.0),
            "mouth_open_norm": self._safe_float(raw_mouth, 0.0),
        }
        with self.audio_lock:
            self.audio_frame_queue.append(blk)
            self.pose_frame_queue.append(pose_row)

        self._seen_frame_events += 1
        self._try_start_playback()
        if self.debug_pose_log:
            has_non_finite = not all(
                math.isfinite(v) for v in (raw_pitch, raw_roll, raw_yaw, raw_eye, raw_mouth)
            )
            should_log = (
                has_non_finite
                or self._seen_frame_events <= 10
                or (self._seen_frame_events % self.debug_pose_log_every_n) == 0
            )
            if should_log:
                self.get_logger().info(
                    "pose recv: "
                    f"frame={self._seen_frame_events}, "
                    f"raw(p,r,y,e,m)=({raw_pitch:.3f},{raw_roll:.3f},{raw_yaw:.3f},{raw_eye:.3f},{raw_mouth:.3f}), "
                    f"safe(p,r,y,e,m)=({pose_row['pitch']:.3f},{pose_row['roll']:.3f},{pose_row['yaw']:.3f},"
                    f"{pose_row['eye_open_norm']:.3f},{pose_row['mouth_open_norm']:.3f}), "
                    f"non_finite={has_non_finite}"
                )
        if self._seen_frame_events <= 3:
            self.get_logger().info(
                "frame_pose received: "
                f"src_sr={self.src_sample_rate}, bytes={len(pcm_bytes)}, "
                f"audio_queue={len(self.audio_frame_queue)}, pose_queue={len(self.pose_frame_queue)}"
            )

    def _publish_pose_row(self, row: Optional[dict]):
        if not row:
            return
        pitch = -float(row.get("pitch", 0.0))
        roll = float(row.get("roll", 0.0))
        yaw = -float(row.get("yaw", 0.0))
        eye = max(0.0, min(1.0, float(row.get("eye_open_norm", 1.0))))
        mouth = max(0.0, min(1.0, float(row.get("mouth_open_norm", 0.0))))

        servo = list(self.face_init)
        servo[8 - 1] = self._ratio_to_servo(8, 1.0 - eye)
        servo[9 - 1] = self._ratio_to_servo(9, eye)
        servo[34 - 1] = self._ratio_to_servo(34, mouth)

        self.face_current = servo
        self._publish_neck(pitch, roll, yaw)
        self._publish_face(servo)

    def _clear_audio_pose_buffers(self):
        with self.audio_lock:
            self.audio_frame_queue.clear()
            self.pose_frame_queue.clear()
            self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
            self.audio_started = False
            self.playback_primed = False
            self.last_underrun_log_ts = 0.0
        self.last_pose_ts = 0.0
        self.current_request_active = False
        self.req_start_ts = 0.0
        self.first_audio_evt_ts = 0.0
        self.first_pose_evt_ts = 0.0
        self.first_pair_ts = 0.0
        self.first_play_ts = 0.0

    def _feedback(self, status: str, message: str):
        msg = String()
        msg.data = json.dumps(
            {"node": "text2pose_stream_player", "status": status, "message": message},
            ensure_ascii=False,
        )
        self.feedback_pub.publish(msg)
        if status != "played":
            self.get_logger().info(msg.data)

    def _publish_monitor_event(self, event_type: str, request_id: str, **payload):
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

    def _publish_output_device_info(self, info: dict, idx, tag: str) -> None:
        self.output_device_info = dict(info)
        self.output_device_index = idx
        self.output_device_selection_tag = str(tag)
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(
                        "audio_output_device",
                        "system",
                        name=str(info.get("name", "unknown")),
                        device_index=idx,
                        sample_rate=int(self.output_sample_rate),
                        channels=int(self.output_channels),
                        default_samplerate=float(info.get("default_samplerate", 0.0)),
                        max_output_channels=int(info.get("max_output_channels", 0)),
                        selection_tag=str(tag),
                    ),
                    ensure_ascii=False,
                )
            )
        )

    def _republish_output_device_info(self) -> None:
        if not self.output_device_info:
            return
        self._publish_output_device_info(
            self.output_device_info,
            self.output_device_index,
            self.output_device_selection_tag,
        )

    def _set_interrupt_grace_window(self):
        if self.interrupt_grace_s <= 0.0:
            return
        deadline = time.monotonic() + self.interrupt_grace_s
        with self.interrupt_lock:
            self.interrupt_grace_deadline = max(self.interrupt_grace_deadline, deadline)

    def _wait_interrupt_grace(self, request_id: str) -> bool:
        while True:
            if request_id != self.current_request_id:
                return False
            if self.stop_event.is_set():
                return False
            with self.interrupt_lock:
                remain = self.interrupt_grace_deadline - time.monotonic()
            if remain <= 0.0:
                return True
            time.sleep(min(0.05, remain))

    def _has_active_stream_or_buffer(self) -> bool:
        if self.current_request_active:
            return True
        with self.active_response_lock:
            if self.active_response is not None:
                return True
        with self.audio_lock:
            if self.audio_started or self.audio_tail.shape[0] > 0:
                return True
            if self.audio_frame_queue or self.pose_frame_queue:
                return True
        return False

    def _interrupt_current_stream(self, clear_queue: bool = True) -> bool:
        had_active = self._has_active_stream_or_buffer()
        self.stop_event.set()
        self._close_active_response()
        if clear_queue:
            with self.queue_lock:
                self.text_queue.clear()
        self._clear_audio_pose_buffers()
        return had_active

    def on_interrupt(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return

        if data.get("status") != "interrupt":
            return

        had_active = self._interrupt_current_stream(clear_queue=True)
        if had_active:
            self._set_interrupt_grace_window()
        self._feedback(
            "cleared",
            f"interrupted: cleared queue/audio/pose without reset, interrupt_grace_s={self.interrupt_grace_s}",
        )

    def on_text(self, msg: String):
        request_id = ""
        text = ""
        req_opts = {}
        data = None
        try:
            data = json.loads(msg.data)
        except Exception:
            text = msg.data.strip()

        if isinstance(data, dict):
            request_id = str(data.get("requestid", "")).strip()
            text = str(data.get("text", "")).strip()
            spk_override = str(data.get("spk_id", "")).strip()
            if spk_override:
                req_opts["spk_id"] = spk_override
            stride_value = data.get("facexformer_stride")
            if stride_value is not None:
                try:
                    req_opts["facexformer_stride"] = max(1, int(stride_value))
                except Exception:
                    self.get_logger().warn(
                        f"invalid facexformer_stride={stride_value}, fallback to node parameter"
                    )

        if not text:
            return
        if not request_id:
            request_id = str(hash(text))

        if request_id != self.current_request_id:
            # 新请求，立即打断当前内容
            had_active = self._interrupt_current_stream(clear_queue=True)
            with self.queue_lock:
                self.current_request_id = request_id
            if had_active:
                self._set_interrupt_grace_window()
            self._feedback(
                "new_request",
                f"switch to request: {request_id}, interrupt_grace_s={self.interrupt_grace_s}",
            )
        elif self.stop_event.is_set():
            # 被打断后允许同 request_id 重新入队，真正恢复在 worker 中处理
            self._feedback("resume", f"resume request: {request_id}")

        with self.queue_lock:
            self.text_queue.append((request_id, text, req_opts))

        with self.worker_lock:
            if self.worker_thread is None or not self.worker_thread.is_alive():
                self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
                self.worker_thread.start()

    def _worker_loop(self):
        # stop_event 用于中断当前流，不应直接让 worker 线程整体退出，
        # 否则新 request 可能入队后无人消费。
        while True:
            with self.queue_lock:
                if not self.text_queue:
                    break
                req_id, text, req_opts = self.text_queue.popleft()
            if req_id != self.current_request_id:
                continue
            self.stop_event.clear()
            if not self._wait_interrupt_grace(req_id):
                continue
            self._run_text2pose_stream(text, req_id, req_opts)
        self._feedback("idle", "worker idle")

    def _run_text2pose_stream(self, text: str, request_id: str, req_opts: dict):
        self._seen_frame_events = 0
        self._configure_source_audio(16000)
        self.current_request_active = True
        self.req_start_ts = time.time()
        self.first_audio_evt_ts = 0.0
        self.first_pose_evt_ts = 0.0
        self.first_pair_ts = 0.0
        self.first_play_ts = 0.0
        req_spk_id = str(req_opts.get("spk_id", self.default_spk_id)).strip()
        req_stride = max(1, int(req_opts.get("facexformer_stride", self.facexformer_stride)))
        payload = {
            "text": text,
            "cond_image": self.cond_image,
            "cached_audio_duration": self.cached_audio_duration,
            "freeze_head_pose": self.freeze_head_pose,
            "return_image": self.return_image,
            "facexformer_stride": req_stride,
            "facexformer_enable_landmark": not self.facexformer_disable_landmark,
            "save_video": False,
        }
        if req_spk_id:
            payload["spk_id"] = req_spk_id
        if self.tts_stream_url:
            payload["tts_stream_url"] = self.tts_stream_url
        if self.output_dir:
            payload["output_dir"] = self.output_dir
        url = f"{self.service_url.rstrip('/')}/v1/text2pose/stream"
        self._feedback(
            "request",
            f"{request_id}: {text[:32]}, spk_id={req_spk_id or '<empty>'}, stride={req_stride}",
        )

        try:
            with requests.post(
                url,
                json=payload,
                stream=True,
                timeout=(self.req_timeout_connect_s, self.req_timeout_read_s),
            ) as resp:
                with self.active_response_lock:
                    self.active_response = resp
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if self.stop_event.is_set() or request_id != self.current_request_id:
                        return
                    if not raw:
                        continue
                    evt = json.loads(raw)
                    etype = evt.get("type")

                    if etype == "frame_pose":
                        self._ingest_frame_pose(evt)
                        continue

                    if etype == "error":
                        raise RuntimeError(evt.get("message", "text2pose stream error"))

                    if etype == "done":
                        self._feedback("done", f"{request_id} segment done")
                        return
        except Exception as e:  # noqa: BLE001
            # 打断/切请求时主动 close 流连接，底层可能抛出 AttributeError(NoneType.read) 等异常。
            # 这类属于预期行为，不应上报为 error。
            interrupted = self.stop_event.is_set() or request_id != self.current_request_id
            known_close_race = (
                isinstance(e, AttributeError)
                and "'NoneType' object has no attribute 'read'" in str(e)
            )
            if interrupted or known_close_race:
                self._feedback("cancelled", f"{request_id} stream interrupted")
            else:
                self._feedback("error", f"{type(e).__name__}: {e}")
        finally:
            self.current_request_active = False
            with self.active_response_lock:
                self.active_response = None

    def _close_active_response(self):
        with self.active_response_lock:
            resp = self.active_response
            self.active_response = None
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    def destroy_node(self):
        self.stop_event.set()
        self._close_active_response()
        with self.worker_lock:
            if self.worker_thread and self.worker_thread.is_alive():
                self.worker_thread.join(timeout=1.0)
        try:
            if hasattr(self, "stream"):
                self.stream.stop()
                self.stream.close()
        finally:
            super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = Text2PoseStreamPlayerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
