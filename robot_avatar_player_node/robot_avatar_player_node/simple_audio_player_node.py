import json
import threading
import time
from collections import deque

import numpy as np
import rclpy
import sounddevice as sd
from rclpy.node import Node
from scipy.signal import resample_poly
from std_msgs.msg import Int16MultiArray, String

from robot_conversation_common.monitor_protocol import build_monitor_event


class SimpleAudioPlayerNode(Node):
    def __init__(self):
        super().__init__("simple_audio_player_node")

        self.declare_parameter("pcm_topic", "tts_data")
        self.declare_parameter("clear_audio_topic", "clear_audio_buffer")
        self.declare_parameter("interrupt_topic", "/vlm/interrupt")
        self.declare_parameter("feedback_topic", "player_feedback")
        self.declare_parameter("output_sample_rate", 16000)
        self.declare_parameter("output_channels", 1)
        self.declare_parameter("output_device", -1)
        self.declare_parameter("audio_frame_ms", 40)
        self.declare_parameter("warmup_ms", 200)

        pcm_topic = str(self.get_parameter("pcm_topic").value).strip()
        clear_audio_topic = str(self.get_parameter("clear_audio_topic").value).strip()
        interrupt_topic = str(self.get_parameter("interrupt_topic").value).strip()
        feedback_topic = str(self.get_parameter("feedback_topic").value).strip()

        self.output_sample_rate = int(self.get_parameter("output_sample_rate").value)
        self.output_channels = int(self.get_parameter("output_channels").value)
        self.output_device = int(self.get_parameter("output_device").value)
        self.audio_frame_ms = int(self.get_parameter("audio_frame_ms").value)
        self.warmup_ms = int(self.get_parameter("warmup_ms").value)

        self.audio_blocksize = int(self.output_sample_rate * self.audio_frame_ms / 1000)
        self.audio_warmup_units = max(1, int(self.warmup_ms / self.audio_frame_ms))
        self.src_sample_rate = 16000

        self.audio_lock = threading.Lock()
        self.audio_frame_queue = deque()
        self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
        self.audio_started = False
        self.playback_primed = False
        self.current_request_id = ""
        self.current_request_active = False
        self.last_underrun_log_ts = 0.0

        self.device_name = "unknown"
        self.output_device_info = None
        self.output_device_index = None
        self.output_device_selection_tag = "unknown"

        self.pcm_sub = self.create_subscription(
            Int16MultiArray, pcm_topic, self.on_pcm, 50
        )
        self.clear_sub = self.create_subscription(
            String, clear_audio_topic, self.on_clear_audio, 10
        )
        self.interrupt_sub = self.create_subscription(
            String, interrupt_topic, self.on_interrupt, 10
        )
        self.feedback_pub = self.create_publisher(String, feedback_topic, 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)

        self.stream = self._setup_output_stream()
        self.device_info_timer = self.create_timer(5.0, self._republish_output_device_info)

        self._feedback("initialized", "simple audio player ready")
        self.get_logger().info(
            f"ready: pcm_topic={pcm_topic}, clear_audio_topic={clear_audio_topic}, "
            f"interrupt_topic={interrupt_topic}, output_sr={self.output_sample_rate}, "
            f"output_channels={self.output_channels}, blocksize={self.audio_blocksize}"
        )

    def _feedback(self, status: str, message: str) -> None:
        self.feedback_pub.publish(
            String(
                data=json.dumps(
                    {
                        "node": "simple_audio_player",
                        "status": status,
                        "message": message,
                    },
                    ensure_ascii=False,
                )
            )
        )
        if status != "played":
            self.get_logger().info(f"{status}: {message}")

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

    def _publish_output_device_info(self, info: dict, idx, tag: str) -> None:
        self.output_device_info = info
        self.output_device_index = idx
        self.output_device_selection_tag = tag
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(
                        "audio_output_device",
                        "system",
                        name=str(info.get("name", "unknown")),
                        device_index=-1 if idx is None else int(idx),
                        channels=int(info.get("max_output_channels", 0)),
                        default_samplerate=float(info.get("default_samplerate", 0.0)),
                        selection_tag=tag,
                    ),
                    ensure_ascii=False,
                )
            )
        )

    def _republish_output_device_info(self) -> None:
        if self.output_device_info is not None:
            self._publish_output_device_info(
                self.output_device_info,
                self.output_device_index,
                self.output_device_selection_tag,
            )

    def _log_audio_device_info(self, device, tag: str) -> None:
        info = sd.query_devices(device=device, kind="output")
        try:
            idx = sd.default.device[1] if device is None else device
        except Exception:
            idx = device
        self.device_name = str(info.get("name", "unknown"))
        self.get_logger().info(
            f"Audio output device ({tag}): index={idx}, name={self.device_name}, "
            f"max_output_channels={info.get('max_output_channels')}, "
            f"default_samplerate={info.get('default_samplerate')}"
        )
        self._publish_output_device_info(info, idx, tag)

    def find_best_output_device(self):
        try:
            devices = sd.query_devices()
        except Exception as exc:
            self.get_logger().warn(f"find_best_output_device failed: {exc}")
            return None

        best_device = None
        best_score = 0
        for index, dev in enumerate(devices):
            if int(dev.get("max_output_channels", 0)) <= 0:
                continue
            score = 0
            name = str(dev.get("name", "")).lower()
            if "dov" in name:
                score += 10
            if score > best_score:
                best_score = score
                best_device = index
        return best_device

    def _setup_output_stream(self):
        device = self.find_best_output_device() if self.output_device == -1 else self.output_device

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
            return stream
        except Exception as exc:
            self.get_logger().warn(f"Failed to use requested output device: {exc}")

        try:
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
            return stream
        except Exception as exc:
            self.get_logger().warn(f"Failed to use default output device: {exc}")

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
        return stream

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

    def _configure_source_audio(self, src_sr: int) -> None:
        src_sr = int(src_sr)
        if src_sr <= 0:
            src_sr = 16000
        self.src_sample_rate = src_sr

    def _convert_audio_frame(self, pcm_src: np.ndarray) -> np.ndarray:
        pcm = pcm_src
        if self.src_sample_rate != self.output_sample_rate:
            gcd = np.gcd(self.src_sample_rate, self.output_sample_rate)
            up = self.output_sample_rate // gcd
            down = self.src_sample_rate // gcd
            pcm_f = resample_poly(pcm.astype(np.float32), up, down)
            pcm = np.clip(pcm_f, -32768, 32767).astype(np.int16)

        if self.output_channels == 1:
            return pcm.reshape(-1, 1)
        return np.repeat(pcm.reshape(-1, 1), self.output_channels, axis=1)

    def _clear_audio_buffers(self) -> None:
        with self.audio_lock:
            self.audio_frame_queue.clear()
            self.audio_tail = np.empty((0, self.output_channels), dtype=np.int16)
            self.audio_started = False
            self.playback_primed = False
            self.current_request_active = False
            self.last_underrun_log_ts = 0.0

    def _try_start_playback(self) -> None:
        with self.audio_lock:
            queue_len = len(self.audio_frame_queue)
            if not self.playback_primed and queue_len >= self.audio_warmup_units:
                self.audio_started = True
                self.playback_primed = True
                self._feedback(
                    "playback_started",
                    f"request_id={self.current_request_id}, audio_queue={queue_len}",
                )
                self._publish_monitor_event(
                    "audio_playback_started",
                    self.current_request_id,
                    audio_queue=int(queue_len),
                    warmup_units=int(self.audio_warmup_units),
                    warmup_ms=int(self.warmup_ms),
                )
            elif self.playback_primed and queue_len > 0:
                self.audio_started = True

    def _play_audio_callback(self, outdata, frames, _time_info, status) -> None:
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
                    if not self.audio_frame_queue:
                        break
                    blk = self.audio_frame_queue.popleft()
                    take = min(need, blk.shape[0])
                    outdata[pos : pos + take, :] = blk[:take]
                    pos += take
                    need -= take
                    if take < blk.shape[0]:
                        self.audio_tail = blk[take:]
                        break

                if self.current_request_active and self.audio_tail.shape[0] == 0:
                    now = time.monotonic()
                    if now - self.last_underrun_log_ts >= 0.5 and not self.audio_frame_queue:
                        self.last_underrun_log_ts = now
                        self.get_logger().info(
                            f"playback underrun: request_id={self.current_request_id}"
                        )
        except Exception as exc:
            self.get_logger().error(f"audio callback error: {exc}")
            outdata[:] = 0

    def on_pcm(self, msg: Int16MultiArray) -> None:
        request_id, status = self._parse_pcm_meta(msg)
        data = list(msg.data)

        if request_id and request_id != self.current_request_id:
            self._clear_audio_buffers()
            self.current_request_id = request_id
            self.current_request_active = True
            self._feedback("new_request", f"switch to request: {request_id}")

        if not data:
            if status == "done" and self.current_request_id:
                self.current_request_active = False
                self._publish_monitor_event("audio_stream_done", self.current_request_id)
                self._feedback("done", f"{self.current_request_id} audio done")
            return

        src_frame = np.asarray(data, dtype=np.int16)
        blk = self._convert_audio_frame(src_frame)

        with self.audio_lock:
            self.audio_frame_queue.append(blk)

        self._try_start_playback()

    def on_clear_audio(self, msg: String) -> None:
        if str(msg.data).strip() == "clear":
            rid = self.current_request_id
            self._clear_audio_buffers()
            if rid:
                self._publish_monitor_event("audio_buffer_cleared", rid, source="clear_audio")
            self._feedback("cleared", "audio buffer cleared")

    def on_interrupt(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if data.get("status") != "interrupt":
            return
        rid = str(data.get("requestid", "")).strip() or self.current_request_id
        self._clear_audio_buffers()
        if rid:
            self._publish_monitor_event("audio_buffer_cleared", rid, source="interrupt")
        self._feedback("cleared", f"interrupt current audio request: {rid}")

    def destroy_node(self):
        try:
            if hasattr(self, "stream") and self.stream is not None:
                self.stream.stop()
                self.stream.close()
        finally:
            return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = SimpleAudioPlayerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
