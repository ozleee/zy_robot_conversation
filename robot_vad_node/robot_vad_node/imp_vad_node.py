#!/usr/bin/env python3
"""
Silero VAD 节点 - 流式优化版本（修复帧长度问题）
确保音频帧长度符合Silero VAD的特定要求
"""

import math
from collections import deque

import numpy as np
import rclpy
import torch
from rclpy.node import Node
from std_msgs.msg import Bool, Int16MultiArray

try:
    from silero_vad import load_silero_vad

    SILERO_AVAILABLE = True
except ImportError:
    SILERO_AVAILABLE = False
    print("Warning: silero_vad not available, falling back to webrtcvad")
    import webrtcvad


class ImpVadNode(Node):
    def __init__(self):
        super().__init__("imp_vad_node")

        self.declare_parameter("sample_rate", 16000)
        self.declare_parameter("frame_ms", 332)
        self.declare_parameter("aggressiveness", 3)
        self.declare_parameter("pre_speech_ms", 100)
        self.declare_parameter("post_speech_ms", 300)
        self.declare_parameter("threshold", 0.6)
        self.declare_parameter("min_speech_duration_ms", 100)
        self.declare_parameter("min_silence_duration_ms", 80)
        self.declare_parameter("use_silero", True)
        self.declare_parameter("streaming_mode", True)
        self.declare_parameter("trigger_consecutive_frames", 5)

        self.sr = int(self.get_parameter("sample_rate").value)
        self.frame_ms = int(self.get_parameter("frame_ms").value)
        self.pre_ms = int(self.get_parameter("pre_speech_ms").value)
        self.post_ms = int(self.get_parameter("post_speech_ms").value)
        self.use_silero = bool(self.get_parameter("use_silero").value)
        self.threshold = float(self.get_parameter("threshold").value)
        self.streaming_mode = bool(self.get_parameter("streaming_mode").value)
        self.trigger_consecutive_frames = max(
            2, int(self.get_parameter("trigger_consecutive_frames").value)
        )

        if self.use_silero:
            if self.sr == 8000:
                self.required_frame_samples = 256
                self.required_frame_ms = 32
            elif self.sr == 16000:
                self.required_frame_samples = 512
                self.required_frame_ms = 32
            elif self.sr == 48000:
                self.required_frame_samples = 1536
                self.required_frame_ms = 32
            else:
                self.get_logger().warn(
                    f"Unsupported sample rate {self.sr}, using 16000Hz settings"
                )
                self.sr = 16000
                self.required_frame_samples = 512
                self.required_frame_ms = 32
        else:
            self.required_frame_samples = int(self.frame_ms / 1000 * self.sr)
            self.required_frame_ms = self.frame_ms

        if self.frame_ms != self.required_frame_ms:
            self.get_logger().info(
                f"Adjusting frame_ms from {self.frame_ms} to {self.required_frame_ms} "
                "for Silero VAD compatibility"
            )
            self.frame_ms = self.required_frame_ms

        self.frame_samples = self.required_frame_samples
        self.frame_bytes = self.frame_samples * 2
        self.audio_buffer = np.array([], dtype=np.int16)
        self.buffer_max_frames = 10

        if self.use_silero and SILERO_AVAILABLE:
            self.init_silero_vad()
        else:
            self.init_webrtc_vad()

        self.sub = self.create_subscription(
            Int16MultiArray, "audio_data", self.on_frame, 10
        )
        self.pub_pcm = self.create_publisher(Int16MultiArray, "/vad/speech_pcm", 10)
        self.pub_evt = self.create_publisher(Bool, "/vad/event", 10)

        self.triggered = False
        self.ring = deque(maxlen=math.ceil(self.pre_ms / self.frame_ms))
        self.trailing = 0
        self.trailing_limit = math.ceil(self.post_ms / self.frame_ms)

        self.speech_prob_history = deque(maxlen=10)
        self.consecutive_speech_count = 0
        self.consecutive_silence_count = 0

        self.frame_count = 0
        self.speech_frame_count = 0

        self.get_logger().info(
            f"VadNode started: sr={self.sr}, frame={self.frame_ms}ms, "
            f"frame_samples={self.frame_samples}, "
            f"trigger_consecutive_frames={self.trigger_consecutive_frames}, "
            f'using {"Silero Streaming" if self.use_silero and SILERO_AVAILABLE and self.streaming_mode else "WebRTC"} VAD'
        )

    def init_silero_vad(self):
        try:
            self.silero_model = load_silero_vad(onnx=True)
            if hasattr(self.silero_model, "reset_states"):
                self.silero_model.reset_states()
            self.get_logger().info(
                f"Silero VAD initialized for {self.sr}Hz, "
                f"required frame: {self.frame_samples} samples "
                f"({self.frame_ms}ms), threshold={self.threshold}"
            )
        except Exception as exc:
            self.get_logger().error(f"Failed to initialize Silero VAD: {exc}")
            self.get_logger().info("Falling back to WebRTC VAD")
            self.use_silero = False
            self.init_webrtc_vad()

    def init_webrtc_vad(self):
        try:
            self.vad = webrtcvad.Vad(int(self.get_parameter("aggressiveness").value))
            self.get_logger().info("WebRTC VAD initialized")
        except Exception as exc:
            self.get_logger().error(f"Failed to initialize WebRTC VAD: {exc}")
            raise

    def process_audio_buffer(self, new_audio: np.ndarray) -> list:
        self.audio_buffer = np.concatenate([self.audio_buffer, new_audio])
        complete_frames = []

        while len(self.audio_buffer) >= self.frame_samples:
            frame = self.audio_buffer[: self.frame_samples]
            complete_frames.append(frame)
            self.audio_buffer = self.audio_buffer[self.frame_samples :]

        if len(self.audio_buffer) > self.frame_samples * self.buffer_max_frames:
            self.get_logger().warn(
                f"Audio buffer too large ({len(self.audio_buffer)} samples), truncating"
            )
            self.audio_buffer = self.audio_buffer[-self.frame_samples * 2 :]

        return complete_frames

    def detect_speech_silero(self, audio_data: np.ndarray):
        try:
            if len(audio_data) != self.frame_samples:
                self.get_logger().warn(
                    f"Invalid frame length: got {len(audio_data)}, "
                    f"expected {self.frame_samples}."
                )
                return False, 0.0

            audio_float = audio_data.astype(np.float32) / 32768.0
            audio_tensor = torch.from_numpy(audio_float)
            with torch.no_grad():
                speech_prob = self.silero_model(audio_tensor, self.sr).item()
            is_speech = speech_prob > self.threshold
            return is_speech, speech_prob
        except Exception as exc:
            self.get_logger().error(f"Error in Silero VAD detection: {exc}")
            return False, 0.0

    def detect_speech_webrtc(self, audio_data: np.ndarray) -> bool:
        import struct

        if len(audio_data) != self.frame_samples:
            return False
        data = struct.pack("<" + "h" * len(audio_data), *audio_data)
        return self.vad.is_speech(data, sample_rate=self.sr)

    def update_speech_state(self, is_speech: bool, speech_prob: float):
        self.speech_prob_history.append(speech_prob)

        if is_speech:
            self.consecutive_speech_count += 1
            self.consecutive_silence_count = 0
        else:
            self.consecutive_silence_count += 1
            self.consecutive_speech_count = 0

        self.frame_count += 1
        if is_speech:
            self.speech_frame_count += 1

        if self.frame_count % 100 == 0:
            speech_ratio = self.speech_frame_count / 100
            self.get_logger().debug(
                f"Frame {self.frame_count}: Speech ratio={speech_ratio:.2f}, "
                f"Avg prob={np.mean(list(self.speech_prob_history)):.3f}"
            )
            self.speech_frame_count = 0

    def on_frame(self, msg: Int16MultiArray):
        if not msg.data:
            return

        audio_frame = np.array(msg.data, dtype=np.int16)
        if len(audio_frame) != self.frame_samples:
            self.get_logger().warn(
                f"Input frame length mismatch: got {len(audio_frame)}, "
                f"expected {self.frame_samples}. Buffering for VAD."
            )

        frames_to_process = self.process_audio_buffer(audio_frame)
        for frame in frames_to_process:
            if self.use_silero and SILERO_AVAILABLE:
                is_speech, speech_prob = self.detect_speech_silero(frame)
            else:
                is_speech = self.detect_speech_webrtc(frame)
                speech_prob = 1.0 if is_speech else 0.0

            self.update_speech_state(is_speech, speech_prob)

            if not self.triggered:
                self.ring.append(frame)
                if self.consecutive_speech_count >= self.trigger_consecutive_frames:
                    self.triggered = True
                    self.pub_evt.publish(Bool(data=True))
                    for buffered_frame in self.ring:
                        self.pub_pcm.publish(
                            Int16MultiArray(data=buffered_frame.astype(np.int16).tolist())
                        )
                    self.ring.clear()
                    self.trailing = 0
            else:
                self.pub_pcm.publish(Int16MultiArray(data=frame.astype(np.int16).tolist()))
                if is_speech:
                    self.trailing = 0
                else:
                    self.trailing += 1
                    if self.trailing >= self.trailing_limit:
                        self.triggered = False
                        self.trailing = 0
                        self.consecutive_speech_count = 0
                        self.consecutive_silence_count = 0
                        self.pub_evt.publish(Bool(data=False))


def main(args=None):
    rclpy.init(args=args)
    node = ImpVadNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
