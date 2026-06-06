import base64
import json
import math
import os
import random
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import requests
import rclpy
from ament_index_python.packages import get_package_share_directory
from std_msgs.msg import String

from robot_avatar_player_node.control_specs import control_list
from robot_avatar_player_node.text2pose_stream_player_node import (
    Text2PoseStreamPlayerNode as LegacyText2PoseStreamPlayerNode,
)


class MergedStreamPoseFromTextAvatarPlayerNode(LegacyText2PoseStreamPlayerNode):
    DUALTALK_POSE_SERVO_IDS = [22, 24, 33, 12, 15, 11, 13, 14]
    DUALTALK_CONTROL_SERVO_IDS = [servo_id + 1 for servo_id in DUALTALK_POSE_SERVO_IDS]
    DUALTALK_FIXED_INIT_POSE_SERVO_IDS = {22, 24}

    def __init__(self):
        self.current_neck_pose = {"pitch": 0.0, "roll": 0.0, "yaw": 0.0}
        self.enable_head_pose_limit = False
        self.head_pose_limit_yaw_deg = 10.0
        self.head_pose_limit_pitch_deg = 10.0
        self.head_pose_limit_roll_deg = 3.0
        super().__init__()

        if not self.has_parameter("tts_server"):
            self.declare_parameter("tts_server", "http://172.17.0.2:7666/tts_stream")
        if not self.has_parameter("speed"):
            self.declare_parameter("speed", 0.9)
        if not self.has_parameter("target_sr"):
            self.declare_parameter("target_sr", 16000)
        if not self.has_parameter("frame_num"):
            self.declare_parameter("frame_num", 33)
        if not self.has_parameter("startup_min_frames"):
            self.declare_parameter("startup_min_frames", 33)
        if not self.has_parameter("startup_sample_steps"):
            self.declare_parameter("startup_sample_steps", 2)
        if not self.has_parameter("sample_steps"):
            self.declare_parameter("sample_steps", 4)
        if not self.has_parameter("color_correction_strength"):
            self.declare_parameter("color_correction_strength", 0.0)
        if not self.has_parameter("include_image"):
            self.declare_parameter("include_image", False)
        if not self.has_parameter("visualize"):
            self.declare_parameter("visualize", False)
        if not self.has_parameter("return_to_init_duration_s"):
            self.declare_parameter("return_to_init_duration_s", 1.0)
        if not self.has_parameter("roll_yaw_scale"):
            self.declare_parameter("roll_yaw_scale", 2.0)
        if not self.has_parameter("enable_head_pose_limit"):
            self.declare_parameter("enable_head_pose_limit", False)
        if not self.has_parameter("head_pose_limit_yaw_deg"):
            self.declare_parameter("head_pose_limit_yaw_deg", 10.0)
        if not self.has_parameter("head_pose_limit_pitch_deg"):
            self.declare_parameter("head_pose_limit_pitch_deg", 10.0)
        if not self.has_parameter("head_pose_limit_roll_deg"):
            self.declare_parameter("head_pose_limit_roll_deg", 3.0)
        if not self.has_parameter("enable_listening_motion"):
            self.declare_parameter("enable_listening_motion", True)
        if not self.has_parameter("listening_fps"):
            self.declare_parameter("listening_fps", 25.0)
        if not self.has_parameter("listening_base_pitch_deg"):
            self.declare_parameter("listening_base_pitch_deg", 3.0)
        if not self.has_parameter("listening_base_yaw_deg"):
            self.declare_parameter("listening_base_yaw_deg", 6.0)
        if not self.has_parameter("listening_base_roll_follow_ratio"):
            self.declare_parameter("listening_base_roll_follow_ratio", 0.4)
        if not self.has_parameter("listening_yaw_range_deg"):
            self.declare_parameter("listening_yaw_range_deg", 10.0)
        if not self.has_parameter("listening_roll_range_deg"):
            self.declare_parameter("listening_roll_range_deg", 4.0)
        if not self.has_parameter("listening_pitch_range_deg"):
            self.declare_parameter("listening_pitch_range_deg", 1.5)
        if not self.has_parameter("listening_micro_nod_pitch_deg"):
            self.declare_parameter("listening_micro_nod_pitch_deg", 3.5)
        if not self.has_parameter("listening_lid_base"):
            self.declare_parameter("listening_lid_base", 0.12)
        if not self.has_parameter("listening_lid_jitter"):
            self.declare_parameter("listening_lid_jitter", 0.05)
        if not self.has_parameter("listening_eye_yaw_follow"):
            self.declare_parameter("listening_eye_yaw_follow", 0.07)
        if not self.has_parameter("listening_eye_pitch_follow"):
            self.declare_parameter("listening_eye_pitch_follow", 0.05)
        if not self.has_parameter("transition_to_listening_duration_s"):
            self.declare_parameter("transition_to_listening_duration_s", 0.8)
        if not self.has_parameter("default_image_path"):
            default_image = Path(__file__).resolve().parent / "utils" / "girl.jpg"
            self.declare_parameter("default_image_path", str(default_image))
        if not self.has_parameter("image_window_name"):
            self.declare_parameter("image_window_name", "Digital Human")
        if not self.has_parameter("image_window_enabled"):
            self.declare_parameter("image_window_enabled", True)
        if not self.has_parameter("image_window_maximize"):
            self.declare_parameter("image_window_maximize", True)
        if not self.has_parameter("image_window_scale"):
            self.declare_parameter("image_window_scale", 0.92)
        if not self.has_parameter("image_window_require_display_env"):
            self.declare_parameter("image_window_require_display_env", True)
        if not self.has_parameter("dualtalk_keep_22_24_init"):
            self.declare_parameter("dualtalk_keep_22_24_init", False)

        self.tts_server = str(self.get_parameter("tts_server").value).strip()
        self.speed = float(self.get_parameter("speed").value)
        self.target_sr = max(1, int(self.get_parameter("target_sr").value))
        self.frame_num = max(1, int(self.get_parameter("frame_num").value))
        self.startup_min_frames = max(1, int(self.get_parameter("startup_min_frames").value))
        self.startup_sample_steps = max(1, int(self.get_parameter("startup_sample_steps").value))
        self.sample_steps = max(1, int(self.get_parameter("sample_steps").value))
        self.color_correction_strength = float(
            self.get_parameter("color_correction_strength").value
        )
        self.include_image = True
        self.visualize = bool(self.get_parameter("visualize").value)
        self.return_to_init_duration_s = max(
            0.0, float(self.get_parameter("return_to_init_duration_s").value)
        )
        self.roll_yaw_scale = float(self.get_parameter("roll_yaw_scale").value)
        self.enable_head_pose_limit = bool(self.get_parameter("enable_head_pose_limit").value)
        self.head_pose_limit_yaw_deg = max(
            0.0, float(self.get_parameter("head_pose_limit_yaw_deg").value)
        )
        self.head_pose_limit_pitch_deg = max(
            0.0, float(self.get_parameter("head_pose_limit_pitch_deg").value)
        )
        self.head_pose_limit_roll_deg = max(
            0.0, float(self.get_parameter("head_pose_limit_roll_deg").value)
        )
        self.enable_listening_motion = bool(self.get_parameter("enable_listening_motion").value)
        self.listening_fps = max(1.0, float(self.get_parameter("listening_fps").value))
        self.listening_dt = 1.0 / self.listening_fps
        self.listening_base_pitch_deg = float(
            self.get_parameter("listening_base_pitch_deg").value
        )
        self.listening_base_yaw_deg = float(self.get_parameter("listening_base_yaw_deg").value)
        self.listening_base_roll_follow_ratio = float(
            self.get_parameter("listening_base_roll_follow_ratio").value
        )
        self.listening_yaw_range_deg = max(
            0.0, float(self.get_parameter("listening_yaw_range_deg").value)
        )
        self.listening_roll_range_deg = max(
            0.0, float(self.get_parameter("listening_roll_range_deg").value)
        )
        self.listening_pitch_range_deg = max(
            0.0, float(self.get_parameter("listening_pitch_range_deg").value)
        )
        self.listening_micro_nod_pitch_deg = max(
            0.0, float(self.get_parameter("listening_micro_nod_pitch_deg").value)
        )
        self.listening_lid_base = self._clamp_unit_interval(
            float(self.get_parameter("listening_lid_base").value), 0.5
        )
        self.listening_lid_jitter = self._clamp_unit_interval(
            float(self.get_parameter("listening_lid_jitter").value), 0.25
        )
        self.listening_eye_yaw_follow = self._clamp_unit_interval(
            float(self.get_parameter("listening_eye_yaw_follow").value), 0.3
        )
        self.listening_eye_pitch_follow = self._clamp_unit_interval(
            float(self.get_parameter("listening_eye_pitch_follow").value), 0.3
        )
        self.transition_to_listening_duration_s = max(
            0.0, float(self.get_parameter("transition_to_listening_duration_s").value)
        )
        if math.isclose(float(self.cached_audio_duration), 4.0, rel_tol=0.0, abs_tol=1e-6):
            self.cached_audio_duration = 1.32
        self.default_image_path = str(self.get_parameter("default_image_path").value).strip()
        self.default_image_path = self._resolve_asset_path(
            self.default_image_path, package_name="robot_avatar_player_node"
        )
        self.image_window_name = str(self.get_parameter("image_window_name").value).strip()
        self.image_window_enabled = bool(self.get_parameter("image_window_enabled").value)
        self.image_window_maximize = bool(self.get_parameter("image_window_maximize").value)
        self.image_window_scale = self._clamp(
            float(self.get_parameter("image_window_scale").value), 0.1, 1.0
        )
        self.image_window_require_display_env = bool(
            self.get_parameter("image_window_require_display_env").value
        )
        self.dualtalk_keep_22_24_init = bool(
            self.get_parameter("dualtalk_keep_22_24_init").value
        )

        configured_service_url = str(self.get_parameter("service_url").value).strip()
        if not configured_service_url or configured_service_url == "http://127.0.0.1:8010":
            configured_service_url = "http://127.0.0.1:18080/v1/stream_pose_from_text"
        self.service_url = self._resolve_stream_pose_url(configured_service_url)
        self.request_state_lock = threading.Lock()
        self.current_request_token = 0
        self.shutdown_event = threading.Event()
        self.active_streams_lock = threading.Lock()
        self.active_streams = {}
        self.listening_random = random.Random()
        self.listening_timer = None
        self.listening_active = False
        self.listening_request_token = 0
        self.listening_elapsed_s = 0.0
        self.listening_current_pose = {"pitch": 0.0, "roll": 0.0, "yaw": 0.0}
        self.listening_segment_start_pose = dict(self.listening_current_pose)
        self.listening_segment_target_pose = dict(self.listening_current_pose)
        self.listening_segment_elapsed_s = 0.0
        self.listening_segment_duration_s = 0.8
        self.listening_active_blinks = []
        self.listening_next_blink_in_s = 0.0
        self.listening_lock = threading.Lock()
        self.image_frame_queue = deque()
        self.display_lock = threading.Lock()
        self.display_shutdown_event = threading.Event()
        self.display_interval_s = 1.0 / 25.0
        self.image_window_available = self._check_image_window_available()
        self.image_window_initialized = False
        self.default_display_frame = self._load_default_display_frame(self.default_image_path)
        self.current_display_frame = self.default_display_frame
        self.display_thread = None
        if self.image_window_available:
            self.display_thread = threading.Thread(target=self._display_loop, daemon=True)
            self.display_thread.start()

        self.get_logger().info(
            "merged_stream_pose_from_text_avatar override active: "
            f"service={self.service_url}, "
            f"tts_server={self.tts_server or '<empty>'}, "
            f"target_sr={self.target_sr}, sample_steps={self.sample_steps}, "
            f"cached_audio_duration={self.cached_audio_duration}, "
            f"roll_yaw_scale={self.roll_yaw_scale}, "
            f"enable_head_pose_limit={self.enable_head_pose_limit}, "
            "head_pose_limit_deg="
            f"(pitch={self.head_pose_limit_pitch_deg},"
            f" roll={self.head_pose_limit_roll_deg},"
            f" yaw={self.head_pose_limit_yaw_deg}), "
            f"dualtalk_keep_22_24_init={self.dualtalk_keep_22_24_init}, "
            f"enable_listening_motion={self.enable_listening_motion}, "
            f"transition_to_listening_duration_s={self.transition_to_listening_duration_s}"
        )

    def _publish_neck(self, pitch_deg: float, roll_deg: float, yaw_deg: float):
        pitch_deg, roll_deg, yaw_deg = self._apply_head_pose_limit(pitch_deg, roll_deg, yaw_deg)
        yaw_deg = self._resolve_outgoing_yaw_deg(yaw_deg)
        self.current_neck_pose = {
            "pitch": float(pitch_deg),
            "roll": float(roll_deg),
            "yaw": float(yaw_deg),
        }
        super()._publish_neck(pitch_deg, roll_deg, yaw_deg)

    def _apply_head_pose_limit(
        self, pitch_deg: float, roll_deg: float, yaw_deg: float
    ) -> tuple[float, float, float]:
        if not getattr(self, "enable_head_pose_limit", False):
            return float(pitch_deg), float(roll_deg), float(yaw_deg)
        pitch_limit = max(0.0, float(getattr(self, "head_pose_limit_pitch_deg", 10.0)))
        roll_limit = max(0.0, float(getattr(self, "head_pose_limit_roll_deg", 3.0)))
        yaw_limit = max(0.0, float(getattr(self, "head_pose_limit_yaw_deg", 10.0)))
        return (
            self._clamp(float(pitch_deg), -pitch_limit, pitch_limit),
            self._clamp(float(roll_deg), -roll_limit, roll_limit),
            self._clamp(float(yaw_deg), -yaw_limit, yaw_limit),
        )

    @staticmethod
    def _clamp(value: float, low: float, high: float) -> float:
        return max(low, min(high, value))

    def _resolve_asset_path(self, configured_path: str, package_name: str) -> str:
        path = (configured_path or "").strip()
        if not path:
            return path

        candidates = [Path(path)]
        module_dir = Path(__file__).resolve().parent
        candidates.append(module_dir / path)
        candidates.append(module_dir.parent / path)
        try:
            share_dir = Path(get_package_share_directory(package_name))
            candidates.append(share_dir / path)
        except Exception:
            pass

        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return path

    @staticmethod
    def _clamp_unit_interval(value: float, high: float) -> float:
        return max(0.0, min(high, value))

    def _check_image_window_available(self) -> bool:
        if not self.image_window_enabled:
            self.get_logger().info("image window disabled by parameter")
            return False

        if os.name != "nt" and self.image_window_require_display_env:
            display = os.environ.get("DISPLAY", "").strip()
            wayland_display = os.environ.get("WAYLAND_DISPLAY", "").strip()
            if not display and not wayland_display:
                self.get_logger().warn(
                    "image window disabled: no DISPLAY/WAYLAND_DISPLAY detected; "
                    "running in headless mode with audio and servo control still enabled"
                )
                return False

        return True

    def _resolve_stream_pose_url(self, value: str) -> str:
        url = (value or "").strip()
        if not url:
            return "http://127.0.0.1:18080/v1/stream_pose_from_text"
        if url.endswith("/v1/stream_pose_from_text"):
            return url
        return f"{url.rstrip('/')}/v1/stream_pose_from_text"

    def _feedback(self, status: str, message: str):
        msg = String()
        msg.data = json.dumps(
            {
                "node": "merged_stream_pose_from_text_avatar_player",
                "status": status,
                "message": message,
            },
            ensure_ascii=False,
        )
        self.feedback_pub.publish(msg)
        if status != "played":
            self.get_logger().info(msg.data)

    def _register_active_response(self, request_token: int, resp) -> None:
        with self.active_streams_lock:
            self.active_streams[request_token] = resp

    def _unregister_active_response(self, request_token: int) -> None:
        with self.active_streams_lock:
            self.active_streams.pop(request_token, None)

    def _close_all_active_responses(self) -> None:
        with self.active_streams_lock:
            responses = list(self.active_streams.values())
            self.active_streams.clear()
        for resp in responses:
            try:
                resp.close()
            except Exception:
                pass

    def _is_request_current(self, request_token: int) -> bool:
        with self.request_state_lock:
            return request_token == self.current_request_token

    @staticmethod
    def _clamp_servo_value(servo_id: int, value: float) -> int:
        min_v = int(control_list[servo_id]["min"])
        max_v = int(control_list[servo_id]["max"])
        return int(max(min_v, min(max_v, round(float(value)))))

    @staticmethod
    def _normalize_range(value: float, min_value: float, max_value: float) -> float:
        if value <= min_value:
            return 0.0
        if value >= max_value:
            return 1.0
        if max_value <= min_value:
            return 0.0
        return (value - min_value) / (max_value - min_value)

    def _extract_pose_values(self, evt: dict):
        pose = evt.get("pose")
        if isinstance(pose, dict):
            return (
                self._float_or_nan(
                    pose.get("pitch", pose.get("pitch_deg", evt.get("pitch", 0.0)))
                ),
                self._float_or_nan(
                    pose.get("roll", pose.get("roll_deg", evt.get("roll", 0.0)))
                ),
                self._float_or_nan(pose.get("yaw", pose.get("yaw_deg", evt.get("yaw", 0.0)))),
                self._float_or_nan(
                    pose.get(
                        "eye_open_norm",
                        pose.get(
                            "eye_open",
                            pose.get("eye", evt.get("eye_open_norm", evt.get("eye_open", 1.0))),
                        ),
                    )
                ),
                self._float_or_nan(
                    pose.get(
                        "mouth_open_norm",
                        pose.get(
                            "mouth_open",
                            pose.get(
                                "mouth",
                                evt.get("mouth_open_norm", evt.get("mouth_open", 0.0)),
                            ),
                        ),
                    )
                ),
            )
        if isinstance(pose, (list, tuple)):
            values = list(pose[:5])
            while len(values) < 5:
                values.append(None)
            return (
                self._float_or_nan(values[0] if values[0] is not None else evt.get("pitch", 0.0)),
                self._float_or_nan(values[1] if values[1] is not None else evt.get("roll", 0.0)),
                self._float_or_nan(values[2] if values[2] is not None else evt.get("yaw", 0.0)),
                self._float_or_nan(
                    values[3]
                    if values[3] is not None
                    else evt.get("eye_open_norm", evt.get("eye_open", 1.0))
                ),
                self._float_or_nan(
                    values[4]
                    if values[4] is not None
                    else evt.get("mouth_open_norm", evt.get("mouth_open", 0.0))
                ),
            )
        return (
            self._float_or_nan(evt.get("pitch", 0.0)),
            self._float_or_nan(evt.get("roll", 0.0)),
            self._float_or_nan(evt.get("yaw", 0.0)),
            self._float_or_nan(evt.get("eye_open_norm", evt.get("eye_open", 1.0))),
            self._float_or_nan(evt.get("mouth_open_norm", evt.get("mouth_open", 0.0))),
        )

    def _extract_dualtalk_pose_values(self, evt: dict) -> list[float]:
        dualtalk_pose = evt.get("dualtalk_pose")
        if not isinstance(dualtalk_pose, (list, tuple)):
            return [0.0] * 8

        values = list(dualtalk_pose[:8])
        while len(values) < 8:
            values.append(0.0)
        return [self._safe_float(v, 0.0) for v in values]

    def _servo_from_ratio(self, servo_id: int, ratio: float) -> int:
        ratio = self._clamp(self._safe_float(ratio, 0.0), 0.0, 1.0)
        min_v = int(control_list[servo_id]["min"])
        max_v = int(control_list[servo_id]["max"])
        value = min_v + ratio * (max_v - min_v)
        return int(max(min_v, min(max_v, round(value))))

    def _publish_pose_row(self, row):
        if not row:
            return

        pitch = -float(row.get("pitch", 0.0))
        roll = float(row.get("roll", 0.0)) * self.roll_yaw_scale
        yaw = -float(row.get("yaw", 0.0)) * self.roll_yaw_scale
        eye_open_raw = float(row.get("eye_open_norm", 1.0))
        eye_open = self._normalize_range(eye_open_raw, 0.1, 0.38)
        blink_ratio = 1.0 - eye_open
        dualtalk_pose = row.get("dualtalk_pose") or [0.0] * 8

        servo = list(self.face_init)

        left_upper_id = 10
        right_upper_id = 11
        left_eye_id = 28
        right_eye_id = 29

        left_upper_idx = left_upper_id - 1
        right_upper_idx = right_upper_id - 1
        left_eye_idx = left_eye_id - 1
        right_eye_idx = right_eye_id - 1

        left_upper_init = self.face_init[left_upper_idx]
        right_upper_init = self.face_init[right_upper_idx]
        left_eye_init = self.face_init[left_eye_idx]
        right_eye_init = self.face_init[right_eye_idx]

        left_upper_target = control_list[left_upper_id]["min"]
        right_upper_target = control_list[right_upper_id]["max"]
        left_eye_target = self._clamp_servo_value(left_eye_id, left_eye_init - 200)
        right_eye_target = self._clamp_servo_value(right_eye_id, right_eye_init + 200)

        servo[left_upper_idx] = self._clamp_servo_value(
            left_upper_id,
            left_upper_init + (left_upper_target - left_upper_init) * blink_ratio,
        )
        servo[right_upper_idx] = self._clamp_servo_value(
            right_upper_id,
            right_upper_init + (right_upper_target - right_upper_init) * blink_ratio,
        )
        servo[left_eye_idx] = self._clamp_servo_value(
            left_eye_id,
            left_eye_init + (left_eye_target - left_eye_init) * blink_ratio,
        )
        servo[right_eye_idx] = self._clamp_servo_value(
            right_eye_id,
            right_eye_init + (right_eye_target - right_eye_init) * blink_ratio,
        )
        for pose_servo_id, control_servo_id, ratio in zip(
            self.DUALTALK_POSE_SERVO_IDS,
            self.DUALTALK_CONTROL_SERVO_IDS,
            dualtalk_pose,
        ):
            if (
                self.dualtalk_keep_22_24_init
                and pose_servo_id in self.DUALTALK_FIXED_INIT_POSE_SERVO_IDS
            ):
                servo[control_servo_id - 1] = self.face_init[control_servo_id - 1]
                continue
            servo[control_servo_id - 1] = self._servo_from_ratio(control_servo_id, ratio)

        self.face_current = servo
        self._publish_neck(pitch, roll, yaw)
        self._publish_face(servo)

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
                    outdata[pos : pos + take, :] = self.audio_tail[:take]
                    self.audio_tail = self.audio_tail[take:]
                    pos += take
                    need -= take

                while need > 0:
                    if not self.audio_frame_queue or not self.pose_frame_queue:
                        break
                    blk = self.audio_frame_queue.popleft()
                    pose_row = self.pose_frame_queue.popleft()
                    frame_bgr = self.image_frame_queue.popleft() if self.image_frame_queue else None
                    self._publish_pose_row(pose_row)
                    self._set_current_display_frame(frame_bgr)
                    self.last_pose_ts = time.monotonic()

                    take = min(need, blk.shape[0])
                    outdata[pos : pos + take, :] = blk[:take]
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
                            f"pose_queue={len(self.pose_frame_queue)}, "
                            f"image_queue={len(self.image_frame_queue)}"
                        )
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"audio callback error: {e}")
            outdata[:] = 0

    def _load_default_display_frame(self, image_path: str):
        frame = None
        if image_path:
            try:
                frame = cv2.imread(image_path, cv2.IMREAD_COLOR)
            except Exception as exc:  # noqa: BLE001
                self.get_logger().warn(f"failed to load default image {image_path}: {exc}")
        if frame is None:
            self.get_logger().warn(
                f"default image unavailable, fallback to blank frame: {image_path or '<empty>'}"
            )
            frame = np.zeros((512, 512, 3), dtype=np.uint8)
        return frame

    def _decode_frame_image(self, evt: dict):
        image_b64 = evt.get("image_base64")
        if not image_b64:
            return None
        image_bytes = base64.b64decode(image_b64)
        if not image_bytes:
            return None
        image_array = np.frombuffer(image_bytes, dtype=np.uint8)
        frame_bgr = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
        if frame_bgr is None:
            raise ValueError(
                f"failed to decode image for frame {evt.get('frame_idx', self._seen_frame_events)}"
            )
        return frame_bgr

    def _set_current_display_frame(self, frame_bgr):
        frame = self.default_display_frame if frame_bgr is None else frame_bgr
        with self.display_lock:
            self.current_display_frame = frame

    def _reset_display_frame(self):
        self._set_current_display_frame(None)

    def _display_loop(self):
        while not self.display_shutdown_event.is_set():
            if not self.image_window_available:
                return
            frame = None
            with self.display_lock:
                if self.current_display_frame is not None:
                    frame = self.current_display_frame.copy()
            if frame is not None:
                try:
                    if not self.image_window_initialized:
                        self._init_image_window(frame)
                    cv2.imshow(self.image_window_name, frame)
                    cv2.waitKey(1)
                except Exception as exc:  # noqa: BLE001
                    self.image_window_available = False
                    self.get_logger().warn(f"image window disabled: {exc}")
                    try:
                        cv2.destroyAllWindows()
                    except Exception:
                        pass
                    return
            time.sleep(self.display_interval_s)

    def _init_image_window(self, frame):
        cv2.namedWindow(self.image_window_name, cv2.WINDOW_NORMAL)
        if self.image_window_maximize:
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_FULLSCREEN,
                )
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_AUTOSIZE,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_VISIBLE,
                    1,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_TOPMOST,
                    1,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_ASPECT_RATIO,
                    cv2.WINDOW_KEEPRATIO,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_TOPMOST,
                    0,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_AUTOSIZE,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass
            try:
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_FULLSCREEN,
                )
                cv2.waitKey(1)
                cv2.setWindowProperty(
                    self.image_window_name,
                    cv2.WND_PROP_FULLSCREEN,
                    cv2.WINDOW_NORMAL,
                )
            except Exception:
                pass

        width, height = self._compute_window_size(frame)
        cv2.resizeWindow(self.image_window_name, width, height)
        self.image_window_initialized = True

    def _compute_window_size(self, frame):
        frame_h, frame_w = frame.shape[:2]
        screen_w = 1920
        screen_h = 1080
        try:
            import tkinter as tk

            root = tk.Tk()
            root.withdraw()
            screen_w = max(1, int(root.winfo_screenwidth()))
            screen_h = max(1, int(root.winfo_screenheight()))
            root.destroy()
        except Exception:
            pass

        max_w = max(1, int(screen_w * self.image_window_scale))
        max_h = max(1, int(screen_h * self.image_window_scale))
        scale = min(max_w / max(1, frame_w), max_h / max(1, frame_h))
        scale = max(scale, 1.0)
        return max(1, int(frame_w * scale)), max(1, int(frame_h * scale))

    def _servo_from_centered_axis(self, servo_id: int, axis_value: float, positive_to: str) -> int:
        axis_value = self._clamp(axis_value, -1.0, 1.0)
        min_v = int(control_list[servo_id]["min"])
        max_v = int(control_list[servo_id]["max"])
        init_v = int(control_list[servo_id]["init"])

        if axis_value >= 0.0:
            target = max_v if positive_to == "max" else min_v
            alpha = axis_value
        else:
            target = min_v if positive_to == "max" else max_v
            alpha = -axis_value

        value = init_v + (target - init_v) * alpha
        return int(max(min_v, min(max_v, round(value))))

    def _compose_listening_face(self, lid: float, eye_ud: float, eye_lr: float):
        positions = list(self.face_init)
        left_lid_init = int(control_list[10]["init"])
        right_lid_init = int(control_list[11]["init"])
        left_lid_target = int(control_list[10]["min"])
        right_lid_target = int(control_list[11]["max"])
        positions[10 - 1] = int(round(left_lid_init + (left_lid_target - left_lid_init) * lid))
        positions[11 - 1] = int(round(right_lid_init + (right_lid_target - right_lid_init) * lid))
        positions[28 - 1] = self._servo_from_centered_axis(28, eye_ud, positive_to="max")
        positions[29 - 1] = self._servo_from_centered_axis(29, eye_ud, positive_to="min")
        positions[30 - 1] = self._servo_from_centered_axis(30, eye_lr, positive_to="max")
        positions[31 - 1] = self._servo_from_centered_axis(31, eye_lr, positive_to="max")
        return positions

    def _ingest_frame_pose(self, evt: dict):
        pcm_b64 = evt.get("audio_chunk_base64") or evt.get("audio_pcm16_base64") or evt.get(
            "pcm16_base64"
        )
        if not pcm_b64:
            raise ValueError("frame missing audio payload")

        pcm_bytes = base64.b64decode(pcm_b64)
        if not pcm_bytes:
            return

        src_sr = int(evt.get("sample_rate", evt.get("audio_sample_rate", self.target_sr)))
        if src_sr != self.src_sample_rate:
            self.get_logger().info(f"source sample rate update: {self.src_sample_rate} -> {src_sr}")
            self._configure_source_audio(src_sr)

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
        frame_bgr = self._decode_frame_image(evt)
        raw_pitch, raw_roll, raw_yaw, raw_eye, raw_mouth = self._extract_pose_values(evt)
        pose_row = {
            "pitch": self._safe_float(raw_pitch, 0.0),
            "roll": self._safe_float(raw_roll, 0.0),
            "yaw": self._safe_float(raw_yaw, 0.0),
            "eye_open_norm": self._safe_float(raw_eye, 1.0),
            "mouth_open_norm": self._safe_float(raw_mouth, 0.0),
            "dualtalk_pose": self._extract_dualtalk_pose_values(evt),
        }

        with self.audio_lock:
            self.audio_frame_queue.append(blk)
            self.pose_frame_queue.append(pose_row)
            self.image_frame_queue.append(frame_bgr)

        self._seen_frame_events += 1
        self._try_start_playback()

        if self.debug_pose_log:
            has_non_finite = not all(
                np.isfinite(v) for v in (raw_pitch, raw_roll, raw_yaw, raw_eye, raw_mouth)
            )
            should_log = (
                has_non_finite
                or self._seen_frame_events <= 10
                or (self._seen_frame_events % self.debug_pose_log_every_n) == 0
            )
            if should_log:
                self.get_logger().info(
                    "pose recv: "
                    f"frame={evt.get('frame_idx', self._seen_frame_events)}, "
                    f"safe(p,r,y,e,m)=({pose_row['pitch']:.3f},{pose_row['roll']:.3f},"
                    f"{pose_row['yaw']:.3f},{pose_row['eye_open_norm']:.3f},"
                    f"{pose_row['mouth_open_norm']:.3f}), "
                    f"dualtalk_pose={pose_row['dualtalk_pose']}"
                )

    def _wait_for_playback_drain(self, request_token: int, poll_s: float = 0.04) -> bool:
        empty_count = 0
        while not self.shutdown_event.is_set():
            if not self._is_request_current(request_token):
                return False
            with self.audio_lock:
                queues_empty = (
                    len(self.audio_frame_queue) == 0
                    and len(self.pose_frame_queue) == 0
                    and len(self.image_frame_queue) == 0
                    and self.audio_tail.shape[0] == 0
                )
            if queues_empty:
                empty_count += 1
                if empty_count >= 2:
                    return True
            else:
                empty_count = 0
            time.sleep(poll_s)
        return False

    def _listening_base_pose(self):
        yaw = self._clamp(
            self.listening_base_yaw_deg + self.listening_random.uniform(-1.2, 1.2),
            -self.listening_yaw_range_deg,
            self.listening_yaw_range_deg,
        )
        roll = self._clamp(
            yaw * self.listening_base_roll_follow_ratio,
            -self.listening_roll_range_deg,
            self.listening_roll_range_deg,
        )
        pitch = self.listening_base_pitch_deg + self.listening_random.uniform(-0.3, 0.25)
        return {"pitch": pitch, "roll": roll, "yaw": yaw}

    def _sample_next_blink_delay(self) -> float:
        if self.listening_random.random() < 0.22:
            return self.listening_random.uniform(1.0, 2.0)
        return self.listening_random.uniform(2.3, 5.2)

    def _schedule_listening_blink_burst(self) -> None:
        blink_count = 2 if self.listening_random.random() < 0.2 else 1
        start_offset_s = self.listening_random.uniform(0.05, 0.22)
        for idx in range(blink_count):
            self.listening_active_blinks.append(
                {
                    "center": self.listening_elapsed_s
                    + start_offset_s
                    + idx * self.listening_random.uniform(0.18, 0.34),
                    "width": self.listening_random.uniform(0.11, 0.2),
                    "amplitude": self.listening_random.uniform(0.72, 0.95),
                }
            )
        self.listening_next_blink_in_s = self._sample_next_blink_delay()

    def _sample_listening_segment_type(self) -> str:
        p = self.listening_random.random()
        if p < 0.52:
            return "hold"
        if p < 0.82:
            return "shift"
        return "nod"

    def _plan_next_listening_segment(self, force_type: str | None = None) -> None:
        self.listening_segment_start_pose = dict(self.listening_current_pose)
        self.listening_segment_elapsed_s = 0.0
        segment_type = force_type or self._sample_listening_segment_type()

        if segment_type == "hold":
            duration_s = self.listening_random.uniform(0.8, 1.7)
            target_yaw = self._clamp(
                self.listening_current_pose["yaw"] + self.listening_random.uniform(-1.4, 1.4),
                -self.listening_yaw_range_deg,
                self.listening_yaw_range_deg,
            )
            target_pitch = self.listening_base_pitch_deg + self.listening_random.uniform(-0.35, 0.9)
        elif segment_type == "shift":
            duration_s = self.listening_random.uniform(0.9, 1.6)
            shift = self.listening_random.uniform(2.8, 6.5)
            if self.listening_current_pose["yaw"] >= 0.0:
                shift *= -1.0
            elif self.listening_random.random() < 0.3:
                shift *= -1.0
            target_yaw = self._clamp(
                self.listening_current_pose["yaw"] + shift,
                -self.listening_yaw_range_deg,
                self.listening_yaw_range_deg,
            )
            target_pitch = self.listening_base_pitch_deg + self.listening_random.uniform(-0.25, 0.8)
        else:
            duration_s = self.listening_random.uniform(0.45, 0.85)
            target_yaw = self._clamp(
                self.listening_current_pose["yaw"] + self.listening_random.uniform(-1.0, 1.0),
                -self.listening_yaw_range_deg,
                self.listening_yaw_range_deg,
            )
            target_pitch = self.listening_base_pitch_deg + self.listening_random.uniform(
                0.8, self.listening_micro_nod_pitch_deg
            )

        target_roll = self._clamp(
            target_yaw * self.listening_base_roll_follow_ratio
            + self.listening_random.uniform(-0.35, 0.35),
            -self.listening_roll_range_deg,
            self.listening_roll_range_deg,
        )
        target_pitch = self._clamp(
            target_pitch,
            self.listening_base_pitch_deg - self.listening_pitch_range_deg,
            self.listening_base_pitch_deg
            + self.listening_pitch_range_deg
            + self.listening_micro_nod_pitch_deg,
        )
        self.listening_segment_duration_s = duration_s
        self.listening_segment_target_pose = {
            "pitch": target_pitch,
            "roll": target_roll,
            "yaw": target_yaw,
        }

    def _listening_blink_value(self) -> float:
        if not self.listening_active_blinks:
            return 0.0

        max_value = 0.0
        active = []
        for blink in self.listening_active_blinks:
            half_width = max(1e-3, float(blink["width"]) * 0.5)
            offset = abs(self.listening_elapsed_s - float(blink["center"]))
            if offset >= half_width:
                if self.listening_elapsed_s < float(blink["center"]) + half_width:
                    active.append(blink)
                continue
            phase = (
                self.listening_elapsed_s - (float(blink["center"]) - half_width)
            ) / (2.0 * half_width)
            max_value = max(max_value, float(blink["amplitude"]) * math.sin(math.pi * phase))
            active.append(blink)

        self.listening_active_blinks = active
        return max_value

    def _listening_lid_ratio(self) -> float:
        drift = 0.5 + 0.5 * math.sin(2.0 * math.pi * self.listening_elapsed_s / 4.1 + 0.7)
        lid = self.listening_lid_base + self.listening_lid_jitter * drift
        lid = max(lid, self._listening_blink_value())
        return self._clamp(lid, 0.0, 0.95)

    def _publish_listening_frame(self) -> None:
        yaw = self.listening_current_pose["yaw"]
        pitch = self.listening_current_pose["pitch"]
        roll = self.listening_current_pose["roll"]
        lid = self._listening_lid_ratio()
        eye_lr = self._clamp(
            yaw / max(1.0, self.listening_yaw_range_deg) * self.listening_eye_yaw_follow,
            -1.0,
            1.0,
        )
        eye_ud = self._clamp(
            -pitch / 10.0 * self.listening_eye_pitch_follow,
            -1.0,
            1.0,
        )
        servo = self._compose_listening_face(lid=lid, eye_ud=eye_ud, eye_lr=eye_lr)
        self.face_current = servo
        self._publish_neck(pitch, roll, yaw)
        self._publish_face(servo)

    def _on_listening_timer(self) -> None:
        with self.listening_lock:
            if not self.listening_active:
                return
            if self.shutdown_event.is_set() or not self._is_request_current(self.listening_request_token):
                self._stop_listening_motion_locked(reset_pose=False)
                return

            self.listening_elapsed_s += self.listening_dt
            self.listening_segment_elapsed_s += self.listening_dt
            self.listening_next_blink_in_s -= self.listening_dt
            if self.listening_next_blink_in_s <= 0.0:
                self._schedule_listening_blink_burst()
            if self.listening_segment_elapsed_s >= self.listening_segment_duration_s:
                self.listening_current_pose = dict(self.listening_segment_target_pose)
                self._plan_next_listening_segment()

            alpha = self._clamp(
                self.listening_segment_elapsed_s / max(self.listening_segment_duration_s, 1e-6),
                0.0,
                1.0,
            )
            ease = 0.5 - 0.5 * math.cos(math.pi * alpha)
            self.listening_current_pose = {
                key: self.listening_segment_start_pose[key]
                + (self.listening_segment_target_pose[key] - self.listening_segment_start_pose[key])
                * ease
                for key in ("pitch", "roll", "yaw")
            }
            self._publish_listening_frame()

    def _start_listening_motion(self, request_token: int) -> bool:
        if not self.enable_listening_motion or not self._is_request_current(request_token):
            return False
        with self.listening_lock:
            if not self._is_request_current(request_token):
                return False
            self._stop_listening_motion_locked(reset_pose=False)
            self.listening_request_token = request_token
            self.listening_elapsed_s = 0.0
            self.listening_current_pose = self._listening_base_pose()
            self.listening_segment_start_pose = dict(self.listening_current_pose)
            self.listening_segment_target_pose = dict(self.listening_current_pose)
            self.listening_segment_elapsed_s = 0.0
            self.listening_segment_duration_s = 0.8
            self.listening_active_blinks = []
            self.listening_next_blink_in_s = self._sample_next_blink_delay()
            self.listening_active = True
            self._plan_next_listening_segment(force_type="hold")
            self._publish_listening_frame()
            self.listening_timer = self.create_timer(self.listening_dt, self._on_listening_timer)
        self._feedback("listening", f"listening motion active token={request_token}")
        return True

    def _stop_listening_motion_locked(self, reset_pose: bool) -> bool:
        was_active = self.listening_active
        self.listening_active = False
        timer = self.listening_timer
        self.listening_timer = None
        if timer is not None:
            timer.cancel()
        if reset_pose:
            self.face_current = list(self.face_init)
            self._publish_neck(0.0, 0.0, 0.0)
            self._publish_face(self.face_init)
            self._reset_display_frame()
        return was_active

    def _stop_listening_motion(self, reset_pose: bool = False) -> bool:
        with self.listening_lock:
            return self._stop_listening_motion_locked(reset_pose=reset_pose)

    def _transition_to_listening(
        self,
        request_token: int,
        duration_s: float | None = None,
        step_s: float = 0.04,
    ) -> bool:
        duration_s = (
            self.transition_to_listening_duration_s if duration_s is None else float(duration_s)
        )
        duration_s = max(0.0, duration_s)
        target_neck = self._listening_base_pose()
        target_face = self._compose_listening_face(
            lid=self.listening_lid_base,
            eye_ud=self._clamp(
                -target_neck["pitch"] / 10.0 * self.listening_eye_pitch_follow,
                -1.0,
                1.0,
            ),
            eye_lr=self._clamp(
                target_neck["yaw"] / max(1.0, self.listening_yaw_range_deg)
                * self.listening_eye_yaw_follow,
                -1.0,
                1.0,
            ),
        )
        start_neck = dict(self.current_neck_pose)
        start_face = list(self.face_current)
        steps = max(1, int(round(duration_s / step_s))) if duration_s > 0.0 else 1

        for step_idx in range(1, steps + 1):
            if self.shutdown_event.is_set() or not self._is_request_current(request_token):
                return False
            progress = step_idx / steps
            ease = 0.5 - 0.5 * math.cos(math.pi * progress)

            pitch = start_neck["pitch"] + (target_neck["pitch"] - start_neck["pitch"]) * ease
            roll = start_neck["roll"] + (target_neck["roll"] - start_neck["roll"]) * ease
            yaw = start_neck["yaw"] + (target_neck["yaw"] - start_neck["yaw"]) * ease
            servo = [
                int(round(src + (dst - src) * ease))
                for src, dst in zip(start_face, target_face)
            ]

            self.face_current = servo
            self._publish_neck(pitch, roll, yaw)
            self._publish_face(servo)
            time.sleep(step_s)

        if self._is_request_current(request_token):
            self.face_current = list(target_face)
            self._publish_neck(target_neck["pitch"], target_neck["roll"], target_neck["yaw"])
            self._publish_face(target_face)
            return True
        return False

    def _interrupt_current_stream(self, clear_queue: bool = True) -> bool:
        had_active = self._has_active_stream_or_buffer()
        listening_was_active = self._stop_listening_motion(reset_pose=False)
        self.stop_event.clear()
        if clear_queue:
            with self.queue_lock:
                self.text_queue.clear()
        self._clear_audio_pose_buffers()
        self._reset_display_frame()
        return had_active or listening_was_active

    def _clear_audio_pose_buffers(self):
        with self.audio_lock:
            self.audio_frame_queue.clear()
            self.pose_frame_queue.clear()
            self.image_frame_queue.clear()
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

    def on_interrupt(self, msg: String):
        try:
            data = json.loads(msg.data)
        except Exception:
            return

        if data.get("status") != "interrupt":
            return

        with self.request_state_lock:
            self.current_request_token += 1
            interrupted_token = self.current_request_token
        had_active = self._interrupt_current_stream(clear_queue=True)
        if had_active:
            self._set_interrupt_grace_window()
        self._feedback(
            "cleared",
            f"interrupted current token={interrupted_token} without reset, interrupt_grace_s={self.interrupt_grace_s}",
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

            for key in (
                "spk_id",
                "tts_server",
                "speed",
                "target_sr",
                "frame_num",
                "startup_min_frames",
                "startup_sample_steps",
                "sample_steps",
                "cached_audio_duration",
                "color_correction_strength",
            ):
                value = data.get(key)
                if value is not None and value != "":
                    req_opts[key] = value

        if not text:
            return
        if not request_id:
            request_id = str(hash(text))

        had_active = self._interrupt_current_stream(clear_queue=True)
        with self.request_state_lock:
            self.current_request_id = request_id
            self.current_request_token += 1
            request_token = self.current_request_token
        if had_active:
            self._set_interrupt_grace_window()
        self._feedback(
            "new_request",
            f"switch to request: {request_id}, token={request_token}, "
            f"interrupt_grace_s={self.interrupt_grace_s}",
        )

        thread = threading.Thread(
            target=self._run_stream_pose_from_text,
            args=(text, request_id, request_token, req_opts),
            daemon=True,
        )
        thread.start()

    def _run_stream_pose_from_text(
        self,
        text: str,
        request_id: str,
        request_token: int,
        req_opts: dict,
    ):
        if not self._wait_interrupt_grace(request_id):
            return
        if not self._is_request_current(request_token):
            return

        self._seen_frame_events = 0
        self._configure_source_audio(int(req_opts.get("target_sr", self.target_sr)))
        self.current_request_active = True
        self._reset_display_frame()
        self.req_start_ts = time.time()
        self.first_audio_evt_ts = 0.0
        self.first_pose_evt_ts = 0.0
        self.first_pair_ts = 0.0
        self.first_play_ts = 0.0

        req_spk_id = str(req_opts.get("spk_id", self.default_spk_id)).strip()
        payload = {
            "text": text,
            "include_image": True,
            "tts_server": str(req_opts.get("tts_server", self.tts_server)).strip(),
            "speed": float(req_opts.get("speed", self.speed)),
            "target_sr": max(1, int(req_opts.get("target_sr", self.target_sr))),
            "spk_id": req_spk_id,
            "freeze_head_pose": self.freeze_head_pose,
            "sample_steps": max(1, int(req_opts.get("sample_steps", self.sample_steps))),
            "cached_audio_duration": float(
                req_opts.get("cached_audio_duration", self.cached_audio_duration)
            ),
            "visualize": self.visualize,
        }
        optional_positive_ints = (
            ("frame_num", self.frame_num),
            ("startup_min_frames", self.startup_min_frames),
            ("startup_sample_steps", self.startup_sample_steps),
        )
        for key, default_value in optional_positive_ints:
            value = req_opts.get(key)
            if value is None:
                continue
            payload[key] = max(1, int(value if value != "" else default_value))
        color_value = req_opts.get("color_correction_strength")
        if color_value is not None and color_value != "":
            payload["color_correction_strength"] = float(color_value)
        if not payload["tts_server"]:
            payload.pop("tts_server")
        if not payload["spk_id"]:
            payload.pop("spk_id")

        self._feedback(
            "request",
            f"{request_id}: {text[:32]}, spk_id={req_spk_id or '<empty>'}, "
            f"target_sr={payload['target_sr']}, sample_steps={payload['sample_steps']}",
        )

        completed_normally = False
        try:
            with requests.post(
                self.service_url,
                json=payload,
                stream=True,
                timeout=(self.req_timeout_connect_s, self.req_timeout_read_s),
            ) as resp:
                self._register_active_response(request_token, resp)
                resp.raise_for_status()
                for raw in resp.iter_lines(decode_unicode=True):
                    if self.shutdown_event.is_set():
                        return
                    if not raw:
                        continue
                    if not self._is_request_current(request_token):
                        continue
                    evt = json.loads(raw)
                    etype = evt.get("type")

                    if etype == "frame":
                        self._ingest_frame_pose(evt)
                        continue
                    if etype == "done":
                        self._feedback("done", f"{request_id} segment done")
                        completed_normally = True
                        return
                    if etype == "error":
                        raise RuntimeError(evt.get("message", "stream_pose_from_text error"))
        except Exception as e:  # noqa: BLE001
            interrupted = self.shutdown_event.is_set() or (not self._is_request_current(request_token))
            if interrupted:
                self._feedback("cancelled", f"{request_id} stream interrupted")
            else:
                self._feedback("error", f"{type(e).__name__}: {e}")
        finally:
            self._unregister_active_response(request_token)
            if self._is_request_current(request_token):
                self.current_request_active = False
            if completed_normally and self._wait_for_playback_drain(request_token):
                self._reset_display_frame()
                if self._transition_to_listening(request_token):
                    self._start_listening_motion(request_token)
            elif self._is_request_current(request_token):
                self._reset_display_frame()

    def destroy_node(self):
        self.shutdown_event.set()
        self.display_shutdown_event.set()
        self._close_all_active_responses()
        self._stop_listening_motion(reset_pose=False)
        try:
            if hasattr(self, "stream"):
                self.stream.stop()
                self.stream.close()
            if self.display_thread is not None and self.display_thread.is_alive():
                self.display_thread.join(timeout=1.0)
            if self.image_window_available:
                try:
                    cv2.destroyAllWindows()
                except Exception:
                    pass
        finally:
            super(LegacyText2PoseStreamPlayerNode, self).destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = MergedStreamPoseFromTextAvatarPlayerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
