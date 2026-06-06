# mic_node.py
import json

import numpy as np
import rclpy
import sounddevice as sd
from rclpy.node import Node
from scipy.signal import resample_poly
from std_msgs.msg import Int16MultiArray, String

from robot_conversation_common.monitor_protocol import build_monitor_event


class MicNode(Node):
    def __init__(self):
        super().__init__("mic_node")
        self.declare_parameter("sample_rate", 16000)
        self.declare_parameter("channels", 1)
        self.declare_parameter("frame_ms", 32)
        self.declare_parameter("device_index", -1)

        self.publisher_ = self.create_publisher(Int16MultiArray, "audio_data", 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)

        self.input_device = int(self.get_parameter("device_index").value)
        self._auto_detect_device()
        self.device_info = sd.query_devices(self.input_device)
        self.get_logger().info(
            f"Using device: {self.device_info['name'], self.input_device}"
        )

        self.sample_rate = int(self.get_parameter("sample_rate").value)
        self._validate_parameters()
        self.channels = int(self.get_parameter("channels").value)
        self.frame_ms = int(self.get_parameter("frame_ms").value)

        self.get_logger().info(f"Sample rate: {self.sample_rate} Hz")
        self.get_logger().info(f"Channels: {self.channels}")
        self._publish_device_info(self.device_info)

        try:
            self.stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                device=self.input_device,
                callback=self.audio_callback,
                blocksize=int(self.sample_rate * self.frame_ms / 1000),
            )
            self.stream.start()
            self.get_logger().info("Mic Node started successfully")
            self.health_timer = self.create_timer(5.0, self._health_check)
        except Exception as exc:
            self.get_logger().error(f"Failed to start mic node: {exc}")

    def _publish_device_info(self, device_info):
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(
                        "audio_input_device",
                        "system",
                        name=str(device_info.get("name", "unknown")),
                        device_index=int(self.input_device),
                        sample_rate=int(self.sample_rate),
                        channels=int(self.channels),
                        default_samplerate=float(
                            device_info.get("default_samplerate", 0.0)
                        ),
                        max_input_channels=int(device_info.get("max_input_channels", 0)),
                    ),
                    ensure_ascii=False,
                )
            )
        )

    def _auto_detect_device(self):
        if self.get_parameter("device_index").value == -1:
            self.input_device = self.find_best_input_device()
        else:
            self.input_device = int(self.get_parameter("device_index").value)

    def _validate_parameters(self):
        sample_rate = self.get_parameter("sample_rate").value
        if sample_rate not in [8000, 16000, 22050, 44100, 48000]:
            self.get_logger().warn(
                f"Unsupported sample rate: {sample_rate}, using 16000"
            )
            self.sample_rate = 16000

    def find_best_input_device(self):
        devices = sd.query_devices()
        best_device = None
        best_score = 0

        for index, device in enumerate(devices):
            if device["max_input_channels"] > 0:
                score = 0
                if any(
                    keyword in device["name"].lower() for keyword in ["dov", "yundea"]
                ):
                    score += 10

                if score > best_score:
                    best_score = score
                    best_device = index

        return best_device if best_device is not None else 0

    def _health_check(self):
        if hasattr(self, "stream"):
            try:
                if hasattr(self, "device_info"):
                    self._publish_device_info(self.device_info)
                if not self.stream.active:
                    self.get_logger().warn("Audio stream inactive, restart is required")
            except Exception as exc:
                self.get_logger().error(f"Health check failed: {exc}")

    def audio_callback(self, indata, frames, time, status):
        if status:
            self.get_logger().warn(f"Audio stream status: {status}")
        if self.channels == 2:
            if indata.shape[1] == 1:
                indata = indata[:, 0]
            else:
                indata = np.mean(indata, axis=1)
            indata = resample_poly(indata, up=1, down=3)
            audio_data = np.clip(indata * 32767, -32768, 32767).astype(np.int16)
        else:
            audio_data = np.clip(indata[:, 0] * 32767, -32768, 32767).astype(np.int16)

        msg = Int16MultiArray()
        msg.data = audio_data.flatten().tolist()
        self.publisher_.publish(msg)

    def destroy_node(self):
        if hasattr(self, "stream"):
            self.stream.stop()
            self.stream.close()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    mic_node = MicNode()
    rclpy.spin(mic_node)
    mic_node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
