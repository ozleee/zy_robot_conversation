import json
import os
import time
import uuid
from typing import List

import numpy as np
import rclpy
from funasr.utils.postprocess_utils import rich_transcription_postprocess
from rclpy.node import Node
from std_msgs.msg import Bool, Int16MultiArray, String

from robot_conversation_common.monitor_protocol import (
    build_asr_payload,
    build_monitor_event,
)


os.environ["CUDA_VISIBLE_DEVICES"] = "0"


class AsrNode(Node):
    def __init__(self):
        super().__init__("asr_node")

        self.declare_parameter("sample_rate", 16000)
        self.declare_parameter("language", "zh")
        self.declare_parameter("model_size_or_path", "checkpoints/SenseVoiceSmall")
        self.declare_parameter("device", "cuda:0")
        self.declare_parameter("emit_partial", False)
        self.declare_parameter("partial_interval_ms", 800)

        self.sr = int(self.get_parameter("sample_rate").value)
        self.model_size_or_path = self.get_parameter("model_size_or_path").value
        self.device = self.get_parameter("device").value
        self.emit_partial = bool(self.get_parameter("emit_partial").value)
        self.partial_interval_ms = int(self.get_parameter("partial_interval_ms").value)
        self.language = self.get_parameter("language").value

        from funasr import AutoModel

        model_path = self._resolve_model_path(self.model_size_or_path)
        self.model_path = model_path
        self.model = AutoModel(
            model=self.model_path,
            trust_remote_code=False,
            vad_model=None,
            punc_model=None,
            disable_update=True,
            disable_postprocess=False,
            hub="ms",
            device=self.device,
        )

        self.buffer = []
        self.in_speech = False

        self.save_audio = True
        self.audio_file = None
        self.audio_filename = None

        self.sub_pcm = self.create_subscription(
            Int16MultiArray, "/vad/speech_pcm", self.on_pcm, 50
        )
        self.sub_evt = self.create_subscription(Bool, "/vad/event", self.on_event, 10)
        self.pub_text = self.create_publisher(String, "/asr/text", 10)
        self.pub_partial = self.create_publisher(String, "/asr/partial_text", 10)
        self.pub_monitor = self.create_publisher(String, "/monitor/events", 50)

        self.partial_timer = None
        if self.emit_partial:
            self.partial_timer = self.create_timer(
                self.partial_interval_ms / 1000.0, self._emit_partial
            )

        self._init_audio_saving()

        self.get_logger().info(
            f"AsrNode started: sr={self.sr}, model path: {self.model_path}, "
            f"是否保存音频：{self.save_audio}"
        )

    def _resolve_model_path(self, model_path: str) -> str:
        if os.path.isabs(model_path):
            return model_path

        local_dir = os.path.dirname(os.path.abspath(__file__))
        candidate = os.path.join(local_dir, model_path)
        if os.path.exists(candidate):
            return candidate

        try:
            from ament_index_python.packages import get_package_share_directory

            share_dir = get_package_share_directory("robot_asr_node")
            return os.path.join(share_dir, model_path)
        except Exception:
            return candidate

    def _init_audio_saving(self):
        if self.save_audio:
            configured_dir = os.environ.get("RECORDED_AUDIO_DIR", "").strip()
            if configured_dir:
                self.save_directory = configured_dir
            else:
                self.save_directory = os.path.join(os.getcwd(), "recorded_audio")
            if not os.path.exists(self.save_directory):
                os.makedirs(self.save_directory)
                self.get_logger().info(
                    f"Created audio save directory: {self.save_directory}"
                )
            self.get_logger().info(f"Audio save directory: {self.save_directory}")

    def _start_audio_saving(self):
        if not self.save_audio:
            return

        import wave
        from datetime import datetime

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.audio_filename = os.path.join(self.save_directory, f"speech_{timestamp}.wav")
        self.audio_file = wave.open(self.audio_filename, "wb")
        self.audio_file.setnchannels(1)
        self.audio_file.setsampwidth(2)
        self.audio_file.setframerate(self.sr)
        self.get_logger().info(f"Started recording audio to: {self.audio_filename}")

    def _save_audio_data(self, audio_data):
        if not self.save_audio or self.audio_file is None:
            return
        audio_bytes = np.array(audio_data, dtype=np.int16).tobytes()
        self.audio_file.writeframes(audio_bytes)

    def _stop_audio_saving(self):
        if self.audio_file is not None:
            self.audio_file.close()
            self.audio_file = None
            self.get_logger().info(f"Stopped recording audio: {self.audio_filename}")
            self._cleanup_old_audio_files()

    def _cleanup_old_audio_files(self):
        if not self.save_audio or not hasattr(self, "save_directory"):
            return

        try:
            audio_files = []
            if os.path.exists(self.save_directory):
                for filename in os.listdir(self.save_directory):
                    if filename.endswith(".wav"):
                        filepath = os.path.join(self.save_directory, filename)
                        audio_files.append((os.path.getmtime(filepath), filepath, filename))

            if len(audio_files) > 10:
                audio_files.sort(key=lambda item: item[0])
                for _, old_filepath, old_filename in audio_files[: len(audio_files) - 10]:
                    os.remove(old_filepath)
                    self.get_logger().info(f"Deleted old audio file: {old_filename}")
        except Exception as exc:
            self.get_logger().warn(f"Error cleaning up old audio files: {exc}")

    def on_event(self, msg: Bool):
        if msg.data and not self.in_speech:
            self.in_speech = True
            self.buffer.clear()
        elif (not msg.data) and self.in_speech:
            self.in_speech = False
            pcm_data = list(self.buffer)
            self.buffer.clear()

            recognize_started_at = time.time()
            text = self.recognize_once(pcm_data)
            asr_elapsed_ms = (time.time() - recognize_started_at) * 1000.0
            if len(text) <= 1:
                text = ""
            self.get_logger().info(f"{text} {len(text)}")

            if text:
                self._start_audio_saving()
                self._save_audio_data(pcm_data)
                self._stop_audio_saving()
                asr_payload = build_asr_payload(
                    text,
                    request_id=str(uuid.uuid4()),
                    source="voice",
                    asr_elapsed_ms=asr_elapsed_ms,
                )
                asr_data = json.dumps(asr_payload, indent=2, ensure_ascii=False)
                self.pub_text.publish(String(data=asr_data))
                self.pub_monitor.publish(
                    String(
                        data=json.dumps(
                            build_monitor_event(
                                "asr_result",
                                asr_payload["requestid"],
                                text=text,
                                source="voice",
                                asr_elapsed_ms=asr_elapsed_ms,
                            ),
                            ensure_ascii=False,
                        )
                    )
                )

    def on_pcm(self, msg: Int16MultiArray):
        if self.in_speech:
            self.buffer.extend(msg.data)

    def recognize_once(self, pcm_data: List[int]) -> str:
        if not pcm_data:
            return ""

        audio = np.array(pcm_data, dtype=np.int16).astype(np.float32) / 32768.0
        res = self.model.generate(
            input=audio,
            cache={},
            language=self.language if self.language not in (None, "", "auto") else "auto",
            use_itn=True,
            batch_size=1,
        )

        if isinstance(res, list) and len(res) > 0:
            return rich_transcription_postprocess(res[0]["text"])
        if isinstance(res, dict):
            return res.get("text", "").strip()
        return str(res).strip() if res else ""

    def _emit_partial(self):
        if self.emit_partial and self.in_speech and len(self.buffer) > 0:
            min_samples = int(self.sr * 0.6)
            if len(self.buffer) >= min_samples:
                text = self.recognize_once(list(self.buffer))
                if text:
                    self.pub_partial.publish(String(data=text))


def main():
    rclpy.init()
    node = AsrNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
