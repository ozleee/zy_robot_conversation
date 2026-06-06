import math
import os
import threading
import time
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np
import rclpy
from ament_index_python.packages import get_package_share_directory
from neck_interface.msg import NeckControlCommand, NeckControlState
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile
from sound_level_interface.msg import SoundLevelState
from std_msgs.msg import Float32

from robot_sound_priority_face_track_node.arith_facenet_infer import FaceNetInfer
from robot_sound_priority_face_track_node.arith_retina_infer import RetinaInfer
from robot_sound_priority_face_track_node.config import cfg_re50


class SoundPriorityFaceTrackNode(Node):
    STATUS_SOUND_TURNING = 1
    STATUS_FACE_CONFIRMING = 2
    STATUS_FACE_TRACKING = 3
    STATUS_HOLD_STILL_AFTER_LOSS = 4

    def __init__(self) -> None:
        super().__init__("sound_priority_face_track_node")

        self._declare_parameters()
        self._load_parameters()

        self.latest_neck_state: NeckControlState | None = None
        self.latest_img: np.ndarray | None = None
        self.img_lock = threading.Lock()
        self.display_img: np.ndarray | None = None
        self.display_lock = threading.Lock()
        self.display_enabled = self._should_enable_display()
        self.display_window_ready = False
        self.running = True

        self.status = self.STATUS_SOUND_TURNING
        self.sound_angle_deg = float(self.initial_yaw_deg)
        self.prev_sound_angle_deg = float(self.initial_yaw_deg)
        self.aim_count = 0
        self.confirm_count = 0
        self.lost_count = 0
        self.candidate_name = ""
        self.tracked_name = ""
        self.track_object_pos = [self.image_width / 2.0, self.image_height / 2.0]
        self.track_object_az = float(self.initial_yaw_deg)
        self.track_object_pt = float(self.initial_pitch_deg)
        self.last_command_ns = 0
        self.last_target_yaw_deg: float | None = None
        self.logged_hold_still = False

        self.retina_net = RetinaInfer(
            self.confidence_threshold,
            self.nms_threshold,
            self.score_threshold,
            self.top_k,
            self.face_max,
        )
        self.retina_net.create_mode(cfg_re50, self.retina_model_path)

        self.face_net = FaceNetInfer()
        self.face_net.create_model(self.facenet_backbone, self.facenet_model_path)
        self.known_face_encodings = np.load(self.face_encodings_path, allow_pickle=True)
        self.known_face_names = np.load(self.face_names_path, allow_pickle=True)

        transient_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.neck_pub = self.create_publisher(NeckControlCommand, self.neck_command_topic, 10)
        self.target_yaw_pub = self.create_publisher(Float32, self.target_yaw_topic, transient_qos)
        self.neck_state_sub = self.create_subscription(
            NeckControlState, self.neck_state_topic, self.on_neck_state, 10
        )
        self.sound_sub = self.create_subscription(
            SoundLevelState, self.sound_topic, self.on_sound_state, 10
        )
        if self.publish_initial_pose:
            self._publish_initial_pose()

        self.display_timer = None
        if self.display_enabled:
            self.display_timer = self.create_timer(self.display_period_s, self.show_loop)

        self.camera = cv2.VideoCapture(self.camera_index)
        self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, self.image_width)
        self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, self.image_height)
        self.camera_thread = threading.Thread(target=self.camera_capture, daemon=True)
        self.camera_thread.start()

        time.sleep(self.camera_warmup_s)
        self.infer_thread = threading.Thread(target=self.inference_loop, daemon=True)
        self.infer_thread.start()

        self.get_logger().info(
            "sound-priority face-track node ready "
            f"(camera_index={self.camera_index}, image={self.image_width}x{self.image_height}, "
            f"display={self.display_enabled}, face_db={len(self.known_face_names)}, "
            f"aim_frames={self.aim_stable_frames}, confirm_frames={self.face_confirm_frames}, "
            f"lost_frames={self.lost_face_frames})"
        )

    def _declare_parameters(self) -> None:
        self.declare_parameter("neck_state_topic", "/neck/neck_ctrl_state")
        self.declare_parameter("sound_topic", "/sound_level/sound_level_state")
        self.declare_parameter("neck_command_topic", "/neck/neck_ctrl_command")
        self.declare_parameter("target_yaw_topic", "/sound_yaw/target_yaw_deg")
        self.declare_parameter("publish_initial_pose", True)
        self.declare_parameter("initial_pitch_deg", 0.0)
        self.declare_parameter("initial_yaw_deg", 0.0)
        self.declare_parameter("initial_roll_deg", 0.0)
        self.declare_parameter("initial_x", 0)
        self.declare_parameter("initial_y", 0)
        self.declare_parameter("initial_z", 0)
        self.declare_parameter("camera_index", 2)
        self.declare_parameter("image_width", 1280)
        self.declare_parameter("image_height", 720)
        self.declare_parameter("target_fps", 25.0)
        self.declare_parameter("camera_warmup_s", 0.5)
        self.declare_parameter("display_enabled", True)
        self.declare_parameter("display_window_name", "SoundPriorityFaceTrack")
        self.declare_parameter("display_require_env", True)
        self.declare_parameter("retina_model_path", "data/retina/Resnet50_Final.pth")
        self.declare_parameter("facenet_model_path", "data/facenet/facenet_inception_resnetv1.pth")
        self.declare_parameter("face_encodings_path", "data/face_npy/face_encodings.npy")
        self.declare_parameter("face_names_path", "data/face_npy/face_names.npy")
        self.declare_parameter("facenet_backbone", "inception_resnetv1")
        self.declare_parameter("confidence_threshold", 0.02)
        self.declare_parameter("nms_threshold", 0.4)
        self.declare_parameter("score_threshold", 0.6)
        self.declare_parameter("top_k", 5000)
        self.declare_parameter("face_max", 100)
        self.declare_parameter("facenet_threshold", 0.9)
        self.declare_parameter("allowed_face_names", Parameter.Type.STRING_ARRAY)
        self.declare_parameter("force_pitch_override", False)
        self.declare_parameter("fixed_pitch_value", 0.0)
        self.declare_parameter("use_feedback_pitch_before_send", True)
        self.declare_parameter("yaw_min_deg", -95.0)
        self.declare_parameter("yaw_max_deg", 95.0)
        self.declare_parameter("pitch_min_deg", -15.0)
        self.declare_parameter("pitch_max_deg", 15.0)
        self.declare_parameter("blocked_sound_angles_deg", [120, 150, 180, 210, 240])
        self.declare_parameter("sound_level_step_deg", 30.0)
        self.declare_parameter("command_cooldown_ms", 40)
        self.declare_parameter("aim_angle_threshold_deg", 2.0)
        self.declare_parameter("aim_stable_frames", 10)
        self.declare_parameter("face_confirm_frames", 10)
        self.declare_parameter("lost_face_frames", 10)
        self.declare_parameter("track_match_distance_px", 150.0)
        self.declare_parameter("face_box_border_tolerance_px", 64.0)
        self.declare_parameter("max_tracking_yaw_step_deg", 8.0)
        self.declare_parameter("max_tracking_pitch_step_deg", 4.0)
        self.declare_parameter("pixel_size_m", 2e-6)
        self.declare_parameter("focus_length_m", 2e-3)

    def _load_parameters(self) -> None:
        self.neck_state_topic = str(self.get_parameter("neck_state_topic").value).strip()
        self.sound_topic = str(self.get_parameter("sound_topic").value).strip()
        self.neck_command_topic = str(self.get_parameter("neck_command_topic").value).strip()
        self.target_yaw_topic = str(self.get_parameter("target_yaw_topic").value).strip()
        self.publish_initial_pose = bool(self.get_parameter("publish_initial_pose").value)
        self.initial_pitch_deg = float(self.get_parameter("initial_pitch_deg").value)
        self.initial_yaw_deg = float(self.get_parameter("initial_yaw_deg").value)
        self.initial_roll_deg = float(self.get_parameter("initial_roll_deg").value)
        self.initial_x = int(self.get_parameter("initial_x").value)
        self.initial_y = int(self.get_parameter("initial_y").value)
        self.initial_z = int(self.get_parameter("initial_z").value)
        self.camera_index = int(self.get_parameter("camera_index").value)
        self.image_width = int(self.get_parameter("image_width").value)
        self.image_height = int(self.get_parameter("image_height").value)
        self.target_fps = max(1.0, float(self.get_parameter("target_fps").value))
        self.frame_period_s = 1.0 / self.target_fps
        self.camera_warmup_s = max(0.0, float(self.get_parameter("camera_warmup_s").value))
        self.display_window_name = str(self.get_parameter("display_window_name").value).strip()
        self.display_period_s = self.frame_period_s
        self.facenet_backbone = str(self.get_parameter("facenet_backbone").value).strip()
        self.confidence_threshold = float(self.get_parameter("confidence_threshold").value)
        self.nms_threshold = float(self.get_parameter("nms_threshold").value)
        self.score_threshold = float(self.get_parameter("score_threshold").value)
        self.top_k = int(self.get_parameter("top_k").value)
        self.face_max = int(self.get_parameter("face_max").value)
        self.facenet_threshold = float(self.get_parameter("facenet_threshold").value)
        self.allowed_face_names = self._normalize_name_list(
            self.get_parameter("allowed_face_names").value
        )
        self.allowed_face_name_set = set(self.allowed_face_names)
        self.force_pitch_override = bool(self.get_parameter("force_pitch_override").value)
        self.fixed_pitch_value = float(self.get_parameter("fixed_pitch_value").value)
        self.use_feedback_pitch_before_send = bool(
            self.get_parameter("use_feedback_pitch_before_send").value
        )
        self.yaw_min_deg = float(self.get_parameter("yaw_min_deg").value)
        self.yaw_max_deg = float(self.get_parameter("yaw_max_deg").value)
        self.pitch_min_deg = float(self.get_parameter("pitch_min_deg").value)
        self.pitch_max_deg = float(self.get_parameter("pitch_max_deg").value)
        self.blocked_sound_angles_deg = self._normalize_blocked_angles(
            self.get_parameter("blocked_sound_angles_deg").value
        )
        self.sound_level_step_deg = float(self.get_parameter("sound_level_step_deg").value)
        self.command_cooldown_ns = int(float(self.get_parameter("command_cooldown_ms").value) * 1e6)
        self.aim_angle_threshold_deg = max(
            0.0, float(self.get_parameter("aim_angle_threshold_deg").value)
        )
        self.aim_stable_frames = max(1, int(self.get_parameter("aim_stable_frames").value))
        self.face_confirm_frames = max(1, int(self.get_parameter("face_confirm_frames").value))
        self.lost_face_frames = max(1, int(self.get_parameter("lost_face_frames").value))
        self.track_match_distance_px = max(
            1.0, float(self.get_parameter("track_match_distance_px").value)
        )
        self.face_box_border_tolerance_px = max(
            0.0, float(self.get_parameter("face_box_border_tolerance_px").value)
        )
        self.max_tracking_yaw_step_deg = max(
            0.0, float(self.get_parameter("max_tracking_yaw_step_deg").value)
        )
        self.max_tracking_pitch_step_deg = max(
            0.0, float(self.get_parameter("max_tracking_pitch_step_deg").value)
        )
        pixel_size_m = float(self.get_parameter("pixel_size_m").value)
        focus_length_m = float(self.get_parameter("focus_length_m").value)
        self.resolution_deg_per_pixel = math.degrees(pixel_size_m / focus_length_m)
        self.retina_model_path = self._resolve_asset_path(
            str(self.get_parameter("retina_model_path").value).strip()
        )
        self.facenet_model_path = self._resolve_asset_path(
            str(self.get_parameter("facenet_model_path").value).strip()
        )
        self.face_encodings_path = self._resolve_asset_path(
            str(self.get_parameter("face_encodings_path").value).strip()
        )
        self.face_names_path = self._resolve_asset_path(
            str(self.get_parameter("face_names_path").value).strip()
        )

    def _resolve_asset_path(self, configured_path: str) -> str:
        if not configured_path:
            return configured_path
        candidate = Path(configured_path).expanduser()
        if candidate.is_file():
            return str(candidate)

        for package_name in ("robot_sound_priority_face_track_node",):
            try:
                package_share = Path(get_package_share_directory(package_name))
            except Exception:
                continue
            share_candidate = package_share / configured_path
            if share_candidate.is_file():
                return str(share_candidate)

        repo_candidate = Path(__file__).resolve().parents[1] / configured_path
        if repo_candidate.is_file():
            return str(repo_candidate)
        return configured_path

    @staticmethod
    def _normalize_name_list(raw_value: object) -> list[str]:
        if raw_value is None:
            return []
        if isinstance(raw_value, str):
            values = [raw_value]
        else:
            try:
                values = list(raw_value)
            except TypeError:
                values = [raw_value]
        normalized: list[str] = []
        for value in values:
            name = str(value).strip()
            if not name:
                continue
            if name not in normalized:
                normalized.append(name)
        return normalized

    def _should_enable_display(self) -> bool:
        enabled = bool(self.get_parameter("display_enabled").value)
        if not enabled:
            return False
        require_env = bool(self.get_parameter("display_require_env").value)
        if not require_env:
            return True
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            return True
        self.get_logger().warning("display disabled because DISPLAY/WAYLAND_DISPLAY is not set")
        return False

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
    def _normalize_0_360_to_180(angle_deg: float) -> float:
        return (float(angle_deg) + 180.0) % 360.0 - 180.0

    @staticmethod
    def _clamp(value: float, min_value: float, max_value: float) -> float:
        return max(min_value, min(max_value, value))

    @staticmethod
    def _limit_step(target_value: float, current_value: float, max_step_deg: float) -> float:
        if max_step_deg <= 0.0:
            return target_value
        delta = target_value - current_value
        if abs(delta) <= max_step_deg:
            return target_value
        return current_value + math.copysign(max_step_deg, delta)

    def _normalize_blocked_angles(self, values: Iterable) -> set[int]:
        blocked = set()
        for value in values:
            try:
                blocked.add(int(round(float(value))))
            except Exception:
                continue
        return blocked

    @staticmethod
    def _has_aim_to_sound(sound_angle: float, servo_angle: float, threshold_deg: float) -> bool:
        sound = float(sound_angle)
        servo = float(servo_angle)
        if servo < 0.0:
            servo += 360.0
        angle_diff = abs(sound - servo)
        angle_diff = min(angle_diff, 360.0 - angle_diff)
        return angle_diff < threshold_deg

    @staticmethod
    def _face_distance(face_encodings: np.ndarray, face_to_compare: np.ndarray) -> np.ndarray:
        if len(face_encodings) == 0:
            return np.empty((0))
        return np.linalg.norm(face_encodings - face_to_compare, axis=1)

    def _compare_faces(
        self, known_face_encodings: np.ndarray, face_encoding_to_check: np.ndarray
    ) -> tuple[list[bool], np.ndarray]:
        distances = self._face_distance(known_face_encodings, face_encoding_to_check)
        return list(distances <= self.facenet_threshold), distances

    def on_neck_state(self, msg: NeckControlState) -> None:
        self.latest_neck_state = msg

    def _reset_face_state(self) -> None:
        self.aim_count = 0
        self.confirm_count = 0
        self.lost_count = 0
        self.candidate_name = ""
        self.tracked_name = ""
        self.track_object_pos = [self.image_width / 2.0, self.image_height / 2.0]
        self.logged_hold_still = False

    def on_sound_state(self, msg: SoundLevelState) -> None:
        sound_angle_deg = int(round(float(msg.level) * self.sound_level_step_deg))
        if sound_angle_deg in self.blocked_sound_angles_deg:
            self.get_logger().debug(f"skip blocked sound angle: {sound_angle_deg}")
            return

        self.prev_sound_angle_deg = self.sound_angle_deg
        self.sound_angle_deg = float(sound_angle_deg)
        self.status = self.STATUS_SOUND_TURNING
        self._reset_face_state()

        if self.latest_neck_state is not None:
            current_pitch_deg = float(self.latest_neck_state.neck_pitch) / 100.0
            self._publish_neck_command(self.sound_angle_deg, current_pitch_deg)

        self.get_logger().info(
            f"sound priority takeover: sound_angle={self.sound_angle_deg:.2f}"
        )

    def camera_capture(self) -> None:
        while self.running and rclpy.ok():
            frame_start = time.perf_counter()
            ret, img = self.camera.read()
            if not ret:
                self.get_logger().warning("camera read failed")
                time.sleep(0.1)
                continue
            img = cv2.flip(img, 1)
            with self.img_lock:
                self.latest_img = img.copy()
            elapsed = time.perf_counter() - frame_start
            sleep_s = self.frame_period_s - elapsed
            if sleep_s > 0.0:
                time.sleep(sleep_s)

    def show_loop(self) -> None:
        if not self.display_enabled:
            return
        with self.display_lock:
            image = None if self.display_img is None else self.display_img.copy()
        if image is None:
            return
        try:
            if not self.display_window_ready:
                cv2.namedWindow(self.display_window_name, cv2.WINDOW_NORMAL)
                self.display_window_ready = True
            cv2.imshow(self.display_window_name, image)
            cv2.waitKey(1)
        except cv2.error as exc:
            self.get_logger().warning(f"display disabled after cv2 error: {exc}")
            self.display_enabled = False

    def _set_display_image(self, image: np.ndarray) -> None:
        if not self.display_enabled:
            return
        with self.display_lock:
            self.display_img = image.copy()

    def _publish_target_yaw(self, target_yaw_deg: float) -> None:
        target_msg = Float32()
        target_msg.data = float(target_yaw_deg)
        self.target_yaw_pub.publish(target_msg)
        self.last_target_yaw_deg = float(target_yaw_deg)

    def _publish_initial_pose(self) -> None:
        msg = NeckControlCommand()
        msg.time = 0
        msg.action = 0
        msg.neck_pitch = self._deg_to_int16(self.initial_pitch_deg)
        msg.neck_yaw = self._deg_to_int16(self.initial_yaw_deg)
        msg.neck_roll = self._deg_to_int16(self.initial_roll_deg)
        msg.x = int(self.initial_x)
        msg.y = int(self.initial_y)
        msg.z = int(self.initial_z)
        self.neck_pub.publish(msg)
        self._publish_target_yaw(self.initial_yaw_deg)

    def _publish_neck_command(self, target_yaw_deg: float, target_pitch_deg: float) -> None:
        if self.latest_neck_state is None:
            return
        now_ns = self.get_clock().now().nanoseconds
        if self.last_command_ns and (now_ns - self.last_command_ns) < self.command_cooldown_ns:
            return

        yaw_deg = self._normalize_0_360_to_180(target_yaw_deg)
        yaw_deg = self._clamp(yaw_deg, self.yaw_min_deg, self.yaw_max_deg)
        if self.force_pitch_override:
            pitch_deg = self.fixed_pitch_value
        else:
            pitch_deg = self._clamp(target_pitch_deg, self.pitch_min_deg, self.pitch_max_deg)
        if self.use_feedback_pitch_before_send and self.latest_neck_state is not None:
            pitch_deg = float(self.latest_neck_state.neck_pitch) / 100.0
            pitch_deg = self._clamp(pitch_deg, self.pitch_min_deg, self.pitch_max_deg)

        cmd = NeckControlCommand()
        cmd.time = int((now_ns // 1_000_000_000) % 256)
        cmd.action = int(self.latest_neck_state.action)
        cmd.neck_pitch = self._deg_to_int16(pitch_deg)
        cmd.neck_yaw = self._deg_to_int16(yaw_deg)
        cmd.neck_roll = 0
        cmd.x = int(self.latest_neck_state.x)
        cmd.y = int(self.latest_neck_state.y)
        cmd.z = int(self.latest_neck_state.z)
        self.neck_pub.publish(cmd)
        self._publish_target_yaw(yaw_deg)
        self.track_object_az = yaw_deg
        self.track_object_pt = pitch_deg
        self.last_command_ns = now_ns
        self.get_logger().info(
            f"send neck command: yaw={yaw_deg:.2f}, pitch={pitch_deg:.2f}"
        )

    def _draw_faces(
        self, faces: list[dict[str, object]], img: np.ndarray, highlight_name: str
    ) -> np.ndarray:
        for face in faces:
            box = face["box"]
            name = str(face["name"])
            color = (0, 0, 255) if name == highlight_name and highlight_name else (0, 255, 255)
            cv2.rectangle(img, (box[0], box[1]), (box[2], box[3]), color, 2)
            cv2.putText(
                img,
                name,
                (box[0] + 4, max(20, box[1] - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
        return img

    def _annotate_debug(self, img: np.ndarray, aim_to_sound: bool) -> np.ndarray:
        lines = [
            f"Status:{self.status} Sound:{self.sound_angle_deg:.1f} Aim:{aim_to_sound}",
            f"Candidate:{self.candidate_name or '-'} Confirm:{self.confirm_count}",
            f"Tracked:{self.tracked_name or '-'} Lost:{self.lost_count}",
        ]
        for index, text in enumerate(lines):
            cv2.putText(
                img,
                text,
                (10, 24 + index * 24),
                cv2.FONT_HERSHEY_DUPLEX,
                0.6,
                (0, 0, 255),
                1,
                cv2.LINE_AA,
            )
        return img

    def _recognize_faces(self, image: np.ndarray) -> list[dict[str, object]]:
        rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        targets = self.retina_net.run_inference(np.float32(rgb_image.copy()))
        face_encodings = self.face_net.run_inference(rgb_image, targets)

        faces: list[dict[str, object]] = []
        for target, face_encoding in zip(targets, face_encodings):
            matches, distances = self._compare_faces(self.known_face_encodings, face_encoding)
            name = "Unknown"
            min_distance = float("inf")
            if len(distances) > 0:
                best_match_index = int(np.argmin(distances))
                min_distance = float(distances[best_match_index])
                if matches[best_match_index]:
                    name = str(self.known_face_names[best_match_index])
            if name == "Unknown":
                continue
            if self.allowed_face_name_set and name not in self.allowed_face_name_set:
                continue
            box = [int(v) for v in target[:4]]
            if not self._is_valid_face_box(box):
                continue
            cx = (float(box[0]) + float(box[2])) / 2.0
            cy = (float(box[1]) + float(box[3])) / 2.0
            faces.append(
                {
                    "box": box,
                    "name": name,
                    "distance": min_distance,
                    "cx": cx,
                    "cy": cy,
                }
            )
        return faces

    def _is_valid_face_box(self, box: list[int]) -> bool:
        left, top, right, bottom = box
        if right <= left or bottom <= top:
            self.get_logger().debug(f"skip invalid face box geometry: {box}")
            return False

        tolerance = self.face_box_border_tolerance_px
        if (
            left < -tolerance
            or top < -tolerance
            or right > self.image_width + tolerance
            or bottom > self.image_height + tolerance
        ):
            self.get_logger().debug(f"skip out-of-range face box: {box}")
            return False
        return True

    def _select_center_face(self, faces: list[dict[str, object]]) -> dict[str, object] | None:
        if not faces:
            return None
        return min(
            faces,
            key=lambda face: math.hypot(
                float(face["cx"]) - self.image_width / 2.0,
                float(face["cy"]) - self.image_height / 2.0,
            ),
        )

    def _select_tracked_face(self, faces: list[dict[str, object]]) -> dict[str, object] | None:
        if not self.tracked_name:
            return None
        matched_faces = [face for face in faces if str(face["name"]) == self.tracked_name]
        if not matched_faces:
            return None
        return min(
            matched_faces,
            key=lambda face: math.hypot(
                float(face["cx"]) - self.track_object_pos[0],
                float(face["cy"]) - self.track_object_pos[1],
            ),
        )

    def _handle_sound_turning(self, current_pitch_deg: float, aim_to_sound: bool) -> None:
        self._publish_neck_command(self.sound_angle_deg, current_pitch_deg)
        if aim_to_sound:
            self.aim_count += 1
            if self.aim_count >= self.aim_stable_frames:
                self.status = self.STATUS_FACE_CONFIRMING
                self.confirm_count = 0
                self.candidate_name = ""
        else:
            self.aim_count = 0

    def _handle_face_confirming(
        self, faces: list[dict[str, object]], current_pitch_deg: float, aim_to_sound: bool
    ) -> None:
        if not aim_to_sound:
            self.status = self.STATUS_HOLD_STILL_AFTER_LOSS
            self.confirm_count = 0
            self.candidate_name = ""
            return

        center_face = self._select_center_face(faces)
        if center_face is None:
            self.confirm_count = 0
            self.candidate_name = ""
            return

        center_name = str(center_face["name"])
        if center_name == self.candidate_name:
            self.confirm_count += 1
        else:
            self.candidate_name = center_name
            self.confirm_count = 1

        if self.confirm_count >= self.face_confirm_frames:
            self.status = self.STATUS_FACE_TRACKING
            self.tracked_name = center_name
            self.track_object_pos[0] = float(center_face["cx"])
            self.track_object_pos[1] = float(center_face["cy"])
            self.lost_count = 0
            self.get_logger().info(f"enter face tracking: tracked_name={self.tracked_name}")

    def _handle_face_tracking(
        self, faces: list[dict[str, object]], current_yaw_deg: float, current_pitch_deg: float
    ) -> None:
        tracked_face = self._select_tracked_face(faces)
        if tracked_face is None:
            self.lost_count += 1
            if self.lost_count >= self.lost_face_frames:
                lost_name = self.tracked_name
                self.status = self.STATUS_HOLD_STILL_AFTER_LOSS
                self.confirm_count = 0
                self.candidate_name = ""
                self.tracked_name = ""
                self.lost_count = 0
                self.logged_hold_still = True
                self.get_logger().info(
                    f"tracked face lost, hold still until next sound or face reacquired: name={lost_name}"
                )
            return

        self.lost_count = 0
        obj_cx = float(tracked_face["cx"])
        obj_cy = float(tracked_face["cy"])
        distance_to_prev = math.hypot(
            obj_cx - self.track_object_pos[0],
            obj_cy - self.track_object_pos[1],
        )
        if distance_to_prev > self.track_match_distance_px:
            self.lost_count += 1
            if self.lost_count >= self.lost_face_frames:
                lost_name = self.tracked_name
                self.status = self.STATUS_HOLD_STILL_AFTER_LOSS
                self.confirm_count = 0
                self.candidate_name = ""
                self.tracked_name = ""
                self.lost_count = 0
                self.logged_hold_still = True
                self.get_logger().info(
                    f"tracked face jumped too far, hold still until next sound or face reacquired: name={lost_name}"
                )
            return

        target_yaw_deg = current_yaw_deg + (
            (obj_cx - self.image_width / 2.0) * self.resolution_deg_per_pixel
        )
        target_pitch_deg = current_pitch_deg + (
            (obj_cy - self.image_height / 2.0) * self.resolution_deg_per_pixel
        )
        limited_yaw_deg = self._limit_step(
            target_yaw_deg, current_yaw_deg, self.max_tracking_yaw_step_deg
        )
        limited_pitch_deg = self._limit_step(
            target_pitch_deg, current_pitch_deg, self.max_tracking_pitch_step_deg
        )
        if (
            abs(limited_yaw_deg - target_yaw_deg) > 1e-6
            or abs(limited_pitch_deg - target_pitch_deg) > 1e-6
        ):
            self.get_logger().warning(
                "limit abnormal tracking jump: "
                f"face=({obj_cx:.1f},{obj_cy:.1f}) "
                f"target_yaw={target_yaw_deg:.2f}->{limited_yaw_deg:.2f}, "
                f"target_pitch={target_pitch_deg:.2f}->{limited_pitch_deg:.2f}"
            )
        self._publish_neck_command(limited_yaw_deg, limited_pitch_deg)
        self.track_object_pos[0] = obj_cx
        self.track_object_pos[1] = obj_cy

    def _handle_hold_still_after_loss(
        self, faces: list[dict[str, object]]
    ) -> None:
        center_face = self._select_center_face(faces)
        if center_face is None:
            self.confirm_count = 0
            self.candidate_name = ""
            return

        center_name = str(center_face["name"])
        if center_name == self.candidate_name:
            self.confirm_count += 1
        else:
            self.candidate_name = center_name
            self.confirm_count = 1

        if self.confirm_count < self.face_confirm_frames:
            return

        self.tracked_name = center_name
        self.track_object_pos[0] = float(center_face["cx"])
        self.track_object_pos[1] = float(center_face["cy"])
        self.status = self.STATUS_FACE_TRACKING
        self.lost_count = 0
        self.confirm_count = 0
        self.candidate_name = ""
        self.logged_hold_still = False
        self.get_logger().info(f"resume face tracking: tracked_name={self.tracked_name}")

    def inference_loop(self) -> None:
        while self.running and rclpy.ok():
            with self.img_lock:
                image = None if self.latest_img is None else self.latest_img.copy()
            if image is None:
                time.sleep(0.02)
                continue
            if self.latest_neck_state is None:
                time.sleep(0.02)
                continue

            current_yaw_deg = float(self.latest_neck_state.neck_yaw) / 100.0
            current_pitch_deg = float(self.latest_neck_state.neck_pitch) / 100.0
            aim_to_sound = self._has_aim_to_sound(
                self.sound_angle_deg, current_yaw_deg, self.aim_angle_threshold_deg
            )

            faces = self._recognize_faces(image)
            highlight_name = self.tracked_name if self.status == self.STATUS_FACE_TRACKING else ""

            if self.status == self.STATUS_SOUND_TURNING:
                self._handle_sound_turning(current_pitch_deg, aim_to_sound)
            elif self.status == self.STATUS_FACE_CONFIRMING:
                self._handle_face_confirming(faces, current_pitch_deg, aim_to_sound)
                highlight_name = self.candidate_name
            elif self.status == self.STATUS_FACE_TRACKING:
                self._handle_face_tracking(faces, current_yaw_deg, current_pitch_deg)
                highlight_name = self.tracked_name
            elif self.status == self.STATUS_HOLD_STILL_AFTER_LOSS:
                self._handle_hold_still_after_loss(faces)

            visual = self._draw_faces(faces, image, highlight_name)
            visual = self._annotate_debug(visual, aim_to_sound)
            self._set_display_image(visual)
            self.prev_sound_angle_deg = self.sound_angle_deg
            time.sleep(0.01)

    def destroy_node(self) -> bool:
        self.running = False
        if hasattr(self, "camera") and self.camera is not None:
            try:
                self.camera.release()
            except Exception:
                pass
        if self.display_window_ready:
            try:
                cv2.destroyWindow(self.display_window_name)
            except Exception:
                pass
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = SoundPriorityFaceTrackNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
